"""Correlate the movement list with the local view's own globe orders."""

from dataclasses import replace

import pytest
from sp2.map_groups import AttackConfirmation, move_selected
from src.shared.ui_sdk import UnitDrop
from test_land_attack import border
from test_map_groups import deployed_world
from test_sp2_pillars import ui_frame


def receipt(ticket, **changes):
    return {
        "command_id": ticket, "actor_id": "me", "action_type": "SP2MilitaryAction",
        "status": "rejected", "message": "No route", **changes,
    }


def neutral_order(state):
    view = AttackConfirmation()
    frame = replace(
        ui_frame(click="unit.attack.yes"), selected_unit_id="1",
        selected_unit_ids=frozenset(("1", "2")), unit_drop=UnitDrop(frozenset(("1", "2")), 2),
    )
    frame.net_client.send_action.side_effect = ["one", "two"]
    move_selected(state, frame, confirmation=view)
    assert [order.group_id for order in view.orders] == [1, 2]
    return view, frame


def test_mixed_outcomes_ignore_history_foreign_and_duplicate_receipts():
    state = border()
    results = state.journal.command_results
    results.append(receipt("one"))
    view, frame = neutral_order(state)
    view.render(state, frame)
    assert frame.net_client.send_action.call_count == 2
    frame.ui.reset_mock()
    results.extend([
        receipt("other"), receipt("one", actor_id="someone"),
        receipt("two", action_type="SP2EconomicAction"), receipt("one", status="pending"),
        receipt("one", status="executed"), receipt("one"),
    ])
    view.render(state, frame)
    frame.ui.window.assert_not_called()
    results.extend([receipt("two", message="Group 2 attacking region 2 — blocked"), receipt("two")])
    view.render(state, frame)
    assert frame.ui.window.call_args.kwargs["layout_template"] == "Unit_Movement_Denial"
    frame.ui.scroll_text.assert_called_once_with(
        "Unit_Movement_Denial/lstDenialList", "Group 2 attacking region 2 — blocked",
        test_id="unit.movement.reasons",
    )
    view.render(state, ui_frame(click="unit.movement.close"))
    frame.ui.reset_mock()
    view.render(state, frame)
    AttackConfirmation().render(state, frame)
    frame.ui.window.assert_not_called()


@pytest.mark.parametrize("close_first", [False, True])
def test_late_reply_is_visible_even_after_previous_dismissal(close_first):
    state = border()
    view, frame = neutral_order(state)
    view.render(state, frame)
    state.journal.command_results.append(receipt("two", message="", code="BLOCKED"))
    view.render(state, ui_frame(click="unit.movement.close" if close_first else ""))
    state.journal.command_results.append(receipt("one"))
    view.render(state, frame)
    expected = "Group 1 — No route" + ("" if close_first else "\nGroup 2 — BLOCKED")
    assert frame.ui.scroll_text.call_args.args[1] == expected


@pytest.mark.parametrize("key,value", [("sp2_player_country_id", 2), ("sp2_player_id", "someone")])
def test_authority_change_drops_unsent_and_pending_orders(key, value):
    state = border()
    waiting, frame = neutral_order(state)
    sent, other = neutral_order(state)
    sent.render(state, other)
    previous = state.globals[key]
    state.globals[key] = value
    waiting.render(state, frame)
    sent.render(state, frame)
    state.globals[key] = previous
    state.journal.command_results.append(receipt("one"))
    waiting.render(state, frame)
    sent.render(state, frame)
    frame.ui.window.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_context_order_while_inspecting_another_country():
    state = deployed_world()
    frame = replace(ui_frame(target="2"), selected_unit_id="1", selected_region_id=2)
    frame.ui.menu_item.return_value = True
    frame.net_client.send_action.return_value = "one"
    view = AttackConfirmation()
    move_selected(state, frame, confirmation=view)
    state.journal.command_results.append(receipt("one"))
    view.render(state, frame)
    assert frame.ui.scroll_text.call_args.args[1] == "Group 1 — No route"
