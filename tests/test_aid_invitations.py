"""Aid requests, voluntary offers and restricted foreign responses."""

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.treaty_responses import review_treaty_invitations
from test_treaty_finance import countries
from test_treaty_responses import world


def setup_aid(**kwargs):
    state = world()
    state.tables["sp2_countries"] = countries().with_columns(
        pl.Series("economic_rank", [2, 1, 3]),
        pl.lit(1e9).alias("budget_revenue_tax"),
        pl.lit(0.0).alias("budget_revenue_imf"),
        pl.lit(0.0).alias("budget_revenue_tourism"),
        pl.lit(0.0).alias("budget_revenue_exports"),
    )
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(40.0).alias("relation")
    )
    state.globals["sp2_controller_countries"]["third"] = 3
    action = SP2DiplomaticAction("player", "create_treaty", 1, treaty_type=8, **kwargs)
    result = execute_diplomatic_action(state, action)
    assert result.accepted, result.reason
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state, result.treaty_id


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ("threshold", "accept"), ("below", "reject"), ("deficit", "reject"),
        ("stronger_recipient", "reject"), ("unknown_rank", None),
        ("missing_relation", None), ("missing_budget", None), ("disabled", None),
        ("missing_grant", None), ("pressure", "accept"), ("unknown_pressure", None),
    ],
)
def test_requested_donor_decides_once(case, expected):
    state, ident = setup_aid(side="B", side_a_invitees=(2,))
    table = state.tables["sp2_countries"]
    if case == "deficit":
        table = table.with_columns(pl.lit(1e8).alias("budget_revenue_tax"))
    if case == "stronger_recipient":
        table = table.with_columns(pl.Series("economic_rank", [1, 2, 3]))
    if case == "unknown_rank":
        table = table.drop("economic_rank")
    if case == "missing_budget":
        table = table.drop("budget_expense_security")
    state.tables["sp2_countries"] = table
    if case == "missing_relation":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].clear()
    if case == "disabled":
        state.globals["sp2_foreign_management"] = False
    if case == "missing_grant":
        del state.globals["sp2_controller_countries"]["ai_fiscal_2"]
    if case in ("below", "pressure", "unknown_pressure"):
        state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
            pl.lit(39.99).alias("relation")
        )
    if "pressure" in case:
        sponsor = SP2DiplomaticAction("third", "sponsor_treaty", 3, treaty_id=ident)
        assert execute_diplomatic_action(state, sponsor).accepted
        if case == "pressure":
            state.tables["sp2_units"] = pl.DataFrame(
                {"owner_id": [3, 2], "design_id": [1, 1], "qty": [1, 2]}
            )
            state.tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [1], "cost": [5.0]})
    for _ in range(2):
        review_treaty_invitations(state)
    row = state.tables["sp2_treaties"].row(-1, named=True)
    assert row["side_b_active"] == [1]
    assert row["side_a_pending"] == ([2] if expected is None else [])
    assert row["side_a_active"] == ([2] if expected == "accept" else [])
    assert row["is_active"] is (expected == "accept")
    if expected is None:
        assert "sp2_response_history" not in state.tables
    else:
        assert state.tables["sp2_response_history"]["outcome"].to_list() == [expected]


def test_public_offer_cannot_collect_an_uninvited_recipient():
    state, ident = setup_aid(target_country_id=2, is_private=False)
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].row(-1, named=True)["side_b_active"] == [2]
    action = SP2DiplomaticAction("third", "join_treaty", 3, treaty_id=ident, side="B")
    assert not execute_diplomatic_action(state, action).accepted


def test_two_donors_alone_do_not_activate_or_retain_aid():
    state, ident = setup_aid(target_country_id=2, side_a_invitees=(3,))
    join = SP2DiplomaticAction("third", "join_treaty", 3, treaty_id=ident, side="B")
    assert execute_diplomatic_action(state, join).accepted
    row = state.tables["sp2_treaties"].row(-1, named=True)
    assert row["side_a_active"] == [1, 3] and not row["is_active"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"]["is_active"][-1]
    leave = SP2DiplomaticAction("ai_fiscal_2", "leave_treaty", 2, treaty_id=ident)
    assert execute_diplomatic_action(state, leave).accepted
    assert not state.tables["sp2_treaties"]["is_active"][-1]


@pytest.mark.parametrize(
    "options",
    [
        {"treaty_type": 8, "side_a_invitees": (2,)},
        {"treaty_type": 8, "side": "B", "target_country_id": 2},
        {"treaty_type": 8, "side": "C", "target_country_id": 2},
        {"treaty_type": 7, "side": "B", "side_a_invitees": (2,)},
    ],
)
def test_malformed_or_unsupported_request_is_rejected(options):
    state = world()
    before = state.tables["sp2_treaties"]
    action = SP2DiplomaticAction("player", "create_treaty", 1, **options)
    assert not execute_diplomatic_action(state, action).accepted
    assert state.tables["sp2_treaties"].equals(before)
