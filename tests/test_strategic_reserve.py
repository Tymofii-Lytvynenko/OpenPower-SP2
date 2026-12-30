"""Strategic deliveries enter the inventory without creating conventional groups."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.capital_location import REGION_CAPITAL
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import _ship_completed_units
from sp2.systems.unit_ids import next_unit_id
from src.shared.ui_sdk import SurfaceDrop
from test_reserve_drop import SHIP, coast
from test_sp2_pillars import military_windows, ui_frame

CAPITAL = SP2MilitaryAction("me", "deploy_capital", 1, unit_id=1)
DROP = replace(SHIP, target_region_id=2, deployment_node=2)


def stock():
    state = coast(ship=False)
    tables = state.tables
    tables["sp2_unit_designs"] = tables["sp2_unit_designs"].with_columns(
        pl.when(pl.col("design_id") == 1).then(20).otherwise(pl.col("unit_type_id")).alias("unit_type_id"),
    )
    tables["sp2_unit_type_defs"] = tables["sp2_unit_type_defs"].with_columns(
        pl.when(pl.col("id") == 1).then(4).otherwise(pl.col("category")).alias("category"),
        pl.when(pl.col("id") == 1).then(20).otherwise(pl.col("id")).alias("id"),
    )
    tables["sp2_units"] = tables["sp2_units"].with_columns(
        pl.when(pl.col("unit_id") == 1).then(3).otherwise(pl.col("qty")).alias("qty"),
    )
    tables["sp2_missiles"] = pl.DataFrame({
        "missile_id": [10, 15], "design_id": [1, 2], "country_id": [1, 2],
        "quantity": [4, 1], "from_sub": [False, True], "sub_id": [0, 3],
    })
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(
        pl.lit(1.0).alias("nuclear_ready"), pl.lit(0.5).alias("human_development"), pl.lit(9).alias("gvt_type"),
    )
    return state


@pytest.mark.parametrize(("allowed", "level"), [(False, 1.0), (True, 0.99), (True, float("nan")), (True, None)])
def test_no_production_before_permission_and_completed_research(allowed, level):
    state = stock()
    state.globals["sp2_nuclear_allowed"] = allowed
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(level, dtype=pl.Float64).alias("nuclear_ready")
    )
    before = dict(state.tables)
    order = SP2MilitaryAction("me", "build_units", 1, design_id=1, qty=1)
    assert order_blocker(state.tables, order, nuclear=allowed)
    assert not execute_military_action(state, order).accepted
    assert state.tables.keys() == before.keys()
    for name, table in before.items():
        assert table.equals(state.tables[name])


@pytest.mark.parametrize("capital", [0, 2, 3])
@pytest.mark.parametrize("strategic", [False, True])
def test_cityless_capital_requires_a_known_controlled_region(capital, strategic):
    state = stock() if strategic else coast(ship=False)
    t = state.tables
    t["sp2_cities"] = t["sp2_cities"].clear()
    t["sp2_countries"] = t["sp2_countries"].with_columns(
        pl.lit(REGION_CAPITAL | capital, dtype=pl.Int64).alias("capital_id")
    )
    allowed = capital == 2
    assert (order_blocker(t, CAPITAL) is None) == allowed
    assert execute_military_action(state, CAPITAL).accepted == allowed
    if allowed:
        rows = t["sp2_missiles"] if strategic else t["sp2_unit_groups"]
        assert rows.select("region_id", "longitude", "latitude").row(-1) == (2, 15.0, 18.0)


def test_retiring_latest_unit_does_not_enable_replayed_deployment():
    state = stock()
    uid = _ship_completed_units(state, 1, 1, 2)
    assert uid == 16
    stale = replace(CAPITAL, unit_id=uid)
    assert execute_military_action(state, replace(stale, action_type="disband_unit")).accepted
    assert _ship_completed_units(state, 1, 1, 2) == 17
    assert not execute_military_action(state, stale).accepted
    assert execute_military_action(state, replace(stale, unit_id=17)).accepted
    assert state.tables["sp2_missiles"]["missile_id"].to_list() == [10, 15, 18, 19]
    state.update_table("sp2_missiles", state.tables["sp2_missiles"].head(2))
    assert _ship_completed_units(state, 1, 1, 1) == 20


def test_synthetic_roster_refresh_retains_ground_stock_and_excludes_carrier_design():
    state = stock()
    assert execute_military_action(state, CAPITAL).accepted
    # Remove the remaining conventional stack to force a complete revaluation.
    assert execute_military_action(state, SP2MilitaryAction("me", "disband_unit", 1, unit_id=2)).accepted
    assert state.tables["sp2_countries"]["budget_expense_unit_upkeep"].to_list() == [7 * 500 * 0.10, 17]


def test_initial_empty_inventory_and_subsequent_deployments_do_not_recycle_ids():
    state = stock()
    state.tables["sp2_missiles"] = state.tables["sp2_missiles"].clear()
    units = state.tables["sp2_units"]
    state.tables["sp2_units"] = pl.concat([
        units, units.head(1).with_columns(pl.lit(100, dtype=pl.Int64).alias("unit_id")),
    ])
    assert execute_military_action(state, replace(DROP, unit_id=100)).accepted
    assert execute_military_action(state, CAPITAL).accepted
    assert state.tables["sp2_missiles"]["missile_id"].to_list() == list(range(101, 107))
    assert next_unit_id(state) == 107


@pytest.mark.parametrize("order", [CAPITAL, DROP])
def test_stock_from_player_controls(order):
    state = stock()
    before = dict(state.tables)
    panel = military_windows()["UNIT_RESERVES"]
    panel.render(state, ui_frame(click="unit_reserves.category.strategic"))
    if order == CAPITAL:
        frame = ui_frame(click="unit_reserves.deploy_capital", unit_click="unit_reserves.row.1")
    else:
        frame = replace(ui_frame(), item_drop=lambda: SurfaceDrop(2, (15.2, 17.8)))
    panel.render(state, frame)
    frame.net_client.send_action.assert_called_once_with(order)
    assert order_blocker(state.tables, order) is None
    assert execute_military_action(state, order).accepted
    tables = state.tables
    inventory = tables["sp2_missiles"]
    assert inventory.head(2).select(before["sp2_missiles"].columns).equals(before["sp2_missiles"])
    assert inventory.head(2)["region_id"].null_count() == 2
    point = (16.25, 18.0) if order == CAPITAL else (15.0, 18.0)
    assert inventory.tail(3).rows() == [(mid, 1, 1, 1, False, 0, 2, *point) for mid in (16, 17, 18)]
    assert next_unit_id(state) == 19
    assert tables["sp2_units"].equals(before["sp2_units"].filter(pl.col("unit_id") != 1))
    assert tables["sp2_selling_units"]["unit_id"].to_list() == [3]
    assert tables["sp2_unit_groups"]["unit_count"].to_list() == [0, 1, 1]
    assert tables["sp2_unit_groups"].height == before["sp2_unit_groups"].height
    assert tables["sp2_countries"]["budget_expense_unit_upkeep"].to_list() == pytest.approx(
        [17 - 3 * 500 * 0.1 * 0.75 * 0.1 + 3 * 500 * 0.1, 17]
    )
    assert tables["sp2_countries"].drop("budget_expense_unit_upkeep").equals(
        before["sp2_countries"].drop("budget_expense_unit_upkeep")
    )
    assert not execute_military_action(state, order).accepted
    assert inventory.equals(state.tables["sp2_missiles"])


@pytest.mark.parametrize("order", [CAPITAL, DROP])
@pytest.mark.parametrize("failure", [
    "disabled", "missing", "duplicate", "occupied", "forged", "foreign", "training",
    "oversized", "wrong_type", "carrier", "range",
])
def test_invalid_deployment_preserves_entire_reserve_and_roster(order, failure):
    state = stock()
    t = state.tables
    if failure == "disabled":
        state.globals["sp2_nuclear_allowed"] = False
    elif failure == "missing":
        del t["sp2_missiles"]
    elif failure == "duplicate":
        t["sp2_missiles"] = pl.concat([t["sp2_missiles"]] * 2)
    elif failure == "occupied":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif failure == "forged":
        order = replace(order, qty=81)
    elif failure == "foreign":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(2).alias("owner_id"))
    elif failure == "training":
        t["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    elif failure == "oversized":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(2**31 - 1).alias("qty"))
    elif failure == "wrong_type":
        t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].with_columns(pl.lit(1).alias("category"))
    elif failure == "carrier":
        t["sp2_missiles"] = t["sp2_missiles"].with_columns(pl.lit(1).alias("sub_id"))
    else:
        t["sp2_missiles"] = t["sp2_missiles"].with_columns(pl.Series("missile_id", [3, 2**63 - 1]))
    before = dict(t)
    assert order_blocker(t, order, nuclear=state.globals.get("sp2_nuclear_allowed", True))
    assert not execute_military_action(state, order).accepted
    assert before.keys() == state.tables.keys()
    for key, table in before.items():
        assert table.equals(state.tables[key]), key
