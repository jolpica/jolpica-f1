import datetime
import json
import secrets
import string
from collections import Counter
from datetime import timedelta
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

if TYPE_CHECKING:
    from jolpica.formula_one.models import Session


def normalize_pit_stop_timestamp(local_time: str | None, session: "Session") -> str | None:
    """Ensure a pit stop timestamp includes a date.

    current records store only a time (e.g. '17:59:17'). When that happens
    we reconstruct the full local datetime from the session's UTC timestamp and
    IANA timezone, then format it as 'YYYY-MM-DDTHH:MM:SS+HH:MM'.
    """
    if local_time is None:
        return None
    # Already contains a date (e.g. '2024-03-24T17:59')
    if "-" in local_time:
        return local_time
    # Time-only value — try to combine with the session's local date
    if session.timezone is None or session.timestamp is None:
        return local_time
    try:
        time_part = datetime.time.fromisoformat(local_time)
    except ValueError:
        return local_time
    timestamp: datetime.datetime = session.timestamp
    timestamp = timestamp.astimezone(session.timezone)
    timestamp = timestamp.replace(
        hour=time_part.hour,
        minute=time_part.minute,
        second=time_part.second,
        microsecond=0,
    )
    return timestamp.isoformat(timespec="seconds")


def generate_api_id(model_prefix: str) -> str:
    """Generate unique API ID with format: {lowercaseletters}_{8_alphanumeric}

    Args:
        model_prefix: Lowercase letters only prefix (e.g., "driver", "pitstop", "roundentry")

    Returns:
        API ID string (e.g., "driver_aB3xK9mP", "pitstop_Xy5nM2pQ")
    """
    alphabet = string.ascii_letters + string.digits
    random_suffix = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"{model_prefix}_{random_suffix}"


def calculate_championship_points(
    round_points: dict[int, float] | Counter[int],
    split_type: int,
    best_results_type: int,
    total_rounds: int,
) -> float | None:
    from .models import (
        BestRoundsChampionshipScheme,
        SplitChampionshipScheme,
    )

    if total_rounds <= 0:
        raise ValueError("Total rounds must be greater than 0")
    clean_round_points: dict[int, float] = {}
    for round, points in round_points.items():
        if round <= 0:
            raise ValueError("Round numbers must be greater than 0")
        if points is not None:
            clean_round_points[round] = float(points)

    splits: list[list[float]] = []
    if split_type == SplitChampionshipScheme.NONE:
        rounds_in_first_split = total_rounds
        splits.append(list(clean_round_points.values()))
    elif split_type in (SplitChampionshipScheme.HALF_LARGER_BACK, SplitChampionshipScheme.HALF_LARGER_FRONT):
        splits = [[], []]
        if split_type == SplitChampionshipScheme.HALF_LARGER_FRONT:
            rounds_in_first_split = (total_rounds + 1) // 2
        else:
            rounds_in_first_split = total_rounds // 2

        for key, points in clean_round_points.items():
            split_index = 0 if key <= rounds_in_first_split else 1
            splits[split_index].append(points)
    else:
        raise ValueError("Invalid season split type")

    if best_results_type == BestRoundsChampionshipScheme.NONE:
        return None

    # Sort points from most to least (unless the point scheme uses all results)
    if best_results_type != BestRoundsChampionshipScheme.ALL:
        if best_results_type == BestRoundsChampionshipScheme.ALL_BUT_ONE:
            if split_type == SplitChampionshipScheme.NONE:
                take_until_indexes = [total_rounds - 1]
            else:
                take_until_indexes = [rounds_in_first_split - 1, (total_rounds - rounds_in_first_split) - 1]
        elif best_results_type > 0:
            take_until_indexes = len(splits) * [best_results_type]
        else:
            raise ValueError("Invalid best results type")

        for i, take_until_index in enumerate(take_until_indexes):
            splits[i] = sorted(splits[i], reverse=True)[:take_until_index]

    total_points = 0.0
    for split in splits:
        total_points += sum(split)
    return total_points


def format_timedelta(time: timedelta) -> str:
    total_seconds = time.total_seconds()
    hours, mins, secs = (
        total_seconds // (60 * 60),
        (total_seconds % (60 * 60)) // 60,
        total_seconds % (60) // 1,
    )
    millis = time.microseconds // 1000
    display_time = ""
    if hours:
        display_time += f"{int(hours):02}:"
    if mins or hours:
        display_time += f"{int(mins):02}:"
    display_time += f"{int(secs):02}.{int(millis):03}"
    if display_time[0] == "0":
        display_time = display_time[1:]
    return display_time


# TODO: Remove this function by using Pydantic serialization
def timedelta_to_iso8601(td: timedelta | None) -> str | None:
    """Convert timedelta to ISO 8601 duration format using Pydantic.

    Args:
        td: Timedelta object to convert

    Returns:
        ISO 8601 duration string (e.g., "PT2M49.888S", "PT13.341S")
        None if td is None

    Examples:
        timedelta(seconds=169, milliseconds=888) -> "PT2M49.888S"
        timedelta(seconds=13, milliseconds=341) -> "PT13.341S"
        timedelta(hours=1, minutes=32, seconds=15, milliseconds=123) -> "PT1H32M15.123S"
    """
    if td is None:
        return None

    adapter = TypeAdapter(timedelta)
    # Use json.loads to extract the string value without JSON encoding quotes
    return json.loads(adapter.dump_json(td))
