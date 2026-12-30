"""One authoritative setup quote for the installed four starting grades."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.cell_controls import roster
from sp2.cell_orders import cell_blocker
from sp2.military_panels import CovertOps
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_IN_CREATION,
    SP2CovertAction,
    execute_covert_action,
    iterate_covert_cells,
    security_level,
)
from test_cell_orders import _mission_state, _order
from test_service_panels import _fixture

# Setup quotes observed from the public SDK 1.5.7 cost function.
GRADES = (
    (0, "Recruit", 100_000_000, 7_500_000, 30),
    (1000, "Regular", 102_000_000, 10_000_000, 60),
    (2500, "Veteran", 110_000_000, 40_000_000, 120),
    (10000, "Elite", 200_000_000, 100_000_000, 240),
)


def _create(tier, destination=1):
    return SP2CovertAction(
        "p", "create_cell", 1, cell_name="  Aurora  ", target_country_id=destination,
        initial_training=tier,
    )


@pytest.mark.parametrize("tier,label,cost,upkeep,days", GRADES)
@pytest.mark.parametrize("destination", [1, 2])
def test_starting_grade_is_paid_once_and_survives_activation(tier, label, cost, upkeep, days, destination):
    state = _mission_state()
    command = _create(tier, destination)
    assert cell_blocker(state.tables, command) is None
    result = execute_covert_action(state, command)
    assert result.accepted
    countries = state.tables["sp2_countries"]
    assert countries["available_money"].to_list() == [500e6 - cost, 500e6, 1.0]
    assert countries["budget_expense_security"].to_list() == [10e6 + upkeep, 123.0, 0.0]
    assert iterate_covert_cells(state, days - 0.5) == 0
    cells = state.tables["sp2_covert_cells"]
    record = cells.filter(pl.col("cell_id") == result.cell_id).row(0, named=True)
    assert record["name"] == "Aurora" and record["assigned_country"] == destination
    assert record["training"] == record["target_training"] == record["experience_level"] == tier
    assert record["actual_status"] == CELL_STATE_IN_CREATION
    assert record["creation_days"] == days
    assert record["state_days_remaining"] == 0.5
    home = countries.row(0, named=True)
    assert security_level(home, cells) == 0
    assert iterate_covert_cells(state, 0.5) == 1
    cells = state.tables["sp2_covert_cells"]
    new = cells.filter(pl.col("cell_id") == result.cell_id)
    assert new.select("training", "experience_level", "actual_status").row(0) == (tier, tier, CELL_STATE_ACTIVE)
    assert (security_level(home, cells) > 0) == (destination == 1)
    assert countries["available_money"].equals(state.tables["sp2_countries"]["available_money"])
    train = replace(_order("train_cell"), cell_id=result.cell_id)
    assert execute_covert_action(state, train).accepted == (label != "Elite")


@pytest.mark.parametrize("order", [
    *(_create(value) for value in (False, True, -1, 1, 2, 3, 1001, 9999, 10001, 1000.0, "2500", None)),
    _create(1000, 3), _create(1000, 999),
    replace(_create(1000), cell_id=55),
    replace(_create(1000), additional_cell_ids=(55,)),
    replace(_order("train_cell"), initial_training=2500),
    replace(_order("disband_cell"), initial_training=10000),
])
def test_malformed_grade_or_destination_is_rejected_without_charges(order):
    state = _mission_state()
    before = state.create_checkpoint()
    assert cell_blocker(state.tables, order)
    assert not execute_covert_action(state, order).accepted
    assert state.globals == before.globals
    assert before.table_revisions == state.create_checkpoint().table_revisions
    assert all(frame.equals(state.tables[key]) for key, frame in before.tables.items())


@pytest.mark.parametrize("tier,label,cost,upkeep,days", GRADES)
def test_grade_quote_and_confirm_use_the_same_selection(tier, label, cost, upkeep, days):
    state = _mission_state()
    _, frame, _ = _fixture()
    frame.net_client.player_id = "p"
    frame.ui.input_text.return_value = (True, "Aurora")
    slots = frame.ui.slots.return_value

    def choose(slot, _label, index, values, *args, **kwargs):
        if slot == "frmCell/cboTraining":
            assert tuple(values) == tuple(row[1] for row in GRADES) and kwargs["enabled"]
            return True, values.index(label)
        return False, index

    slots.combo_at.side_effect = choose
    panel = CovertOps(dialog="create_cell", destination=1)
    panel._detail(state, frame, [], 1)
    frame.net_client.send_action.assert_not_called()
    displayed = {call.args[0]: call.args[1] for call in slots.text.call_args_list}
    assert displayed["frmCell/txtCost"] == f"${cost:,}"
    assert displayed["frmCell/txtUpkeep"] == f"${upkeep:,}"
    assert displayed["frmCell/txtTime"] == ("1 month" if days == 30 else f"{days // 30} months")
    time, = [call for call in slots.text.call_args_list if call.args[0] == "frmCell/txtTime"]
    assert time.kwargs["tooltip"] == f"{days} days"
    slots.button.side_effect = lambda path, *a, **kw: path == "btnConfirm" and kw["enabled"]
    panel._detail(state, frame, [], 1)
    frame.net_client.send_action.assert_called_once_with(replace(_create(tier), cell_name="Aurora"))


def test_legacy_and_graded_cells_have_independent_progress_bars():
    state = _mission_state()
    _, frame, _ = _fixture()
    assert execute_covert_action(state, _create(0)).accepted
    state.tables["sp2_covert_cells"] = state.tables["sp2_covert_cells"].drop("creation_days").with_columns(
        pl.when(pl.col("actual_status") == CELL_STATE_IN_CREATION)
        .then(60.0).otherwise(0.0).alias("state_days_remaining")
    )
    assert execute_covert_action(state, _create(2500)).accepted
    assert iterate_covert_cells(state, 30) == 0
    cells = state.tables["sp2_covert_cells"].tail(2).to_dicts()
    slots = frame.ui.slots.return_value
    frame.ui.row_list.side_effect = lambda path, template, keys, draw: [draw(i, slots) for i in range(len(keys))]
    roster(frame, cells, (), {1: "A"}, False)
    assert [call.args[1] for call in slots.meter.call_args_list] == [0.5, 0.25]
    assert iterate_covert_cells(state, 30) == 1
    assert state.tables["sp2_covert_cells"]["actual_status"].tail(2).to_list() == [
        CELL_STATE_ACTIVE, CELL_STATE_IN_CREATION,
    ]
