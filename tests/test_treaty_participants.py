"""Exercise the two-list editor and the same server commands used by the native session."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Treaties
from sp2.service_records import MailPanel
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    execute_diplomatic_action,
    pending_treaty_invitations,
)
from sp2.treaty_rows import member_rows
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from test_politics_panels import _edit_proposal, _frame, _panel, _state


def _world():
    state = _state()
    state.tables["sp2_countries"] = pl.DataFrame(
        {"id": [1, 2, 3, 4, 5, 6], "activated": [True] * 5 + [False]}
    )
    state.globals["sp2_controller_countries"].update({"b": 3, "c": 4, "d": 5})
    return state


def _apply(state, player, operation, actor, **kwargs):
    return execute_diplomatic_action(
        state, SP2DiplomaticAction(player, operation, actor, **kwargs)
    )


@pytest.mark.parametrize("height", [720, 576, 547, 480, 479, 360])
def test_list_shrinks_only_scrollable_content_before_moving_footer(height):
    frame = _frame()
    frame.ui.viewport_height.return_value = height
    Treaties().render(_world(), frame)
    options = frame.ui.window.call_args.kwargs
    adjustments = {
        c.args[0].split("frmInner/")[-1]: c.kwargs for c in frame.ui.adjust_layout.call_args_list
    }
    if height >= 547:
        assert options["size_override"] is None and not adjustments
        assert options["y"] + 547 <= height
        return
    assert options["size_override"] == (422, height)
    assert options["y"] == 0
    shift = 547 - height
    for key in ("btnView", "btnNew", "frmFilters"):
        assert adjustments[key]["y"] == -shift
    active = adjustments["frmActiveTreaties/lstTreaties"]["height"]
    pending = adjustments["frmPendingTreaties/lstTreaties"]["height"]
    assert active + pending == 342 - shift
    assert abs(active - pending) <= 1
    assert adjustments["frmPendingTreaties"]["y"] == active - 171


def test_paired_rows_do_not_repeat_the_previous_flag_at_the_end():
    state = _world()
    state.globals["sp2_country_labels"] = {"1": "A (AAA)", "2": "B (BBB)", "3": "C (CCC)"}
    ui = Mock()
    member_rows(
        state, ui, "frmMain/lstCountriesA", "members", {3: "suspended", 1: "active", 2: "refused"},
        paired=True, invalid={2},
    )
    _, _, identities, draw = ui.row_list.call_args.args
    assert identities == ("members.1", "members.3")
    row = Mock()
    draw(0, row)
    assert row.text_at.call_args_list[0].kwargs["color"] is None
    assert row.text_at.call_args_list[2].kwargs["color"] is not None
    assert row.text_at.call_args_list[3].args == ("txtStatus1", "refused")
    row.reset_mock()
    draw(1, row)
    assert [c.args for c in row.text_at.call_args_list] == [("txtCode", "CCC"), ("txtStatus", "suspended")]
    assert [c.args[1] for c in ui.image_at.call_args_list] == ["1", "2", "3"]


def test_both_sides_require_individual_consent_after_checkpoint(tmp_path):
    state = _world()
    panel = _panel("NEW_TREATY")
    _edit_proposal(state, panel)
    for source, cid, action in [
        ("available", 2, "add_b"),
        ("available", 3, "add_a"),
        ("available", 4, "add_b"),
        ("side_b", 2, "move_b_to_a"),
        ("side_a", 3, "move_a_to_b"),
    ]:
        frame = _frame(
            f"treaty.participants.{source}.{cid}", f"treaty.participants.{action}"
        )
        panel.render(state, frame)
        frame.net_client.send_action.assert_not_called()
    panel.render(state, _frame("treaty.participants.apply"))
    submit = _frame("treaty.proposal.submit")
    panel.render(state, submit)
    command = submit.net_client.send_action.call_args.args[0]
    assert execute_diplomatic_action(state, command).accepted
    assert _apply(state, "d", "sponsor_treaty", 5).accepted
    assert not _apply(state, "d", "sponsor_treaty", 5).accepted
    assert not _apply(state, "ai", "sponsor_treaty", 2).accepted
    assert not _apply(state, "d", "join_treaty", 5).accepted
    config = GameConfig(
        tmp_path,
        module_dirs=[Path(__file__).resolve().parents[1] / "modules"],
        requested_mods=["sp2"],
        profile="multi",
        user_data_dir=tmp_path / "user",
        cache_dir=tmp_path / "cache",
    )
    assert SaveWriter(config).save_game(state, "proposal")
    saved = DataLoader(config).load_save("proposal")
    row = saved.tables["sp2_treaties"].row(0, named=True)
    assert row["pressure_members"] == [5]
    assert row["side_a_active"] == [1] and row["side_b_active"] == []
    assert row["side_a_originals"] == [1, 2] and row["side_b_originals"] == [3, 4]
    assert pending_treaty_invitations(row) == [2, 3, 4]
    assert not _apply(saved, "b", "join_treaty", 2).accepted
    assert _apply(saved, "ai", "join_treaty", 2, side="B").accepted
    assert _apply(saved, "b", "leave_treaty", 3).accepted
    assert _apply(saved, "c", "join_treaty", 4, side="A").accepted
    row = saved.tables["sp2_treaties"].row(0, named=True)
    assert row["pressure_members"] == []
    assert pending_treaty_invitations(row) == []
    assert row["side_a_active"] == [1, 2] and row["side_b_active"] == [4]
    assert row["is_active"]


@pytest.mark.parametrize(
    "extra", [(1,), (2,), (True,), ("3",), (3, 3), (6,), (99,), 4, None]
)
def test_invalid_invitation_rejects_entire_proposal(extra):
    state = _world()
    command = SP2DiplomaticAction("p", "create_treaty", 1, target_country_id=2)
    assert not execute_diplomatic_action(
        state, replace(command, side_a_invitees=extra)
    ).accepted
    assert "sp2_treaties" not in state.tables


@pytest.mark.parametrize("reply", ["accept", "reject"])
def test_mail_invitation_opens_original_details_before_player_response(reply):
    state = _world()
    assert _apply(
        state, "p", "create_treaty", 1, side_a_invitees=[3], is_private=True
    ).accepted
    state.globals.update(
        sp2_player_country_id=3, sp2_player_id="b",
        sp2_country_labels={"1": "Philippines (PHL)", "3": "United States (USA)"},
    )
    before = state.tables["sp2_treaties"].clone()
    view = replace(
        _frame("mail.treaty.0.view"), target_tag="2", is_own_country=False,
        select_target=Mock(),
    )
    view.net_client.player_id = "b"
    view.ui.viewport_height.return_value = 720
    view.ui.row_list.side_effect = lambda anchor, name, keys, draw: draw(
        keys.index("treaty.0"), view.ui.slots.return_value
    )
    details = Treaties()
    mail = MailPanel(details.inspect_invitation)
    mail.render(state, view)
    view.select_target.assert_called_once_with("3", True)
    view.open_panel.assert_called_once_with("TREATIES")
    view.net_client.send_action.assert_not_called()
    assert state.tables["sp2_treaties"].equals(before)
    answer = replace(_frame("treaties.details." + reply), target_tag="3")
    answer.net_client.player_id = "b"
    details.render(state, answer)
    (anchor, layout, keys, draw), = (
        c.args for c in answer.ui.row_list.call_args_list if c.args[0].endswith("/lstCountriesA")
    )
    assert anchor.endswith("/lstCountriesA")
    assert layout.name == "lstCountryFlagCodeStatusDoubleItem"
    assert keys == ("treaties.details.side_a.1",)
    answer.ui.adjust_layout.assert_called_once_with(anchor, width=283)
    cells = Mock()
    draw(0, cells)
    assert [c.args for c in cells.text_at.call_args_list] == [
        ("txtCode", "PHL"), ("txtStatus", "active"),
        ("txtCode1", "USA"), ("txtStatus1", "pending"),
    ]
    assert [c.args[1] for c in answer.ui.image_at.call_args_list] == ["1", "3"]
    assert answer.ui.window.call_args.kwargs["layout_template"] == "Treaty_Details_Window"
    answer.net_client.send_action.assert_called_once()
    command = answer.net_client.send_action.call_args.args[0]
    assert (command.actor_country_id, command.treaty_id, command.side) == (3, 0, "A")
    assert command.action_type == ("join_treaty" if reply == "accept" else "leave_treaty")
    assert execute_diplomatic_action(state, command).accepted
    record = state.tables["sp2_treaties"].row(0, named=True)
    assert 3 not in pending_treaty_invitations(record)
    assert (3 in record["side_a_active"]) == (reply == "accept")


def test_private_proposal_acceptance_and_sponsor_withdrawal():
    state = _world()
    assert _apply(
        state, "p", "create_treaty", 1, side_a_invitees=[3], is_private=True
    ).accepted
    assert _apply(state, "d", "sponsor_treaty", 5).accepted
    assert not _apply(state, "ai", "withdraw_sponsorship", 2).accepted
    assert _apply(state, "d", "withdraw_sponsorship", 5).accepted
    state.globals["sp2_player_country_id"] = 3
    frame = replace(
        _frame(
            "treaties.pending.0", "treaties.view_selected", "treaties.details.accept"
        ),
        target_tag="3",
    )
    frame.net_client.player_id = "b"
    _panel("TREATIES").render(state, frame)
    consent = frame.net_client.send_action.call_args.args[0]
    assert consent.side == "A"
    assert execute_diplomatic_action(state, consent).accepted
    assert state.tables["sp2_treaties"].row(0, named=True)["side_a_active"] == [1, 3]


def test_pressure_display_uses_world_unit_value_and_declined_originals_cannot_sponsor():
    from sp2.politics_ui_diplomacy import _unit_shares

    state = _world()
    assert _apply(
        state, "p", "create_treaty", 1, target_country_id=2, side_b_invitees=(3,)
    ).accepted
    assert _apply(state, "ai", "leave_treaty", 2).accepted
    assert not _apply(state, "ai", "sponsor_treaty", 2).accepted
    assert _apply(state, "d", "sponsor_treaty", 5).accepted
    units = pl.DataFrame({"owner_id": [1, 5], "design_id": [44, 45], "qty": [3, 1]})
    designs = pl.DataFrame({"design_id": [44, 45], "cost": [100.0, 200.0]})
    assert _unit_shares(units, designs.head(1)) is None
    assert _unit_shares(units, designs) == {1: 0.6, 5: 0.4}
    state.tables.update(sp2_units=units, sp2_unit_designs=designs)
    frame = _frame("treaties.pending.0", "treaties.view_selected")
    _panel("TREATIES").render(state, frame)
    frame.ui.slots.return_value.text.assert_any_call(
        "frmPressure/txtValue", "40.0%", test_id="treaties.details.pressure.value"
    )
