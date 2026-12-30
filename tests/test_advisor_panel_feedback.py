from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

from sp2.advisors import PLANS_KEY, SETTINGS_KEY
from sp2.service_panels import AdvisorSettingsPanel
from src.shared.ui_sdk import Commands, Frame, LayoutSlots, Widgets


def test_receipts_retry_and_pagination():
    ui = Mock(spec=Widgets)
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    ui.window.return_value = nullcontext(True)
    slots = Mock(spec=LayoutSlots)
    ui.slots.return_value = slots
    clicked = {"advisor.settings.apply", "advisor.plan.1.accept"}
    slots.toggle.side_effect = lambda slot, value, test_id, **kw: (
        (True, True) if test_id == "advisor.settings.economy.automatic" else (False, value)
    )
    slots.button.side_effect = lambda slot, label, test_id, **kw: test_id in clicked
    ui.button.side_effect = lambda label, **kw: kw["test_id"] in clicked
    commands = Mock(spec=Commands)
    commands.player_id = "p"
    commands.send_action.side_effect = ["settings", "plan", "retry"]
    frame = Frame(ui, commands, Mock(), "1", True)
    state = SimpleNamespace(globals={
        "sp2_player_country_id": 1,
        SETTINGS_KEY: dict.fromkeys(("politics", "military", "economy"), "manual"),
        PLANS_KEY: [{"plan_id": i, "country_id": 1, "domain": "economy", "summary": str(i)} for i in range(1, 5)],
    }, journal=SimpleNamespace(command_results=[]))
    panel = AdvisorSettingsPanel()
    panel.render(state, frame)
    panel.render(state, frame)
    assert commands.send_action.call_count == 2
    state.journal.command_results = [{"command_id": "other", "status": "executed"}]
    panel.render(state, frame)
    assert commands.send_action.call_count == 2
    clicked.clear()
    state.journal.command_results = [
        {"command_id": "settings", "status": "rejected", "message": "Denied"},
        {"command_id": "plan", "status": "executed"},
    ]
    panel.render(state, frame)
    ui.text_wrapped.assert_any_call("Denied")
    ui.text_wrapped.assert_any_call("Decision recorded for recommendation #1.")
    clicked.add("advisor.settings.apply")
    panel.render(state, frame)
    assert commands.send_action.call_args.args[0].economy == "automatic"
    clicked.clear()
    clicked.add("advisor.plans.next")
    panel.render(state, frame)
    clicked.clear()
    panel.render(state, frame)
    assert any(call.kwargs.get("test_id") == "advisor.plan.4.accept" for call in ui.button.call_args_list)
    ui.button.reset_mock()
    commands.send_action.reset_mock()
    clicked.update({"advisor.settings.apply", "advisor.plan.4.accept"})
    state.globals["sp2_player_id"] = "other"
    panel.render(state, frame)
    ui.button.assert_not_called()
    commands.send_action.assert_not_called()
