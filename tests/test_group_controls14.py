"""Roster group order controls use the authoritative eligibility checks."""

import polars as pl
from sp2.military_ui_units import DesignSelection, Inventory
from test_sp2_pillars import snapshot, ui_frame


def world():
    state = snapshot()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1],
            "owner_id": [1],
            "status": [1],
            "region_id": [1],
            "bombard_region_id": [2],
        }
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame(
        {
            "design_id": [1],
            "unit_type_id": [18],
            "name": ["SSBN"],
        }
    )
    state.tables["sp2_missiles"] = pl.DataFrame(
        {
            "missile_id": [10, 11],
            "country_id": [1, 2],
            "quantity": [1, 1],
            "from_sub": [False, False],
            "sub_id": [0, 0],
        }
    )
    return state


def draw(state, click, rows=({"group_id": 1, "unit_id": 1},), inventory=None):
    frame = ui_frame(click=click)
    frame.ui.combo.return_value = (False, 0)
    inventory = inventory or Inventory(DesignSelection())
    inventory.group_controls.opened = True
    inventory.group_controls.render(state, frame, inventory, rows)
    return frame, inventory


def test_move_cancel_sends_group_order_and_reports_receipt():
    state = world()
    frame, inventory = draw(state, "unit_list.orders.cancel_move")
    action = frame.net_client.send_action.call_args.args[0]
    assert (action.action_type, action.group_id, action.actor_country_id) == (
        "cancel_move",
        1,
        1,
    )
    state.journal.command_results.append(
        {"command_id": "ticket", "status": "rejected", "message": "Route changed"}
    )
    inventory.receive(state)
    assert inventory.feedback == "Route changed"


def test_assignment_and_removal_use_owned_missile_and_selected_carrier():
    state = world()
    for click, expected in (("assign", 1), ("unassign", 0)):
        frame, _ = draw(state, "unit_list.orders." + click)
        action = frame.net_client.send_action.call_args.args[0]
        assert (action.action_type, action.missile_id, action.unit_id) == (
            "assign_missile_sub",
            10,
            expected,
        )
        assert len(frame.ui.combo.call_args.args[2]) == 1


def test_assignment_denied_for_disabled_nuclear_or_non_submarine():
    state = world()
    state.globals["sp2_nuclear_allowed"] = False
    frame, _ = draw(state, "unit_list.orders.assign")
    frame.net_client.send_action.assert_not_called()
    frame.ui.text_disabled.assert_any_call("Nuclear gameplay is disabled")
    state.globals["sp2_nuclear_allowed"] = True
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.lit(1).alias("unit_type_id")
    )
    frame, _ = draw(state, "unit_list.orders.assign")
    frame.net_client.send_action.assert_not_called()
    frame.ui.text_disabled.assert_any_call(
        "Carrier must be a ballistic missile submarine"
    )


def test_pending_disables_all_actions():
    inventory = Inventory(DesignSelection(), pending={"old": 1})
    frame, _ = draw(world(), "unit_list.orders.cancel_move", inventory=inventory)
    frame.net_client.send_action.assert_not_called()


def test_cancel_deployment_requires_a_unique_reserve_and_deploying_group():
    state = world()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 9],
            "owner_id": [1, 1],
            "status": [4, 10],
            "region_id": [1, 0],
        }
    )
    frame, _ = draw(state, "unit_list.orders.cancel_deployment")
    action = frame.net_client.send_action.call_args.args[0]
    assert (action.action_type, action.group_id) == ("cancel_deployment", 1)
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].filter(
        pl.col("group_id") != 9
    )
    frame, _ = draw(state, "unit_list.orders.cancel_deployment")
    frame.net_client.send_action.assert_not_called()
    frame.ui.text_disabled.assert_any_call("No unique permanent reserve")


def test_national_roster_opens_controls_for_selected_unit():
    state = world()
    inventory = Inventory(DesignSelection())
    frame = ui_frame(
        click="unit_list.orders.open", unit_click="unit_list.view_design.1"
    )
    frame.ui.combo.return_value = (False, 0)
    inventory.unit_list(state, frame, frame.ui.slots.return_value)
    assert inventory.group_controls.opened
    assert frame.ui.window.call_args.kwargs["test_id"] == "unit_list.orders.panel"
    frame = ui_frame(click="unit_list.orders.cancel_move")
    frame.ui.combo.return_value = (False, 0)
    inventory.unit_list(state, frame, frame.ui.slots.return_value)
    assert frame.net_client.send_action.call_args.args[0].group_id == 1
