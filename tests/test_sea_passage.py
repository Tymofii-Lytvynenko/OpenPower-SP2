"""Peaceful movement across directed shores, without naval privileges."""

from itertools import product

import polars as pl
import pytest
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_land_routes import group, set_access
from test_military_withdrawal import visiting
from test_player_movement import order


def links(*pairs):
    return pl.DataFrame({
        "source_id": [a for a, _ in pairs], "target_id": [b for _, b in pairs],
        "distance": [1.0] * len(pairs),
    })


def islands():
    state = visiting()
    nodes = state.tables["sp2_regions"]
    state.tables["sp2_regions"] = pl.concat([
        nodes, nodes.tail(1).with_columns(pl.lit(99, dtype=pl.Int64).alias("node_index")),
    ])
    state.tables["sp2_region_adjacency"] = links((0, 99))
    state.tables["sp2_shore_links"] = links((103, 0), (99, 20))
    return state


def war(state, actor=1):
    state.tables["sp2_wars"] = pl.DataFrame({
        "is_active": [True], "attacking_side": [[3]], "defending_side": [[actor]],
    })


@pytest.mark.parametrize("forced", [False, True])
def test_exit_waits_for_both_sea_vertices_and_landfall(forced):
    state = islands()
    before = dict(state.tables)
    war(state, actor=2)
    if forced:
        assert order_group_movement(state, 1, 1, 0, withdraw_from=2)[0]
    else:
        assert execute_military_action(state, order()).accepted
    route = group(state)
    assert route["path_waypoints"] == [0, 0, 2] and route["path_node_ids"] == [0, 99, 20]
    assert route["move_days_remaining"] == 3
    assert advance_group_movements(state, 2.5) == 0
    assert group(state)["region_id"] == 1 and group(state)["status"] == 3
    assert advance_group_movements(state, 0.5) == 1
    assert group(state)["region_id"] == 2 and group(state)["status"] == 1
    assert not group(state)["path_node_ids"]
    for name in ("sp2_territories", "sp2_units", "sp2_relations"):
        assert before[name].equals(state.tables[name])


@pytest.mark.parametrize("reason", ["sea", "departure", "landing", "unmarked", "war", "neutral", "fleet", "injected"])
def test_missing_or_unauthorized_links_never_move_the_group(reason):
    state = islands()
    if reason == "sea":
        state.tables["sp2_region_adjacency"] = links((99, 0))
    elif reason == "departure":
        state.tables["sp2_shore_links"] = links((0, 103), (99, 20))
    elif reason == "landing":
        state.tables["sp2_shore_links"] = links((103, 0), (20, 99))
    elif reason == "unmarked":
        state.tables["sp2_region_adjacency"] = links((103, 0), (0, 99), (99, 20))
        state.tables["sp2_shore_links"] = links((0, 103))
    elif reason == "war":
        war(state)
    elif reason == "neutral":
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.lit(2).alias("military_owner_id")
        )
    before = state.tables["sp2_unit_groups"]
    if reason == "fleet":
        assert not execute_military_action(state, order(target_region_id=0, naval_node=99)).accepted
    elif reason == "injected":
        assert not order_group_movement(state, 1, 1, 2, route_waypoints=[0, 0, 2])[0]
    else:
        assert not execute_military_action(state, order()).accepted
    assert before.equals(state.tables["sp2_unit_groups"])


@pytest.mark.parametrize("reason", ["war", "access", "cancel", "roster"])
def test_interruption_keeps_group_at_last_land_position(reason):
    state = islands()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [1, 2, 1, 1, 1])
    )
    set_access(state)
    start = group(state)
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 1) == 0
    if reason == "war":
        war(state)
    elif reason == "access":
        state.tables.pop("sp2_treaties")
    elif reason == "cancel":
        assert execute_military_action(state, order(action_type="cancel_move", target_region_id=0)).accepted
    else:
        state.tables["sp2_units"] = state.tables["sp2_units"].head(0)
    assert advance_group_movements(state, 2) == 0
    result = group(state)
    assert not result["path_waypoints"] and not result["path_node_ids"]
    for name in ("region_id", "longitude", "latitude", "status"):
        assert result[name] == start[name]


def test_land_legs_around_a_crossing_are_independent_of_step_partition():
    worlds = [islands(), islands()]
    for state in worlds:
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.Series("military_owner_id", [2, 1, 2, 1, 2])
        )
        state.tables["sp2_region_adjacency"] = links((103, 31), (0, 99), (4, 20))
        state.tables["sp2_shore_links"] = links((31, 0), (99, 4))
        assert execute_military_action(state, order()).accepted
        assert group(state)["path_waypoints"] == [3, 0, 0, 4, 2]
    assert advance_group_movements(worlds[0], 5) == 3
    for expected in (3, 3, 3, 4, 2):
        advance_group_movements(worlds[1], 1)
        assert group(worlds[1])["region_id"] == expected
    assert group(worlds[0]) == group(worlds[1])


@pytest.mark.parametrize("directions", list(product(range(4), repeat=3)))
def test_each_required_link_must_exist_in_the_forward_direction(directions):
    state = islands()
    shores = [(101, 0)]
    sea = [(0, 0)]
    for mask, (source, target), edges in zip(
        directions, [(103, 0), (0, 99), (99, 20)], [shores, sea, shores], strict=True,
    ):
        if mask & 1:
            edges.append((source, target))
        if mask & 2:
            edges.append((target, source))
    state.tables["sp2_region_adjacency"] = links(*sea)
    state.tables["sp2_shore_links"] = links(*shores)
    assert execute_military_action(state, order()).accepted == all(mask & 1 for mask in directions)


def test_land_route_takes_precedence_and_does_not_depend_on_shores():
    state = islands()
    state.tables["sp2_region_adjacency"] = links((0, 99), (103, 20)).with_columns(
        pl.when(pl.col("source_id") == 103).then(100.0).otherwise(1.0).alias("distance")
    )
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [2]
    state.tables.pop("sp2_shore_links")
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [2]


def test_war_revokes_a_pending_crossing_before_reaching_the_coast():
    state = islands()
    state.tables["sp2_region_adjacency"] = links((103, 31), (0, 99))
    state.tables["sp2_shore_links"] = links((31, 0), (99, 20))
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [3, 0, 0, 2]
    war(state)
    assert advance_group_movements(state, 1) == 0
    assert group(state)["region_id"] == 1 and not group(state)["path_waypoints"]
