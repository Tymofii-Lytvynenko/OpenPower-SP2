"""Grouped orders stay atomic across authorization, treasury and mission rolls."""

from copy import deepcopy
from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.cell_controls import roster
from sp2.cell_orders import cell_blocker
from sp2.systems.sp2_covert import execute_covert_action, iterate_covert_cells
from test_cell_orders import _mission_state, _order, _prepare


def _group():
    state = _mission_state()
    table = state.tables["sp2_covert_cells"]
    second = table.head(1).with_columns(
        pl.lit(56, dtype=pl.Int64).alias("cell_id"),
        pl.lit(0, dtype=pl.Int64).alias("training"),
        pl.lit("C").alias("name"),
    )
    state.tables["sp2_covert_cells"] = pl.concat([table, second])
    return state


@pytest.mark.parametrize("extra", [(55,), (56, 56), (True,), ("56",), (0,), (72,), (56, 72), (999,), None])
def test_invalid_selection_restores_all_charges(extra):
    state = _group()
    order = replace(_order("train_cell"), additional_cell_ids=extra)
    before = dict(state.tables)
    assert cell_blocker(state.tables, order)
    assert not execute_covert_action(state, order).accepted
    assert all(state.tables[name].equals(table) for name, table in before.items())


@pytest.mark.parametrize("op", ["set_dormant", "disband_cell", "deploy_cell", "train_cell", "prepare_mission"])
def test_same_effect_as_ordered_individual_actions(op):
    grouped = _group()
    separate = deepcopy(grouped)
    order = _prepare() if op == "prepare_mission" else _order(op)
    if op == "deploy_cell":
        order = replace(order, target_country_id=1)
    group = replace(order, additional_cell_ids=[56])
    assert cell_blocker(grouped.tables, group) is None
    assert execute_covert_action(grouped, group).accepted
    for cid in (55, 56):
        assert execute_covert_action(separate, replace(order, cell_id=cid)).accepted
    assert all(grouped.tables[name].equals(table) for name, table in separate.tables.items())
    if op == "train_cell":
        assert grouped.tables["sp2_countries"]["available_money"][0] == 488e6


def test_group_cancellation_and_rejected_execution_restore_rng_and_news():
    state = _group()
    prepare = replace(_prepare(), additional_cell_ids=(56,))
    assert execute_covert_action(state, prepare).accepted
    cancel = replace(_order("cancel_mission"), additional_cell_ids=(56,))
    assert execute_covert_action(state, cancel).accepted
    assert execute_covert_action(state, prepare).accepted
    iterate_covert_cells(state, 60)
    replay = deepcopy(state)
    bad = replace(_order("execute_mission"), additional_cell_ids=(72,))
    assert not execute_covert_action(state, bad).accepted
    assert state.globals == replay.globals
    assert all(state.tables[k].equals(t) for k, t in replay.tables.items())
    assert execute_covert_action(state, replace(bad, additional_cell_ids=(56,))).accepted
    for cid in (55, 56):
        assert execute_covert_action(replay, replace(_order("execute_mission"), cell_id=cid)).accepted
    assert [r["cell_id"] for r in state.globals["sp2_covert_news"]] == [55, 56]
    assert state.globals == replay.globals
    assert all(state.tables[k].equals(t) for k, t in replay.tables.items())


def test_ctrl_toggle_uses_stable_ids_and_single_click_replaces_selection():
    state = _group()
    rows = state.tables["sp2_covert_cells"].filter(pl.col("owner_id") == 1).to_dicts()
    frame, slots = Mock(), Mock()
    frame.net_client.player_id = "p"

    def draw(path, template, keys, callback):
        for idx in range(len(keys)):
            callback(idx, slots)

    frame.ui.row_list.side_effect = draw
    slots.combo_at.return_value = (False, 0)

    def pick(ids, clicked, ctrl):
        frame.ctrl_down = ctrl
        slots.button_at.side_effect = lambda path, label, key, **kw: key == f"covert_ops.cell.{clicked}"
        return roster(frame, rows, ids, {1: "A", 2: "B"}, False)[0]

    assert pick((), 56, False) == (56,)
    assert pick((56,), 55, True) == (55, 56)
    assert pick((55, 56), 56, True) == (55,)
    assert pick((55, 56), 56, False) == (56,)
    slots.button_at.return_value = False
    slots.button_at.side_effect = None
    slots.combo_at.side_effect = [(False, 0), (False, 0), (True, 0), (False, 0)]
    ids, order = roster(frame, rows, (55, 56), {1: "A", 2: "B"}, False)
    assert ids == (55, 56)
    assert order == replace(_order("deploy_cell"), additional_cell_ids=(56,), target_country_id=1)
