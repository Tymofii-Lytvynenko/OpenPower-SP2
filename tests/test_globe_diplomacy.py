"""The globe opens existing dialogs and never signs on behalf of the player."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.sp2_diplomacy import execute_diplomatic_action
from test_politics_panels import _frame, _state


def setup_menu(choice):
    state = _state()
    state.globals["sp2_player_id"] = "p"
    frame = replace(
        _frame(), select_target=Mock(), target_tag="2", is_own_country=False
    )
    frame.ui.menu_item.return_value = choice == "map.relations"
    frame.ui.submenu.return_value = choice
    return state, frame


def test_relations_replaces_stale_pair_even_when_target_did_not_change():
    state, frame = setup_menu("map.relations")
    relations = Relations()
    relations.target = 2
    relations.pair = {"A": 2, "B": 1}
    diplomacy_menu(state, frame, 2, relations, Proposal())
    frame.open_panel.assert_called_once_with("RELATIONS")
    frame.select_target.assert_not_called()
    assert relations.render(state, frame)
    assert relations.pair == {"A": 1, "B": 2}
    assert relations.requested_pair is None
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("kind", [0, 2, 6, 7, 8, 10, 11, 12, 13, 14, 15, 17])
def test_quick_draft_requires_confirmation_and_uses_actual_sides(kind):
    state, frame = setup_menu(f"map.treaty.{kind}")
    proposal = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    frame.select_target.assert_called_once_with("1", True)
    frame.open_panel.assert_called_once_with("NEW_TREATY")
    assert proposal.kind == kind
    frame.net_client.send_action.assert_not_called()
    confirm = _frame("treaty.proposal.submit")
    assert proposal.render(state, confirm)
    action = confirm.net_client.send_action.call_args.args[0]
    assert action.treaty_type == kind and action.actor_country_id == 1
    assert action.side == ("B" if kind in (2, 8) else "A")
    if kind in (10, 12):
        assert not action.side_a_invitees and action.target_country_id == 2
    else:
        assert action.side_a_invitees == (2,) and not action.target_country_id
    assert execute_diplomatic_action(state, action).accepted


@pytest.mark.parametrize(
    "reason", ["open", "pending", "principal", "own", "missing", "anarchy", "unsupported", "no_finance", "no_land"]
)
def test_no_overwrite_or_invalid_quick_draft(reason):
    state, frame = setup_menu(
        {"unsupported": "map.treaty.999", "no_finance": "map.treaty.9", "no_land": "map.treaty.18"}
        .get(reason, "map.treaty.7")
    )
    owner = {"own": 1, "missing": 999}.get(reason, 2)
    proposal = Proposal()
    proposal.name = "Existing"
    if reason == "pending":
        proposal.pending = "awaiting"
    if reason == "open":
        frame = replace(frame, panel_visible=lambda key: key == "NEW_TREATY")
    if reason == "principal":
        frame.net_client.player_id = "foreign"
    if reason == "anarchy":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(1).alias("gvt_type")
        )
    diplomacy_menu(state, frame, owner, Relations(), proposal)
    assert proposal.name == "Existing"
    frame.select_target.assert_not_called()
    frame.open_panel.assert_not_called()
    frame.net_client.send_action.assert_not_called()
