"""Drive the public SDK against real SP2 policy and treaty handlers, without graphics."""

from contextlib import nullcontext
from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.domestic import DomesticAction, execute_domestic
from sp2.politics_panels import panels
from sp2.systems.sp2_diplomacy import execute_diplomatic_action
from src.shared.state import GameState
from src.shared.ui_sdk import Frame


def _state():
    return GameState(
        globals={
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"p": 1, "ai": 2},
        },
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "leader_party_id": [1, 2],
                    "gvt_type": [9, 9],
                    "martial_law": [False, False],
                    "gvt_stability": [0.8, 0.6],
                    "freedom_of_speech": [True, False],
                    "immigration_closed": [True, False],
                    "gvt_approval": [0.5, 0.75],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [-65.5]}
            ),
            "sp2_parties": pl.DataFrame(
                {
                    "country_id": [1, 1, 1],
                    "party_id": [14, 1, 15],
                    "gvt_type": [9, 9, 9],
                    "status": [1, 1, 1],
                    "in_power": [False, True, False],
                    "percentage": [0.25, 0.6, 0.15],
                }
            ),
        },
    )


def _panel(name):
    return next(panel for panel in panels() if panel.id == name).factory()


def _frame(*clicks):
    ui = Mock()
    ui.window.side_effect = lambda *a, **kw: nullcontext(True)
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    def combo(slot, label, i, items, test_id, **kw):
        if test_id.startswith("identity.") and kw.get("enabled", True):
            for index, item in enumerate(items):
                if test_id + "." + item.lower() in clicks:
                    return True, index
        if test_id.startswith(("migration.", "laws.")) and test_id in clicks and kw.get("enabled", True):
            return True, 1 - i
        return False, i
    ui.slots.return_value.combo_at.side_effect = combo

    def rows(anchor, template, identities, draw):
        # Treaty tests drive their own visible rows through the captured callback.
        if anchor.startswith("Internal_Laws/"):
            for index in range(len(identities)):
                draw(index, ui.slots.return_value)

    ui.row_list.side_effect = rows
    ui.slots.return_value.button.side_effect = lambda slot, label, key, **kw: (
        kw.get("enabled", True) and key in clicks
    )
    ui.slots.return_value.button_at.return_value = False
    ui.slots.return_value.toggle.side_effect = lambda slot, value, *a, **kw: (False, value)
    ui.button.side_effect = lambda label, *, test_id, enabled=True: (
        enabled and test_id in clicks
    )
    ui.table.side_effect = lambda *a, row_ids=(), **kw: next(
        (i for i, key in enumerate(row_ids) if key in clicks), None
    )
    ui.input_text.return_value = (True, "Research pact")
    ui.combo.side_effect = lambda label, i, *a, **kw: (False, i)
    return Frame(ui, Mock(player_id="p"), Mock(), "1", True)


def _edit_proposal(state, pane, kind="Economic aid"):
    frame = _frame("treaty.proposal.edit_participants")
    frame.ui.slots.return_value.combo_at.side_effect = (
        lambda slot, label, i, choices, *a, **kw:
        (True, choices.index(kind)) if slot == "frmMain/cboType" else (False, i)
    )
    pane.render(state, frame)
    assert frame.ui.window.call_args.kwargs["layout_template"] == "Treaty_Details_Window"
    assert pane.editor is not None
    frame.net_client.send_action.assert_not_called()


def _proposal(state):
    pane = _panel("NEW_TREATY")
    _edit_proposal(state, pane)
    pane.render(state, _frame("treaty.participants.available.2", "treaty.participants.add_b"))
    pane.render(state, _frame("treaty.participants.apply"))
    return pane


def test_existing_panels_render_snapshot_and_read_only_foreign_country():
    state = _state()
    context = replace(
        _frame(
            "treaty.proposal.submit",
            "migration.immigration",
            "laws.apply",
            "laws.value.freedom_of_speech",
            "constitutional_form.martial_law",
            "constitutional_form.apply",
        ),
        target_tag="2",
        is_own_country=False,
    )
    for panel in panels():
        assert panel.factory().render(state, context)
    context.net_client.send_action.assert_not_called()
    context.ui.slots.return_value.text.assert_any_call(
        "lblTitle", "RELATIONS  -65.5", test_id="relations.summary"
    )
    assert [call.args[:2] for call in context.ui.meter.call_args_list] == [
        ("Approval: 75.0%", 75), ("Stability: 60.0%", 60)
    ]


@pytest.mark.parametrize(
    ("panel", "clicks", "expected"),
    [
        (
            "CONSTITUTIONAL_FORM",
            ("constitutional_form.martial_law", "constitutional_form.apply"),
            DomesticAction("p", 1, "martial_law", True),
        ),
        (
            "INTERNAL_LAWS",
            ("laws.value.freedom_of_speech", "laws.apply"),
            DomesticAction("p", 1, "freedom_of_speech", False),
        ),
        (
            "INTERNAL_LAWS",
            ("laws.party.14.status", "laws.apply"),
            DomesticAction("p", 1, "party_banned", True, 14),
        ),
        (
            "MIGRATION",
            ("migration.immigration", "laws.apply"),
            DomesticAction("p", 1, "immigration_closed", False),
        ),
    ],
)
def test_policy_command_uses_session_principal(panel, clicks, expected):
    state = _state()
    frame = _frame(*clicks)
    assert _panel(panel).render(state, frame)
    frame.net_client.send_action.assert_called_once_with(expected)
    assert execute_domestic(state, expected).accepted


@pytest.mark.parametrize("missing", ["martial_law", "gvt_stability"])
def test_constitution_requires_both_transition_inputs(missing):
    state = _state()
    panel = _panel("CONSTITUTIONAL_FORM")
    panel.render(state, _frame("constitutional_form.martial_law"))
    state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(missing)
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    frame = _frame("constitutional_form.apply")
    assert panel.render(state, frame)
    assert panel.draft is None
    frame.net_client.send_action.assert_not_called()
    for principal in ("p", "ai", "unknown"):
        action = DomesticAction(principal, 1, "martial_law", True)
        assert not execute_domestic(state, action).accepted
    assert state._table_revisions == revisions
    assert all(table.equals(state.tables[key]) for key, table in before.items())


def test_foreign_selection_discards_drafts():
    pane = _panel("INTERNAL_LAWS")
    frame = _frame("laws.value.freedom_of_speech")
    state = _state()
    pane.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    pane.render(state, replace(frame, target_tag="2"))
    apply = _frame("laws.apply")
    pane.render(state, apply)
    apply.net_client.send_action.assert_not_called()


def test_treaty_zero_invitation_does_not_enroll_other_country_without_consent():
    state = _state()
    proposal = _frame("treaty.proposal.submit")
    assert _proposal(state).render(state, proposal)
    action = proposal.net_client.send_action.call_args.args[0]
    assert (action.player_id, action.actor_country_id, action.target_country_id) == (
        "p",
        1,
        2,
    )
    assert not execute_diplomatic_action(
        state, replace(action, player_id="ai")
    ).accepted
    assert execute_diplomatic_action(state, action).accepted
    record = state.tables["sp2_treaties"].row(0, named=True)
    assert record["treaty_id"] == 0 and record["side_b_pending"] == [2]
    assert not record["is_active"]
    clicks = ("treaties.pending.0", "treaties.view_selected", "treaties.details.accept")
    spoof = replace(_frame(*clicks), target_tag="2", is_own_country=True)
    _panel("TREATIES").render(state, spoof)
    spoof.net_client.send_action.assert_not_called()
    state.globals["sp2_player_country_id"] = 2
    recipient = replace(
        _frame(*clicks), target_tag="2", net_client=Mock(player_id="ai")
    )
    _panel("TREATIES").render(state, recipient)
    consent = recipient.net_client.send_action.call_args.args[0]
    assert (consent.player_id, consent.actor_country_id, consent.treaty_id) == (
        "ai",
        2,
        0,
    )
    assert execute_diplomatic_action(state, consent).accepted
    assert state.tables["sp2_treaties"].row(0, named=True)["side_b_active"] == [2]


def test_filters_keep_zero_id_and_refresh_when_authoritative_treaty_table_changes():
    state = _state()
    frame = _frame("treaties.pending.0", "treaties.view_selected")
    pane = _panel("TREATIES")
    pane.render(state, frame)
    assert frame.ui.window.call_count == 1
    proposal = _frame("treaty.proposal.submit")
    _proposal(state).render(state, proposal)
    assert execute_diplomatic_action(
        state, proposal.net_client.send_action.call_args.args[0]
    ).accepted
    pane.render(state, frame)
    assert frame.ui.window.call_args.kwargs["test_id"] == "treaties.details.dialog"
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    pane.render(state, frame)
    assert frame.ui.window.call_args.kwargs["test_id"] == "treaties.panel"


def test_treaty_acknowledgement_remains_visible_after_authoritative_result():
    state = _state()
    pane = _proposal(state)
    frame = _frame("treaty.proposal.submit")
    frame.net_client.send_action.return_value = "submitted"
    pane.render(state, frame)
    pane.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append(
        {
            "command_id": "submitted",
            "message": "Duplicate treaty command",
            "status": "rejected",
        }
    )
    display = _frame()
    pane.render(state, display)
    pane.render(state, display)
    results = [c.args[1] for c in display.ui.slots.return_value.text.call_args_list
               if c.kwargs.get("test_id") == "treaty.proposal.result"]
    assert results == ["Duplicate treaty command"] * 2
