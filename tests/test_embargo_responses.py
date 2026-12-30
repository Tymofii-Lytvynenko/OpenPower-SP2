"""Responses from prospective imposing countries never grant control of a target."""

from unittest.mock import Mock

import polars as pl
import pytest
from sp2.service_records import _notices
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.treaty_access import active_embargoes
from sp2.treaty_responses import review_treaty_invitations
from test_economic_cooperation import shortage


def offer(*, kind=TREATY_ECONOMIC_EMBARGO, relation=-40.0, sponsor=0.0, supply=100.0, target_units=2):
    state = shortage(partner=1, supply=supply, relation=sponsor)
    state.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 2], "country_b": [2, 3], "relation": [sponsor, relation],
    })
    state.tables["sp2_units"] = pl.DataFrame({
        "owner_id": [1, 2, 3], "design_id": [1] * 3, "qty": [1, 1, target_units],
    })
    state.tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [1], "cost": [1.0]})
    result = execute_diplomatic_action(state, SP2DiplomaticAction(
        "owner", "create_treaty", 1, treaty_type=kind,
        side_a_invitees=(2,), side_b_invitees=(3,), name="Trade restriction",
    ))
    assert result.accepted
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state


@pytest.mark.parametrize(("terms", "reason", "text"), [
    ({}, None, "accepted"),
    ({"supply": 80.0, "sponsor": -39.99}, None, "accepted"),
    ({"relation": -39.99}, "target_relations", "target"),
    ({"sponsor": -40.0}, "relations", "Relations"),
    ({"supply": 79.9}, "supply", "resources"),
    ({"target_units": 3}, "military_balance", "stronger"),
])
def test_managed_embargo_reply_controls_actual_trade_and_mail(terms, reason, text):
    state = offer(**terms)
    assert active_embargoes(state.tables["sp2_treaties"], TREATY_ECONOMIC_EMBARGO) == {(1, 3)}
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    assert not state.globals["sp2_player_proposals"]
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["is_active"] and not row["side_a_pending"] and row["side_b_active"] == [3]
    assert row["side_a_active"] == ([1, 2] if reason is None else [1])
    expected = {(1, 3), (2, 3)} if reason is None else {(1, 3)}
    assert active_embargoes(state.tables["sp2_treaties"], TREATY_ECONOMIC_EMBARGO) == expected
    history, = state.tables["sp2_response_history"].to_dicts()
    assert history["responder_country"] == 2 and history["refusal"] == reason
    assert history["outcome"] == ("reject" if reason else "accept")
    frame = Mock()
    frame.net_client.player_id = "owner"
    notice, = [n for n in _notices(state, frame) if n.key == "response.1"]
    assert text in notice.subject + notice.message and "Trade restriction" in notice.message


@pytest.mark.parametrize("missing", ["resources", "prices", "relation", "duplicate", "grant", "opt_in", "provenance"])
def test_no_presumed_answer_from_an_absent_observation_or_grant(missing):
    state = offer()
    if missing == "resources":
        state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].drop("cereals_import")
    elif missing == "prices":
        del state.tables["sp2_unit_designs"]
    elif missing == "relation":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].head(1)
    elif missing == "duplicate":
        ties = state.tables["sp2_relations"]
        state.tables["sp2_relations"] = ties.vstack(ties.tail(1))
    elif missing == "grant":
        del state.globals["sp2_controller_countries"]["ai_fiscal_2"]
    elif missing == "opt_in":
        state.globals["sp2_foreign_management"] = False
    else:
        state.globals["sp2_player_proposals"] = []
    before = state.tables["sp2_treaties"].clone()
    review_treaty_invitations(state)
    assert before.equals(state.tables["sp2_treaties"])
    assert "sp2_response_history" not in state.tables


def test_shared_allies_are_counted_only_once_per_coalition():
    state = offer(target_units=3)
    treaties = state.tables["sp2_treaties"]
    alliance = dict(treaties.row(0, named=True), treaty_id=2, treaty_type=TREATY_ALLIANCE,
                    side_a_active=[1, 2], side_a_pending=[], side_b_active=[],
                    side_a_originals=[1, 2], side_b_originals=[])
    state.tables["sp2_treaties"] = treaties.vstack(pl.DataFrame([alliance], schema=treaties.schema))
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["refusal"].item() == "military_balance"


@pytest.mark.parametrize(("sponsor", "expense", "reason"), [
    (-40.0, 100_000_001.0, None),
    (-39.99, 0.0, "partner_relations"),
    (-50.0, 100_000_002.0, "upkeep"),
])
def test_weapon_embargo_uses_imposing_partners_and_current_expenses(sponsor, expense, reason):
    state = offer(kind=TREATY_WEAPON_TRADE_EMBARGO, sponsor=sponsor, relation=70.0)
    del state.tables["sp2_country_resources"]
    del state.tables["sp2_units"]
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(expense).alias("budget_expense_security")
    )
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["refusal"].item() == reason
    expected = {(1, 3), (2, 3)} if reason is None else {(1, 3)}
    treaties = state.tables["sp2_treaties"]
    assert active_embargoes(treaties, TREATY_WEAPON_TRADE_EMBARGO) == expected
    assert not active_embargoes(treaties, TREATY_ECONOMIC_EMBARGO)


@pytest.mark.parametrize("kind", [TREATY_ECONOMIC_EMBARGO, TREATY_WEAPON_TRADE_EMBARGO])
def test_later_hostility_rejects_invitation_without_lifting_existing_embargo(kind):
    state = offer(kind=kind)
    state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["refusal"].item() == "hostile"
    assert active_embargoes(state.tables["sp2_treaties"], kind) == {(1, 3)}
