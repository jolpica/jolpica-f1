from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.db.models import Prefetch
from django.urls import reverse
from pydantic import HttpUrl
from rest_framework import request

from jolpica.formula_one import models as f1
from jolpica_api.f1_api.utils import safe_get_country_flag
from jolpica_schemas.f1_api.alpha import shared


@dataclass
class ResultRowSessionEntryData:
    """Data for a single session entry within a result row."""

    session_order_number: int | None
    session_type: str
    session_api_id: str
    position: int | None
    grid_position: int | None
    is_classified: bool | None
    is_eligible_for_points: bool | None
    status: str | None
    points: float | None
    laps_completed: int | None
    time: timedelta | None
    fastest_lap_time: timedelta | None
    fastest_lap_rank: int | None
    is_pit_lane_start: bool = False
    driver_of_the_day_percentage: float | None = None
    driver_of_the_day_winner: bool | None = None


@dataclass
class ResultRowData:
    """Data for a single row in the results table."""

    row_key: tuple
    session_entries: list[ResultRowSessionEntryData]
    car_number: int | None
    driver: shared.Driver
    team: shared.Team


@dataclass
class ResultData:
    """Complete result data for a set of sessions."""

    rows: list[ResultRowData]
    round: shared.Round
    season: shared.Season
    circuit: shared.Circuit
    sessions: list[shared.Session]


class ResultDataLoader:
    @classmethod
    def load(cls, req: request.Request, round_api_id: str, session_filter: str) -> ResultData:
        round = f1.Round.objects.filter(api_id=round_api_id).select_related("season", "circuit").first()

        if round is None:
            raise ValueError(f"Round not found: {round_api_id}")

        sessions = f1.Session.objects.filter(round=round, type__startswith=session_filter).order_by("timestamp")

        # Prefetch session entries filtered to relevant sessions, with fastest laps
        session_entries_prefetch = Prefetch(
            "session_entries",
            queryset=f1.SessionEntry.objects.filter(session__in=sessions)
            .prefetch_related(
                Prefetch(
                    "laps",
                    queryset=f1.Lap.objects.filter(is_entry_fastest_lap=True),
                    to_attr="fastest_laps",
                )
            )
            .select_related("session"),
            to_attr="prefetched_session_entries",
        )

        round_entries = (
            f1.RoundEntry.objects.filter(sessions__in=sessions)
            .select_related("team_driver__driver", "team_driver__team")
            .prefetch_related(session_entries_prefetch)
            .distinct()
        )

        row_data: list[ResultRowData] = []
        if len(round_entries) == 0:
            pass  # No data to display
        else:
            for rentry in round_entries:
                driver = rentry.team_driver.driver
                team = rentry.team_driver.team
                key = (rentry.car_number, driver.forename, rentry.api_id)
                session_entry_list = cls._generate_session_entry_list(rentry.prefetched_session_entries)  # ty: ignore[missing-attribute]  # set by Prefetch(to_attr=...)

                row_data.append(
                    ResultRowData(
                        row_key=key,
                        session_entries=session_entry_list,
                        car_number=rentry.car_number,
                        driver=shared.Driver(
                            id=driver.api_id,
                            given_name=driver.forename,
                            family_name=driver.surname,
                            url=HttpUrl(req.build_absolute_uri(reverse("core-drivers-detail", args=[driver.api_id]))),
                            abbreviation=driver.abbreviation,
                            nationality=driver.nationality,
                            country_code=driver.country_code,
                            country_flag=safe_get_country_flag(driver.country_code),
                            permanent_car_number=driver.permanent_car_number,
                            date_of_birth=driver.date_of_birth,
                            wikipedia=HttpUrl(driver.wikipedia) if driver.wikipedia else None,
                        ),
                        team=shared.Team(
                            id=team.api_id,
                            name=team.name,
                            url=HttpUrl(req.build_absolute_uri(reverse("core-teams-detail", args=[team.api_id]))),
                            primary_color=team.primary_color,
                            nationality=team.nationality,
                            country_code=team.country_code,
                            country_flag=safe_get_country_flag(team.country_code),
                            wikipedia=HttpUrl(team.wikipedia) if team.wikipedia else None,
                        ),
                    )
                )

        return ResultData(
            rows=row_data,
            round=shared.Round(
                id=round.api_id,
                url=HttpUrl(req.build_absolute_uri(reverse("core-rounds-detail", args=[round.api_id]))),
                name=round.name,
                number=round.number,
                race_number=round.race_number,
                wikipedia=HttpUrl(round.wikipedia) if round.wikipedia else None,
                is_cancelled=round.is_cancelled,
            ),
            season=shared.Season(
                id=round.season.api_id,
                url=HttpUrl(req.build_absolute_uri(reverse("core-seasons-detail", args=[round.season.api_id]))),
                year=round.season.year,
                wikipedia=HttpUrl(round.season.wikipedia) if round.season.wikipedia else None,
            ),
            circuit=shared.Circuit(
                id=round.circuit.api_id,
                url=HttpUrl(req.build_absolute_uri(reverse("core-circuits-detail", args=[round.circuit.api_id]))),
                name=round.circuit.name,
                locality=round.circuit.locality,
                country_code=round.circuit.country_code,
                country_flag=safe_get_country_flag(round.circuit.country_code),
                latitude=round.circuit.latitude,
                longitude=round.circuit.longitude,
                altitude=round.circuit.altitude,
                wikipedia=HttpUrl(round.circuit.wikipedia) if round.circuit.wikipedia else None,
            ),
            sessions=[
                shared.Session(
                    id=s.api_id,
                    url=HttpUrl(req.build_absolute_uri(reverse("core-sessions-detail", args=[s.api_id]))),
                    number=s.number,
                    type=s.type,
                    type_display=f1.SessionType(s.type).label,
                    timestamp=s.timestamp,
                    # We set to null (omitted) to not bloat modern session responses
                    missing_time_data=None if s.has_time_data else True,
                    local_timestamp=str(s.local_timestamp) if s.local_timestamp else None,
                    timezone=str(s.timezone) if s.timezone else None,
                    scheduled_laps=s.scheduled_laps,
                    completed_laps=s.completed_laps,
                    completed_distance=s.completed_distance,
                    is_cancelled=s.is_cancelled,
                )
                for s in sessions
            ],
        )

    @classmethod
    def _generate_session_entry_list(cls, session_entries: list[f1.SessionEntry]) -> list[ResultRowSessionEntryData]:
        """Helper to convert a list of SessionEntry objects to a list of ResultRowSessionEntryData."""
        session_entry_list = []
        for se in session_entries:
            fastest_lap_time: timedelta | None = None
            # This attribute is from the prefetch in the load method
            fastest_laps: list[f1.Lap] = se.fastest_laps  # ty: ignore[missing-attribute]  # set by Prefetch(to_attr=...)
            if fastest_laps:
                fastest_lap_time = fastest_laps[0].time

            session_entry_list.append(
                ResultRowSessionEntryData(
                    session_order_number=se.session.number,
                    session_type=se.session.type,
                    session_api_id=se.session.api_id,
                    position=se.position,
                    grid_position=se.grid,
                    is_pit_lane_start=se.is_pit_lane_start,
                    is_classified=se.is_classified,
                    is_eligible_for_points=se.is_eligible_for_points,
                    status=f1.SessionStatus(se.status).name if se.status is not None else None,
                    points=se.points,
                    laps_completed=se.laps_completed,
                    time=se.time,
                    fastest_lap_time=fastest_lap_time,
                    fastest_lap_rank=se.fastest_lap_rank,
                    driver_of_the_day_percentage=se.driver_of_the_day_percentage,
                    driver_of_the_day_winner=se.driver_of_the_day_winner,
                )
            )
        return session_entry_list
