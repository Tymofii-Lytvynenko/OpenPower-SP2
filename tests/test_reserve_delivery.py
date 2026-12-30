import polars as pl
import pytest
from sp2.systems.sp2_production_and_market import (
    _ship_completed_units,
    buy_used_unit,
    order_unit_training,
    reserve_group_id,
    toggle_sell_unit,
)
from test_sp2_production_research_market import _base_military_state


def market_world():
    state = _base_military_state()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [100, 900, 901],
            "owner_id": [1, 1, 2],
            "region_id": [10, 0, 0],
            "status": [1, 10, 10],
            "unit_count": [1, 0, 0],
            "longitude": [12.0, 40.0, 50.0],
        },
        schema_overrides={
            "unit_count": pl.Int32,
            "status": pl.Int8,
            "longitude": pl.Float32,
        },
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [50],
            "owner_id": [1],
            "group_id": [100],
            "design_id": [2],
            "qty": [10],
            "training": [2],
            "hp": [1950],
            "missile_count": [7],
            "tag": ["veteran"],
        },
        schema_overrides={"qty": pl.Int32, "training": pl.Int8},
    )
    state.tables["sp2_selling_units"] = pl.DataFrame({"id": [1], "unit_id": [50]})
    return state


def test_partial_purchase_preserves_fields_schemas_and_seller_group():
    state = market_world()
    schemas = {
        k: state.tables[k].schema
        for k in ("sp2_unit_groups", "sp2_units", "sp2_selling_units")
    }
    assert reserve_group_id(state.tables, 2) == 901
    assert buy_used_unit(state, 2, 50, 4)[0]
    units = state.tables["sp2_units"].sort("unit_id").to_dicts()
    assert [
        (
            u["unit_id"],
            u["owner_id"],
            u["group_id"],
            u["qty"],
            u["training"],
            u["hp"],
            u["tag"],
        )
        for u in units
    ] == [(50, 1, 100, 6, 2, 1150, "veteran"), (51, 2, 901, 4, 2, 800, "veteran")]
    assert sum(u["missile_count"] for u in units) == 7
    assert state.tables["sp2_unit_groups"]["unit_count"].to_list() == [1, 0, 1]
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [50]
    assert all(state.tables[k].schema == v for k, v in schemas.items())


def test_training_and_sale_are_exclusive_and_move_to_reserve():
    state = market_world()
    assert not order_unit_training(state, 1, 50)[0]
    assert toggle_sell_unit(state, 1, 50)[0]
    assert order_unit_training(state, 1, 50)[0]
    assert state.tables["sp2_units"]["group_id"].item() == 900
    groups = state.tables["sp2_unit_groups"]
    assert groups.select("group_id", "unit_count").rows() == [(900, 1), (901, 0)]
    assert not toggle_sell_unit(state, 1, 50)[0]
    assert state.tables["sp2_selling_units"].is_empty()


def test_full_purchase_preserves_id_and_training_repairs_hp():
    state = market_world()
    assert buy_used_unit(state, 2, 50, 10)[0]
    unit = state.tables["sp2_units"].row(0, named=True)
    assert (
        unit["unit_id"],
        unit["owner_id"],
        unit["group_id"],
        unit["training"],
        unit["hp"],
    ) == (50, 2, 901, 2, 2000)
    assert state.tables["sp2_unit_groups"]["unit_count"].to_list() == [0, 0, 1]
    assert state.tables["sp2_selling_units"].is_empty()


@pytest.mark.parametrize(
    "fault", ["missing", "ambiguous", "wrong_region", "duplicate_group"]
)
def test_invalid_reserve_rejects_before_mutations(fault):
    state = market_world()
    groups = state.tables["sp2_unit_groups"]
    if fault == "missing":
        groups = groups.filter(pl.col("group_id") != 901)
    if fault == "ambiguous":
        groups = pl.concat(
            [
                groups,
                groups.filter(pl.col("group_id") == 901).with_columns(
                    pl.lit(902, dtype=groups.schema["group_id"]).alias("group_id")
                ),
            ]
        )
    if fault == "wrong_region":
        groups = groups.with_columns(
            pl.when(pl.col("group_id") == 901)
            .then(3)
            .otherwise(pl.col("region_id"))
            .alias("region_id")
        )
    if fault == "duplicate_group":
        groups = pl.concat([groups, groups.filter(pl.col("group_id") == 901)])
    state.tables["sp2_unit_groups"] = groups
    before = dict(state.tables)
    assert reserve_group_id(state.tables, 2) is None
    assert not buy_used_unit(state, 2, 50, 4)[0]
    assert all(state.tables[k].equals(v) for k, v in before.items())


def test_production_ships_to_reserve_without_losing_schema():
    state = market_world()
    groups = state.tables["sp2_unit_groups"]
    units = state.tables["sp2_units"]
    assert _ship_completed_units(state, 1, 2, 3) == 51
    assert state.tables["sp2_unit_groups"].schema == groups.schema
    assert state.tables["sp2_units"].schema == units.schema
    new = state.tables["sp2_units"].filter(pl.col("unit_id") == 51).row(0, named=True)
    assert (new["group_id"], new["training"], new["qty"]) == (900, 0, 3)
    assert state.tables["sp2_unit_groups"]["unit_count"].to_list() == [1, 1, 0]


def test_production_waits_for_unambiguous_reserve_and_retries():
    from sp2.systems.sp2_production_and_market import (
        iterate_unit_production,
        order_unit_production,
    )

    state = _base_military_state()
    assert order_unit_production(state, 1, 1, 1, 10).accepted
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.filter(pl.col("owner_id") != 1)
    assert iterate_unit_production(state, 15) == 0
    assert state.tables["sp2_production_queue"]["qty_shipped"].item() == 0
    assert state.tables.get("sp2_units") is None
    state.tables["sp2_unit_groups"] = groups
    assert iterate_unit_production(state, 1) == 10
    assert state.tables["sp2_units"]["group_id"].item() == 900
