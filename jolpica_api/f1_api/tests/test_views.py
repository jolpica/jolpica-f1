from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from django.urls import reverse
from rest_framework.test import APIClient

from jolpica.formula_one import models as f1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["endpoint_name", "model_class", "min_results"],
    [
        ("core-rounds-list", f1.Round, 100),
        ("core-circuits-list", f1.Circuit, 1),
    ],
    ids=["rounds", "circuits"],
)
def test_list_query_optimization(
    api_client, django_assert_max_num_queries, endpoint_name: str, model_class: type, min_results: int
):
    """Verify list endpoints make fewer than 10 database queries."""
    url = reverse(endpoint_name)

    with django_assert_max_num_queries(10):
        response = api_client.get(url)

    assert response.status_code == 200
    rsp = response.json()
    assert rsp["metadata"]["count"] == model_class.objects.count()
    assert len(rsp["data"]) >= min_results


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["filter_name", "get_params", "validate_result"],
    [
        (
            "year",
            lambda season: {"year": season.year},
            lambda data, season: all(round_data["season"]["year"] == season.year for round_data in data),
        ),
        (
            "round_number",
            lambda season: (
                {"round_number": season.rounds.first().number}
                if season.rounds.first() and season.rounds.first().number is not None
                else None
            ),
            lambda data, season: all(round_data["number"] == season.rounds.first().number for round_data in data),
        ),
        (
            "is_cancelled_false",
            lambda season: {"is_cancelled": "false"},
            lambda data, season: all(round_data["is_cancelled"] is False for round_data in data),
        ),
        (
            "driver_id",
            lambda season: (
                {"driver_id": entry.team_driver.driver.api_id}
                if (
                    entry := f1.RoundEntry.objects.filter(round__season=season)
                    .select_related("team_driver__driver")
                    .first()
                )
                else None
            ),
            lambda data, season: len(data) > 0,
        ),
        (
            "team_id",
            lambda season: (
                {"team_id": entry.team_driver.team.api_id}
                if (
                    entry := f1.RoundEntry.objects.filter(round__season=season)
                    .select_related("team_driver__team")
                    .first()
                )
                else None
            ),
            lambda data, season: len(data) > 0,
        ),
    ],
    ids=[
        "filter_by_year",
        "filter_by_round_number",
        "filter_by_is_cancelled",
        "filter_by_driver_id",
        "filter_by_team_id",
    ],
)
def test_rounds_filter_valid(
    api_client: APIClient,
    sample_season_data: f1.Season,
    filter_name: str,
    get_params: Callable[[f1.Season], dict[str, Any] | None],
    validate_result: Callable[[list[dict[str, Any]], f1.Season], bool],
):
    """Test filtering rounds with valid parameters."""
    params = get_params(sample_season_data)

    if params is None:
        pytest.skip(f"No data available for testing {filter_name}")

    url = reverse("core-rounds-list")
    response = api_client.get(url, params)

    assert response.status_code == 200
    response_data = response.json()

    assert validate_result(response_data["data"], sample_season_data)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["params", "error_field"],
    [
        ({"year": "not_a_number"}, "year"),
        ({"round_number": "-1"}, "round_number"),
        ({"race_number": "-1"}, "race_number"),
    ],
    ids=["invalid_year_type", "negative_round_number", "negative_race_number"],
)
def test_rounds_filter_invalid_input(
    api_client: APIClient,
    params: dict[str, str],
    error_field: str,
):
    """Test that invalid filter parameters return validation errors."""
    url = reverse("core-rounds-list")
    response = api_client.get(url, params)

    assert response.status_code == 400
    response_data = response.json()
    assert error_field in response_data


@pytest.mark.django_db
def test_rounds_filter_combined(api_client: APIClient, sample_season_data: f1.Season):
    """Test combining multiple filters."""
    url = reverse("core-rounds-list")
    response = api_client.get(url, {"year": sample_season_data.year, "is_cancelled": "false"})

    assert response.status_code == 200
    response_data = response.json()

    # Verify all returned rounds match both filters
    for round_data in response_data["data"]:
        assert round_data["season"]["year"] == sample_season_data.year
        assert round_data["is_cancelled"] is False


@pytest.mark.django_db
@pytest.mark.parametrize(
    ["filter_name", "get_params", "validate_result"],
    [
        (
            "year",
            lambda season: {"year": season.year},
            lambda data, season: len(data) > 0,
        ),
        (
            "country_code",
            lambda season: (
                {"country_code": circuit.country_code}
                if (circuit := f1.Circuit.objects.filter(country_code__isnull=False).first())
                else None
            ),
            lambda data, season: len(data) > 0,
        ),
    ],
    ids=["filter_by_year", "filter_by_country_code"],
)
def test_circuits_filter_valid(
    api_client: APIClient,
    sample_season_data: f1.Season,
    filter_name: str,
    get_params: Callable[[f1.Season], dict[str, Any] | None],
    validate_result: Callable[[list[dict[str, Any]], f1.Season], bool],
):
    """Test filtering circuits with valid parameters."""
    params = get_params(sample_season_data)

    if params is None:
        pytest.skip(f"No data available for testing {filter_name}")

    url = reverse("core-circuits-list")
    response = api_client.get(url, params)

    assert response.status_code == 200
    response_data = response.json()

    assert validate_result(response_data["data"], sample_season_data)


@pytest.mark.django_db
def test_circuits_filter_combined(api_client: APIClient, sample_season_data: f1.Season):
    """Test combining year and country_code filters for circuits."""
    circuit_with_country = (
        f1.Circuit.objects.filter(rounds__season=sample_season_data, country_code__isnull=False).distinct().first()
    )

    if not circuit_with_country:
        pytest.skip("No circuit with country code in sample season")

    url = reverse("core-circuits-list")
    response = api_client.get(url, {"year": sample_season_data.year, "country_code": circuit_with_country.country_code})

    assert response.status_code == 200
    response_data = response.json()

    # Verify all returned circuits match both filters
    for circuit_data in response_data["data"]:
        assert circuit_data["country_code"] == circuit_with_country.country_code
        # Verify circuit appears in the filtered year (by checking the database)
        assert f1.Circuit.objects.filter(
            api_id=circuit_data["id"], rounds__season__year=sample_season_data.year
        ).exists()


@pytest.mark.django_db
def test_session_entry_exposes_is_pit_lane_start(api_client: APIClient) -> None:
    entry = f1.SessionEntry.objects.filter(session__type="R", grid__isnull=False).first()
    assert entry is not None
    entry.grid = 20
    entry.is_pit_lane_start = True
    entry.save()

    response = api_client.get(reverse("core-session-entries-detail", kwargs={"api_id": entry.api_id}))

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["grid"] == 20
    assert data["is_pit_lane_start"] is True


def _expected_lap_order(year: int, driver_api_id: str) -> list[str]:
    """Reference chronological order computed independently of the pagination code."""
    laps = f1.Lap.objects.filter(
        session_entry__session__round__season__year=year,
        session_entry__round_entry__team_driver__driver__api_id=driver_api_id,
    ).select_related("session_entry__session")
    return [
        lap.api_id
        for lap in sorted(
            laps,
            key=lambda lap: (
                lap.session_entry.session.timestamp,
                lap.session_entry.session_id,
                lap.number if lap.number is not None else float("inf"),
                lap.id,
            ),
        )
    ]


def _walk(api_client: APIClient, url: str, key: str) -> tuple[list[str], int]:
    ids: list[str] = []
    pages = 0
    while url:
        body = api_client.get(url).json()
        ids += [lap["id"] for lap in body["data"]]
        url = body["metadata"].get(key)
        pages += 1
    return ids, pages


@pytest.mark.django_db
def test_laps_cursor_pagination_is_chronological(
    api_client: APIClient, sample_season_data: f1.Season, django_assert_max_num_queries
) -> None:
    """Laps are in session-chronological order regardless of lap id, with no gaps/duplicates, forward and back."""
    # A lap with the newest id but belonging to the oldest session must still be listed first-session-first.
    year = sample_season_data.year
    oldest_entry = (
        f1.SessionEntry.objects.filter(session__round__season__year=year)
        .order_by("session__timestamp", "session_id")
        .first()
    )
    assert oldest_entry is not None
    driver_api_id = oldest_entry.round_entry.team_driver.driver.api_id
    f1.Lap.objects.create(session_entry=oldest_entry, number=9999, api_id="lap_newer_id_older_session")

    url = f"{reverse('core-laps-list')}?year={year}&driver_id={driver_api_id}"
    with django_assert_max_num_queries(12):
        first = api_client.get(url)
    assert first.status_code == 200
    metadata = first.json()["metadata"]
    assert "count" not in metadata
    assert metadata["page_size"] == 100
    assert metadata.get("previous_url") is None

    expected = _expected_lap_order(year, driver_api_id)
    forward, pages = _walk(api_client, url, "next_url")
    assert pages > 1, "fixture should span several pages"
    assert forward == expected
    assert forward.index("lap_newer_id_older_session") < len(forward) - 1  # not at the end despite newest id

    # Walk backwards from the last page.
    last_url = url
    while (nxt := api_client.get(last_url).json()["metadata"].get("next_url")) is not None:
        last_url = nxt
    backward_pages: list[list[str]] = []
    cursor: str | None = last_url
    while cursor:
        body = api_client.get(cursor).json()
        backward_pages.append([lap["id"] for lap in body["data"]])
        cursor = body["metadata"].get("previous_url")
    assert [lap for page in reversed(backward_pages) for lap in page] == expected


@pytest.mark.django_db
def test_laps_cursor_pages_stable_when_laps_appended(api_client: APIClient, sample_season_data: f1.Season) -> None:
    """Adding a lap to a later session leaves earlier pages (and their cursor URLs) unchanged."""
    url = reverse("core-laps-list")
    page_one = api_client.get(url).json()
    second_url = page_one["metadata"]["next_url"]
    before = api_client.get(second_url).json()["data"]

    newest_entry = f1.SessionEntry.objects.order_by("-session__timestamp", "-session_id").first()
    assert newest_entry is not None
    f1.Lap.objects.create(session_entry=newest_entry, number=9998, api_id="lap_appended_later")

    assert api_client.get(url).json()["data"] == page_one["data"]
    assert api_client.get(second_url).json()["data"] == before


@pytest.mark.django_db
def test_laps_cursor_with_filter_and_bad_cursor(api_client: APIClient, sample_season_data: f1.Season) -> None:
    url = reverse("core-laps-list")
    fastest = api_client.get(url, {"is_fastest_lap": "true"})
    assert fastest.status_code == 200
    assert fastest.json()["data"]
    assert all(lap["is_entry_fastest_lap"] for lap in fastest.json()["data"])

    bad = api_client.get(url, {"cursor": "not-a-cursor"})
    assert bad.status_code == 400
    assert "cursor" in bad.json()


@pytest.mark.django_db
def test_laps_rejects_legacy_page_param(api_client: APIClient, sample_season_data: f1.Season) -> None:
    """Offset ?page= is gone; a clear 400 beats silently serving page one to clients walking pages."""
    response = api_client.get(reverse("core-laps-list"), {"page": 7000})
    assert response.status_code == 400
    assert "page" in response.json()
