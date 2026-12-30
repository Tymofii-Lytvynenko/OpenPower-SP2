"""Nested windows use the same snapshot, target and command principal as their owner."""

from dataclasses import replace

import polars as pl
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from test_politics_panels import _edit_proposal, _frame, _panel, _proposal, _state


def test_new_uses_empty_details_and_no_implicit_invitee():
    panel = _panel("NEW_TREATY")
    frame = _frame("treaty.proposal.edit_participants", "treaty.proposal.submit")
    frame.ui.input_text.return_value = (False, "")
    assert panel.render(_state(), frame)
    assert panel.kind == -1 and panel.name == "" and not panel.open_membership
    assert not panel.side_a and not panel.side_b and panel.editor is None
    assert frame.ui.window.call_args.kwargs["layout_template"] == "Treaty_Details_Window"
    assert frame.ui.input_text.call_args.kwargs["anchor"].endswith("frmMain/edtName")
    frame.ui.combo.assert_not_called()
    frame.ui.button.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_one_sided_alliance_requires_explicit_members_and_not_at_war():
    panel = _panel("NEW_TREATY")
    state = _state()
    _edit_proposal(state, panel, "Alliance")
    frame = _frame("treaty.participants.available.2", "treaty.participants.add_b")
    panel.render(state, frame)
    assert not panel.editor.side_b
    assert all("side_b" not in call.args[0] for call in frame.ui.table.call_args_list)
    panel.render(state, _frame("treaty.participants.add_a"))
    panel.render(state, _frame("treaty.participants.apply"))
    send = _frame("treaty.proposal.submit")
    send.ui.slots.return_value.toggle.return_value = (True, True)
    send.ui.slots.return_value.toggle.side_effect = None
    panel.render(state, send)
    action = send.net_client.send_action.call_args.args[0]
    assert not action.is_private and action.conditions[-1] == 1
    assert action.side_a_invitees == (2,) and action.target_country_id == 0
    assert execute_diplomatic_action(state, action).accepted
    assert state.tables["sp2_treaties"]["side_a_pending"].item().to_list() == [2]


def test_anarchy_prevents_proposals_on_both_sides_of_dispatch():
    state = _state()
    panel = _proposal(state)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1).alias("gvt_type")
    )
    frame = _frame("treaty.proposal.submit")
    panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    result = execute_diplomatic_action(
        state, SP2DiplomaticAction("p", "create_treaty", 1, target_country_id=2)
    )
    assert not result.accepted and "anarchy" in result.reason
    assert "sp2_treaties" not in state.tables


def test_sponsor_and_participant_draft_are_isolated_until_commit():
    state = _state()
    table = state.tables["sp2_countries"]
    state.tables["sp2_countries"] = pl.concat(
        [table, table.head(1).with_columns(pl.lit(3, dtype=pl.Int64).alias("id"))]
    )
    panel = _panel("NEW_TREATY")
    _edit_proposal(state, panel)
    editor = _frame("treaty.participants.available.3", "treaty.participants.add_b")
    panel.render(state, editor)
    assert editor.ui.window.call_args.kwargs["layout_template"] == "Add_Remove_Window"
    assert not panel.side_b
    assert panel.editor.side_b == [3]
    panel.render(state, _frame("treaty.participants.apply"))
    assert panel.editor is None and panel.side_b == (3,)
    editor.net_client.send_action.assert_not_called()
    send = _frame("treaty.proposal.submit")
    panel.render(state, send)
    action = send.net_client.send_action.call_args.args[0]
    assert action.actor_country_id == 1 and action.target_country_id == 3
    assert execute_diplomatic_action(state, action).accepted
    assert state.tables["sp2_treaties"]["side_b_pending"][0].to_list() == [3]


def test_proposal_condition_vector_and_private_flag_are_authoritative():
    state = _state()
    panel = _proposal(state)
    frame = _frame("treaty.proposal.submit")
    frame.ui.slots.return_value.combo_at.side_effect = lambda slot, label, i, *a, **kw: (
        slot == "frmConditions/cboRelations",
        1 if slot == "frmConditions/cboRelations" else i,
    )
    panel.render(state, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert action.conditions == (0, 0, 0, 0, 0, 1)
    assert action.is_private
    assert execute_diplomatic_action(state, action).accepted
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["is_private"] and row["conditions"] == list(action.conditions)


def test_foreign_target_cancels_participant_dialog():
    panel = _panel("NEW_TREATY")
    state = _state()
    _edit_proposal(state, panel)
    foreign = replace(
        _frame("treaty.participants.apply", "treaty.proposal.submit"), target_tag="2"
    )
    panel.render(state, foreign)
    assert panel.editor is None
    foreign.net_client.send_action.assert_not_called()


def test_identity_pages_use_live_group_ids_without_an_extra_window():
    state = _state()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("language_ids", [[22], [8]]),
        pl.Series("illegal_language_ids", [[22], []]),
        pl.Series("official_language_ids", [[], []]),
        pl.Series("religion_ids", [[51], [1]]),
    )
    panel = _panel("INTERNAL_LAWS")
    frame = _frame("identity.1.language.22.status.legal")
    panel.render(state, frame)
    assert frame.ui.window.call_count == 1
    identity = frame.ui.row_list.call_args_list[0]
    assert "Tab2/lstGroups" in identity.args[0]
    assert identity.args[1:3] == ("lstInternalLawsGroups", ("identity.1.language.22",))
    combo = frame.ui.slots.return_value.combo_at.call_args_list[0]
    assert combo.args[2:4] == (1, ("Legal", "Illegal", "Official"))
    assert not combo.kwargs["enabled"] and not panel.groups.drafts
    page = _frame()
    page.ui.slots.return_value.button_at.side_effect = (
        lambda slot, title, key, **kwargs: key == "identity.tab.religion"
    )
    panel.render(state, page)
    assert "Tab1/lstGroups" in page.ui.row_list.call_args_list[0].args[0]
    assert page.ui.row_list.call_args_list[0].args[2] == ("identity.1.religion.51",)
    assert page.ui.window.call_count == 1
    page.ui.slots.return_value.text_at.assert_any_call("cboStatus", "Unavailable", offset=(3, 2))
    page.net_client.send_action.assert_not_called()


def test_group_names_status_and_share_from_snapshot():
    state = _state()
    state.globals["sp2_language_labels"] = {"5": "Example"}
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("language_ids", [[5, 7], []]),
        pl.Series("language_populations", [[3, 1], []]),
        pl.Series("official_language_ids", [[5], []]),
        pl.Series("illegal_language_ids", [[7], []]),
    )
    frame = _frame()
    _panel("INTERNAL_LAWS").render(state, frame)
    slots = frame.ui.slots.return_value
    slots.text.assert_any_call("lblName", "Example", tooltip="Example / 3")
    slots.text.assert_any_call("lblName", "#7", tooltip="#7 / 1")
    slots.text.assert_any_call("lblPerc", "75.0%", right=True)
    slots.text.assert_any_call("lblPerc", "25.0%", right=True)
    assert [c.args[2] for c in slots.combo_at.call_args_list[:2]] == [2, 1]


def test_all_saved_laws_are_visible_without_inventing_commands():
    state = _state()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("internal_laws", [[False] * 9, [True] * 9])
    )
    frame = _frame("laws.value.number_of_children", "laws.apply")
    _panel("INTERNAL_LAWS").render(state, frame)
    laws = frame.ui.row_list.call_args_list[1]
    assert laws.args[1] == "lstInternalLawsLawsItem"
    assert len(laws.args[2]) == 9
    combo = frame.ui.slots.return_value.combo_at.call_args_list[3]
    assert combo.args[2:] == (1, ("Unlimited", "Limited"), "laws.value.number_of_children")
    assert not combo.kwargs["enabled"]
    frame.net_client.send_action.assert_not_called()
