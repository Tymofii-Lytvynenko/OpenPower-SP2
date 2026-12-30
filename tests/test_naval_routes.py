"""Naval orders share the globe, command and checkpoint paths with land movement."""

from dataclasses import replace
from types import SimpleNamespace

import polars as pl
import pytest
from sp2.interactive import _restore_legacy_graph
from sp2.map_groups import AttackConfirmation, deployed_groups, move_selected
from sp2.military_orders import order_blocker
from sp2.systems.naval_routes import nearest_water
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from src.shared.ui_sdk import UnitDrop
from test_land_routes import graph_world
from test_sp2_pillars import ui_frame

SAIL = SP2MilitaryAction("me", "move_unit_group", 1, group_id=1, naval_node=2)


def sea_world(status=1):
    state = graph_world()
    state.globals["sp2_player_id"] = "me"
    tables = state.tables
    tables["sp2_unit_groups"] = tables["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 1).then(0).otherwise(pl.col("region_id")).alias("region_id"),
        pl.lit(status).alias("status"),
    )
    tables["sp2_units"] = tables["sp2_units"].with_columns(
        pl.when(pl.col("group_id") == 1).then(2).otherwise(pl.col("design_id")).alias("design_id")
    )
    tables["sp2_regions"] = pl.DataFrame({
        "id": [0, 0, 0, 1, 0], "node_index": [0, 1, 2, 3, 4],
        "longitude": [179.0, -179.0, -175.0, -178.0, -168.0], "latitude": [0.0] * 5,
    })
    # The cheaper shortcut through vertex 3 would beach the fleet.
    tables["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [0, 1, 0, 3, 0, 4], "target_id": [1, 2, 3, 2, 2, 0],
        "distance": [2.0, 4.0, 0.1, 0.1, 12.0, 1.0],
    })
    return state


def fleet(state):
    return state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 1).row(0, named=True)


@pytest.mark.parametrize("drag", [True, False])
def test_mixed_selection_and_foreign_inspection_send_only_the_selected_fleet(drag):
    state = sea_world()
    before = state.tables["sp2_unit_groups"].clone()
    ids = frozenset({"1", "2"})
    point = (-175.25, 0.0)
    frame = replace(
        ui_frame(target="2"), selected_unit_id="1", selected_unit_ids=ids,
        context_geo=None if drag else point, selected_region_id=None,
        unit_drop=UnitDrop(ids, 0, point) if drag else None,
    )
    frame.ui.menu_item.side_effect = lambda label, **kwargs: label == "Move"
    move_selected(state, frame, confirmation=AttackConfirmation())
    frame.net_client.send_action.assert_called_once_with(SAIL)
    assert state.tables["sp2_unit_groups"].equals(before)
    assert order_blocker(state.tables, SAIL) is None
    assert execute_military_action(state, SAIL).accepted
    assert fleet(state)["path_node_ids"] == [1, 2]
    assert fleet(state)["path_waypoints"] == [0, 0]


def test_water_route_wraps_and_never_captures_or_starts_a_global_sea_battle():
    state = sea_world()
    before = state.tables["sp2_territories"].clone()
    assert nearest_water(state.tables, (-180.0, 0.0)) in {0, 1}
    assert execute_military_action(state, SAIL).accepted
    assert advance_group_movements(state, 3.75) == 0
    assert fleet(state)["longitude"] == 179.0
    assert advance_group_movements(state, 0.25) == 1
    assert fleet(state)["longitude"] == -179.0
    assert advance_group_movements(state, 4.0) == 1
    group = fleet(state)
    assert (group["status"], group["region_id"], group["longitude"]) == (1, 0, -175.0)
    assert group["path_node_ids"] == [] and group["waypoint_count"] == 0
    assert state.tables["sp2_territories"].equals(before)
    assert "sp2_combat_arenas" not in state.tables
    assert not execute_military_action(state, replace(SAIL, naval_node=0)).accepted


def test_parked_route_can_be_retargeted_and_stopped_without_teleporting():
    state = sea_world(0)
    assert execute_military_action(state, SAIL).accepted
    assert fleet(state)["status"] == 0
    advance_group_movements(state, 1.5)
    remaining = fleet(state)["move_days_remaining"]
    assert execute_military_action(state, replace(SAIL, naval_node=1)).accepted
    assert fleet(state)["move_days_remaining"] == remaining
    advance_group_movements(state, remaining)
    assert fleet(state)["status"] == 3 and fleet(state)["move_days_remaining"] == 4.0
    stop = SP2MilitaryAction("me", "ready_group", 1, group_id=1)
    assert order_blocker(state.tables, stop) is None
    assert execute_military_action(state, stop).accepted
    advance_group_movements(state, 8)
    assert fleet(state)["longitude"] == 179.0 and not fleet(state)["path_node_ids"]


@pytest.mark.parametrize("changes", [
    {"naval_node": 3}, {"naval_node": 4}, {"naval_node": -1}, {"naval_node": True},
    {"naval_node": 2.0}, {"naval_node": 99}, {"naval_node": 0}, {"travel_days": 0.1},
    {"target_region_id": 1}, {"group_id": 2}, {"group_id": 3}, {"action_type": "park_group"},
    {"attack_country_id": 2}, {"merge_with_group_id": 2}, {"player_id": "ai"},
])
def test_invalid_route_never_mutates_the_world(changes):
    state = sea_world()
    before = dict(state.tables)
    assert not execute_military_action(state, replace(SAIL, **changes)).accepted
    assert before.keys() == state.tables.keys()
    assert all(state.tables[key].equals(table) for key, table in before.items())


@pytest.mark.parametrize("case", ["reserve", "mixed", "missing", "foreign", "dead"])
def test_region_zero_alone_does_not_create_a_fleet(case):
    state = sea_world()
    tables = state.tables
    assert "1" in deployed_groups(state)["id"]
    if case == "reserve":
        tables["sp2_unit_groups"] = tables["sp2_unit_groups"].with_columns(pl.lit(10).alias("status"))
    elif case == "mixed":
        unit = tables["sp2_units"].head(1).with_columns(pl.lit(1, dtype=pl.Int64).alias("design_id"))
        tables["sp2_units"] = tables["sp2_units"].vstack(unit)
    elif case == "missing":
        del tables["sp2_unit_type_defs"]
    else:
        field, value = ("qty", 0) if case == "dead" else ("owner_id", 2)
        tables["sp2_units"] = tables["sp2_units"].with_columns(pl.lit(value).alias(field))
    assert "1" not in deployed_groups(state)["id"]
    assert not execute_military_action(state, SAIL).accepted


def test_legacy_graph_only_upgrades_identical_land_links(monkeypatch):
    state = sea_world()
    tables = state.tables
    nodes = tables["sp2_regions"]
    edges = tables["sp2_region_adjacency"].head(2)
    land = pl.DataFrame({"source_id": [3], "target_id": [3], "distance": [10.0]})
    combined = land.vstack(edges)
    monkeypatch.setattr("sp2.interactive.discover_sp2_installation", lambda: SimpleNamespace(root="local"))
    monkeypatch.setattr("sp2.interactive.load_movement_graph", lambda root: (nodes, combined))
    tables["sp2_region_adjacency"] = land.with_columns(pl.lit(11.0).alias("distance"))
    _restore_legacy_graph(SimpleNamespace(state=state))
    assert tables["sp2_region_adjacency"].height == 1
    tables["sp2_region_adjacency"] = land
    _restore_legacy_graph(SimpleNamespace(state=state))
    assert tables["sp2_region_adjacency"].equals(combined)


@pytest.mark.parametrize("receiver_leaves", [False, True])
def test_split_then_merge_only_with_stationary_fleet_at_rendezvous(receiver_leaves):
    state = sea_world()
    split = SP2MilitaryAction(
        "me", "split_group", 1, group_id=1, split_units=((1, 20),), split_source_qty=400
    )
    assert execute_military_action(state, split).accepted
    merge = SP2MilitaryAction("me", "move_unit_group", 1, group_id=4, merge_with_group_id=1)
    frame = replace(
        ui_frame(target="2"), selected_unit_id="4", context_unit_id="1",
        selected_region_id=None, context_geo=(179.0, 0.0),
    )
    frame.ui.menu_item.side_effect = lambda label, **kwargs: label == "Merge"
    move_selected(state, frame, confirmation=AttackConfirmation())
    frame.net_client.send_action.assert_called_once_with(merge)
    assert order_blocker(state.tables, merge) is None
    assert execute_military_action(state, merge).accepted
    if receiver_leaves:
        assert execute_military_action(state, SAIL).accepted
    advance_group_movements(state, 4.0)
    units = state.tables["sp2_units"].filter(pl.col("group_id").is_in([1, 4]))
    assert units["qty"].sum() == 400
    assert (4 in state.tables["sp2_unit_groups"]["group_id"]) == receiver_leaves
    assert (4 in units["group_id"]) == receiver_leaves
    if receiver_leaves:
        assert fleet(state)["longitude"] == -179.0
        assert state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 4)["longitude"].item() == 179.0


@pytest.mark.parametrize("source,target", [(1, 2), (2, 1), (1, 3), (1, 1)])
def test_merge_rejects_cross_domain_foreign_or_self(source, target):
    state = sea_world()
    merge = SP2MilitaryAction("me", "move_unit_group", 1, group_id=source, merge_with_group_id=target)
    assert order_blocker(state.tables, merge)
    assert not execute_military_action(state, merge).accepted


def test_reserves_cannot_split_into_a_deployed_fleet():
    state = sea_world(10)
    split = SP2MilitaryAction(
        "me", "split_group", 1, group_id=1, split_units=((1, 20),), split_source_qty=400
    )
    assert not execute_military_action(state, split).accepted
