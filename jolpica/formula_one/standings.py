from __future__ import annotations

import logging
import math
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum
from typing import Literal, overload

from django.db.models import Count, Prefetch, Q

from .models import (
    ChampionshipAdjustment,
    ChampionshipAdjustmentType,
    ChampionshipSystem,
    EligibilityChampionshipScheme,
    FastestLapPointScheme,
    PointSystem,
    PositionPointScheme,
    Season,
    Session,
    SessionEntry,
    SessionType,
)
from .models.managed_views import DriverChampionship, TeamChampionship
from .utils import calculate_championship_points

logger = logging.getLogger(__name__)


def update_championship_standings_in_db(season_years: set[int]) -> None:
    team_standings = []
    driver_standings = []

    seasons = (
        Season.objects.filter(year__in=season_years)
        .select_related("championship_system")
        .prefetch_related("championship_adjustments")
    )

    for season in seasons:
        season_data = SeasonData.from_season(season)
        driver_objs = season_data.generate_standings(Group.DRIVER)
        driver_standings.extend(driver_objs)
        team_objs = season_data.generate_standings(Group.TEAM)
        team_standings.extend(team_objs)

    unique_fields = ["session_id", "driver_id"]
    driver_bulk = DriverChampionship.objects.bulk_create(
        driver_standings,
        update_conflicts=True,
        unique_fields=unique_fields,
        update_fields=[
            f.name
            for f in DriverChampionship._meta.get_fields()
            if getattr(f, "column", None) not in {"id", *unique_fields}
        ],
    )
    driver_pks = [obj.pk for obj in driver_bulk if obj.pk is not None]
    DriverChampionship.objects.filter(year__in=season_years).exclude(pk__in=driver_pks).delete()

    unique_fields = ["session_id", "team_id"]
    team_bulk = TeamChampionship.objects.bulk_create(
        team_standings,
        update_conflicts=True,
        unique_fields=unique_fields,
        update_fields=[
            f.name
            for f in TeamChampionship._meta.get_fields()
            if getattr(f, "column", None) not in {"id", *unique_fields}
        ],
    )
    team_pks = [obj.pk for obj in team_bulk if obj.pk is not None]
    TeamChampionship.objects.filter(year__in=season_years).exclude(pk__in=team_pks).delete()


class Group(Enum):
    DRIVER = 1
    TEAM = 2
    OTHER = 3


@dataclass()
class EntryData:
    round_number: int
    session_number: int

    driver_id: int
    team_id: int

    points: float | None
    position: int | None
    is_classified: bool | None
    fastest_lap_rank: int | None

    @classmethod
    def from_session_entry(cls, entry: SessionEntry) -> EntryData:
        if entry.round_entry and entry.round_entry.round.number and entry.session.number:
            return cls(
                round_number=entry.round_entry.round.number,
                session_number=entry.session.number,
                driver_id=entry.round_entry.team_driver.driver_id,
                team_id=entry.round_entry.team_driver.team_id,
                points=entry.points,
                position=entry.position,
                is_classified=entry.is_classified,
                fastest_lap_rank=entry.fastest_lap_rank,
            )
        raise ValueError("Missing required fields in entry")


@dataclass
class BestQualiRound:
    # Needed to ensure we don't double count for Q1/Q2/Q3
    at_session_number: int
    position: int


class Stats:
    points_by_round: Counter[int]
    finish_counts: Counter[int]
    unclassified_counts: Counter[int]
    best_quali_by_round: dict[int, BestQualiRound]

    group_type: Group
    championship_system: ChampionshipSystem | None
    total_rounds: int | None

    def __init__(
        self,
        points: float | dict | None = None,
        # list of every finish position, or dict of finish position to count
        finish_positions: dict | list | None = None,
        unclassified_positions: dict | list | None = None,
        best_quali_by_round: dict[int, BestQualiRound] | None = None,
        championship_system: ChampionshipSystem | None = None,
        total_rounds: int | None = None,
        group_type: Group = Group.OTHER,
        point_adjustment: float = 0,
    ) -> None:
        if isinstance(points, int | float):
            # If not a dict, we don't know which round the points are from
            logger.warning(f"Creating Stats with non-dict points: {points}.")
            self.points_by_round = Counter({99: points})
        elif points is None:
            self.points_by_round = Counter()
        else:
            self.points_by_round = Counter(points)

        self.finish_counts = Counter(finish_positions if finish_positions is not None else {})
        self.unclassified_counts = Counter(unclassified_positions if unclassified_positions is not None else {})
        self.best_quali_by_round = best_quali_by_round or {}
        self.championship_system = championship_system
        self.total_rounds = total_rounds
        self.group_type = group_type
        self.point_adjustment = point_adjustment

    @property
    def points(self) -> float:
        if self.championship_system is None:
            return self.points_by_round.total()
        if self.total_rounds is None:
            raise ValueError("total_rounds is required to calculate championship points")

        if self.group_type == Group.DRIVER:
            season_split = self.championship_system.driver_season_split
            best_results = self.championship_system.driver_best_results
        elif self.group_type == Group.TEAM:
            season_split = self.championship_system.team_season_split
            best_results = self.championship_system.team_best_results
        else:
            raise NotImplementedError()

        points = calculate_championship_points(
            self.points_by_round,
            season_split,
            best_results,
            self.total_rounds,
        )
        if points is None:
            points = 0

        points = max(0, points + self.point_adjustment)

        return points

    def with_point_adjustment(self, point_adjustment: float) -> Stats:
        """Create a copy of this Stat, with an updated point adjustment"""
        new = self + Stats()
        new.point_adjustment = point_adjustment
        return new

    @staticmethod
    def from_entry(
        entry: EntryData,
        group_type: Group,
        session_type: SessionType,
        session_number: int,
        round_number: int,
        championship_system: ChampionshipSystem | None = None,
        total_rounds: int | None = None,
        should_remove_fastest_lap_points: bool = False,
    ):
        finishes, unclassifies = [], []
        best_quali_by_round = {}
        if session_type == SessionType.RACE and entry.position is not None:
            if entry.is_classified is True:
                finishes.append(entry.position)
            elif entry.is_classified is False:
                unclassifies.append(entry.position)
        elif session_type.startswith("Q") and entry.position is not None:
            best_quali_by_round[round_number] = BestQualiRound(
                at_session_number=session_number, position=entry.position
            )
        if entry.points is None:
            points_by_round = {}
        else:
            points = entry.points
            if should_remove_fastest_lap_points and entry.fastest_lap_rank == 1:
                points = math.ceil(points) - 1  # TODO Handle fractional points from non-fastest lap
            points_by_round = {round_number: points}
        return Stats(
            points_by_round,
            finishes,
            unclassifies,
            best_quali_by_round,
            championship_system,
            total_rounds,
            group_type,
        )

    def _should_use_qualifying_instead_of_unclassified_as_tiebreaker(self) -> bool:
        # Tie breaking:
        #  - If HAS_FINISH_OR_QUALI, tie break by qualifying if not classified finishes,
        #    otherwise tie break by unclassified
        #  - Otherwise, always tie break by unclassified
        return bool(
            not self.finish_counts  # no classified finishes, so qualifying should be tiebreaker in this scheme
            and self.championship_system
            and self.championship_system.eligibility == EligibilityChampionshipScheme.HAS_FINISH_OR_QUALI
        )

    def __eq__(self, other):
        if not isinstance(other, Stats):
            raise NotImplementedError()

        is_eq = (
            self.points == other.points
            and self.finish_counts == other.finish_counts
            and self.unclassified_counts == other.unclassified_counts
        )

        if self._should_use_qualifying_instead_of_unclassified_as_tiebreaker():
            this_quali_counts = Counter([v.position for v in self.best_quali_by_round.values()])
            other_quali_counts = Counter([v.position for v in other.best_quali_by_round.values()])
            is_eq = is_eq and this_quali_counts == other_quali_counts

        return is_eq

    def __gt__(self, other):
        if not isinstance(other, Stats):
            raise NotImplementedError()

        if self.points > other.points:
            return True
        elif self.points < other.points:
            return False

        if self.finish_counts != other.finish_counts:
            for finish in sorted([*self.finish_counts, *other.finish_counts]):
                this_val, other_val = self.finish_counts.get(finish, 0), other.finish_counts.get(finish, 0)
                if this_val == other_val:
                    continue
                else:
                    return this_val > other_val

        if self._should_use_qualifying_instead_of_unclassified_as_tiebreaker():
            this_quali_counts = Counter([v.position for v in self.best_quali_by_round.values()])
            other_quali_counts = Counter([v.position for v in other.best_quali_by_round.values()])
            for qualification in sorted([*this_quali_counts, *other_quali_counts]):
                this_val, other_val = (
                    this_quali_counts.get(qualification, 0),
                    other_quali_counts.get(qualification, 0),
                )
                if this_val == other_val:
                    continue
                else:
                    return this_val > other_val
        elif self.unclassified_counts != other.unclassified_counts:
            for finish in sorted([*self.unclassified_counts, *other.unclassified_counts]):
                this_val, other_val = self.unclassified_counts.get(finish, 0), other.unclassified_counts.get(finish, 0)
                if this_val == other_val:
                    continue
                else:
                    return this_val > other_val

        return False

    def __add__(self, other):
        if not isinstance(other, Stats):
            raise NotImplementedError()

        # All Stats should have the same number of rounds
        if None not in (self.total_rounds, other.total_rounds) and self.total_rounds != other.total_rounds:
            raise ValueError("Can only add stats of seasons with the same number of rounds")

        if (self.championship_system == other.championship_system and self.group_type == other.group_type) or (
            other == Stats()
        ):
            championship_system = self.championship_system
            total_rounds = self.total_rounds if self.total_rounds is not None else other.total_rounds
            group_type = self.group_type
        elif self == Stats():
            championship_system = other.championship_system
            total_rounds = other.total_rounds
            group_type = other.group_type
        else:
            raise ValueError("Can only add stats of same group type and point system")

        finishes = Counter(self.finish_counts)
        finishes.update(other.finish_counts)
        unclassifieds = Counter(self.unclassified_counts)
        unclassifieds.update(other.unclassified_counts)
        points_by_round = Counter(self.points_by_round)
        points_by_round.update(other.points_by_round)

        best_quali_by_round: dict[int, BestQualiRound] = {}
        for round_num in {*self.best_quali_by_round, *other.best_quali_by_round}:
            self_best = self.best_quali_by_round.get(round_num, None)
            other_best = other.best_quali_by_round.get(round_num, None)
            if other_best and (self_best is None or other_best.at_session_number > self_best.at_session_number):
                best_quali_by_round[round_num] = other_best
            elif self_best and (other_best is None or self_best.at_session_number > other_best.at_session_number):
                best_quali_by_round[round_num] = self_best

        return Stats(
            points_by_round,
            finishes,
            unclassifieds,
            best_quali_by_round,
            championship_system,
            total_rounds,
            group_type,
        )


@dataclass(order=True)
class SessionData:
    round_number: int
    session_number: int

    entry_datas: list[EntryData] = field(compare=False)
    session_type: SessionType
    session_id: int
    round_id: int
    point_system: PointSystem
    championship_system: ChampionshipSystem | None = None
    total_rounds: int | None = None

    @classmethod
    def from_session(
        cls,
        session: Session,
        round_number: int,
        session_type: SessionType,
        championship_system: ChampionshipSystem | None,
        total_rounds: int,
    ) -> SessionData:
        entry_datas = [EntryData.from_session_entry(entry) for entry in session.session_entries.all()]
        if session.number is None:
            raise ValueError("Session must have non-null number")

        return cls(
            round_number=round_number,
            session_number=session.number,
            entry_datas=entry_datas,
            session_type=session_type,
            session_id=session.id,
            round_id=session.round_id,
            point_system=session.point_system,
            championship_system=championship_system,
            total_rounds=total_rounds,
        )

    def group_data_by(self, grouping_type: Group) -> dict[int, list[EntryData]]:
        """Group all entry data by driver_id or team_id.

        Args:
            grouping_type: What to group by

        Raises:
            ValueError for invalid grouping_type

        Returns:
            Mapping of driver_id/team_id to entry data.
        """
        data: dict[int, list[EntryData]] = {}
        for entry_data in self.entry_datas:
            key = entry_data.driver_id if grouping_type == Group.DRIVER else entry_data.team_id
            if key in data:
                data[key].append(entry_data)
            else:
                data[key] = [entry_data]
        return data

    def stats_by_group(self, grouping_type: Group, aggregate: Literal["SUM", "BEST"]) -> dict[int, Stats]:
        """Get a mapping of stats (points/position) by driver or team for the session.

        Args:
            grouping_type: What to get stats by: DRIVER or TEAM
            aggregate: How to aggregate multiple points values in a group: SUM or BEST

        Raises:
            ValueError: Invalid grouping_type or aggregate

        Returns:
            Mapping of group id to points for this session
        """
        # If no points awarded for the group, return empty
        pos_point_scheme = (
            self.point_system.driver_position_points
            if grouping_type == Group.DRIVER
            else self.point_system.team_position_points
        )
        if pos_point_scheme == PositionPointScheme.NONE:
            if (
                self.championship_system
                and self.championship_system.eligibility == EligibilityChampionshipScheme.HAS_FINISH_OR_QUALI
                and self.session_type.startswith("Q")
            ):
                # If no points, but eligibility is based on finish or quali, we should still return stats for standings
                pass
            else:
                return {}

        # If there are points awarded for driver fastest lap, but not for team fastest lap, then
        # we should subtract the fastest lap points from the team points.
        should_remove_fastest_lap_points = False
        if grouping_type == Group.TEAM and self.point_system.team_fastest_lap != self.point_system.driver_fastest_lap:
            if self.point_system.team_fastest_lap != FastestLapPointScheme.NONE:
                raise NotImplementedError(
                    "team fastest lap points different from driver fastest lap points, but team fastest lap is not NONE"
                )
            should_remove_fastest_lap_points = True

        data_map = self.group_data_by(grouping_type)

        stat_map = {}
        for key, entries in data_map.items():
            stats = map(
                lambda x: Stats.from_entry(
                    x,
                    grouping_type,
                    self.session_type,
                    self.session_number,
                    self.round_number,
                    self.championship_system,
                    self.total_rounds,
                    should_remove_fastest_lap_points,
                ),
                entries,
            )
            if aggregate == "SUM":
                stat_map[key] = sum(stats, start=Stats())
            elif aggregate == "BEST":
                stat_map[key] = max(stats)
            else:
                raise ValueError("Invalid aggregate")

        return stat_map


@dataclass()
class SeasonData:
    season_year: int
    session_datas: list[SessionData]
    season_id: int
    total_rounds: int
    championship_system: ChampionshipSystem
    adjustments: dict[tuple[Group, int], ChampionshipAdjustment]
    aggregate_by_grouping: dict[Group, Literal["SUM", "BEST"]]

    @classmethod
    def from_season(cls, season: Season) -> SeasonData:
        # Get all non-cancelled rounds in the season
        rounds = list(
            season.rounds.filter(is_cancelled=False, number__isnull=False).prefetch_related(
                Prefetch(
                    "sessions",
                    to_attr="prefetched_sessions",  # All sessions in each round
                    queryset=Session.objects.all()
                    .annotate(
                        session_entires_count=Count(
                            "session_entries",
                            filter=Q(session_entries__position__isnull=False)
                            | Q(session_entries__points__isnull=False)
                            | Q(session_entries__is_classified__isnull=False),
                        )
                    )
                    .filter(
                        session_entires_count__gt=0
                    )  # Only sessions with outcome data, skip pre-race grid-only entries
                    .select_related("point_system")  # Get point system for each session
                    .prefetch_related(
                        Prefetch(
                            "session_entries",  # Get all entries' info. for each session
                            queryset=SessionEntry.objects.all().select_related(
                                "session", "round_entry", "round_entry__round", "round_entry__team_driver"
                            ),
                        )
                    ),
                )
            )
        )

        # The number of rounds in the season, which some championship systems (e.g. year 1976) use
        # to decide where to split the season and how many results to count in each split. This is
        # the length of the whole season rather than the rounds held so far, as the split must not
        # move as the season progresses

        session_datas = []
        for round in rounds:
            if round.number is None:
                # Should never happen, as we filtered for rounds with non-null numbers
                raise ValueError("Round must have non-null number")
            for session in round.prefetched_sessions:  # Created by Prefetch
                if session.number is None:
                    continue
                session_data = SessionData.from_session(
                    session, round.number, SessionType(session.type), season.championship_system, len(rounds)
                )
                if not cls._should_filter_session(session_data):
                    session_datas.append(session_data)

        adjustments = {}
        for adjustment in season.championship_adjustments.all():
            if adjustment.driver_id:
                adjustments[Group.DRIVER, adjustment.driver_id] = adjustment
            if adjustment.team_id:
                adjustments[Group.TEAM, adjustment.team_id] = adjustment

        if season.championship_system is None:
            raise ValueError()

        return cls(
            season_year=season.year,
            session_datas=session_datas,
            season_id=season.id,
            total_rounds=len(rounds),
            championship_system=season.championship_system,
            adjustments=adjustments,
            aggregate_by_grouping={
                Group.DRIVER: "BEST",
                Group.TEAM: "SUM" if season.championship_system.team_points_per_session == 0 else "BEST",
            },
        )

    def get_adjustment(self, group_type: Group, group_id: int) -> ChampionshipAdjustment:
        return self.adjustments.get(
            (group_type, group_id), ChampionshipAdjustment(adjustment=ChampionshipAdjustmentType.NONE)
        )

    def is_stat_eligible_for_standings(self, stat: Stats) -> bool:
        """Return True if the stat has met the baseline for inclusion in standings"""
        if self.championship_system.eligibility == EligibilityChampionshipScheme.HAS_POINT:
            return stat.points > 0
        elif self.championship_system.eligibility == EligibilityChampionshipScheme.HAS_FINISH:
            return bool(stat.finish_counts)
        elif self.championship_system.eligibility == EligibilityChampionshipScheme.HAS_FINISH_OR_QUALI:
            # From 2026, if not classified in the race, they are classified if they completed qualifying
            return bool(stat.finish_counts) or bool(stat.best_quali_by_round)
        else:
            raise NotImplementedError()

    def is_stat_disqualified_from_standings(self, group_type: Group, group_id: int) -> bool:
        """Return True if this driver/team should be exclused from standings"""
        # Adjustments with value > 100 will result in removal
        return self.get_adjustment(group_type, group_id).adjustment >= ChampionshipAdjustmentType.DISQUALIFIED

    def is_stripped_of_points(self, adjustment: ChampionshipAdjustment) -> bool:
        """Return True if this driver/team should be stripped of points"""
        return adjustment.adjustment == ChampionshipAdjustmentType.EXCLUDED

    def get_points_from_stat(self, stat: Stats, group_type: Group, group_id: int) -> float:
        adjustment = self.get_adjustment(group_type, group_id)
        if self.is_stripped_of_points(adjustment):
            return 0

        return stat.points

    @overload
    def create_group_standing(
        self, grouping_type: Literal[Group.DRIVER], group_id: int, stat: Stats, position: int
    ) -> DriverChampionship: ...

    @overload
    def create_group_standing(
        self, grouping_type: Literal[Group.TEAM], group_id: int, stat: Stats, position: int
    ) -> TeamChampionship: ...

    @overload
    def create_group_standing(
        self, grouping_type: Group, group_id: int, stat: Stats, position: int
    ) -> DriverChampionship | TeamChampionship: ...

    def create_group_standing(
        self,
        grouping_type: Group,
        group_id: int,
        stat: Stats,
        position: int,
    ) -> DriverChampionship | TeamChampionship:
        is_eligible = self.is_stat_eligible_for_standings(stat)
        is_disqualified = self.is_stat_disqualified_from_standings(grouping_type, group_id)
        kwargs = {
            "year": self.season_year,
            "position": position if is_eligible and not is_disqualified else None,
            "points": self.get_points_from_stat(stat, grouping_type, group_id),
            "win_count": stat.finish_counts[1],
            "highest_finish": min(stat.finish_counts.keys()) if stat.finish_counts else None,
            "is_eligible": is_eligible,
            "adjustment_type": self.get_adjustment(grouping_type, group_id).adjustment,
        }
        if grouping_type == Group.DRIVER:
            return DriverChampionship(driver_id=group_id, **kwargs)
        elif grouping_type == Group.TEAM:
            return TeamChampionship(team_id=group_id, **kwargs)
        else:
            raise NotImplementedError()

    @overload
    def stats_to_group_standings(
        self, stats: dict[int, Stats], grouping_type: Literal[Group.DRIVER]
    ) -> list[DriverChampionship]: ...

    @overload
    def stats_to_group_standings(
        self, stats: dict[int, Stats], grouping_type: Literal[Group.TEAM]
    ) -> list[TeamChampionship]: ...

    @overload
    def stats_to_group_standings(
        self, stats: dict[int, Stats], grouping_type: Group
    ) -> list[DriverChampionship | TeamChampionship]: ...

    def stats_to_group_standings(self, stats: dict[int, Stats], grouping_type: Group) -> list:
        for group_id, stat in stats.items():
            adjustment = self.get_adjustment(grouping_type, group_id)
            if adjustment.adjustment == ChampionshipAdjustmentType.POINT_DEDUCTION and adjustment.points:
                stats[group_id] = stat.with_point_adjustment(-adjustment.points)

        ordered_stats = sorted(stats.items(), key=lambda t: t[1], reverse=True)
        standings = []

        position = 1
        draw_count = -1
        last_stat = None
        for group_id, stat in ordered_stats:
            # Increment Position
            if self.is_stat_disqualified_from_standings(grouping_type, group_id):
                pass
            elif last_stat is None or stat < last_stat:
                position += 1 + draw_count
                draw_count = 0
            elif stat == last_stat:
                draw_count += 1
            else:
                raise NotImplementedError()

            standing = self.create_group_standing(grouping_type, group_id, stat, position)

            standings.append(standing)
        return standings

    @overload
    def generate_standings(self, grouping_type: Literal[Group.DRIVER]) -> list[DriverChampionship]: ...

    @overload
    def generate_standings(self, grouping_type: Literal[Group.TEAM]) -> list[TeamChampionship]: ...

    def generate_standings(self, grouping_type: Group) -> list:
        ordered_sessions = sorted(self.session_datas, key=lambda x: (x.round_number, x.session_number))

        stats_by_group: dict[int, Stats] = {}
        season_standings: list = []
        for session, next_session in zip(ordered_sessions, [*ordered_sessions[1:], None]):
            new_stats = session.stats_by_group(grouping_type, self.aggregate_by_grouping[grouping_type])
            for group_id in {*stats_by_group, *new_stats}:
                stats_by_group[group_id] = stats_by_group.get(group_id, Stats()) + new_stats.get(group_id, Stats())

            standings = self.stats_to_group_standings(stats_by_group, grouping_type)
            for standing in standings:
                standing.session_id = session.session_id
                standing.round_number = session.round_number
                standing.session_number = session.session_number
                if next_session is None or session.round_number != next_session.round_number:
                    # Last point scoring session of round
                    standing.round_id = session.round_id
                if next_session is None:
                    # Last point scoring session of season
                    standing.season_id = self.season_id
            season_standings.extend(standings)
        return season_standings

    @staticmethod
    def _should_filter_session(session_data: SessionData) -> bool:
        # If no points awarded for the session, we can skip it entirely
        should_skip = (  # The "No Points" system
            session_data.point_system.driver_position_points == PositionPointScheme.NONE
            and session_data.point_system.team_position_points == PositionPointScheme.NONE
        )

        if (
            should_skip
            and session_data.championship_system
            and session_data.championship_system.eligibility == EligibilityChampionshipScheme.HAS_FINISH_OR_QUALI
        ):
            # We need to include qualifying sessions for this eligibility scheme
            # We are skipping Sprint Qualifying here, as we have no evidence this counts towards the championship
            should_skip = not session_data.session_type.startswith("Q")

        return should_skip
