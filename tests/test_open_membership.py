"""Voluntary membership follows public terms and does not answer invitations."""

import polars as pl
import pytest
from sp2.country_management import PARTNERSHIP_INTERVAL, validate_management
from sp2.open_membership import review_membership
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_RESEARCH_PARTNERSHIP,
)
from sp2.treaty_finance import annual_transfers
from test_development_cooperation import world


def public_world(kind=TREATY_COMMON_MARKET, relation=0.0, rank=3, human=1, **changes):
    state = world(human=human)
    state.time.total_minutes = PARTNERSHIP_INTERVAL
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("economic_rank", [1, rank, 2])
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 3],
            "country_b": [2, 2],
            "relation": [relation, relation],
        }
    )
    row = {
        "treaty_id": 6,
        "treaty_type": kind,
        "is_active": True,
        "is_private": False,
        "side_a_active": [1, 3],
        "side_b_active": [],
        "side_a_originals": [1, 3],
        "side_b_originals": [],
        "side_a_pending": [],
        "side_b_pending": [],
        "side_a_suspended": [],
        "side_b_suspended": [],
        "pressure_members": [],
        "eligible_countries": [1, 2, 3],
        "conditions": [0] * 6,
        "cost_country_ids": [1, 3],
        "country_costs": [60e6, 60e6],
        **changes,
    }
    state.tables["sp2_treaties"] = pl.DataFrame([row])
    return state


@pytest.mark.parametrize(
    "kind,score,withdraw",
    [
        (TREATY_ECONOMIC_PARTNERSHIP, -40.0, True),
        (TREATY_ECONOMIC_PARTNERSHIP, -39.99, False),
        (TREATY_HUMAN_DEV_COLLAB, -40.0, True),
        (TREATY_HUMAN_DEV_COLLAB, -39.99, False),
        (TREATY_COMMON_MARKET, -20.0, False),
        (TREATY_COMMON_MARKET, -20.01, True),
    ],
)
def test_membership_reconsidered_without_applying_new_entrant_checks(
    kind, score, withdraw
):
    state = public_world(kind, is_private=True, name="Cooperation")
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [3], "country_b": [1], "relation": [score]}
    )
    review_membership(state)
    (row,) = state.tables["sp2_treaties"].iter_rows(named=True)
    assert row["is_active"] is not withdraw
    assert row["side_a_active"] == ([1] if withdraw else [1, 3])
    if withdraw:
        assert state.tables["sp2_response_history"].select(
            "responder_country", "outcome"
        ).rows() == [(3, "withdraw")]
        assert row["country_costs"] is None
    else:
        assert "sp2_response_history" not in state.tables


@pytest.mark.parametrize(
    "kind,score,leaving",
    [
        (TREATY_COMMON_MARKET, -30.0, False),
        (TREATY_ECONOMIC_PARTNERSHIP, -80.0, False),
        (TREATY_ECONOMIC_PARTNERSHIP, -80.01, True),
        (TREATY_HUMAN_DEV_COLLAB, -80.01, True),
    ],
)
def test_existing_membership_considers_the_mean_and_only_applicable_vetoes(
    kind, score, leaving
):
    state = public_world(kind, side_a_active=[1, 2, 3], side_a_originals=[1, 2, 3])
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 1, 2],
            "country_b": [2, 3, 3],
            "relation": [score, 70.0, 70.0],
        }
    )
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == (
        [[1, 3]] if leaving else [[1, 2, 3]]
    )


@pytest.mark.parametrize(
    "case", ["incomplete", "duplicate", "pressure_unknown", "pressure", "out_of_range"]
)
def test_incomplete_evidence_and_sufficient_sponsorship_keep_the_partnership(case):
    state = public_world(
        TREATY_ECONOMIC_PARTNERSHIP,
        is_private=True,
        pressure_members=[2] if "pressure" in case else [],
    )
    if case == "pressure":
        state.tables["sp2_units"] = pl.DataFrame(
            {"owner_id": [2, 3], "design_id": [5, 5], "qty": [3, 1]}
        )
        state.tables["sp2_unit_designs"] = pl.DataFrame(
            {"design_id": [5], "cost": [50.0]}
        )
    if case != "incomplete":
        state.tables["sp2_relations"] = pl.DataFrame(
            {
                "country_a": [3],
                "country_b": [1],
                "relation": [-101.0 if case == "out_of_range" else -50.0],
            }
        )
    if case == "duplicate":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].vstack(
            pl.DataFrame({"country_a": [1], "country_b": [3], "relation": [10.0]})
        )
    before = state.tables["sp2_treaties"]
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(before)


@pytest.mark.parametrize(
    "kind,below,at_or_above",
    [
        # SDK HandleCommonMarketOffer requires mean >= c_fRelationsGood (20.0).
        (TREATY_COMMON_MARKET, 19.9, 20.0),
        # SDK HandleEconomicPartnershipOffer refuses when mean <= -40.0.
        (TREATY_ECONOMIC_PARTNERSHIP, -40.0, -39.9),
    ],
)
def test_sdk_relation_threshold_and_real_fee(kind, below, at_or_above):
    state = public_world(kind, below)
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3]]
    assert state.globals["sp2_next_membership_review"] == 2 * PARTNERSHIP_INTERVAL
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(at_or_above).alias("relation")
    )
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3]]
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    treaties = state.tables["sp2_treaties"]
    assert treaties["side_a_active"].to_list() == [[1, 3, 2]]
    assert treaties["side_a_originals"].to_list() == [[1, 3]]
    assert treaties["country_costs"].item() is None
    charged = annual_transfers(state.tables["sp2_countries"], treaties, [0.0] * 3)
    assert charged["budget_expense_diplomacy"][1] == pytest.approx(130e6 / 3)


def test_research_partnership_uses_sdk_higher_rank_ratio():
    # Rank 1 has zero higher-ranked members (better == 0), so SDK HandleResearchPartnershipOffer refuses.
    top_ranked = public_world(TREATY_RESEARCH_PARTNERSHIP, 80.0, rank=1)
    review_membership(top_ranked)
    assert top_ranked.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3]]

    # Rank 3 sees 2/2 higher-ranked members (ratio 1.0 >= 0.5), so it joins even at neutral relations.
    lower_ranked = public_world(TREATY_RESEARCH_PARTNERSHIP, 0.0, rank=3)
    review_membership(lower_ranked)
    assert lower_ranked.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3, 2]]


def test_economic_partnership_rejects_hatred_veto_despite_positive_mean():
    state = public_world(TREATY_ECONOMIC_PARTNERSHIP)
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 3],
            "country_b": [2, 2],
            "relation": [-80.1, 90.0],
        }
    )
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3]]


@pytest.mark.parametrize(
    "fields",
    [
        {"human": 2},
        {"is_private": True},
        {"is_active": False},
        {"side_a_suspended": [2]},
        {"side_a_pending": [2]},
        {"side_a_originals": [1, 2, 3]},
        {"pressure_members": [2]},
        {"eligible_countries": [1, 3]},
        {"relation": float("nan")},
        {"conditions": [0, 0, 0, 0, 3, 0]},
    ],
)
def test_no_entry(fields):
    state = public_world(**{"relation": 30.0, **fields})
    before = state.tables["sp2_treaties"]
    review_membership(state)
    assert before.equals(state.tables["sp2_treaties"])


@pytest.mark.parametrize(
    "case", ["paused", "off", "legacy", "grant", "owner", "unfunded", "war", "missing"]
)
def test_safeguards(case):
    state = public_world(relation=30.0)
    before = state.tables["sp2_treaties"]
    if case == "paused":
        state.time.is_paused = True
    elif case == "off":
        state.globals["sp2_foreign_management"] = False
    elif case == "legacy":
        del state.globals["sp2_next_membership_review"]
    elif case == "grant":
        state.globals["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif case == "owner":
        state.globals["sp2_controller_countries"]["owner"] = 2
    elif case == "unfunded":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(42e6).alias("budget_revenue_tax")
        )
    elif case == "war":
        state.tables["sp2_wars"] = pl.DataFrame(
            {"attacking_side": [[1]], "defending_side": [[2]]}
        )
    else:
        state.tables["sp2_relations"] = state.tables["sp2_relations"].head(1)
    review_membership(state)
    assert before.equals(state.tables["sp2_treaties"])


@pytest.mark.parametrize("invalid", [True, -1, 0.5, PARTNERSHIP_INTERVAL + 1])
def test_reject_invalid_membership_cursor(invalid):
    state = world()
    state.globals["sp2_next_membership_review"] = invalid
    with pytest.raises(ValueError, match="membership"):
        validate_management(state)
