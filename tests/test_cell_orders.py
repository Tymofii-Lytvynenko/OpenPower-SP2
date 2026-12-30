"""Check interactive cell requests before entering the simulation handler."""

from copy import deepcopy
from dataclasses import replace

import polars as pl
import pytest
from sp2.cell_orders import cell_blocker
from sp2.systems.sp2_covert import (
    SP2CovertAction,
    execute_covert_action,
    iterate_covert_cells,
    security_level,
)
from test_politics_panels import _state
from test_research_orders import research_world


def test_training_cannot_overwrite_pending_work_or_touch_foreign_budget():
    state = _state()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1e9).alias("available_money"),
        pl.lit(123.0).alias("budget_expense_security"),
    )
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {
            "owner_id": [1, 2],
            "assigned_country": [1, 2],
            "cell_id": [1, 2],
            "actual_status": [4, 4],
            "training": [0, 1000],
            "name": ["A", "B"],
            "experience_level": [0.0, 1000.0],
        }
    )
    train = SP2CovertAction("p", "train_cell", 1, 1)
    assert cell_blocker(state.tables, train) is None
    assert cell_blocker(state.tables, replace(train, cell_id=2))
    assert cell_blocker(state.tables, replace(train, action_type="execute_mission"))
    assert cell_blocker(
        state.tables, SP2CovertAction("p", "create_cell", 1, cell_name="   ")
    )
    assert execute_covert_action(state, train).accepted
    assert cell_blocker(state.tables, train)
    assert state.tables["sp2_countries"]["budget_expense_security"][1] == 123.0


def _mission_state():
    state = research_world()
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [2], "country_b": [1], "relation": [30.0]}
    )
    state.tables["sp2_countries"] = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "activated": [True, True, False],
            "population": [1, 4_000_000, 10],
            "available_money": [500e6, 500e6, 1.0],
            "budget_expense_security": [0.0, 123.0, 0.0],
            "gvt_stability": [0.45, 0.6, 0.0],
            "gvt_approval": [0.6, 0.8, 0.0],
        }
    )
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {
            "owner_id": [1, 2],
            "assigned_country": [2, 2],
            "cell_id": [55, 72],
            "actual_status": [4, 4],
            "training": [1000, 1000],
            "name": ["A", "B"],
            "experience_level": [1000.0, 1000.0],
        }
    )
    return state


def _order(op):
    return SP2CovertAction("p", op, 1, 55)


def _prepare():
    return replace(
        _order("prepare_mission"),
        target_country_id=2,
        target_sector=1,
        specific_target=1,
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"target_country_id": 1},
        {"target_country_id": 3},
        {"country_to_frame": 1},
        {"country_to_frame": 2},
        {"country_to_frame": 3},
        {"specific_target": 0},
        {"specific_target": 5},
        {"mission_complexity": 3},
        {"target_sector": 2},
        {"mission_type": 0, "mission_complexity": 0},
        {"mission_type": 5},
        {"cell_id": 72},
    ],
)
def test_malformed_or_stale_orders_do_not_charge(changes):
    state = _mission_state()
    order = replace(_prepare(), **changes)
    before = dict(state.tables)
    assert cell_blocker(state.tables, order)
    assert not execute_covert_action(state, order).accepted
    assert all(state.tables[name].equals(table) for name, table in before.items())


@pytest.mark.parametrize(
    ("op", "duration", "final"), [("prepare_mission", 60, 8), ("train_cell", 120, 4), ("activate_cell", 1, 4)]
)
def test_dormant_cell_queue_is_partition_independent(op, duration, final):
    state = _mission_state()
    assert execute_covert_action(state, _order("set_dormant")).accepted
    order = _prepare() if op == "prepare_mission" else _order(op)
    assert execute_covert_action(state, order).accepted
    assert state.tables["sp2_covert_cells"]["actual_status"][0] == 3
    assert not execute_covert_action(state, order).accepted
    single = deepcopy(state)
    iterate_covert_cells(single, 28 + duration)
    for elapsed in (27, 1.5, duration - 0.5):
        iterate_covert_cells(state, elapsed)
    cells = state.tables["sp2_covert_cells"]
    assert cells.equals(single.tables["sp2_covert_cells"])
    assert cells["actual_status"][0] == final
    assert cells["training"][0] == (2500 if op == "train_cell" else 1000)
    assert state.tables["sp2_countries"]["budget_expense_security"][1] == 123.0


def test_preparation_cancellation_execution_and_random_stream():
    state = _mission_state()
    order, cancel, execute = (
        _prepare(),
        _order("cancel_mission"),
        _order("execute_mission"),
    )
    assert cell_blocker(state.tables, order) is None
    assert not execute_covert_action(
        state, replace(order, player_id="intruder")
    ).accepted
    assert execute_covert_action(state, order).accepted
    assert not execute_covert_action(state, execute).accepted
    assert execute_covert_action(state, cancel).accepted
    assert not execute_covert_action(state, cancel).accepted
    assert "sp2_cell_order_rng" not in state.globals
    assert execute_covert_action(state, order).accepted
    assert state.tables["sp2_countries"]["available_money"][0] == 480e6
    iterate_covert_cells(state, 60)
    saved = deepcopy(state)
    result = execute_covert_action(state, execute)
    assert result.accepted and result == execute_covert_action(saved, execute)
    assert all(state.tables[k].equals(v) for k, v in saved.tables.items())
    assert state.globals["sp2_cell_order_rng"] == saved.globals["sp2_cell_order_rng"]
    assert not execute_covert_action(state, execute).accepted
    assert state.globals["sp2_cell_order_rng"] == saved.globals["sp2_cell_order_rng"]
    assert len(state.globals["sp2_covert_news"]) == 1


def test_sdk_population_threshold_accounts_for_home_defenders():
    state = _mission_state()
    cells = state.tables["sp2_covert_cells"]
    assert security_level({"id": 2, "population": 3_999_999}, cells) == 0.95 / 2
    assert security_level({"id": 2, "population": 4_000_000}, cells) == 0.95 / 3
    assert security_level({"id": 1, "population": 4_000_000}, cells) == 0.0


def test_missing_bilateral_input_cannot_charge_or_consume_a_roll():
    state = _mission_state()
    pair = state.tables.pop("sp2_relations")
    before = dict(state.tables)
    assert not execute_covert_action(state, _prepare()).accepted
    assert all(state.tables[k].equals(v) for k, v in before.items())
    state.tables["sp2_relations"] = pair
    assert execute_covert_action(state, _prepare()).accepted
    iterate_covert_cells(state, 60)
    state.tables["sp2_relations"] = pl.concat([pair, pair])
    assert not execute_covert_action(state, _order("execute_mission")).accepted
    assert "sp2_cell_order_rng" not in state.globals
    assert state.tables["sp2_covert_cells"]["actual_status"][0] == 8


def test_successful_mission_reports_unchanged_research():
    state = _mission_state()
    order = replace(_prepare(), mission_complexity=0)
    research = state.tables["sp2_country_research"]
    assert execute_covert_action(state, order).accepted
    iterate_covert_cells(state, 60)
    assert execute_covert_action(state, _order("execute_mission")).accepted
    result = state.globals["sp2_covert_news"][-1]
    assert result["succeeded"] and result["effect_changed"] is False
    assert research.equals(state.tables["sp2_country_research"])
