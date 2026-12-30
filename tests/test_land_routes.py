"""Synthetic directed graphs exercise the server's overland orders."""

from types import SimpleNamespace

import polars as pl
import pytest
from sp2.interactive import _restore_legacy_graph
from sp2.military_orders import order_blocker
from sp2.systems.sp2_diplomacy import TREATY_MILITARY_ACCESS
from sp2.systems.sp2_military import SP2MilitarySystem, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_player_movement import order, positioned_world


def graph_world():
    state = positioned_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(1).alias("status")
    )
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [1, 2, 3, 4, 5],
            "country_id": [1, 1, 1, 2, 2],
            "military_owner_id": [1, 1, 1, 1, 2],
        }
    )
    state.tables["sp2_regions"] = pl.DataFrame(
        {
            "id": [1, 1, 3, 3, 4, 5, 2, 2, 0],
            "node_index": [101, 103, 31, 32, 4, 5, 20, 21, 0],
            "longitude": [100.0, 179.0, 176.0, 177.0, 178.0, 164.0, -179.0, 160.0, 0.0],
            "latitude": [0.0] * 9,
        }
    )
    state.tables["sp2_region_adjacency"] = pl.DataFrame(
        {
            "source_id": [101, 103, 103, 103, 31, 32, 4, 5, 103, 0],
            "target_id": [20, 31, 4, 5, 32, 20, 20, 20, 0, 20],
            "distance": [0.1, 1.0, 3.0, 0.5, 1.0, 2.0, 3.0, 0.5, 0.1, 0.1],
        }
    )
    return state


def group(state):
    return (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 1)
        .row(0, named=True)
    )


def set_access(state):
    state.tables["sp2_treaties"] = pl.DataFrame(
        {
            "treaty_type": [TREATY_MILITARY_ACCESS],
            "is_active": [True],
            "side_a_active": [[1]],
            "side_b_active": [[2]],
        }
    )


def test_imported_time_never_counts_toward_new_orders():
    state = graph_world()
    state.time.is_paused = False
    system = SP2MilitarySystem()
    start = 375 + 329 / 1440
    state.globals.update(sp2_game_time_days=start + 0.25, sp2_military_epoch=start)
    assert execute_military_action(state, order()).accepted
    system.update(state, 0.25)
    assert group(state)["move_days_remaining"] == pytest.approx(0.75)
    assert "sp2_military_epoch" not in state.globals
    resumed = SP2MilitarySystem()
    resumed.import_persistent_state(system.export_persistent_state())
    state.globals["sp2_game_time_days"] = start + 1
    resumed.update(state, 0.75)
    assert group(state)["region_id"] == 3
    assert group(state)["move_days_remaining"] == pytest.approx(1)


@pytest.mark.parametrize("government,delay", [(9, 4), (5, 2)])
def test_parked_groups_prepare_once_and_only_start_after_readiness(government, delay):
    state = graph_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("status")
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(government).alias("gvt_type")
    )
    assert execute_military_action(state, order()).accepted
    assert group(state)["status"] == 0 and group(state)["move_days_remaining"] == delay
    assert advance_group_movements(state, 0.75) == 0
    assert execute_military_action(state, order(target_region_id=3)).accepted
    assert group(state)["move_days_remaining"] == delay - 0.75
    assert advance_group_movements(state, delay - 0.75) == 0
    assert group(state)["status"] == 3 and group(state)["region_id"] == 1
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 3 and group(state)["status"] == 1


def test_preparation_cannot_be_skipped_by_cancelling_or_losing_the_roster():
    state = graph_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("status")
    )
    assert execute_military_action(state, order()).accepted
    stop = order(action_type="cancel_move", target_region_id=0)
    assert order_blocker(state.tables, stop) is None
    assert execute_military_action(state, stop).accepted
    assert group(state)["status"] == 0 and not group(state)["path_node_ids"]
    assert execute_military_action(state, order()).accepted
    state.tables["sp2_units"] = state.tables["sp2_units"].head(0)
    assert advance_group_movements(state, 6) == 0
    assert group(state)["status"] == 0 and not group(state)["path_waypoints"]


def test_select_nearest_vertices_preserve_direction_and_do_not_invent_crossings():
    state = graph_world()
    before = state.tables["sp2_unit_groups"].clone()
    assert execute_military_action(state, order()).accepted
    moving = group(state)
    assert moving["path_waypoints"] == [3, 2]
    assert moving["path_node_ids"] == [32, 20]
    assert moving["move_city_id"] == 10
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 3
    assert group(state)["longitude"] == 177.0
    assert group(state)["path_node_ids"] == [20]
    assert group(state)["waypoint_count"] == 1
    assert advance_group_movements(state, 1) == 1
    assert group(state)["longitude"] == -179.0
    assert group(state)["path_node_ids"] == []
    assert group(state)["move_city_id"] is None
    assert not execute_military_action(state, order(target_region_id=1)).accepted
    assert state.tables["sp2_unit_groups"].select(before.columns).row(1) == before.row(
        1
    )


@pytest.mark.parametrize("invalid_index", [None, -1, 103])
def test_inaccessible_vertices_still_require_valid_unique_indices(invalid_index):
    state = graph_world()
    graph = state.tables["sp2_regions"]
    state.tables["sp2_regions"] = graph.with_columns(
        pl.when(pl.col("id") == 5).then(invalid_index).otherwise(pl.col("node_index")).alias("node_index")
    )
    before = state.tables["sp2_unit_groups"]
    assert not execute_military_action(state, order()).accepted
    assert state.tables["sp2_unit_groups"].equals(before)


@pytest.mark.parametrize("steps", [(0.75, 0.5, 0.75), (1.5, 0.5), (2.0,)])
def test_elapsed_time_crosses_stops_without_losing_credit(steps):
    state = graph_world()
    # City 11 becomes closer at the intermediate stop. The initial order
    # already selected city 10 from the departure point across the date line.
    state.tables["sp2_cities"] = state.tables["sp2_cities"].with_columns(
        pl.Series("longitude", [-179.0, 176.0])
    )
    assert execute_military_action(state, order()).accepted
    assert sum(advance_group_movements(state, step) for step in steps) == 2
    arrived = group(state)
    assert arrived["region_id"] == 2
    assert arrived["longitude"] == -179.0
    assert arrived["move_days_remaining"] == 0


def test_weighted_transit_uses_military_control_and_deterministic_ties():
    state = graph_world()
    set_access(state)
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [5, 2]
    edges = state.tables["sp2_region_adjacency"]
    # Increasing only the entry edge from 0.5 to 2 makes the allied path
    # cheaper by raw distance but more expensive by the SDK's factor of two.
    state.tables["sp2_region_adjacency"] = edges.with_columns(
        pl.when(pl.col("target_id") == 5)
        .then(2.0)
        .otherwise(pl.col("distance"))
        .alias("distance")
    )
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [3, 2]
    tied = edges.with_columns(
        pl.when(pl.col("target_id") == 5)
        .then(1.75)
        .otherwise(pl.col("distance"))
        .alias("distance")
    )
    for table in (tied, tied.reverse()):
        state.tables["sp2_region_adjacency"] = table
        assert execute_military_action(state, order()).accepted
        assert group(state)["path_waypoints"] == [3, 2]
    state.tables["sp2_region_adjacency"] = edges.filter(pl.col("source_id") != 31)
    state.tables.pop("sp2_treaties")
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [4, 2]
    assert order_blocker(state.tables, order(target_region_id=4)) is None


@pytest.mark.parametrize(
    "failure",
    ["gap", "bad_weight", "duplicate", "missing", "naval", "neutral", "water"],
)
def test_rejection_cannot_mutate_existing_orders_or_take_a_shortcut(failure):
    state = graph_world()
    assert execute_military_action(state, order()).accepted
    before = state.tables["sp2_unit_groups"].clone()
    edges = state.tables["sp2_region_adjacency"]
    if failure == "gap":
        state.tables["sp2_region_adjacency"] = edges.filter(
            ~pl.col("source_id").is_in([4, 31])
        )
    elif failure == "water":
        state.tables["sp2_region_adjacency"] = edges.filter(
            (pl.col("source_id") == 0) | (pl.col("target_id") == 0)
        )
    elif failure == "bad_weight":
        state.tables["sp2_region_adjacency"] = edges.with_columns(
            pl.lit(float("nan")).alias("distance")
        )
    elif failure == "duplicate":
        nodes = state.tables["sp2_regions"]
        state.tables["sp2_regions"] = pl.concat([nodes, nodes.head(1)])
    elif failure == "missing":
        state.tables["sp2_world_meta"] = pl.DataFrame({"id": ["legacy"]})
        state.tables.pop("sp2_region_adjacency")
    elif failure == "naval":
        state.tables["sp2_unit_type_defs"] = state.tables[
            "sp2_unit_type_defs"
        ].with_columns(pl.lit(3).alias("category"))
    elif failure == "neutral":
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.when(pl.col("id") == 2)
            .then(2)
            .otherwise(pl.col("military_owner_id"))
            .alias("military_owner_id")
        )
        assert order_blocker(state.tables, order())
    assert not execute_military_action(state, order()).accepted
    assert not order_group_movement(state, 1, 1, 2, route_waypoints=[2])[0]
    assert not execute_military_action(state, order(travel_days=0.1)).accepted
    assert state.tables["sp2_unit_groups"].equals(before)


@pytest.mark.parametrize("event", ["cancel", "access", "hostile", "node"])
def test_stop_before_an_illegal_intermediate_entry(event):
    state = graph_world()
    set_access(state)
    assert execute_military_action(state, order()).accepted
    assert group(state)["path_waypoints"] == [5, 2]
    if event == "cancel":
        assert execute_military_action(
            state, order(action_type="cancel_move", target_region_id=0)
        ).accepted
    elif event == "node":
        state.tables["sp2_regions"] = state.tables["sp2_regions"].filter(
            pl.col("id") != 5
        )
    else:
        state.tables.pop("sp2_treaties")
        if event == "hostile":
            state.tables["sp2_wars"] = pl.DataFrame(
                {"attacking_side": [[1]], "defending_side": [[2]]}
            )
    assert advance_group_movements(state, 1) == 0
    stopped = group(state)
    assert (
        stopped["status"] == 1
        and stopped["region_id"] == stopped["move_region_id"] == 1
    )
    assert stopped["path_node_ids"] == stopped["path_waypoints"] == []
    assert stopped["move_city_id"] is None and stopped["waypoint_count"] == 0


def test_legacy_checkpoint_only_attaches_matching_local_graph(monkeypatch):
    state = graph_world()
    nodes = state.tables["sp2_regions"]
    edges = state.tables.pop("sp2_region_adjacency")
    game = SimpleNamespace(state=state)
    monkeypatch.setattr(
        "sp2.interactive.discover_sp2_installation",
        lambda: SimpleNamespace(root="local"),
    )
    monkeypatch.setattr(
        "sp2.interactive.load_movement_graph", lambda root: (nodes.reverse(), edges)
    )
    _restore_legacy_graph(game)
    assert "sp2_region_adjacency" not in state.tables
    monkeypatch.setattr(
        "sp2.interactive.load_movement_graph", lambda root: (nodes, edges)
    )
    _restore_legacy_graph(game)
    assert state.tables["sp2_region_adjacency"].equals(edges)
    monkeypatch.setattr(
        "sp2.interactive.load_movement_graph", lambda root: pytest.fail("reloaded")
    )
    _restore_legacy_graph(game)
