"""A deployment to a land position must not inherit an earlier movement order."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.capital_location import REGION_CAPITAL, capital_position
from sp2.systems.region_control import change_control
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    SP2MilitarySystem,
    execute_military_action,
)
from sp2.systems.sp2_military_status import STATUS_READY
from sp2.systems.sp2_movement import advance_group_movements
from test_reserve_planner import AI, ORDER, managed


def staging():
    state = managed()
    tables = state.tables
    tables["sp2_region_adjacency"] = pl.DataFrame(
        {"source_id": [3, 1], "target_id": [1, 3], "distance": [1.0, 1.0]}
    )
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(9).alias("gvt_type"))
    tables["sp2_regions"] = tables["sp2_regions"].with_columns(
        pl.Series("longitude", [16.25, 60.0, 40.0]), pl.Series("latitude", [18.0, 25.0, 20.0])
    )
    return state


@pytest.mark.parametrize("source", ["deploy_at", "deploy_capital", "mobilize_reserve"])
@pytest.mark.parametrize("cancel", [False, True])
def test_ordered_departure_and_arrival_are_independent_across_restore(source, cancel):
    state = staging()
    t = state.tables
    command = replace(ORDER, action_type=source)
    destination = 2
    if source == "deploy_at":
        command = replace(command, target_region_id=2, deployment_node=3)
    elif source == "mobilize_reserve":
        destination = 1
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
            pl.Series("region_id", [0, 1, 3]),
            pl.Series("longitude", [0.0, 40.0, 8.0]),
            pl.Series("latitude", [0.0, 20.0, 6.0]),
        )
    assert execute_military_action(state, command).accepted
    deadline = t["sp2_unit_groups"]["deploy_due_day"][-1]
    assert deadline < 4
    move = SP2MilitaryAction(AI, "move_unit_group", 1, group_id=2, target_region_id=3 - destination)
    assert execute_military_action(state, move).accepted
    if cancel:
        assert execute_military_action(state, SP2MilitaryAction(AI, "cancel_move", 1, group_id=2)).accepted
    restored = staging()
    restored.restore_checkpoint(state.create_checkpoint())
    for world in (state, restored):
        finish_deployments(world, deadline, STATUS_READY)
        advance_group_movements(world, 6)
        groups = world.tables["sp2_unit_groups"]
        roster = world.tables["sp2_units"].join(groups, on="group_id").sort("unit_id")
        assert roster.select("unit_id", "group_id", "region_id", "qty").rows() == [
            (1, 2 if cancel else 4, destination, 400),
            (2, 2, destination if cancel else 3 - destination, 32),
            (3, 3, 3, 100),
        ]
        assert groups["unit_count"].sum() == 3
    assert all(frame.equals(restored.tables[key]) for key, frame in state.tables.items())


@pytest.mark.parametrize("bad", ["naval", "foreign", "empty", "unknown", "duplicate"])
def test_invalid_land_receiver_leaves_an_independent_group(bad):
    state = staging()
    t = state.tables
    assert execute_military_action(state, replace(ORDER, action_type="deploy_capital")).accepted
    if bad == "duplicate":
        groups = t["sp2_unit_groups"]
        t["sp2_unit_groups"] = groups.vstack(groups.filter(pl.col("group_id") == 2))
    else:
        key, value = {
            "naval": ("design_id", 2), "foreign": ("owner_id", 2),
            "empty": ("qty", 0), "unknown": ("design_id", 999),
        }[bad]
        t["sp2_units"] = t["sp2_units"].with_columns(
            pl.when(pl.col("group_id") == 2).then(value).otherwise(pl.col(key)).alias(key)
        )
    finish_deployments(state, 10, STATUS_READY)
    assert t["sp2_units"]["group_id"].to_list() == [4, 2, 3]
    assert t["sp2_unit_groups"].filter(pl.col("group_id") == 4)["status"].item() == STATUS_READY


@pytest.mark.parametrize("reverse", [False, True])
def test_foreign_review_recovers_after_losing_the_capital_and_last_home(reverse):
    state = staging()
    system = SP2MilitarySystem()
    tables = state.tables
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(0.9).alias("gvt_stability"))
    tables["sp2_cities"] = tables["sp2_cities"].with_columns(pl.lit(1000).alias("population"))
    if reverse:
        tables["sp2_regions"] = tables["sp2_regions"].reverse()

    def review(world, military, day, change):
        if change:
            change_control(world, [change])
        world.time.total_minutes = day * 1440
        world.globals.update(
            sp2_game_time_days=float(day), sp2_scheduled_countries=[(1, float(day)), (2, float(day))],
        )
        military.update(world, 1.0)
        return world.tables["sp2_units"]["group_id"].to_list()

    assert review(state, system, 1, (2, 2)) == [4, 2, 3]
    assert tables["sp2_countries"]["capital_id"][0] == REGION_CAPITAL | 1
    assert tables["sp2_unit_groups"].select("region_id", "longitude", "latitude", "deploy_due_day").row(-1) == (
        1, 40.0, 20.0, 2.0,
    )
    checkpoint = state.create_checkpoint()
    replay = staging()
    replay.restore_checkpoint(checkpoint)
    restored = SP2MilitarySystem()
    restored.import_persistent_state(system.export_persistent_state())
    for world, military in ((state, system), (replay, restored)):
        assert review(world, military, 2, (1, 2)) == [1, 2, 3]
        assert world.tables["sp2_countries"]["capital_id"][0] == REGION_CAPITAL
        assert military.total_military_actions == 1
        assert review(world, military, 3, (1, 1)) == [4, 2, 3]
        assert review(world, military, 4, None) == [4, 2, 3]
        assert military.total_military_actions == 2
        assert world.tables["sp2_unit_groups"].select("region_id", "status").row(-1) == (1, STATUS_READY)
    assert system.export_persistent_state() == restored.export_persistent_state()
    assert state.globals == replay.globals
    assert all(frame.equals(replay.tables[key]) for key, frame in state.tables.items())


@pytest.mark.parametrize("invalid", ["duplicate", "null", "negative", "legacy", "coordinates"])
def test_ambiguous_or_invalid_first_vertex_cannot_authorize_deployment(invalid):
    state = staging()
    t = state.tables
    capital = REGION_CAPITAL | 1
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("capital_id", [capital, 24]))
    graph = t["sp2_regions"]
    if invalid == "legacy":
        graph = graph.drop("node_index")
    elif invalid == "coordinates":
        graph = graph.with_columns(pl.Series("latitude", [18.0, 25.0, 95.0]))
    else:
        first = {"duplicate": 2, "null": None, "negative": -1}[invalid]
        graph = graph.with_columns(pl.Series("node_index", [3, 2, first]))
    t["sp2_regions"] = graph
    before = state.create_checkpoint()
    assert capital_position(t, capital) is None
    assert not execute_military_action(state, ORDER).accepted
    assert all(frame.equals(state.tables[key]) for key, frame in before.tables.items())
