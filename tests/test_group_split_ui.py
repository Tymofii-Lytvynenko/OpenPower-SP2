"""Context selection, quantity drafts and receipt ownership for group splits."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
from sp2.group_split import Draft, GroupSplit, Transfer
from sp2.map_groups import move_selected
from test_group_split import setup_world
from test_sp2_pillars import ui_frame


def opened():
    state = setup_world()
    state.globals.update(sp2_player_id="me", sp2_player_country_id=1)
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.lit("Infantry").alias("name")
    )
    frame = replace(
        ui_frame("2"),
        selected_unit_id="1",
        selected_unit_ids=frozenset({"1"}),
        context_unit_id="1",
        show_message=Mock(),
    )
    frame.ui.menu_item.side_effect = lambda _, *, test_id: test_id == "map.split"
    frame.ui.submenu.return_value = None
    window = GroupSplit()
    move_selected(state, frame, split_menu=window.menu)
    assert window.draft and window.draft.actor == 1
    return window, state, frame


def test_single_marker_only_and_foreign_inspection_never_changes_the_principal():
    window, state, frame = opened()
    assert frame.target_tag == "2"
    for other in (
        replace(frame, selected_unit_ids=frozenset({"1", "2"})),
        replace(frame, context_unit_id="2"),
        replace(frame, selected_unit_id="2"),
    ):
        menu = Mock()
        move_selected(state, other, split_menu=menu)
        menu.assert_not_called()
    window.render(state, replace(frame, net_client=Mock(player_id="visitor")))
    assert window.draft is None
    frame.net_client.send_action.assert_not_called()


def test_odd_stacks_reset_and_arrows_transfer_opposite_sides():
    window, _, _ = opened()
    draft = window.draft
    assert isinstance(draft, Draft)
    draft.equal()
    assert draft.moved == {11: 3, 12: 2}
    draft.accept_transfer(Transfer(11, False, 3))
    assert draft.moved[11] == 1
    draft.accept_transfer(Transfer(11, True, 4))
    assert draft.moved[11] == 3
    draft.accept_transfer(Transfer(12, False, 2))
    draft.equal()
    assert draft.moved == {11: 3, 12: 2}


def test_changed_roster_cancels_draft_before_dispatch():
    window, state, frame = opened()
    window.draft.equal()
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        (pl.col("qty") + 1).alias("qty")
    )
    window.render(state, frame)
    assert window.draft is None
    frame.show_message.assert_called_once()
    frame.net_client.send_action.assert_not_called()


def test_apply_waits_for_own_receipt_and_surfaces_rejection():
    window, state, frame = opened()
    window.draft.equal()
    frame.ui.slots.return_value.button.side_effect = lambda _, label, key, **kw: (
        key == "split.apply"
    )
    window.render(state, frame)
    submitted = frame.net_client.send_action.call_args.args[0]
    assert submitted.split_units == ((11, 3), (12, 2))
    assert submitted.split_source_qty == 8 and submitted.actor_country_id == 1
    state.journal.command_results.append({"command_id": "other", "status": "executed"})
    window.render(state, frame)
    assert window.pending == "ticket"
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append(
        {
            "command_id": "ticket",
            "status": "rejected",
            "message": "Roster changed",
        }
    )
    window.render(state, frame)
    assert window.pending is None and window.draft is None
    frame.show_message.assert_called_once_with("Split group", "Roster changed")
