"""Exercise authored service bindings against the public SDK without a native window."""

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
from sp2.service_panels import panels
from src.shared.ui_sdk import Commands, Frame, LayoutSlots, Widgets


def _fixture():
    ui = Mock(spec=Widgets)
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    ui.window.side_effect = lambda *args, **kwargs: nullcontext(True)
    ui.table.return_value = None
    ui.popup.side_effect = lambda key, opened: nullcontext(opened)
    ui.combo.side_effect = lambda label, index, *args, **kwargs: (False, index)
    ui.button.return_value = False
    slots = Mock(spec=LayoutSlots)
    slots.toggle.side_effect = lambda slot, value, *args, **kwargs: (False, value)
    slots.combo_at.return_value = (False, 0)
    slots.button.return_value = slots.button_at.return_value = False
    slots.hitbox.return_value = False
    ui.slots.return_value = slots

    def draw_rows(anchor, template, keys, draw):
        if anchor == "Event_Log/frmInner/lstEvents":
            assert template.name == "lstEventLogItem"
            assert (template.width, template.height) == (432, 16)
        else:
            assert (anchor, template) == ("Mail_Window/frmInner/lstMail", "lstMailItem")
        for index in range(len(keys)):
            draw(index, slots)

    ui.row_list.side_effect = draw_rows
    commands = Mock(spec=Commands)
    commands.player_id = "me"
    context = Frame(
        ui, commands, Mock(), "1", True, select_target=Mock(), show_message=Mock()
    )
    state = SimpleNamespace(
        time=SimpleNamespace(total_minutes=0),
        globals={
            "sp2_player_country_id": 1,
            "sp2_country_labels": {"1": "Republic", "2": "Kingdom"},
        },
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "available_money": [100, 500],
                    "personal_income_tax": [0.25, 0.4],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [34, 35],
                    "side_b_pending": [[1], [2]],
                    "name": ["Peace", "Private"],
                }
            ),
        },
        journal=SimpleNamespace(
            command_results=(
                {
                    "command_id": "1",
                    "actor_id": "me",
                    "action_type": "BudgetAction",
                    "status": "executed",
                    "sequence": 4,
                },
                {
                    "command_id": "2",
                    "actor_id": "ai",
                    "action_type": "SP2MilitaryAction",
                    "status": "rejected",
                    "sequence": 99,
                },
            )
        ),
    )
    return state, context, {panel.id: panel.factory() for panel in panels()}


def test_progress_uses_player_observations_only_and_respects_time_window():
    state, frame, windows = _fixture()
    state.time.total_minutes = 45 * 1440
    state.tables["sp2_player_history"] = pl.DataFrame({
        "country_id": [1, 2, 1, 1, 1],
        "day": [45, 45, 15, 14, 46],
        "gvt_approval": [0.52, 0.91, 0.47, 0.11, 0.82],
        "population": [4000, 12, 4100, 7200, 1],
        "budget": [float("nan"), 0.0, None, None, None],
    })
    assert windows["OBJECTIVES"].render(state, frame)
    lines = [
        call.args[1] for call in frame.ui.slots.return_value.text_at.call_args_list
        if call.kwargs.get("test_id", "").startswith("objectives.progress.")
    ]
    assert lines == [
        "Day 45   Change over 30 days", "Population  4,000  (-100)", "Approval  52.0%  (+5.0 pp)",
    ]
    frame.net_client.send_action.assert_not_called()


def test_command_log_filters_local_receipts_and_opens_full_reason():
    state, frame, windows = _fixture()
    state.journal.command_results += ({
        "sequence": 6, "actor_id": "me", "status": "rejected",
        "action_type": "BudgetAction", "message": "Budget exceeds available funds",
    },)
    frame.ui.button.side_effect = lambda label, **kw: kw["test_id"] == "console.rejected"
    frame.ui.table.return_value = 0
    assert windows["CONSOLE"].render(state, frame)
    assert frame.ui.table.call_args.args[2] == (
        ("6", "Budget", "rejected", "Budget exceeds available funds"),
    )
    frame.show_message.assert_called_once_with(
        "Budget #6 (rejected)", "Budget exceeds available funds"
    )
    frame.net_client.send_action.assert_not_called()


def test_all_service_windows_use_the_public_sdk_and_honor_close():
    state, context, windows = _fixture()
    assert list(windows) == [
        "MAIL",
        "NEWS_LOG",
        "HISTORY",
        "OBJECTIVES",
        "ADVISOR_SETTINGS",
        "CONSOLE",
        "TOOLTIP_HELP",
        "SETTINGS",
    ]
    for panel in windows.values():
        assert panel.render(state, context)
    context.ui.settings.assert_called_once()
    context.ui.window.side_effect = lambda *args, **kwargs: nullcontext(False)
    for panel in windows.values():
        assert not panel.render(state, context)
    context.ui.settings.assert_called_once()
    context.net_client.send_action.assert_not_called()


def test_mail_preserves_invited_side_and_labels_policy_receipts():
    state, context, windows = _fixture()
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].rename(
        {"side_b_pending": "side_a_pending"}
    )
    state.journal.command_results[0]["action_type"] = "InternalLawsAction"
    assert windows["MAIL"].render(state, context)
    slots = context.ui.slots.return_value
    assert slots.text.call_args.args[:2] == ("txtMail", "Internal laws #4 — executed")
    context.net_client.send_action.assert_not_called()
    from sp2.politics_ui_diplomacy import _responses

    row = state.tables["sp2_treaties"].row(0, named=True)
    slots.button.side_effect = lambda slot, label, *a, **kw: label == "ACCEPT"
    _responses(state, context, dict(row, treaty_type=0), slots)
    context.net_client.send_action.assert_called_once()
    order = context.net_client.send_action.call_args.args[0]
    assert (order.treaty_id, order.side, order.actor_country_id) == (34, "A", 1)


def test_clock_receipt_uses_player_facing_names():
    state, context, windows = _fixture()
    for action, label in (
        ("ActionSetPaused", "Game clock"),
        ("ActionSetGameSpeed", "Game speed"),
    ):
        state.journal.command_results[0].update(action_type=action, message="Updated")
        assert windows["MAIL"].render(state, context)
        text = context.ui.slots.return_value.text.call_args.args[1]
        assert text == f"{label} #4 — executed / Updated"


def test_mail_is_personal_and_dismissed_only_in_this_panel():
    state, context, windows = _fixture()
    slots = context.ui.slots.return_value
    slots.button.return_value = True
    assert not windows["MAIL"].render(state, context)
    assert context.ui.window.call_args.kwargs["frameless"] is True
    rows = context.ui.row_list.call_args.args[2]
    assert rows == ("treaty.34", "command.1")
    slots.button.return_value = False
    windows["MAIL"].render(state, context)
    assert context.ui.row_list.call_args.args[2] == ()
    panels()[0].factory().render(state, context)
    assert context.ui.row_list.call_args.args[2] == rows
    context.net_client.send_action.assert_not_called()


def test_feed_filters_personal_reports_by_category():
    state, context, windows = _fixture()
    context.ui.slots.return_value.toggle.side_effect = (
        lambda slot, current, *args, **kwargs: (slot == "togFilterEconomic", False)
    )
    windows["NEWS_LOG"].render(state, context)
    assert context.ui.row_list.call_args.args[2] == ("treaty.34",)
    slots = context.ui.slots.return_value
    assert slots.text.call_args.args == ("txtEvent", "Treaty invitation — Peace")
    assert slots.hitbox.call_args.args == ("txtEvent", "news.item.treaty.34")
    assert slots.button.call_args.kwargs["enabled"] is False
    context.net_client.send_action.assert_not_called()


def test_history_tracks_player_without_interpolating_days_or_inventing_controls():
    state, context, windows = _fixture()
    panel = windows["HISTORY"]
    state.time.total_minutes = 1440 * 5
    state.tables["sp2_player_history"] = pl.DataFrame(
        {
            "country_id": [1, 2, 1],
            "day": [0, 1, 5],
            "population": [100.0, 500.0, 110.0],
            "gvt_approval": [0.2, 0.9, 0.3],
        }
    )
    slots = context.ui.slots.return_value
    slots.combo_at.side_effect = lambda slot, label, index, *args: (False, index)
    panel.render(state, context)
    assert slots.combo_at.call_args.args[2:4] == (
        1,
        ("Government Approval", "Population"),
    )
    assert context.ui.trend.call_args.args[1] == ((0, 100.0), (5, 110.0))
    panel.render(state, Frame(context.ui, context.net_client, Mock(), "2", False))
    assert context.ui.trend.call_args.args[1] == ((0, 100.0), (5, 110.0))
    slots.combo_at.side_effect = lambda *args: (True, 0)
    panel.render(state, context)
    assert context.ui.trend.call_args.args[1] == ((0, 0.2), (5, 0.3))
    slots.button.assert_not_called()
    slots.toggle.assert_not_called()
    context.ui.popup.assert_not_called()
    context.net_client.send_action.assert_not_called()


def test_objectives_track_player_and_expose_absent_goals():
    state, context, windows = _fixture()
    slots = context.ui.slots.return_value
    slots.button_at.side_effect = lambda slot, label, key, **kwargs: (
        key == "objectives.tab.goals"
    )
    windows["OBJECTIVES"].render(
        state, Frame(context.ui, context.net_client, Mock(), "2", False)
    )
    labels = {
        call.kwargs.get("test_id"): call.args[1]
        for call in slots.text_at.call_args_list
    }
    assert labels["objectives.header.country"] == "Republic"
    assert labels["objectives.goals.empty"] == "No objectives are configured."
    windows["ADVISOR_SETTINGS"].render(state, context)
    assert len(slots.toggle.call_args_list) == 9
    assert sum(1 for call in slots.toggle.call_args_list if call.kwargs["enabled"]) == 6
    context.net_client.send_action.assert_not_called()


def test_tutorial_buttons_start_session_owned_guides():
    state, frame, windows = _fixture()
    for key in ("interface", "military"):
        frame.ui.button.side_effect = lambda *args, wanted=key, **kw: (
            kw["test_id"] == "help.tutorial." + wanted
        )
        windows["TOOLTIP_HELP"].render(state, frame)
        frame.ui.text.assert_any_call("Right Click / Drag")
        frame.ui.text.assert_any_call("F3 / F4")
        frame.ui.text.assert_any_call("Wheel / Alt + Left Drag")
        guide, _, steps = frame.ui.open_guide.call_args.args
        assert guide == key
        assert any(step.required_panel_states for step in steps)
        assert all(
            step.arrow_target not in ("mini_map.map", "mini_map.zoom") for step in steps
        )


def test_mail_deep_link_clears_previous_filters_and_orders_as_player():
    from sp2.politics_ui_diplomacy import Treaties, _responses
    from sp2.service_records import MailPanel

    state, frame, _ = _fixture()
    treaties = Treaties()
    treaties.country = 2
    treaties.kind = 1
    mail = MailPanel(treaties.inspect_invitation)
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kw: (
        key == "mail.treaty.34.view"
    )
    mail.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    frame.ui.popup.assert_not_called()
    frame.show_message.assert_not_called()
    frame.select_target.assert_called_once_with("1", True)
    mail.render(state, frame)
    assert frame.ui.row_list.call_args.args[2] == ("command.1",)
    assert treaties.selected == 34 and treaties.show
    assert treaties.country is None and treaties.kind is None
    frame.open_panel.assert_called_once_with("TREATIES")
    row = state.tables["sp2_treaties"].row(0, named=True)
    for button in ("ACCEPT", "REJECT"):
        slots.button.side_effect = lambda slot, label, *a, wanted=button, **kw: (
            label == wanted
        )
        _responses(state, frame, dict(row, treaty_type=0), slots)
    actions = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert [
        (a.actor_country_id, a.treaty_id, a.action_type, a.side) for a in actions
    ] == [(1, 34, "join_treaty", "B"), (1, 34, "leave_treaty", "B")]
    assert state.tables["sp2_treaties"]["side_b_pending"].to_list() == [[1], [2]]


def test_mail_delete_cannot_reject_and_view_uses_existing_message_window():
    state, frame, windows = _fixture()
    mail = windows["MAIL"]
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kw: (
        key == "mail.item.treaty.34.delete"
    )
    assert mail.render(state, frame)
    frame.open_panel.assert_not_called()
    frame.show_message.assert_not_called()
    slots.button.side_effect = lambda slot, label, key, **kw: (
        key == "mail.item.command.1.view"
    )
    assert not mail.render(state, frame)
    assert frame.ui.row_list.call_args.args[2] == ("command.1",)
    frame.show_message.assert_called_once_with("Budget #4", "executed")
    frame.net_client.send_action.assert_not_called()
    assert state.tables["sp2_treaties"]["side_b_pending"].to_list() == [[1], [2]]
