"""Map population groups follow the same cohorts as production and political transfers."""

import polars as pl
import pytest
from sp2.regional_population import distribution
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_manpower import MANPOWER, adjust_manpower
from src.shared.state import GameState


@pytest.mark.parametrize("saved", [True, False])
def test_aging_updates_only_saved_allowances_before_migration(saved):
    nations = pl.DataFrame({
        "id": [3, 1, 2, 4, 5, 6, 7], "birth_rate": [0.0] * 7,
        "death_rate": [0.0, 0.0, 0.04, 0.04, 0.0, 0.0, 0.0],
        "immigration_level": [1.0] * 7, MANPOWER: [50, 10, 10, 1, None, 0, 10],
    })
    if not saved:
        nations = nations.drop(MANPOWER)
    regions = pl.DataFrame({
        "country_id": [1, 2, 3, 1, 4, 5, 6, 7],
        "population_15": [45, 0, 90, 45, 0, 90, 15 * 16_777_219, 0],
        "population_15_65": [0, 100, 0, 0, 100, 0, 0, 150],
        "population_65": [0] * 8,
    })
    state = GameState(tables={"sp2_countries": nations, "sp2_territories": regions})
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(cid, 365.0) for cid in (1, 2, 4, 5, 6, 7)]
    SP2DemographicsSystem().update(state, 0)
    result = state.tables["sp2_countries"]
    assert result.schema == nations.schema
    assert result["id"].equals(nations["id"])
    if saved:
        # Two regions add trunc(3 * .75) each. Country 7 loses trunc(3 * .75).
        # Country 6 rounds the signed change to REAL32 before multiplying.
        assert result[MANPOWER].to_list() == [50, 14, 6, 0, None, 12_582_915, 8]
    else:
        assert result.equals(nations)
    assert state.tables["sp2_territories"]["population_15_65"][0] == 6


def test_national_shares_and_local_remainders():
    assert distribution(
        {1: 80, 2: 20}, {1: 10, 2: 40, 3: 50}, set(),
        population=110, arriving=4, leaving=0, years=1, conversion=0.05,
    ) == {1: 87, 2: 23}
    assert distribution(
        {1: 60, 2: 40}, {1: 50, 2: 50}, {2},
        population=100, arriving=10, leaving=10, years=1, conversion=0.1,
    ) == {1: 68, 2: 32}


@pytest.mark.parametrize("target", [0, 1, 2, 45, 98, 99, 100, 1000])
def test_losses_and_no_legal_group_cannot_create_people(target):
    local = {10: 41, 11: 32, 12: 27}
    result = distribution(
        local, {10: 0, 11: 0, 12: 0, 13: 500}, set(local),
        population=target, arriving=0, leaving=70, years=10, conversion=0.1,
    )
    assert set(result) == set(local)
    assert sum(result.values()) == target
    assert min(result.values()) >= 0


def test_callbacks_and_recruitment_preserve_group_totals_and_unscheduled_rows():
    nation = pl.DataFrame({
        "id": [1, 2], "last_iteration": [0.0, 0.0], "birth_rate": [0.1, 0.2],
        "death_rate": [0.0, 0.0], "immigration_level": [0.05, 0.1],
        "emigration_level": [0.02, 0.0], "mili_manpower_available": [50, 50],
    })
    regions = pl.DataFrame({
        "id": [2, 3, 1], "country_id": [1, 2, 1], "population_15": [10, 10, 10],
        "population_15_65": [80, 80, 80], "population_65": [10, 10, 10],
    })
    for group in ("religion", "language"):
        nation = nation.with_columns(
            pl.Series(group + "_ids", [[9, 1], [8]]),
            pl.Series(group + "_populations", [[100, 100], [100]]),
            pl.Series("illegal_" + group + "_ids", [[9], []]),
        )
        regions = regions.with_columns(
            pl.Series(group + "_ids", [[1, 9], [8], [9, 1]]),
            pl.Series(group + "_populations", [[10, 90], [100], [10, 90]]),
        )
    state = GameState(tables={"sp2_countries": nation, "sp2_territories": regions})
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(1, 365.0)]
    SP2DemographicsSystem().update(state, 0)
    for delta in (0, -34, 34):
        if delta:
            assert adjust_manpower(state, 1, delta) is None
        countries = state.tables["sp2_countries"]
        local = state.tables["sp2_territories"]
        assert countries.row(1) == nation.row(1)
        assert local.row(1) == regions.row(1)
        assert local["id"].to_list() == [2, 3, 1]
        total = pl.sum_horizontal("population_15", "population_15_65", "population_65")
        for group in ("religion", "language"):
            counts = group + "_populations"
            assert local.select((pl.col(counts).list.sum() == total).all()).item()
            assert countries[group + "_ids"][0].to_list() == [9, 1]
            held = local.filter(pl.col("country_id") == 1)
            assert countries[counts][0].sum() == held.select(total.sum()).item()
            assert countries[counts][0][0] == held[counts][0][1] + held[counts][1][0]
