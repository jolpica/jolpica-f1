from datetime import timedelta
from importlib import import_module

import pytest
from django.apps import apps
from django.db import connection

from jolpica.formula_one import models as f1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("round_number", "trulli_laps", "alesi_laps", "swapped"),
    [(13, 75, 53, True), (15, 52, 0, True), (13, 75, 52, False), (12, 45, 34, False)],
    ids=["overlap", "zero-lap-retirement", "incomplete-data", "previous-round"],
)
def test_correct_2001_jordan_laps(round_number, trulli_laps, alesi_laps, swapped):
    season, _ = f1.Season.objects.get_or_create(year=2001)
    circuit = f1.Circuit.objects.create(name="Test circuit")
    race_round, _ = f1.Round.objects.get_or_create(season=season, number=round_number, defaults={"circuit": circuit})
    points, _ = f1.PointSystem.objects.get_or_create(
        driver_position_points=0,
        team_position_points=0,
        driver_fastest_lap=0,
        team_fastest_lap=0,
        partial=0,
        shared_drive=0,
        is_double_points=False,
    )
    race, _ = f1.Session.objects.get_or_create(round=race_round, type="R", defaults={"point_system": points})
    team = f1.Team.objects.create(name="Test Jordan")
    owners = {}
    expected = {}
    for ref, other, count in [("trulli", "alesi", trulli_laps), ("alesi", "trulli", alesi_laps)]:
        driver, _ = f1.Driver.objects.get_or_create(reference=ref, defaults={"forename": ref, "surname": ref})
        team_driver = f1.TeamDriver.objects.create(team=team, driver=driver, season=season)
        round_entry = f1.RoundEntry.objects.create(round=race_round, team_driver=team_driver)
        owners[ref] = f1.SessionEntry.objects.create(session=race, round_entry=round_entry)
        for number in range(1, count + 1):
            time = timedelta(seconds=75 if ref == "alesi" else 80, milliseconds=number)
            lap = f1.Lap.objects.create(
                session_entry=owners[ref], number=number, time=time, position=number, is_entry_fastest_lap=(number == 1)
            )
            expected[lap.pk] = (other if swapped else ref, lap.api_id, number, time, number, number == 1)

    migration = import_module("jolpica.formula_one.migrations.0015_correct_2001_jordan_laps")
    with connection.schema_editor(atomic=False) as editor:
        for _ in range(2):
            migration.correct_lap_owners(apps, editor)
            rows = f1.Lap.objects.filter(session_entry__in=owners.values()).values_list(
                "pk",
                "session_entry__round_entry__team_driver__driver__reference",
                "api_id",
                "number",
                "time",
                "position",
                "is_entry_fastest_lap",
            )
            assert {pk: tuple(fields) for pk, *fields in rows} == expected
