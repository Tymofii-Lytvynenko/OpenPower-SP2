"""Player deployment to a mapped site and authoritative checks at arrival."""

from dataclasses import replace
from types import SimpleNamespace

import polars as pl
import pytest
from sp2.interactive import _restore_legacy_graph
from sp2.military_orders import order_blocker
from sp2.systems.sp2_deployment import finish_deployments, nearest_site
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.ui_sdk import SurfaceDrop
from test_capital_deployment import reserve_world
from test_reserve_rows import choose, reserves
from test_sp2_pillars import military_windows, ui_frame

SHIP = SP2MilitaryAction("me", "deploy_at", 1, unit_id=1, deployment_node=0)


def coast(*, ship=True):
    state = reserve_world()
    t = state.tables
    if ship:
        t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(2).alias("design_id"))
    t["sp2_regions"] = pl.DataFrame({
        "node_index": [0, 1, 2, 3], "id": [0, 0, 2, 3],
        "longitude": [18.0, 6.0, 15.0, 7.0], "latitude": [17.0, 6.0, 18.0, 7.0],
        "coastal_node": [None, None, 0, 1],
    })
    t["sp2_region_adjacency"] = pl.DataFrame({"source_id": [0, 1], "target_id": [1, 0], "distance": [5.0, 5.0]})
    return state


@pytest.mark.parametrize("ship", [False, True])
def test_drag_from_source_row_and_arrive(ship):
    state = coast(ship=ship)
    panel = military_windows()["UNIT_RESERVES"]
    if ship:
        panel.render(state, ui_frame(click="unit_reserves.category.naval"))
    drop = SurfaceDrop(0, (17.9, 17.1)) if ship else SurfaceDrop(2, (15.2, 17.8))
    frame = replace(ui_frame(), item_drop=lambda: drop)
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    action = frame.net_client.send_action.call_args.args[0]
    assert action == (SHIP if ship else replace(SHIP, target_region_id=2, deployment_node=2))
    assert order_blocker(state.tables, action) is None
    assert execute_military_action(state, action).accepted
    assert not execute_military_action(state, action).accepted
    groups = state.tables["sp2_unit_groups"]
    row = groups.tail(1).row(0, named=True)
    assert row["status"] == 4 and row["deploy_due_day"] > 1.25 and row["region_id"] == drop.region_id
    assert row["deploy_node"] == action.deployment_node
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [3]
    finish_deployments(state, row["deploy_due_day"] - 0.01, 1)
    assert groups.equals(state.tables["sp2_unit_groups"])
    finish_deployments(state, row["deploy_due_day"], 1)
    assert state.tables["sp2_unit_groups"].select("status", "deploy_node").row(-1) == (1, None)


@pytest.mark.parametrize("change", [
    {"deployment_node": None}, {"deployment_node": 1}, {"deployment_node": 100},
    {"deployment_node": True}, {"deployment_node": -1}, {"deployment_node": 2},
    {"actor_country_id": 2}, {"player_id": "ai"}, {"naval_node": 0},
    {"action_type": "deploy_capital"}, {"target_region_id": 2}, {"group_id": 2},
    {"unit_id": 2}, {"qty": 1}, {"design_specs": {}},
])
def test_deployment_rejection_preserves_reserve_and_listing(change):
    state = coast()
    before = state.create_checkpoint()
    action = replace(SHIP, **change)
    assert not execute_military_action(state, action).accepted
    assert state.tables.keys() == before.tables.keys()
    assert all(state.tables[key].equals(table) for key, table in before.tables.items())
    assert state.globals == before.globals


@pytest.mark.parametrize("reason", ["training", "inland", "duplicate", "foreign", "legacy", "malformed"])
def test_no_fallback_to_unverified_ship_placement(reason):
    state = coast()
    t = state.tables
    nodes = t["sp2_regions"]
    if reason == "training":
        t["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    elif reason == "inland":
        t["sp2_regions"] = nodes.with_columns(pl.lit(None, dtype=pl.Int64).alias("coastal_node"))
    elif reason == "duplicate":
        t["sp2_regions"] = pl.concat([nodes, nodes.head(1)])
    elif reason == "foreign":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif reason == "legacy":
        t["sp2_regions"] = nodes.drop("coastal_node")
    else:
        t["sp2_regions"] = nodes.with_columns(pl.lit(float("nan")).alias("latitude"))
    assert order_blocker(t, SHIP)
    assert not execute_military_action(state, SHIP).accepted


def test_malformed_reserve_on_land_cannot_launch_a_ship():
    state = coast()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(pl.lit(2).alias("region_id"))
    assert order_blocker(state.tables, SHIP)
    assert not execute_military_action(state, SHIP).accepted


def test_drop_selected_rows_skips_training_and_merges_on_arrival():
    state, panel = reserves()
    t = state.tables
    t["sp2_regions"] = coast().tables["sp2_regions"]
    t["sp2_training_queue"] = pl.DataFrame({"unit_id": [4]})
    choose(state, panel, 1, 4, 5)
    drops = iter((SurfaceDrop(2, (15.0, 18.0)), None, None))
    frame = replace(ui_frame(), item_drop=lambda: next(drops))
    frame.net_client.send_action.side_effect = ["one", "five"]
    assert panel.render(state, frame)
    orders = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert [order.unit_id for order in orders] == [1, 5]
    for order in orders:
        assert execute_military_action(state, order).accepted
    finish_deployments(state, 100, 1)
    units = t["sp2_units"]
    assert units.filter(pl.col("unit_id") == 4)["group_id"].item() == 1
    assert units.filter(pl.col("unit_id").is_in([1, 5]))["group_id"].to_list() == [4, 4]
    assert t["sp2_unit_groups"].filter(pl.col("group_id") == 4)["unit_count"].item() == 2


def test_coast_lost_in_transit_returns_to_permanent_reserve():
    state = coast()
    assert execute_military_action(state, SHIP).accepted
    t = state.tables
    t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    finish_deployments(state, 100, 1)
    assert t["sp2_units"].filter(pl.col("unit_id") == 1)["group_id"].item() == 1
    assert t["sp2_unit_groups"].height == 3


def test_legacy_coast_added_only_to_matching_world(monkeypatch):
    state = coast()
    t = state.tables
    nodes, edges = t["sp2_regions"], t["sp2_region_adjacency"]
    assert nearest_site(t, 0, (17.0, 17.0)) == 0
    monkeypatch.setattr("sp2.interactive.discover_sp2_installation", lambda: SimpleNamespace(root=None))
    monkeypatch.setattr("sp2.interactive.load_movement_graph", lambda root: (nodes, edges))
    t["sp2_regions"] = nodes.drop("coastal_node")
    t["sp2_region_adjacency"] = edges.reverse()
    _restore_legacy_graph(SimpleNamespace(state=state))
    assert "coastal_node" not in t["sp2_regions"]
    t["sp2_region_adjacency"] = edges
    _restore_legacy_graph(SimpleNamespace(state=state))
    assert t["sp2_regions"].equals(nodes)
