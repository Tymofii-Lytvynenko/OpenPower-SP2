"""SDK 1.5.7 fleet shortfalls and scheduled wartime acquisitions."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.research_orders import METRICS
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL
from sp2.systems.sp2_military import execute_acquisition
from sp2.war_procurement import needed_type, wartime_orders
from test_war_procurement import design_world


@pytest.mark.parametrize(("counts", "expected"), [
    ({}, 13), ({14: 12}, 13), ({13: 39, 9: 61}, 13),
    ({13: 40, 14: 1000, 9: 60}, 15),
    ({13: 40, 15: 25, 18: 35}, 16),
    ({13: 40, 15: 25, 16: 15, 18: 20}, 17),
    ({13: 40, 15: 25, 16: 15, 17: 10, 18: 10}, 19),
    ({13: 40, 15: 25, 16: 15, 17: 10, 19: 5, 18: 5}, 9),
    ({13: 40, 15: 25, 16: 15, 17: 10, 19: 5, 9: 5}, 18),
])
def test_naval_type_order_and_denominator(counts, expected):
    assert needed_type(UNIT_CATEGORY_NAVAL, counts) == expected


def coastal_belligerent():
    state = design_world()
    t = state.tables
    t["sp2_regions"] = pl.DataFrame({
        "id": [2, 0], "node_index": [11, 12], "coastal_node": [12, None],
        "longitude": [10.0, 12.0], "latitude": [11.0, 13.0],
    })
    t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].vstack(
        pl.DataFrame({"id": [13], "category": [3]})
    )
    # The third country owns ships too, making the actor last at sea.
    t["sp2_units"] = t["sp2_units"].with_columns(
        pl.when(pl.col("owner_id") == 3).then(3).otherwise(pl.col("design_id")).alias("design_id")
    )
    t["sp2_country_research"] = t["sp2_country_research"].with_columns(
        *(pl.lit(3.75).alias(f"max_naval_{metric.lower()}") for metric in METRICS)
    )
    return state


def test_ship_design_production_and_pending_order():
    state = coastal_belligerent()
    order, = wartime_orders(state)
    assert order.qty == 5 and order.prototype
    assert order.prototype.kind == 13 and order.prototype.category == UNIT_CATEGORY_NAVAL
    assert order.prototype.levels == (3,) * 12
    assert not execute_acquisition(state, replace(order, qty=6)).accepted
    assert execute_acquisition(state, order).accepted
    tables = state.tables
    design = tables["sp2_unit_designs"].row(-1, named=True)
    assert (design["designer_id"], design["unit_type_id"]) == (2, 13)
    assert tables["sp2_production_queue"]["design_id"].to_list() == [design["design_id"]]
    assert not list(wartime_orders(state))


@pytest.mark.parametrize("change", ["inland", "occupied", "invalid", "missing", "equal_rank"])
def test_no_fleet_order_without_usable_coast_or_strict_shortfall(change):
    state = coastal_belligerent()
    order, = wartime_orders(state)
    assert order.prototype and order.prototype.kind == 13
    t = state.tables
    if change == "inland":
        t["sp2_regions"] = t["sp2_regions"].drop("coastal_node")
    elif change == "occupied":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(1).alias("military_owner_id"))
    elif change == "invalid":
        t["sp2_regions"] = t["sp2_regions"].with_columns(pl.lit(11).alias("coastal_node"))
    elif change == "missing":
        t["sp2_country_research"] = t["sp2_country_research"].drop(f"max_naval_{METRICS[0].lower()}")
    else:
        t["sp2_units"] = t["sp2_units"].filter(pl.col("owner_id") != 3)
    assert not execute_acquisition(state, order).accepted
    assert "sp2_production_queue" not in t
    if change == "missing":
        assert not list(wartime_orders(state))
    else:
        fallback, = wartime_orders(state)
        assert fallback.prototype and fallback.prototype.kind == 2
        assert fallback.qty == 50
