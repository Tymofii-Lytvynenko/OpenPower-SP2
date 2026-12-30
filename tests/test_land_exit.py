"""Voluntary overland departure from a host that no longer grants access."""

from itertools import product

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from test_land_routes import group, set_access
from test_military_withdrawal import visiting
from test_player_movement import order


def test_visitor_can_go_home_without_reopening_access_or_merging():
    state = visiting()
    # A friendly unit waits at the destination. Move must not turn into Merge.
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 2).then(160.0).otherwise(pl.col("longitude")).alias("longitude")
    )
    set_access(state)
    assert execute_military_action(state, order(target_region_id=5)).accepted
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 5
    state.tables.pop("sp2_treaties")
    assert order_blocker(state.tables, order()) is None
    # The nearest city from vertex 5 is across a disconnected branch.
    assert not execute_military_action(state, order()).accepted
    edges = state.tables["sp2_region_adjacency"]
    state.tables["sp2_region_adjacency"] = edges.vstack(
        pl.DataFrame({"source_id": [5], "target_id": [21], "distance": [1.0]})
    )
    before = dict(state.tables)
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_node_ids"] == [21]
    assert group(state)["return_from"] == 2
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 2
    assert not group(state)["return_from"]
    assert not can_enter_territory(1, 2, None, None)[0]
    assert state.tables["sp2_units"].equals(before["sp2_units"])
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])


@pytest.mark.parametrize("source", [None, 0, 999])
def test_unknown_controller_cannot_create_an_exit_corridor(source):
    state = visiting()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [source, 1, source, source, source])
    )
    before = state.tables["sp2_unit_groups"]
    assert not execute_military_action(state, order()).accepted
    assert state.tables["sp2_unit_groups"].equals(before)


def test_restored_permission_replaces_the_departure_on_a_new_order():
    state = visiting()
    assert execute_military_action(state, order()).accepted
    assert group(state)["return_from"] == 2
    set_access(state)
    assert execute_military_action(state, order(target_region_id=5)).accepted
    assert not group(state)["return_from"]
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 5


@pytest.mark.parametrize("middle", list(product((1, 2, 3), repeat=3)))
def test_exit_path_never_reenters_the_host_or_crosses_a_third_neutral(middle):
    state = visiting()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [2, 1, *middle])
    )
    state.tables["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [103, 31, 4, 5], "target_id": [31, 4, 5, 20], "distance": [1.0] * 4,
    })
    before = dict(state.tables)
    # Region 1 is controlled by 2. Only a prefix controlled by 2 is legal.
    legal = 3 not in middle and list(middle) == sorted(middle, reverse=True)
    result = execute_military_action(state, order())
    assert result.accepted == legal, (middle, result)
    if not legal:
        assert state.tables.keys() == before.keys()
        assert all(table.equals(state.tables[key]) for key, table in before.items())
        return
    assert group(state)["path_waypoints"] == [3, 4, 5, 2]
    assert advance_group_movements(state, 4) == 4
    assert group(state)["region_id"] == 2 and not group(state)["return_from"]
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])


@pytest.mark.parametrize("change", ["cancel", "war", "origin", "border", "destination"])
def test_exit_rechecks_live_control_and_clears_the_departure(change):
    state = visiting()
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [5, 2]
    assert not execute_military_action(state, order(target_region_id=5)).accepted
    if change == "cancel":
        assert execute_military_action(state, order(action_type="cancel_move", target_region_id=0)).accepted
    elif change == "war":
        state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    else:
        if change == "destination":
            assert advance_group_movements(state, 1) == 1
        region = {"origin": 1, "border": 5, "destination": 2}[change]
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.when(pl.col("id") == region).then(3).otherwise(pl.col("military_owner_id")).alias("military_owner_id")
        )
    before = state.tables["sp2_territories"]
    assert advance_group_movements(state, 2) == 0
    stopped = group(state)
    assert stopped["region_id"] == (5 if change == "destination" else 1)
    assert stopped["status"] == 1 and not stopped["return_from"]
    assert not stopped["path_waypoints"] and not stopped["path_node_ids"]
    assert state.tables["sp2_territories"].equals(before)
