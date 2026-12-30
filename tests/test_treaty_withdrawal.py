"""Voluntary treaty exit and eligibility changes through the existing details window."""

from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Treaties
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_PARTNERSHIP,
    SP2DiplomaticAction,
    execute_diplomatic_action,
    iterate_treaty_suspensions,
)
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from test_politics_panels import _frame
from test_sp2_diplomacy import _condition_world


def _proposal():
    state = _condition_world()
    command = SP2DiplomaticAction(
        "p1", "create_treaty", 1, treaty_type=TREATY_ECONOMIC_PARTNERSHIP,
        target_country_id=2, conditions=(0, 0, 0, 1, 0, 0),
    )
    assert execute_diplomatic_action(state, command).accepted
    return state


def _details(state, actor, click):
    state.globals.update(sp2_player_country_id=actor, sp2_player_id=f"p{actor}")
    frame = replace(_frame("treaties.details." + click), target_tag=str(actor))
    frame.net_client.player_id = f"p{actor}"
    panel = Treaties()
    panel.inspect_invitation(0)
    before = state.tables["sp2_treaties"].clone()
    panel.render(state, frame)
    assert state.tables["sp2_treaties"].equals(before)
    return frame


def _government(state, actor, code):
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == actor).then(code).otherwise(pl.col("gvt_type")).alias("gvt_type")
        ),
    )


@pytest.mark.parametrize(("actor", "side"), [(1, "a"), (2, "b")])
def test_suspended_member_can_withdraw_before_eligibility_returns(tmp_path, actor, side):
    state = _proposal()
    assert execute_diplomatic_action(state, SP2DiplomaticAction("p2", "join_treaty", 2)).accepted
    _government(state, actor, 7)
    assert iterate_treaty_suspensions(state) == 1
    before = state.tables["sp2_treaties"].row(0, named=True)
    assert before[f"side_{side}_suspended"] == [actor]
    frame = _details(state, actor, "leave")
    frame.net_client.send_action.assert_called_once()
    command = frame.net_client.send_action.call_args.args[0]
    assert command.action_type == "leave_treaty"
    assert execute_diplomatic_action(state, command).accepted
    assert not execute_diplomatic_action(state, command).accepted
    config = GameConfig(
        tmp_path, module_dirs=[Path(__file__).resolve().parents[1] / "modules"],
        requested_mods=["sp2"], profile="treaty", user_data_dir=tmp_path / "user",
        cache_dir=tmp_path / "cache",
    )
    assert SaveWriter(config).save_game(state, "withdrawn")
    saved = DataLoader(config).load_save("withdrawn")
    _government(saved, actor, 8)
    assert iterate_treaty_suspensions(saved) == 0
    row = saved.tables["sp2_treaties"].row(0, named=True)
    assert row[f"side_{side}_originals"] == [actor]
    assert not row[f"side_{side}_suspended"] and not row[f"side_{side}_active"]
    assert row["side_b_active" if actor == 1 else "side_a_active"] == [3 - actor]
    assert not row["is_active"]


@pytest.mark.parametrize("war", [True, False])
def test_ineligible_invitee_can_decline_but_cannot_accept(war):
    state = _proposal()
    if war:
        state.update_table("sp2_wars", pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]}))
    else:
        _government(state, 2, 7)
    frame = _details(state, 2, "accept")
    frame.net_client.send_action.assert_not_called()
    result = execute_diplomatic_action(state, SP2DiplomaticAction("p2", "join_treaty", 2))
    assert result.reason == ("At war with member" if war else "Country not eligible")
    decline = _details(state, 2, "reject")
    assert execute_diplomatic_action(state, decline.net_client.send_action.call_args.args[0]).accepted


def test_public_join_rechecks_current_conditions_and_active_leave_uses_modify_slot():
    state = _proposal()
    assert execute_diplomatic_action(state, SP2DiplomaticAction("p2", "join_treaty", 2)).accepted
    _details(state, 3, "join").net_client.send_action.assert_not_called()
    _government(state, 3, 8)
    join = _details(state, 3, "join").net_client.send_action.call_args.args[0]
    assert execute_diplomatic_action(state, join).accepted
    frame = _details(state, 3, "leave")
    assert any(
        call.args[:3] == ("frmMain/frmModify/btnModify", "LEAVE", "treaties.details.leave")
        for call in frame.ui.slots.return_value.button.call_args_list
    )
    assert execute_diplomatic_action(state, frame.net_client.send_action.call_args.args[0]).accepted


def test_details_refresh_eligibility_without_overwriting_stored_restrictions():
    state = _proposal()
    state.globals.update(sp2_player_country_id=2, sp2_player_id="p2")
    panel = Treaties()
    panel.inspect_invitation(0)

    def visible():
        frame = replace(_frame("treaties.details.accept"), target_tag="2")
        frame.net_client.player_id = "p2"
        panel.render(state, frame)
        cells = frame.ui.slots.return_value
        cells.text_at.reset_mock()
        for request in frame.ui.row_list.call_args_list:
            anchor, _, keys, draw = request.args
            if anchor.endswith("/lstEligibleCountries"):
                for i in range(len(keys)):
                    draw(i, cells)
        return tuple(c.kwargs["test_id"] for c in cells.text_at.call_args_list), frame.net_client.send_action.call_count

    before = state.tables["sp2_treaties"].clone()
    assert visible() == (("treaties.eligible.1", "treaties.eligible.2"), 1)
    _government(state, 3, 9)
    assert visible() == (("treaties.eligible.1", "treaties.eligible.2", "treaties.eligible.3"), 1)
    state.update_table("sp2_wars", pl.DataFrame({"attacking_side": [[3]], "defending_side": [[1]]}))
    assert visible() == (("treaties.eligible.1", "treaties.eligible.2"), 1)
    assert state.tables["sp2_treaties"].equals(before)
    state.update_table(
        "sp2_treaties", before.with_columns(pl.lit([], dtype=pl.List(pl.Int64)).alias("eligible_countries"))
    )
    assert visible() == ((), 0)
    blocked = execute_diplomatic_action(state, SP2DiplomaticAction("p2", "join_treaty", 2))
    assert not blocked.accepted and blocked.reason == "Country not eligible"


def test_outstanding_offer_blocks_public_join_from_an_uninvited_country():
    state = _proposal()
    assert execute_diplomatic_action(state, SP2DiplomaticAction("p2", "join_treaty", 2)).accepted
    _government(state, 3, 8)
    state.update_table(
        "sp2_treaties",
        state.tables["sp2_treaties"].with_columns(pl.lit([4], dtype=pl.List(pl.Int64)).alias("side_a_pending")),
    )
    frame = _details(state, 3, "join")
    frame.net_client.send_action.assert_not_called()
    button, = (
        call for call in frame.ui.slots.return_value.button.call_args_list
        if call.args[2] == "treaties.details.join"
    )
    assert not button.kwargs["enabled"] and button.kwargs["tooltip"] == "Consent pending"
    assert execute_diplomatic_action(state, SP2DiplomaticAction("p3", "join_treaty", 3)).reason == "Consent pending"
