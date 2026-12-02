from __future__ import annotations

import pytest

import jolpica.formula_one.models as f1


@pytest.fixture
def season_2026_data() -> f1.Season:
    """Return the 2026 season with the prerequisites for the 2026 Australian GP import.

    The test DB fixtures (tests/fixtures/db/tables.sql) already contain Season 2026,
    Round 1 with its FP1/FP2 sessions, and the 2026 teams, drivers and TeamDriver records.
    """
    return f1.Season.objects.get(year=2026)
