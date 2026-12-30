"""Original reserve row interactions and selected orders across snapshots."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
from sp2.reserve_rows import DEPLOY_ROW
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military import STATUS_READY, execute_military_action
from test_capital_deployment import reserve_world
from test_sp2_pillars import military_windows, ui_frame


def reserves():
    state = reserve_world()
    del state.tables["sp2_selling_units"]
    units = state.tables["sp2_units"]
    state.tables["sp2_units"] = pl.concat([
        units,
        *(units.head(1).with_columns(
            pl.lit(uid, pl.Int64).alias("unit_id"),
            pl.lit(0, pl.Int64).alias("training"),
        ) for uid in (4, 5)),
    ])
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("unit_count", [3, 1, 1])
    )
    return state, military_windows()["UNIT_RESERVES"]


def choose(state, panel, *ids):
    for i, uid in enumerate(ids):
        frame = replace(ui_frame(unit_click=f"unit_reserves.row.{uid}"), ctrl_down=i > 0)
        assert panel.render(state, frame)
        frame.net_client.send_action.assert_not_called()
        anchor, layout, keys, _ = frame.ui.row_list.call_args.args
        assert layout == DEPLOY_ROW and "Tab4/lstDeploy" in anchor
        assert keys == ("unit_reserves.row.1", "unit_reserves.row.4", "unit_reserves.row.5")


def test_selection_skips_training_and_deploys_eligible_units_to_controlled_capital():
    state, panel = reserves()
    state.tables["sp2_training_queue"] = pl.DataFrame({"unit_id": [4]})
    choose(state, panel, 1, 4, 5)
    issue = ui_frame(click="unit_reserves.deploy_capital")
    issue.net_client.send_action.side_effect = ["one", "five"]
    assert panel.render(state, issue)
    orders = [call.args[0] for call in issue.net_client.send_action.call_args_list]
    assert [order.unit_id for order in orders] == [1, 5]
    for order in orders:
        assert execute_military_action(state, order).accepted
    finish_deployments(state, 1.25, STATUS_READY)
    assert state.tables["sp2_units"].select("unit_id", "group_id").rows() == [
        (1, 2), (2, 2), (3, 3), (4, 1), (5, 2),
    ]
    assert state.tables["sp2_unit_groups"]["unit_count"].to_list() == [1, 3, 1]
    assert state.tables["sp2_training_queue"]["unit_id"].to_list() == [4]


def test_reserve_quote_excludes_existing_course_and_shows_its_progress():
    state, panel = reserves()
    state.time.total_minutes = 15 * 1440
    state.tables["sp2_training_queue"] = pl.DataFrame({
        "unit_id": [4], "start_day": [0.0], "completion_day": [30.0],
    })
    choose(state, panel, 1, 4, 5)
    ask = ui_frame(click="unit_reserves.train")
    assert panel.render(state, ask)
    ask.net_client.send_action.assert_not_called()
    draw = ask.ui.row_list.call_args.args[-1]
    row = Mock()
    row.button_at.return_value = False
    draw(1, row)
    assert row.meter.call_args.args[:2] == ("frmProgress/btnUnfilled", 0.5)
    row.text_at.assert_any_call(
        "frmProgress/lblValue", "15 days", font_size=11, test_id="unit_reserves.row.4.days",
    )
    ok = ui_frame(click="unit_reserves.training.ok")
    assert panel.render(state, ok)
    ok.net_client.send_action.assert_called_once()
    assert ok.net_client.send_action.call_args.args[0].training_units == ((1, 1, 400, 1), (5, 1, 400, 0))


def test_reserve_tab_change_drops_question_and_selection():
    state, panel = reserves()
    choose(state, panel, 1, 4)
    assert panel.render(state, ui_frame(click="unit_reserves.train"))
    assert panel.render(state, ui_frame(click="unit_reserves.category.air"))
    assert panel.render(state, ui_frame(click="unit_reserves.category.ground"))
    for button in ("training.ok", "deploy_capital"):
        reply = ui_frame(click="unit_reserves." + button)
        assert panel.render(state, reply)
        reply.net_client.send_action.assert_not_called()
