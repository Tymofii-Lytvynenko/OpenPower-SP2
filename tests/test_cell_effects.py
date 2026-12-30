"""Synthetic checks for SDK mission effect data and settlement."""

import polars as pl
import pytest
from sp2.cell_effects import apply_effect, effect_blocker
from test_production_increase import producer
from test_research_orders import research_world


def test_civilian_espionage_updates_owner_regions_and_market():
    state = producer()
    before = state.tables["sp2_territories"]
    assert apply_effect(state, 1, 2, 3, 0, 0, 1.0) is None
    after = state.tables["sp2_territories"]
    assert after.schema == before.schema
    assert after["id"].to_list() == before["id"].to_list()
    assert after["resource_production"][0][0] == pytest.approx(61.08)
    assert after["resource_production"][1][0] == 90.0
    assert state.tables["sp2_country_resources"].filter(pl.col("id") == 1)[
        "cereals_export_desired"
    ].item() == pytest.approx(101.8)


def test_civilian_sabotage_removes_target_production():
    state = producer()
    assert apply_effect(state, 1, 2, 0, 0, 0, 1.0) is None
    assert state.tables["sp2_territories"]["resource_production"][1][
        0
    ] == pytest.approx(89.1)


def test_military_espionage_and_sabotage():
    state = research_world()
    research = state.tables["sp2_country_research"]
    state.tables["sp2_country_research"] = research.with_columns(
        pl.when(pl.col("id") == 2)
        .then(5.75)
        .otherwise(pl.col("max_ground_gunrange"))
        .alias("max_ground_gunrange")
    )
    assert apply_effect(state, 1, 2, 3, 1, 1, 1.0) is None
    rows = state.tables["sp2_country_research"]
    assert rows.filter(pl.col("id") == 1)["max_ground_gunrange"].item() == 3.0
    assert apply_effect(state, 1, 2, 0, 1, 1, 1.0) is None
    assert (
        state.tables["sp2_country_research"]
        .filter(pl.col("id") == 2)["max_ground_gunrange"]
        .item()
        == 5.25
    )


@pytest.mark.parametrize("sector,specific", [(0, 0), (1, 1)])
def test_missing_effect_data_is_rejected_without_mutation(sector, specific):
    state = producer()
    state.tables.pop("sp2_territories")
    before = dict(state.tables)
    assert effect_blocker(state.tables, 1, 2, 3, sector, specific)
    assert apply_effect(state, 1, 2, 3, sector, specific, 1.0)
    assert all(state.tables[k].equals(v) for k, v in before.items())
