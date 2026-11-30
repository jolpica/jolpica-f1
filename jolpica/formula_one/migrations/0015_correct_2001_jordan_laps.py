from django.db import migrations

# Race classification, in laps completed by Trulli and Alesi respectively.
CLASSIFIED_LAPS = {13: (53, 75), 14: (31, 36), 15: (0, 52), 16: (73, 72), 17: (52, 5)}


def correct_lap_owners(apps, schema_editor):
    db = schema_editor.connection.alias
    entries = apps.get_model("formula_one", "SessionEntry").objects.using(db)
    laps = apps.get_model("formula_one", "Lap").objects.using(db)
    driver = "round_entry__team_driver__driver__reference"

    for round_number, (trulli_count, alesi_count) in CLASSIFIED_LAPS.items():
        pair = list(
            entries.filter(
                session__round__season__year=2001,
                session__round__number=round_number,
                session__type="R",
                round_entry__team_driver__driver__reference__in=("trulli", "alesi"),
            )
            .order_by(driver)
            .select_for_update(of=("self",))
            .values_list(driver, "pk")
        )
        if [name for name, _ in pair] != ["alesi", "trulli"]:
            continue
        (_, alesi), (_, trulli) = pair
        race_laps = laps.filter(session_entry_id__in=(alesi, trulli))
        rows = list(race_laps.select_for_update().order_by("number"))
        alesi_numbers = [lap.number for lap in rows if lap.session_entry_id == alesi]
        trulli_numbers = [lap.number for lap in rows if lap.session_entry_id == trulli]
        if alesi_numbers != list(range(1, trulli_count + 1)) or trulli_numbers != list(range(1, alesi_count + 1)):
            continue

        # These races have no recorded pit stops. A linked stop would also need its owner reviewed.
        if race_laps.filter(pit_stop__isnull=False).exists():
            raise ValueError(f"Unexpected pit stop linked to a 2001 round {round_number} Jordan lap")

        # Free the per-entry lap-number and fastest-lap keys before restoring them under the other entry.
        race_laps.update(number=None, is_entry_fastest_lap=False)
        for lap in rows:
            lap.session_entry_id = trulli if lap.session_entry_id == alesi else alesi
        laps.bulk_update(rows, ["session_entry", "number", "is_entry_fastest_lap"])


class Migration(migrations.Migration):
    dependencies = [("formula_one", "0014_session_completed_distance_session_completed_laps_and_more")]
    operations = [migrations.RunPython(correct_lap_owners, migrations.RunPython.noop)]
