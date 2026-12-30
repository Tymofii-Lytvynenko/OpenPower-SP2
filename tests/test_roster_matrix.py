"""Cross all two-record selections, including both click orders and mixed eligibility."""

from dataclasses import replace
from itertools import product

import polars as pl
import pytest
from sp2.systems.sp2_military import execute_military_action
from test_capital_deployment import reserve_world
from test_sp2_pillars import military_windows, ui_frame

LEVEL = {"recruit": 0, "regular": 1, "veteran": 2, "elite": 3}
RESERVE = (*LEVEL, "listed", "training")
FIELD = (*RESERVE, "deploying", "attacking")
CASES = [
    (panel, first, second)
    for panel, statuses in (("UNIT_LIST", FIELD), ("UNIT_RESERVES", RESERVE))
    for first, second in product(statuses, repeat=2)
]


def _world(panel, pair):
    state = reserve_world()
    t = state.tables
    is_list = panel == "UNIT_LIST"
    groups = t["sp2_unit_groups"]
    if is_list:
        groups = groups.vstack(groups.filter(pl.col("group_id") == 2).with_columns(
            pl.lit(4, pl.Int64).alias("group_id")
        ))
        statuses = [{"deploying": 4, "attacking": 5}.get(s, 1) for s in pair]
        groups = groups.with_columns(
            pl.Series("unit_count", [0, 1, 1, 1]), pl.Series("status", [10, statuses[0], 0, statuses[1]]),
        )
    else:
        groups = groups.with_columns(pl.Series("unit_count", [2, 0, 1]))
    t["sp2_unit_groups"] = groups
    t["sp2_units"] = t["sp2_units"].with_columns(
        pl.Series("group_id", [2, 4, 3] if is_list else [1, 1, 3]),
        pl.Series("training", [*(LEVEL.get(s, 0) for s in pair), 0]),
        pl.Series("design_id", [2, 2, 1]),
    )
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.Series("unit_type_id", [1, 5]))
    t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].with_columns(
        pl.Series("id", [1, 5]), pl.Series("category", [0, 1]),
    )
    t["sp2_selling_units"] = pl.DataFrame({"unit_id": [i for i, s in enumerate(pair, 1) if s == "listed"]},
                                          schema={"unit_id": pl.Int64})
    if "training" in pair:
        t["sp2_training_queue"] = pl.DataFrame(
            [(i, 1, 0, 1, 0.0, 30.0) for i, s in enumerate(pair, 1) if s == "training"],
            schema=["unit_id", "owner_id", "previous_training", "target_training", "start_day", "completion_day"],
            orient="row",
        )
    return state


@pytest.mark.parametrize("panel,first,second", CASES)
def test_two_record_training_and_capital_deployment(panel, first, second):
    pair = (first, second)
    state = _world(panel, pair)
    prefix = panel.lower()
    roster = military_windows()[panel]
    row = "unit_list.view_design." if panel == "UNIT_LIST" else "unit_reserves.row."
    for uid in (1, 2):
        pick = replace(ui_frame(unit_click=row + str(uid)), ctrl_down=uid == 2)
        assert roster.render(state, pick)
        pick.net_client.send_action.assert_not_called()
    ask = ui_frame(click=prefix + ".train")
    assert roster.render(state, ask)
    ask.net_client.send_action.assert_not_called()
    eligible = [i for i, s in enumerate(pair, 1) if s in ("recruit", "regular", "veteran")]
    if "listed" in pair or (panel == "UNIT_LIST" and len(eligible) != 2):
        eligible = []
    assert (ask.ui.window.call_count == 2) == bool(eligible)
    decision = ui_frame(click=prefix + ".training.ok")
    assert roster.render(state, decision)
    if eligible:
        decision.net_client.send_action.assert_called_once()
        order = decision.net_client.send_action.call_args.args[0]
        assert [item[0] for item in order.training_units] == eligible
        # Execute on a separate copy so deployment below sees the same selection.
        trial = _world(panel, pair)
        assert execute_military_action(trial, order).accepted
        queue = trial.tables["sp2_training_queue"]
        assert sorted(queue["unit_id"]) == sorted(eligible + [i for i, s in enumerate(pair, 1) if s == "training"])
    else:
        decision.net_client.send_action.assert_not_called()
    if panel == "UNIT_RESERVES":
        if eligible:
            state.journal.command_results.append({"command_id": "ticket", "status": "rejected"})
        deploy = ui_frame(click="unit_reserves.deploy_capital")
        deploy.net_client.send_action.side_effect = ["first", "second"]
        assert roster.render(state, deploy)
        orders = [call.args[0] for call in deploy.net_client.send_action.call_args_list]
        assert [order.unit_id for order in orders] == [i for i, s in enumerate(pair, 1) if s != "training"]
        for order in orders:
            assert execute_military_action(state, order).accepted
