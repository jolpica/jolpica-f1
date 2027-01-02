import json
import re
from pathlib import Path

import pytest
from rest_framework.test import APIClient

from jolpica.formula_one.models import (
    RoundEntry,
    Season,
    Session,
    SessionEntry,
)


def remove_url_keys(data: dict):
    if "url" in data and "en.wikipedia.org/wiki" in data["url"]:
        data.pop("url")
    for key, value in data.items():
        if isinstance(value, dict):
            remove_url_keys(value)
        if isinstance(value, list):
            for item in value:
                remove_url_keys(item)


@pytest.mark.parametrize(
    ["endpoint", "path"],
    list(
        (
            path.name.replace("@", "/").replace("^", "?"),
            path,
        )
        for path in Path("tests/fixtures/ergast_responses").glob("**/*.json*")
    ),
)
@pytest.mark.django_db
def test_viewsets(client: APIClient, endpoint: str, path: Path, django_assert_max_num_queries):
    # endpoint = endpoint_fixture.name.replace("@", "/")
    with open(path, mode="rb") as f:
        expected = json.load(f)

    # We intentially do not match the xmlns or url
    expected["MRData"]["xmlns"] = ""
    expected["MRData"]["url"] = expected["MRData"]["url"].replace(
        "http://ergast.com/api/f1/",
        "http://testserver/ergast/f1/",
    )

    with django_assert_max_num_queries(10):
        response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 200
    result = response.json()

    if re.search(r"(?i)(?:results|sprint)(?:/[0-9]+)?.json", endpoint):
        if "sprint" in endpoint:
            result_prefix = "Sprint"
        else:
            result_prefix = ""
        for race_data, exp_race_data in zip(
            result["MRData"]["RaceTable"]["Races"], expected["MRData"]["RaceTable"]["Races"]
        ):
            for result_data, expected_data in zip(
                race_data[f"{result_prefix}Results"], exp_race_data[f"{result_prefix}Results"]
            ):
                if expected_data.get("positionText") in ("N", "W") and expected_data.get("status") != "Withdrew":
                    # Ergast is inconsistent with positionText vs status
                    expected_data["positionText"] = "R"
                if result_data.get("Time"):
                    # Ergast is inconsistent with trailing 0s
                    expected_data["Time"]["time"] = expected_data["Time"]["time"].rstrip("0")
                    result_data["Time"]["time"] = result_data["Time"]["time"].rstrip("0")
    if re.search(r"(?i)laps(?:/[0-9]+)?.json", endpoint):
        for i, race_data in enumerate(result["MRData"]["RaceTable"]["Races"]):
            for j, laps_data in enumerate(race_data["Laps"]):
                for k, timing_data in enumerate(laps_data["Timings"]):
                    expected_data = expected["MRData"]["RaceTable"]["Races"][i]["Laps"][j]["Timings"][k]
                    if timing_data.get("time"):
                        # Ergast is inconsistent with trailing 0s
                        expected_data["time"] = expected_data["time"].rstrip("0")
                        timing_data["time"] = timing_data["time"].rstrip("0")

    if re.search(r"(?i)(?:driverstandings|constructorstandings)(?:/[0-9]+)?.json", endpoint):
        # We add round to standings tables while ergast doesn't. remove for comparison
        if re.search(r"^[0-9]{4}/(?![0-9]{1,2}/)", endpoint):
            result["MRData"]["StandingsTable"].pop("round", "")

    if re.match(r"2023(/(next|last))?(/races)?\.json$", endpoint):
        # Ergast doesn't properly support sprint shootout
        for race_data in result["MRData"]["RaceTable"]["Races"]:
            if "Sprint" in race_data:
                assert "SprintShootout" in race_data
                race_data["SecondPractice"] = race_data["SprintShootout"]
                race_data.pop("SprintShootout")

    if re.match(r"2024(/(next|last))?(/races)?\.json$", endpoint):
        # Ergast doesn't properly support sprint qualifying
        for race_data in result["MRData"]["RaceTable"]["Races"]:
            if "Sprint" in race_data:
                assert "SprintQualifying" in race_data
                race_data["SecondPractice"] = race_data["SprintQualifying"]
                race_data.pop("SprintQualifying")

    if re.search(r"(?i)status(?:/[0-9]+)?.json", endpoint):
        # Intentional Difference from Ergast, sort by count instead of statusId
        expected["MRData"]["StatusTable"]["Status"] = sorted(
            expected["MRData"]["StatusTable"]["Status"], key=lambda x: (-int(x["count"]), x["status"])
        )

    remove_url_keys(result)
    remove_url_keys(expected)

    assert result == expected


@pytest.mark.parametrize(
    ["endpoint1", "endpoint2"],
    [
        # Check json & non-json formats return same data
        ("circuits/monza", "circuits/monza.json"),
        ("drivers/alonso/status/1", "drivers/alonso/status/1.json"),
        ("2017/results/2?limit=2", "2017/results/2.json?limit=2"),
    ],
)
@pytest.mark.django_db
def test_equivalent_urls(client: APIClient, endpoint1, endpoint2):
    response1 = client.get(f"/ergast/f1/{endpoint1}", follow=True)
    response2 = client.get(f"/ergast/f1/{endpoint2}", follow=True)
    assert response1.status_code == response2.status_code

    result1 = response1.json()
    result2 = response2.json()

    if "MRData" in result1:
        result1["MRData"]["url"] = result2["MRData"]["url"]

    assert result1 == result2


@pytest.mark.parametrize(
    "endpoint",
    [
        "laps.json",
        "2023/laps.json",
        "pitstops.json",
        "2023/pitstops.json",
    ],
)
@pytest.mark.django_db
def test_missing_required_parameters(client: APIClient, endpoint):
    response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Bad Request: Missing one of the required parameters")


@pytest.mark.parametrize(
    "endpoint",
    [
        "2023/races/1.json",
        "seasons/2010.json",
    ],
)
@pytest.mark.django_db
def test_endpoint_does_not_support_final_filter(client: APIClient, endpoint):
    response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Bad Request: Endpoint does not support final filter")


@pytest.mark.parametrize(
    "endpoint",
    [
        "2023/11/laps/1/races.json",
        "2023/11/laps/1/drivers.json",
        "2023/11/drivers/1/constructorstandings.json",
        "2023/11/constructors/1/driverstandings.json",
    ],
)
@pytest.mark.django_db
def test_unsupported_filter_for_endpoint(client: APIClient, endpoint):
    response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 400
    assert response.json()["detail"].startswith("Bad Request: Unsupported filter for endpoint")


@pytest.mark.parametrize(
    "endpoint",
    [
        "2023/results/fish.json",
        "2023/grid/fish/results/1.json",
    ],
)
@pytest.mark.django_db
def test_invalid_filter_or_final_filter_for_endpoint(client: APIClient, endpoint):
    """Giving a non-integer input to an integer filter/final filter should return 404"""
    response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 404


@pytest.mark.parametrize("url", ["/ergast/.json", "/ergast/f1.api"])
@pytest.mark.django_db
def test_invalid_format_suffix_returns_404(client: APIClient, url):
    response = client.get(url)
    assert response.status_code == 404


@pytest.mark.parametrize(
    ["endpoint", "table_key", "list_key"],
    [
        ("2024/12/status/{status_id}/results.json", "RaceTable", "Races"),
        ("2024/6/status/{status_id}/sprint.json", "RaceTable", "Races"),
        ("2024/status/{status_id}/qualifying.json", "RaceTable", "Races"),
    ],
)
@pytest.mark.parametrize("status_id", ["0", "52", "999999"])
@pytest.mark.django_db
def test_unknown_status_id_returns_empty_results(
    client: APIClient, endpoint: str, table_key: str, list_key: str, status_id: str
):
    """An unknown status ID matches nothing, like an unknown driver/constructor ref: 200 with no results."""
    response = client.get(f"/ergast/f1/{endpoint.format(status_id=status_id)}")
    assert response.status_code == 200
    data = response.json()["MRData"]
    assert data["total"] == "0"
    assert data[table_key][list_key] == []


@pytest.mark.parametrize(
    ["endpoint", "table_key", "list_key"],
    [
        ("2023/drivers/not_a_driver/results.json", "RaceTable", "Races"),
        ("2023/constructors/not_a_team/drivers.json", "DriverTable", "Drivers"),
    ],
)
@pytest.mark.django_db
def test_unknown_reference_filter_returns_empty_results(
    client: APIClient, endpoint: str, table_key: str, list_key: str
):
    """Documents the existing convention that unknown status IDs follow."""
    response = client.get(f"/ergast/f1/{endpoint}")
    assert response.status_code == 200
    data = response.json()["MRData"]
    assert data["total"] == "0"
    assert data[table_key][list_key] == []


@pytest.mark.parametrize("url", ["/ergast/", "/ergast/f1.json"])
@pytest.mark.django_db
def test_valid_root_and_format_suffix_urls(client: APIClient, url):
    response = client.get(url)
    assert response.status_code == 200


@pytest.mark.django_db
def test_qualifying_with_null_position_filtered_out(client: APIClient):
    """When a qualifying session entry has a null position, it should be filtered out and return 200"""

    # Use existing 2023 round 1 data (Bahrain)
    season = Season.objects.get(year=2023)
    round_obj = season.rounds.filter(number=1).first()

    # Get existing round entries (drivers who participated in the race)
    round_entry_1 = RoundEntry.objects.filter(round=round_obj).order_by("id").first()
    round_entry_2 = RoundEntry.objects.filter(round=round_obj).order_by("id")[1]

    # Create or get qualifying sessions (Q1 and Q2)
    session_q1, _ = Session.objects.get_or_create(
        round=round_obj,
        type="Q1",
        defaults={"api_id": f"test_session_q1_{round_obj.id}", "number": 3},
    )
    session_q2, _ = Session.objects.get_or_create(
        round=round_obj,
        type="Q2",
        defaults={"api_id": f"test_session_q2_{round_obj.id}", "number": 4},
    )

    # Delete ALL existing qualifying session entries for our test drivers to ensure clean test
    SessionEntry.objects.filter(
        session__round=round_obj, session__type__startswith="Q", round_entry__in=[round_entry_1, round_entry_2]
    ).delete()

    # Create Q1 session entries for both drivers with valid positions
    SessionEntry.objects.create(
        api_id=f"test_se_q1_{session_q1.id}_{round_entry_1.id}",
        session=session_q1,
        round_entry=round_entry_1,
        position=1,  # Valid position in Q1
    )

    SessionEntry.objects.create(
        api_id=f"test_se_q1_{session_q1.id}_{round_entry_2.id}",
        session=session_q1,
        round_entry=round_entry_2,
        position=2,  # Valid position in Q1
    )

    # Create Q2 session entry with NULL position for round_entry_2
    session_entry_with_null = SessionEntry.objects.create(
        api_id=f"test_se_q2_{session_q2.id}_{round_entry_2.id}",
        session=session_q2,
        round_entry=round_entry_2,
        position=None,  # NULL position - should be filtered out from prefetch
    )

    response = client.get("/ergast/f1/2023/1/qualifying.json")

    assert response.status_code == 200, f"Expected 200 but got {response.status_code}: {response.content}"
    data = response.json()
    qualifying_results = data["MRData"]["RaceTable"]["Races"][0]["QualifyingResults"]
    assert len(qualifying_results) >= 1
    positions = [result["position"] for result in qualifying_results]
    assert None not in positions, f"Found None in positions: {qualifying_results}"
    assert "None" not in positions, f"Found 'None' string in positions: {qualifying_results}"
    assert SessionEntry.objects.filter(id=session_entry_with_null.id, position__isnull=True).exists()


@pytest.mark.django_db
def test_qualifying_status_filter_excludes_drivers_without_qualifying_position(client: APIClient):
    """Filtering qualifying by status must not include drivers with no classified qualifying entry."""
    round_obj = Season.objects.get(year=2023).rounds.get(number=1)
    finished_entries = RoundEntry.objects.filter(
        round=round_obj, session_entries__session__type="R", session_entries__detail="Finished"
    ).order_by("id")
    unclassified_entry = finished_entries[0]
    SessionEntry.objects.filter(round_entry=unclassified_entry, session__type__startswith="Q").update(position=None)

    response = client.get("/ergast/f1/2023/1/status/1/qualifying.json")

    assert response.status_code == 200, response.content
    qualifying_results = response.json()["MRData"]["RaceTable"]["Races"][0]["QualifyingResults"]
    returned_numbers = {result["number"] for result in qualifying_results}
    assert str(unclassified_entry.car_number) not in returned_numbers
    assert len(qualifying_results) == finished_entries.count() - 1
    assert all(result["position"] is not None for result in qualifying_results)


@pytest.mark.django_db
def test_json_suffix_response_does_not_vary_on_accept(client: APIClient):
    response = client.get("/ergast/f1/seasons.json", headers={"Accept": "application/json"})
    assert response.status_code == 200
    assert "Accept" not in response.get("Vary", "")


@pytest.mark.django_db
def test_no_suffix_response_varies_on_accept(client: APIClient):
    response = client.get("/ergast/f1/seasons/", headers={"Accept": "application/json"})
    assert response.status_code == 200
    assert "Accept" in response.get("Vary", "")


@pytest.mark.django_db
def test_prerace_grid_entries_preserve_next_last_and_results(client: APIClient):
    """Pre-race starting grid entries (grid set, no race outcome yet) must not break Ergast views."""
    round_22_entries = SessionEntry.objects.filter(
        session__round__season__year=2023,
        session__round__number=22,
        session__type="R",
    )
    round_22_entries.update(
        position=None,
        is_classified=None,
        status=None,
        detail=None,
        points=None,
        time=None,
        fastest_lap_rank=None,
        laps_completed=None,
    )
    last_grid = round_22_entries.order_by("-grid").first()
    assert last_grid is not None
    last_grid.is_pit_lane_start = True
    last_grid.save(update_fields=["is_pit_lane_start"])

    next_resp = client.get("/ergast/f1/2023/next/races.json")
    assert next_resp.status_code == 200
    next_races = next_resp.json()["MRData"]["RaceTable"]["Races"]
    assert len(next_races) == 1
    assert next_races[0]["round"] == "22"

    last_resp = client.get("/ergast/f1/2023/last/results.json")
    assert last_resp.status_code == 200
    last_races = last_resp.json()["MRData"]["RaceTable"]["Races"]
    assert len(last_races) == 1
    assert last_races[0]["round"] == "21"

    round_results_resp = client.get("/ergast/f1/2023/22/results.json")
    assert round_results_resp.status_code == 200
    assert round_results_resp.json()["MRData"]["RaceTable"]["Races"] == []

    # Direct serialization guard if pre-race entry reaches ListResultsSerializer
    from django.db.models import Prefetch

    from jolpica.formula_one.models import Lap
    from jolpica_api.ergastapi.serializers import RaceResultsSerializer

    serialized = RaceResultsSerializer(
        SessionEntry.objects.filter(id=last_grid.id)
        .select_related(
            "round_entry__round__season",
            "round_entry__round__circuit",
            "round_entry__team_driver__driver",
            "round_entry__team_driver__team",
        )
        .prefetch_related(
            Prefetch("laps", queryset=Lap.objects.filter(is_entry_fastest_lap=True), to_attr="fastest_lap_list")
        ),
        many=True,
    ).data
    assert serialized[0]["Results"][0]["status"] is None
    assert serialized[0]["Results"][0]["positionText"] is None
