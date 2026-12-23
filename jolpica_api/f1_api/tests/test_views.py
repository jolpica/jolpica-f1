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


@pytest.mark.django_db
def test_laps_cursor_pagination(
    api_client: APIClient, sample_season_data: f1.Season, django_assert_max_num_queries
) -> None:
    """Laps use keyset pagination: ordered by id, no count, stable cursors, no offset."""
    url = reverse("core-laps-list")

    with django_assert_max_num_queries(10):
        first = api_client.get(url)
    assert first.status_code == 200
    body = first.json()
    assert "count" not in body["metadata"]
    assert body["metadata"]["page_size"] == 100
    assert body["metadata"]["next_url"] is not None
    assert body["metadata"].get("previous_url") is None
    first_ids = [lap["id"] for lap in body["data"]]
    assert first_ids == list(f1.Lap.objects.order_by("id").values_list("api_id", flat=True)[:100])

    second = api_client.get(body["metadata"]["next_url"])
    assert second.status_code == 200
    second_body = second.json()
    second_ids = [lap["id"] for lap in second_body["data"]]
    assert second_ids == list(f1.Lap.objects.order_by("id").values_list("api_id", flat=True)[100:200])

    # Adding a row must not change an already-issued page or its cursor URL.
    session_entry = f1.SessionEntry.objects.first()
    assert session_entry is not None
    f1.Lap.objects.create(session_entry=session_entry, number=9999, api_id="lap_cache_stability_test")
    again = api_client.get(body["metadata"]["next_url"]).json()
    assert [lap["id"] for lap in again["data"]] == second_ids

    # Going back from page two returns page one.
    back = api_client.get(second_body["metadata"]["previous_url"]).json()
    assert [lap["id"] for lap in back["data"]] == first_ids


@pytest.mark.django_db
def test_laps_rejects_legacy_page_param(api_client: APIClient, sample_season_data: f1.Season) -> None:
    """Offset ?page= is gone; a clear 400 beats silently serving page one to clients walking pages."""
    response = api_client.get(reverse("core-laps-list"), {"page": 7000})
    assert response.status_code == 400
    assert "page" in response.json()
