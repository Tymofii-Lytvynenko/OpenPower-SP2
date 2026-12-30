"""Exercise the treaty draft, principal opinions and authoritative save boundary."""

from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.military_panels import WarList
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, active_war_pairs
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_globe_diplomacy import setup_menu
from test_politics_panels import _frame
from test_session_lifecycle import _config, _seed


def countries():
    return pl.DataFrame({"id": [1, 2, 3], "activated": [True] * 3, "gvt_type": [9] * 3})


def declare(state, target=2):
    result = execute_military_action(state, SP2MilitaryAction("p", "declare_war", 1, target))
    assert result.accepted
    return result.war_id


def test_quick_war_draft_needs_explicit_confirmation_and_rechecks_target():
    state, frame = setup_menu("map.treaty.1")
    state.update_table("sp2_countries", countries())
    proposal = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    frame.open_panel.assert_called_once_with("NEW_TREATY")
    assert proposal.side_a == () and proposal.side_b == (2,)
    frame.net_client.send_action.assert_not_called()
    cancel = _frame("treaty.proposal.cancel")
    assert not proposal.render(state, cancel)
    cancel.net_client.send_action.assert_not_called()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    confirm = _frame("treaty.proposal.submit")
    confirm.net_client.send_action.return_value = "first"
    assert proposal.render(state, confirm)
    assert proposal.render(state, confirm)
    confirm.net_client.send_action.assert_called_once_with(SP2MilitaryAction("p", "declare_war", 1, 2))
    assert "sp2_wars" not in state.tables
    declare(state)
    state.journal.append_command_result({"command_id": "first", "status": "executed"})
    assert proposal.render(state, confirm)
    confirm.net_client.send_action.assert_called_once()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    assert "map.treaty.1" not in dict(frame.ui.submenu.call_args.args[1])


def test_closing_before_receipt_does_not_permanently_block_the_menu():
    state, frame = setup_menu("map.treaty.1")
    state.update_table("sp2_countries", countries())
    proposal = Proposal()
    proposal.pending = "opening"
    state.journal.append_command_result({"command_id": "other", "status": "executed"})
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    frame.open_panel.assert_not_called()
    state.journal.append_command_result({"command_id": "opening", "status": "rejected"})
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    frame.open_panel.assert_called_once_with("NEW_TREATY")


def test_only_matching_peace_opinions_end_one_war_and_preserve_other_flags():
    state = GameState(tables={"sp2_countries": countries()},
                      globals={"sp2_controller_countries": {"p": 1, "q": 2, "r": 3}})
    first, second = declare(state), declare(state, 3)
    def order(player, actor, verb):
        return execute_military_action(state, SP2MilitaryAction(player, verb, actor, war_id=first))
    before = state.tables["sp2_wars"]
    assert before["attacker_wants_peace"].to_list() == [False, False]
    assert before["defender_wants_peace"].to_list() == [True, True]
    assert not order("r", 3, "offer_peace").accepted
    assert not order("q", 1, "offer_peace").accepted
    assert not order("q", 2, "offer_peace").accepted
    assert state.tables["sp2_wars"].equals(before)
    assert order("q", 2, "withdraw_peace").accepted
    assert order("p", 1, "offer_peace").accepted
    assert (1, 2) in active_war_pairs(state.tables["sp2_wars"])
    assert order("p", 1, "withdraw_peace").accepted
    assert order("q", 2, "offer_peace").accepted
    assert order("p", 1, "offer_peace").accepted
    assert not order("p", 1, "withdraw_peace").accepted
    wars = state.tables["sp2_wars"]
    assert wars.filter(pl.col("is_active"))["war_id"].to_list() == [second]
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, False, True]


@pytest.mark.parametrize("attacking", [True, False])
def test_join_preserves_principals_and_does_not_grant_settlement_rights(attacking):
    state, _ = setup_menu("")
    state.update_table("sp2_countries", countries())
    state.globals["sp2_controller_countries"]["q"] = 3
    state.update_table("sp2_relations", pl.DataFrame({
        "country_a": [1, 2], "country_b": [3, 3], "relation": [12.0, 13.0],
    }))
    ident = declare(state)
    state.globals.update(sp2_player_country_id=3, sp2_player_id="q")
    button = "war_list.join." + ("attacker" if attacking else "defender")
    frame = replace(_frame(button), target_tag="3")
    frame.net_client.player_id = "q"
    view = WarList()
    view.render(state, frame, frame.ui.slots.return_value)
    view.render(state, frame, frame.ui.slots.return_value)
    action = SP2MilitaryAction("q", "join_attackers" if attacking else "join_defenders", 3, war_id=ident)
    frame.net_client.send_action.assert_called_once_with(action)
    assert execute_military_action(state, action).accepted
    war = state.tables["sp2_wars"].row(0, named=True)
    assert war["attacking_side"] == ([1, 3] if attacking else [1])
    assert war["defending_side"] == ([2] if attacking else [2, 3])
    assert war["master_attacking"] == 1 and war["master_defending"] == 2
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, True, True]
    expected = [12.0, -100.0] if attacking else [-100.0, 13.0]
    assert state.tables["sp2_relations"]["relation"].to_list() == expected
    before = dict(state.tables)
    for verb in ("join_attackers", "join_defenders", "offer_peace", "withdraw_peace"):
        assert not execute_military_action(state, replace(action, action_type=verb)).accepted
    assert all(state.tables[name].equals(table) for name, table in before.items())
    assert execute_military_action(state, SP2MilitaryAction("p", "offer_peace", 1, war_id=ident)).accepted
    assert not state.tables["sp2_countries"]["is_at_war"].any()
    assert not execute_military_action(state, action).accepted


def test_longer_joining_country_refits_the_roster_and_keeps_row_ids():
    state, _ = setup_menu("")
    state.update_table("sp2_countries", countries())
    state.globals["sp2_country_labels"] = {"2": "Spain (ESP)", "3": "Albania (ALB)"}
    state.globals["sp2_controller_countries"]["q"] = 3
    ident = declare(state)
    frame = _frame()
    view = WarList()
    view.render(state, frame, frame.ui.slots.return_value)
    original = frame.ui.table.call_args
    assert execute_military_action(state, SP2MilitaryAction("q", "join_defenders", 3, war_id=ident)).accepted
    view.render(state, frame, frame.ui.slots.return_value)
    updated = frame.ui.table.call_args
    assert original.args[0] != updated.args[0]
    assert original.kwargs["row_ids"][0] == updated.kwargs["row_ids"][0]
    assert updated.args[2] == (("Spain (ESP)",), ("Albania (ALB)",))


def test_missing_legacy_opinion_is_not_consent():
    state = GameState(tables={"sp2_countries": countries()},
                      globals={"sp2_controller_countries": {"p": 1, "q": 2}})
    war = declare(state)
    state.update_table("sp2_wars", state.tables["sp2_wars"].drop(
        "attacker_wants_peace", "defender_wants_peace"
    ))
    assert execute_military_action(state, SP2MilitaryAction("p", "offer_peace", 1, war_id=war)).accepted
    assert state.tables["sp2_wars"]["is_active"].item()
    assert execute_military_action(state, SP2MilitaryAction("q", "offer_peace", 2, war_id=war)).accepted
    assert not state.tables["sp2_wars"]["is_active"].item()


@pytest.mark.parametrize("own", [True, False])
def test_war_list_can_only_change_own_position_and_waits_for_receipt(own):
    state, _ = setup_menu("")
    state.update_table("sp2_countries", countries())
    ident = declare(state)
    frame = replace(_frame(), is_own_country=own, target_tag="1" if own else "2")
    frame.net_client.send_action.return_value = "vote"
    slots = frame.ui.slots.return_value
    slots.toggle.side_effect = lambda *a, **kw: (True, True)
    view = WarList()
    view.render(state, frame, slots)
    view.render(state, frame, slots)
    if own:
        frame.net_client.send_action.assert_called_once_with(
            SP2MilitaryAction("p", "offer_peace", 1, war_id=ident)
        )
    else:
        frame.net_client.send_action.assert_not_called()
    assert state.tables["sp2_wars"]["is_active"].item()


def test_free_play_rejects_ambiguous_orders_and_round_trips_positions(tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    _seed(config)
    def restore(name):
        return start(SessionRequest(tmp_path, name, PLAYER, None), headless_services(config))
    session = restore("seed")
    session.state.update_table("sp2_countries", countries())
    action = SP2MilitaryAction(PLAYER, "declare_war", 1, 2)
    for bad in (
        SP2DiplomaticAction(PLAYER, "create_treaty", 1, treaty_type=1, target_country_id=2),
        replace(action, target_country_id=1), replace(action, target_country_id=99),
        replace(action, actor_country_id=3), replace(action, group_id=2),
    ):
        assert not session.execute(bad).accepted
    assert "sp2_wars" not in session.state.tables
    assert "sp2_player_proposals" not in session.state.globals
    for column, value in (("activated", False), ("gvt_type", 1)):
        session.state.update_table("sp2_countries", countries().with_columns(pl.lit(value).alias(column)))
        assert not session.execute(action).accepted
    session.state.update_table("sp2_countries", countries())
    assert session.execute(action).accepted
    assert not session.execute(action).accepted
    wars = session.state.tables["sp2_wars"]
    assert session.execute(ActionSaveGame(PLAYER, "active")).accepted
    restored = restore("active")
    assert restored.state.tables["sp2_wars"].equals(wars)
    peace = SP2MilitaryAction(PLAYER, "offer_peace", 1, war_id=wars["war_id"].item())
    assert not restored.execute(replace(peace, target_country_id=2)).accepted
    assert restored.execute(peace).accepted
    assert restored.execute(ActionSaveGame(PLAYER, "settled")).accepted
    assert not restore("settled").state.tables["sp2_wars"]["is_active"].item()
