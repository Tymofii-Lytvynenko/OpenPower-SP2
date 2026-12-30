"""Acceptance must never teleport a visitor or grant unrestricted access."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.military_withdrawal import agrees_to_withdraw, presence
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    compute_pressure_relation_losses,
    execute_diplomatic_action,
)
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from sp2.treaty_responses import review_treaty_invitations
from test_globe_diplomacy import setup_menu
from test_land_routes import graph_world, group
from test_politics_panels import _edit_proposal, _frame

OFFER = SP2DiplomaticAction("ai", "create_treaty", 2, target_country_id=1, treaty_type=16)
ACCEPT = SP2DiplomaticAction("me", "join_treaty", 1)


def visiting():
    state = graph_world()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [2, 1, 2, 2, 2])
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("region_id", [1, 2, 3])
    )
    state.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 2, 1], "country_b": [2, 3, 3], "relation": [95.0, -90.0, 7.0],
    })
    return state


def test_directed_exit_without_opening_transit_or_changing_ownership():
    state = visiting()
    before = dict(state.tables)
    assert presence(state.tables, 2, 1) == {1: True}
    # Returning home is legal, moving deeper into the host is not.
    assert not order_group_movement(state, 1, 1, 5)[0]
    assert execute_diplomatic_action(state, OFFER).accepted
    assert not execute_diplomatic_action(state, OFFER).accepted
    assert state.tables["sp2_unit_groups"].equals(before["sp2_unit_groups"])
    assert state.tables["sp2_relations"].equals(before["sp2_relations"])
    assert compute_pressure_relation_losses(state.tables["sp2_treaties"].to_dicts(), periods=1) == {
        (1, 2): pytest.approx(100 / 365)
    }
    assert execute_diplomatic_action(state, ACCEPT).accepted
    assert state.tables["sp2_treaties"].is_empty()
    assert state.tables["sp2_relations"]["relation"].to_list() == [100, -80, 7]
    assert not execute_diplomatic_action(state, ACCEPT).accepted
    assert not execute_diplomatic_action(state, OFFER).accepted
    assert group(state)["region_id"] == 1 and group(state)["withdraw_from"] == 2
    assert group(state)["path_waypoints"] == [5, 2]
    assert not can_enter_territory(1, 2, state.tables["sp2_treaties"], None)[0]
    assert advance_group_movements(state, 1.0) == 1
    assert group(state)["region_id"] == 5
    assert advance_group_movements(state, 1.0) == 1
    assert group(state)["region_id"] == 2 and group(state)["withdraw_from"] == 0
    assert group(state)["longitude"] == -179.0
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])
    assert state.tables["sp2_units"].equals(before["sp2_units"])


@pytest.mark.parametrize("action", [
    replace(OFFER, player_id="me"), replace(OFFER, side="B"),
    replace(OFFER, conditions=(0, 0, 0, 0, 0, 1)), replace(OFFER, target_country_id=0),
    replace(OFFER, side_a_invitees=(1,), target_country_id=0),
])
def test_invalid_request_has_no_effect(action):
    state = visiting()
    assert not execute_diplomatic_action(state, action).accepted
    assert "sp2_treaties" not in state.tables


@pytest.mark.parametrize("refusal", [
    replace(ACCEPT, action_type="leave_treaty"),
    SP2DiplomaticAction("ai", "terminate_treaty", 2),
])
def test_decline_or_cancellation_stops_pressure_without_reward(refusal):
    state = visiting()
    before = dict(state.tables)
    assert execute_diplomatic_action(state, OFFER).accepted
    assert not execute_diplomatic_action(state, replace(ACCEPT, player_id="ai")).accepted
    assert execute_diplomatic_action(state, refusal).accepted
    assert state.tables["sp2_treaties"].is_empty()
    assert all(state.tables[name].equals(table) for name, table in before.items())
    assert execute_diplomatic_action(state, OFFER).treaty_id == 1
    assert not execute_diplomatic_action(state, ACCEPT).accepted


@pytest.mark.parametrize("problem", ["disconnected", "duplicate", "unavailable", "moved", "suspended"])
def test_failed_return_is_atomic(problem):
    state = visiting()
    assert execute_diplomatic_action(state, OFFER).accepted
    if problem == "disconnected":
        state.tables["sp2_region_adjacency"] = state.tables["sp2_region_adjacency"].clear()
    if problem == "duplicate":
        table = state.tables["sp2_relations"]
        state.tables["sp2_relations"] = pl.concat([table, table.head(1)])
    if problem == "unavailable":
        # A second group with an unsupported roster must undo the first group's route.
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.Series("region_id", [1, 1, 3])
        )
    if problem == "moved":
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.lit(2).alias("region_id")
        )
    if problem == "suspended":
        state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
            pl.lit([1]).alias("side_b_suspended")
        )
    before = dict(state.tables)
    assert not execute_diplomatic_action(state, ACCEPT).accepted
    assert all(state.tables[name].equals(table) for name, table in before.items())
    assert "sp2_last_withdrawal_offer" not in state.globals


def test_inbound_route_is_cancelled_outside_host():
    state = visiting()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [1, 1, 1, 1, 2])
    )
    access = replace(OFFER, treaty_type=2)
    assert execute_diplomatic_action(state, access).accepted
    assert execute_diplomatic_action(state, ACCEPT).accepted
    assert order_group_movement(state, 1, 1, 5)[0]
    assert presence(state.tables, 2, 1) == {1: False}
    result = execute_diplomatic_action(state, OFFER)
    assert result.accepted
    assert execute_diplomatic_action(state, replace(ACCEPT, treaty_id=result.treaty_id)).accepted
    assert group(state)["region_id"] == 1 and not group(state)["path_waypoints"]
    assert advance_group_movements(state, 2.0) == 0
    assert can_enter_territory(1, 2, state.tables["sp2_treaties"], None) == (True, False)


def test_recheck_destination_before_border():
    state = visiting()
    assert execute_diplomatic_action(state, OFFER).accepted
    assert execute_diplomatic_action(state, ACCEPT).accepted
    assert advance_group_movements(state, 1.0) == 1
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.lit(2).alias("military_owner_id")
    )
    assert advance_group_movements(state, 1.0) == 0
    assert group(state)["region_id"] == 5 and not group(state)["withdraw_from"]


@pytest.mark.parametrize("relation,values,result", [
    (-39.99, None, True), (-40, None, None), (-40, {1: 5, 2: 10}, False),
    (-70, {1: 7, 2: 10}, True), (-70, {1: 7.5, 2: 10}, False),
    (-100, {}, False), (-100, {1: 2}, False), (-100, {2: 1}, True),
])
def test_strength_thresholds(relation, values, result):
    assert agrees_to_withdraw(2, 1, relation, pl.DataFrame(), values) is result


def test_allied_value_and_closest_non_host_destination():
    state = visiting()
    alliance = pl.DataFrame({
        "treaty_id": [4], "treaty_type": [0], "is_active": [True], "is_private": [False],
        "name": ["Partners"], "side_a_active": [[1, 2, 3]], "side_b_active": [[]],
    })
    state.tables["sp2_treaties"] = alliance
    assert not agrees_to_withdraw(2, 1, -70, alliance, {1: 2.0, 2: 8.0, 3: 1.0})
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [2, 1, 2, 3, 2])
    )
    offer = execute_diplomatic_action(state, OFFER)
    assert offer.accepted
    assert execute_diplomatic_action(state, replace(ACCEPT, treaty_id=offer.treaty_id)).accepted
    assert group(state)["move_region_id"] == 4


def test_management_off_and_missing_consent_never_move_guest():
    state = visiting()
    assert execute_diplomatic_action(state, OFFER).accepted
    state.globals["sp2_player_proposals"] = [0]
    state.globals["sp2_player_country_id"] = 2
    review_treaty_invitations(state)
    state.globals["sp2_foreign_management"] = True
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"]["side_b_pending"].to_list() == [[1]]
    assert not group(state).get("path_waypoints")


def test_managed_blocked_route_declines_without_phantom_consent():
    state = visiting()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(True).alias("activated")
    )
    state.globals.update({
        "sp2_player_country_id": 2, "sp2_foreign_management": True,
        "sp2_controller_countries": {"ai": 2, "ai_fiscal_1": 1},
        "sp2_controllers": {"ai_fiscal_1": {"config": {
            "player_id": "ai_fiscal_1", "country_id": 1, "objective": "pilot",
        }}},
    })
    assert execute_diplomatic_action(state, OFFER).accepted
    state.globals["sp2_player_proposals"] = [0]
    state.tables["sp2_region_adjacency"] = state.tables["sp2_region_adjacency"].clear()
    before = dict(state.tables)
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["reject"]
    assert state.tables["sp2_unit_groups"].equals(before["sp2_unit_groups"])
    assert state.tables["sp2_relations"].equals(before["sp2_relations"])
    assert state.tables["sp2_treaties"].is_empty()


def test_withdrawing_parked_group_keeps_readiness_and_can_merge_on_arrival():
    state = visiting()
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(pl.lit(1).alias("design_id"))
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [0, 1, 1]), pl.Series("longitude", [179.0, -179.0, 179.0])
    )
    original = state.tables["sp2_units"]["unit_id"].to_list()
    assert execute_diplomatic_action(state, OFFER).accepted
    assert execute_diplomatic_action(state, ACCEPT).accepted
    assert group(state)["status"] == 0
    delay = group(state)["move_days_remaining"]
    assert delay > 0 and advance_group_movements(state, delay) == 0
    assert group(state)["region_id"] == 1
    assert advance_group_movements(state, 2.0) == 2
    assert state.tables["sp2_units"]["unit_id"].to_list() == original
    assert state.tables["sp2_units"]["group_id"].to_list() == [2, 2, 3]
    assert 1 not in state.tables["sp2_unit_groups"]["group_id"]


def test_editor_and_quick_action_require_a_real_visitor_and_confirmation():
    state, frame = setup_menu("map.treaty.16")
    draft = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), draft)
    frame.open_panel.assert_not_called()
    state.tables["sp2_territories"] = pl.DataFrame({"id": [1], "military_owner_id": [1]})
    state.tables["sp2_unit_groups"] = pl.DataFrame({
        "group_id": [11], "region_id": [1], "status": [1], "owner_id": [2],
    })
    diplomacy_menu(state, frame, 2, Relations(), draft)
    frame.open_panel.assert_called_once_with("NEW_TREATY")
    frame.net_client.send_action.assert_not_called()
    other = Proposal()
    _edit_proposal(state, other, "Military withdrawal")
    other.render(state, _frame("treaty.participants.available.2", "treaty.participants.add_b"))
    other.render(state, _frame("treaty.participants.apply"))
    for offer in (draft, other):
        submit = _frame("treaty.proposal.submit")
        offer.render(state, submit)
        action = submit.net_client.send_action.call_args.args[0]
        assert action.treaty_type == 16 and action.side == "A" and action.target_country_id == 2
        assert action.is_private and not action.side_a_invitees and not action.side_b_invitees
