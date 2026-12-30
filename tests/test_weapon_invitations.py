"""Foreign consent precedes any access to a new arms supplier."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import (
    TREATY_WEAPON_TRADE,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_production_and_market import foreign_builders
from sp2.treaty_responses import review_treaty_invitations
from test_foreign_production import ORDER
from test_foreign_production import world as suppliers
from test_partnership_responses import invite
from test_player_notices import notices
from test_treaty_responses import world


@pytest.mark.parametrize(
    ("private", "rank", "revenue", "relation", "reason"),
    [
        (False, 39, 1e9, 80.0, "public"),
        (False, 40, 1e9, 60.0, None),
        (True, 1, 1e9, 60.0, None),
        (True, 2, 2e8 - 1, 60.0, None),
        (True, 2, 2e8 - 1.01, 90.0, "upkeep"),
        (True, 2, 1e9, 59.99, "relations"),
    ],
)
def test_weapon_offer_thresholds_and_single_reply(private, rank, revenue, relation, reason):
    state, _ = invite(
        TREATY_WEAPON_TRADE, relation=relation, revenue=revenue, rank=rank, private=private
    )
    before = state.tables["sp2_countries"]
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    history = state.tables["sp2_response_history"]
    assert history["refusal"].to_list() == [reason]
    assert history["outcome"].to_list() == ["reject" if reason else "accept"]
    assert not state.globals["sp2_player_proposals"]
    assert state.tables["sp2_countries"].equals(before)
    if reason == "public":
        assert any("Requires a private agreement" in item.message for item in notices(state))


def test_other_invitees_need_individual_observations_and_consent():
    state, _ = invite(11, relation=90.0, private=True, invitees=(2, 3))
    review_treaty_invitations(state)
    assert "sp2_response_history" not in state.tables
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [90.0, 59.0]}
    )
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["refusal"].to_list() == ["relations"]
    assert state.tables["sp2_treaties"]["side_a_pending"].to_list()[-1] == [3]


def test_only_authorized_side_a_members_can_open_procurement():
    state, _ = invite(11, relation=65.0, private=True)
    commerce = suppliers().tables
    state.tables.update({k: v for k, v in commerce.items() if k not in state.tables})
    state.tables["sp2_countries"] = state.tables["sp2_countries"].join(
        commerce["sp2_countries"].select("id", "accept_foreign_order", "gdp_value", "infrastructure"),
        on="id", how="left",
    )
    order = replace(ORDER, player_id="player")
    assert not foreign_builders(state.tables, 1)
    assert not execute_military_action(state, order).accepted
    review_treaty_invitations(state)
    assert foreign_builders(state.tables, 1) == {2}
    assert execute_military_action(state, order).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [2e9 - 1400, 1e9 + 400, 1e9]
    ident = state.tables["sp2_response_history"]["proposal_id"].item()
    leave = SP2DiplomaticAction("player", "leave_treaty", 1, treaty_id=ident)
    assert execute_diplomatic_action(state, leave).accepted
    assert not foreign_builders(state.tables, 1)
    assert not execute_military_action(state, order).accepted


def test_invalid_offer_cannot_grant_weapon_trade_via_side_b():
    state = world()
    command = SP2DiplomaticAction("player", "create_treaty", 1, treaty_type=11, target_country_id=2)
    assert not execute_diplomatic_action(state, command).accepted
    assert not execute_diplomatic_action(state, replace(command, target_country_id=0)).accepted
    state, _ = invite(11, relation=60.0, rank=40)
    ident = state.globals["sp2_player_proposals"][0]
    review_treaty_invitations(state)
    state.globals["sp2_controller_countries"]["third"] = 3
    join = SP2DiplomaticAction("third", "join_treaty", 3, treaty_id=ident, side="B")
    assert not execute_diplomatic_action(state, join).accepted
    assert execute_diplomatic_action(state, replace(join, side="A")).accepted
