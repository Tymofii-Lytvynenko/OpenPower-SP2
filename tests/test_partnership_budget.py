"""Dues compete across voluntary reviews without changing the settled budget."""

import polars as pl
import pytest
from sp2.development_cooperation import review_development
from sp2.open_membership import review_membership
from sp2.politics_ui_diplomacy import Treaties
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.treaty_finance import annual_transfers
from test_economic_cooperation import shortage
from test_open_membership import public_world
from test_politics_panels import _frame


def competing(partner, income=100e6):
    state = shortage(partner=partner)
    state.tables["sp2_treaties"] = public_world(is_active=False, name="Inactive market").tables["sp2_treaties"]
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("human_development", [0.8, 0.4, 0.8]),
        pl.Series("budget_revenue_tax", [0.0, income, income]),
    )
    return state


def settle(state):
    return annual_transfers(state.tables["sp2_countries"], state.tables["sp2_treaties"], [0.0] * 3)


def reply(state, action):
    receipt = execute_diplomatic_action(state, SP2DiplomaticAction("owner", action, 1, treaty_id=7))
    assert receipt.accepted, receipt


@pytest.mark.parametrize("partner", [1, 3])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("income,expected", [(100e6, 1), (120e6 - 1, 1), (120e6, 2)])
def test_pending_and_active_commitments_share_one_budget(partner, reverse, income, expected):
    state = competing(partner, income)
    before = state.tables["sp2_countries"].clone()
    first, second = review_development, review_membership
    types = [TREATY_HUMAN_DEV_COLLAB, TREATY_ECONOMIC_PARTNERSHIP]
    if reverse:
        first, second = second, first
        types.reverse()
    first(state)
    second(state)
    assert state.tables["sp2_treaties"]["treaty_type"].to_list()[1:] == types[:expected]
    assert state.tables["sp2_countries"].equals(before)
    assert settle(state)["budget_expense_diplomacy"][1] == (0.0 if partner == 1 else 60e6 * expected)
    if partner == 1:
        reply(state, "join_treaty")
        assert settle(state)["budget_expense_diplomacy"][1] == 60e6


def test_an_unsigned_offer_stops_consuming_capacity_on_refusal():
    state = competing(1)
    review_development(state)
    reply(state, "leave_treaty")
    review_membership(state)
    assert state.tables["sp2_treaties"]["treaty_type"][-1] == TREATY_ECONOMIC_PARTNERSHIP
    assert settle(state)["budget_expense_diplomacy"][1] == 0.0


def test_active_dues_are_counted_once_after_settlement():
    state = competing(3, 120e6)
    review_development(state)
    state.tables["sp2_countries"] = settle(state)
    review_membership(state)
    assert settle(state)["budget_expense_diplomacy"].to_list() == [0.0, 120e6, 120e6]


def test_pending_offer_competes_with_public_entry():
    state = competing(1)
    state.tables["sp2_treaties"] = public_world().tables["sp2_treaties"]
    state.tables["sp2_relations"] = public_world(relation=30.0).tables["sp2_relations"]
    review_development(state)
    assert state.tables["sp2_treaties"]["side_a_pending"].to_list()[-1] == [1]
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3], [2]]


def test_economic_invitation_shows_the_players_share_before_consent():
    state = competing(1)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("economic_strength", [3.0, 1.0, 1.0])
    )
    review_membership(state)
    frame = _frame()
    frame.net_client.player_id = "owner"
    details = Treaties()
    details.inspect_invitation(7)
    details.render(state, frame)
    frame.ui.slots.return_value.text.assert_any_call(
        "frmMain/frmDescription/txtDetail", "Your estimated dues $90.0M/year",
        test_id="treaties.details.description",
    )
    assert settle(state)["budget_expense_diplomacy"].sum() == 0.0
    reply(state, "join_treaty")
    assert settle(state)["budget_expense_diplomacy"].to_list() == [90e6, 30e6, 0.0]


def test_first_offer_in_empty_ledger_does_not_disable_the_next_review():
    state = shortage()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(120e6).alias("budget_revenue_tax")
    )
    review_development(state)
    review_membership(state)
    assert state.tables["sp2_treaties"]["treaty_type"].to_list() == [
        TREATY_HUMAN_DEV_COLLAB, TREATY_ECONOMIC_PARTNERSHIP,
    ]


def test_missing_eligibility_never_opens_a_public_agreement():
    state = public_world(relation=70.0)
    original = state.tables["sp2_treaties"].drop("eligible_countries")
    state.tables["sp2_treaties"] = original
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(original)
