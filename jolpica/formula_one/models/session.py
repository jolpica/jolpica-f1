from __future__ import annotations

import datetime
from typing import TYPE_CHECKING, ClassVar

from django.db import models
from timezone_field import TimeZoneField

from .mixins import ApiIDMixin

if TYPE_CHECKING:
    from . import Lap, PitStop
    from .managed_views import DriverChampionship, TeamChampionship


class SessionType(models.TextChoices):
    """The type of session"""

    RACE = "R"
    QUALIFYING_ONE = "Q1"
    QUALIFYING_TWO = "Q2"
    QUALIFYING_THREE = "Q3"
    QUALIFYING_AGGREGATE = "QA"
    QUALIFYING_ORDER = "QO"
    QUALIFYING_BEST = "QB"
    PRACTICE_ONE = "FP1"
    PRACTICE_TWO = "FP2"
    PRACTICE_THREE = "FP3"
    PREQUALIFYING = "PQ"
    SPRINT_RACE = "SR"
    SPRINT_QUALIFYING_ONE = "SQ1"
    SPRINT_QUALIFYING_TWO = "SQ2"
    SPRINT_QUALIFYING_THREE = "SQ3"


class Session(ApiIDMixin, models.Model):
    """Information about a scheduled session where cars are on track"""

    ID_PREFIX = "session"

    id = models.BigAutoField(primary_key=True)
    round_id: int
    round = models.ForeignKey("formula_one.Round", on_delete=models.CASCADE, related_name="sessions")
    number = models.PositiveSmallIntegerField(null=True, blank=True)
    point_system = models.ForeignKey("PointSystem", on_delete=models.PROTECT, default=1, related_name="sessions")  # ty: ignore[invalid-argument-type]  # django-types: FK default must be Model | None
    round_entries = models.ManyToManyField(
        "formula_one.RoundEntry", through="formula_one.SessionEntry", related_name="sessions"
    )
    session_entries: models.QuerySet[SessionEntry]
    driver_championships: models.QuerySet[DriverChampionship]
    team_championships: models.QuerySet[TeamChampionship]

    api_id = models.CharField(max_length=64, unique=True, db_index=True)
    type = models.CharField(max_length=3, choices=SessionType.choices)
    timestamp = models.DateTimeField(
        null=True,
        blank=True,
        help_text="UTC datetime of the session start. If time is unknown, uses midnight (00:00:00 UTC).",
    )
    has_time_data = models.BooleanField(
        default=False,
        help_text="Indicates whether the timestamp includes actual time data or just date with default midnight time.",
    )
    timezone = TimeZoneField(
        null=True,
        blank=True,
        help_text="IANA timezone identifier for the session location (e.g., 'Europe/Monaco', 'Asia/Singapore').",
    )
    scheduled_laps = models.PositiveSmallIntegerField(null=True, blank=True)
    completed_laps = models.PositiveSmallIntegerField(null=True, blank=True)
    completed_distance = models.FloatField(
        null=True, blank=True, db_comment="Distance covered by finishing all completed laps, in kilometres."
    )
    is_cancelled = models.BooleanField(default=False)

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["round", "number"], name="session_unique_number_round"),
        ]
        ordering = ["timestamp", "type"]

    def __str__(self) -> str:
        return f"{self.round} - {SessionType(self.type).label}"

    @property
    def local_timestamp(self) -> datetime.datetime | None:
        """Convert UTC timestamp to local timezone.

        Returns:
            Local datetime if both timestamp and timezone are set, None otherwise
        """
        if self.timestamp and self.timezone:
            return self.timestamp.astimezone(self.timezone)
        return None


class SessionStatus(models.IntegerChoices):
    """Finishing status of an entry for a session"""

    FINISHED = 0, "Finished"
    LAPPED = 1, "Car Finished Lap(s) behind Leader"
    ACCIDENT = 10, "Accident, Collision or Driver Error on Track"
    RETIRED = 11, "Mechanial, Safety or Other Retirement"
    DISQUALIFIED = 20, "Disqualified"
    DID_NOT_START = 30, "Withdrawn or Did Not Start"
    DID_NOT_QUALIFY = 40
    DID_NOT_PREQUALIFY = 41


class SessionEntry(ApiIDMixin, models.Model):
    """All information for a round entry for the session"""

    ID_PREFIX = "sessionentry"

    id = models.BigAutoField(primary_key=True)
    session = models.ForeignKey("Session", on_delete=models.CASCADE, related_name="session_entries")
    round_entry = models.ForeignKey("RoundEntry", on_delete=models.CASCADE, related_name="session_entries")
    laps: models.QuerySet[Lap]
    pit_stops: models.QuerySet[PitStop]
    penalties: models.QuerySet[Penalty]
    served_penalities: models.QuerySet[Penalty]

    api_id = models.CharField(max_length=64, unique=True, db_index=True)
    position = models.PositiveSmallIntegerField(null=True, blank=True)
    is_classified = models.BooleanField(null=True, blank=True)
    status = models.PositiveSmallIntegerField(choices=SessionStatus.choices, null=True, blank=True)
    detail = models.CharField(max_length=255, null=True, blank=True)
    # Race Specific
    points = models.FloatField(null=True, blank=True)
    is_eligible_for_points = models.BooleanField(default=True)
    grid = models.PositiveSmallIntegerField(null=True, blank=True)
    is_pit_lane_start = models.BooleanField(
        default=False,
        db_comment="True if the entry started from the pit lane. grid is still the ordinal among all starters.",
    )
    time = models.DurationField(null=True, blank=True)
    fastest_lap_rank = models.PositiveSmallIntegerField(null=True, blank=True)
    laps_completed = models.PositiveSmallIntegerField(null=True, blank=True)
    driver_of_the_day_percentage = models.FloatField(
        null=True, blank=True, db_comment="Share of driver of the day votes received, 0-100."
    )
    driver_of_the_day_winner = models.BooleanField(
        null=True,
        blank=True,
        db_comment="Only True is stored; non-winning entries and missing entries are NULL.",
    )

    class Meta:
        constraints: ClassVar = [
            models.UniqueConstraint(fields=["session", "round_entry"], name="session_entry_unique_session_round_entry"),
            models.UniqueConstraint(
                fields=["session"],
                condition=models.Q(driver_of_the_day_winner__isnull=False),
                name="session_entry_unique_driver_of_the_day_winner",
                violation_error_message="Only one session entry per session can set the driver of the day winner.",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.session} - {self.round_entry}"


class Penalty(ApiIDMixin, models.Model):
    """Penalty given/served in an entry's session"""

    ID_PREFIX = "penalty"

    id = models.BigAutoField(primary_key=True)
    earned = models.ForeignKey(
        "SessionEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="penalties"
    )
    served = models.ForeignKey(
        "SessionEntry", on_delete=models.SET_NULL, null=True, blank=True, related_name="served_penalties"
    )

    api_id = models.CharField(max_length=64, unique=True, db_index=True)
    license_points = models.PositiveSmallIntegerField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(null=True, blank=True)
    time = models.DurationField(null=True, blank=True)
    is_time_served_in_pit = models.BooleanField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.earned}"
