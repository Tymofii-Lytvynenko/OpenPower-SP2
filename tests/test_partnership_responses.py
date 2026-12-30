"""Managed replies to original single-side invitations."""

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.treaty_finance import market_refusal, research_refusal
from sp2.treaty_responses import review_treaty_invitations
from test_player_notices import notices
from test_treaty_finance import countries
from test_treaty_responses import world


def invite(kind, *, revenue=1e9, relation=30.0, rank=2, private=False, invitees=(2,)):
    state = world()
    # The shared fixture starts with an older side B economic invitation.
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    state.globals["sp2_player_proposals"] = []
    state.tables["sp2_countries"] = countries().with_columns(
        pl.Series("economic_rank", [1, rank, 3]),
        pl.lit(revenue).alias("budget_revenue_tax"),
        pl.lit(0.0).alias("budget_revenue_imf"),
        pl.lit(0.0).alias("budget_revenue_tourism"),
        pl.lit(0.0).alias("budget_revenue_exports"),
        pl.lit(0.0).alias("budget_expense_diplomacy"),
    )
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(relation).alias("relation")
    )
    order = SP2DiplomaticAction(
        "player", "create_treaty", 1, treaty_type=kind, side_a_invitees=invitees, is_private=private
    )
    result = execute_diplomatic_action(state, order)
    assert result.accepted, result.reason
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state, order


@pytest.mark.parametrize(
    ("kind", "options", "expected"),
    [
        (14, {"revenue": 2e8}, "reject"),
        (14, {"revenue": 2e8 + 1}, "accept"),
        (7, {"relation": 19.99}, "reject"),
        (7, {"relation": 20.0}, "accept"),
        (7, {"revenue": 1e8}, "reject"),
        (15, {"rank": 1}, "reject"),
        (15, {"rank": 2}, "accept"),
        (15, {"revenue": 1e8}, "reject"),
    ],
)
def test_response_is_logged_once_without_player_budget_mutation(
    kind, options, expected
):
    state, _ = invite(kind, **options)
    countries_before = state.tables["sp2_countries"]
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == [expected]
    assert not state.globals["sp2_player_proposals"]
    assert countries_before.equals(state.tables["sp2_countries"])


@pytest.mark.parametrize(
    ("kind", "field"),
    [(11, "economic_rank"), (11, "budget_revenue_tax"), (7, "budget_expense_security"), (15, "economic_rank"), (14, "budget_revenue_imf")],
)
def test_unknown_observations_keep_invitation_pending(kind, field):
    state, _ = invite(kind)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(field)
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.globals["sp2_player_proposals"]
    assert before.equals(state.tables["sp2_treaties"])
    assert "sp2_response_history" not in state.tables


def test_market_requires_at_least_one_new_partner():
    state, order = invite(7)
    review_treaty_invitations(state)
    # Model an existing larger market. A second identical member set
    # would already be rejected at creation, before the invitee can reply.
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.when(pl.col("treaty_type") == 7)
        .then(pl.lit([1, 2, 3]))
        .otherwise(pl.col("side_a_active"))
        .alias("side_a_active")
    )
    second = execute_diplomatic_action(state, order)
    assert second.accepted, second.reason
    state.globals["sp2_player_proposals"] = [second.treaty_id]
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == [
        "accept",
        "reject",
    ]


def test_sdk_thresholds_and_research_war_exception():
    assert market_refusal((99, 125), [15.0], 0.5) is None
    assert market_refusal((99, 125.01), [15.0], 0.5) is not None
    assert research_refusal((99, 111), [20.0], 0, 1, 0, False) is not None
    assert research_refusal((99, 111), [20.0], 0, 1, 0, True) is None
    assert research_refusal((99, 99), [0.0] * 5, 0, 2, 0, False) is not None
    assert research_refusal((99, 99), [8.0] * 5, 0, 2, 0, False) is None
    assert research_refusal((99, 99), [80.0], 0, 0, 3, True) is not None


def test_refusal_message_survives_legacy_history_and_is_private():
    state, _ = invite(14, revenue=1e8)
    from sp2.response_history import append_response

    append_response(
        state, player=1, responder=2, kind="trade", proposal=42, outcome="accept"
    )
    state.tables["sp2_response_history"] = state.tables["sp2_response_history"].drop(
        "proposal_name", "refusal"
    )
    review_treaty_invitations(state)
    history = state.tables["sp2_response_history"]
    assert history["refusal"].to_list() == [None, "surplus"]
    visible = {item.key: item.message for item in notices(state)}
    assert "No budget surplus" in visible["response.2"]
    assert history["proposal_name"][1] in visible["response.2"]
    assert "No budget surplus" not in visible["response.1"]
    assert not any(
        item.key.startswith("response.") for item in notices(state, "observer")
    )


@pytest.mark.parametrize("kind", [6, 13])
@pytest.mark.parametrize(
    ("first", "second", "outcome"),
    [
        (-40.0, -40.0, "reject"),
        (-39.99, -40.0, "accept"),
        (80.0, -80.0, "accept"),
        (99.0, -80.01, "reject"),
    ],
)
def test_cooperation_checks_mean_and_worst_partner_without_budget(kind, first, second, outcome):
    state, _ = invite(kind, invitees=(2, 3))
    state.tables["sp2_countries"] = state.tables["sp2_countries"].select("id", "activated")
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [first, second]}
    )
    review_treaty_invitations(state)
    history = state.tables["sp2_response_history"]
    assert history["outcome"].to_list() == [outcome]
    assert history["refusal"].item() == ("relations" if outcome == "reject" else None)


@pytest.mark.parametrize(
    ("revenue", "outside", "reason"),
    [(2e8, 40.0, None), (2e8 - 1, 0.0, "upkeep"), (2e8, 40.01, "friends")],
)
def test_noble_cause_checks_countries_outside_the_proposal(revenue, outside, reason):
    state, _ = invite(17, revenue=revenue)
    review_treaty_invitations(state)
    if reason != "upkeep":
        assert "sp2_response_history" not in state.tables
        assert state.globals["sp2_player_proposals"]
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [10.0, outside]}
    )
    review_treaty_invitations(state)
    history = state.tables["sp2_response_history"]
    assert history["refusal"].to_list() == [reason]
    assert history["outcome"].item() == ("reject" if reason else "accept")


@pytest.mark.parametrize(
    ("kind", "relation", "strength", "revenue", "reason"),
    [
        (17, 20.0, 1, 2e8, "friends"),
        (17, 20.0, 2, 2e8, None),
        (17, 20.0, 2, 1e8, "upkeep"),
        (11, 50.0, 1, 2e8, None),
        (11, 49.99, 1, 2e8, "relations"),
        (6, -50.0, 1, 1e8, "relations"),
        (13, -50.0, 2, 1e8, None),
    ],
)
def test_sponsor_strength_changes_only_the_applicable_threshold(
    kind, relation, strength, revenue, reason
):
    state, _ = invite(kind, private=True, relation=relation, revenue=revenue)
    state.globals["sp2_controller_countries"]["third"] = 3
    ident = state.globals["sp2_player_proposals"][0]
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("third", "sponsor_treaty", 3, treaty_id=ident)
    ).accepted
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [relation, 41.0]}
    )
    review_treaty_invitations(state)
    assert "sp2_response_history" not in state.tables
    state.tables["sp2_units"] = pl.DataFrame(
        {"owner_id": [2, 3], "design_id": [1, 1], "qty": [1, strength]}
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [1], "cost": [1.0]})
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["refusal"].to_list() == [reason]


@pytest.mark.parametrize("reverse", [False, True])
def test_ambiguous_relation_cannot_authorize_a_deal_by_row_order(reverse):
    state, _ = invite(11, private=True)
    observations = pl.DataFrame(
        {"country_a": [1, 2, 1], "country_b": [2, 1, 3], "relation": [2.0, 90.0, 41.0]}
    )
    state.tables["sp2_relations"] = observations.reverse() if reverse else observations
    review_treaty_invitations(state)
    assert state.globals["sp2_player_proposals"]
    assert "sp2_response_history" not in state.tables
    state.tables["sp2_relations"] = observations.tail(2)
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["accept"]
