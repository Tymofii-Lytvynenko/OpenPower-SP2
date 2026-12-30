"""Resource shortages can prompt foreign offers without committing a human participant."""

import polars as pl
import pytest
from sp2 import economic_cooperation
from sp2.country_management import PARTNERSHIP_INTERVAL
from sp2.open_membership import review_membership
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_PARTNERSHIP,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from test_open_membership import public_world


def shortage(*, rank=3, relation=30.0, partner=1, supply=0.0, imports=0.0, exports=0.0):
    state = public_world(TREATY_ECONOMIC_PARTNERSHIP, rank=rank)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    state.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [partner], "country_b": [2], "relation": [relation],
    })
    state.tables["sp2_country_resources"] = pl.DataFrame({
        "id": [1, 2, 3],
        **{f"{prefix}_{suffix}": values for prefix in SP2_RESOURCE_PREFIXES for suffix, values in (
            ("export_desired", [200.0, supply, 200.0]), ("import_desired", [99.0] * 3),
            ("import", [0.0, imports, 0.0]), ("export", [0.0, exports, 0.0]),
        )},
    })
    return state


@pytest.mark.parametrize("rank,private", [(100, True), (101, False)])
def test_player_decides_and_refusal_persists(rank, private):
    state = shortage(rank=rank, supply=100.0, exports=75.0)
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_active"] == [2] and row["side_a_pending"] == [1]
    assert row["is_private"] == private and not row["is_active"]
    assert not state.globals.get("sp2_player_proposals")
    action = SP2DiplomaticAction("owner", "leave_treaty", 1, treaty_id=row["treaty_id"])
    assert execute_diplomatic_action(state, action).accepted
    before = state.tables["sp2_treaties"].clone()
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(before)


@pytest.mark.parametrize("case", [
    "duplicate", "missing", "ambiguous", "nonfinite", "negative", "bad_id", "war",
    "unfunded", "inactive", "off", "paused", "legacy", "grant", "partner_grant",
])
def test_no_offer_on_incomplete_evidence_or_missing_authority(case):
    state = shortage(partner=3)
    tables = state.tables
    ledger = tables["sp2_country_resources"]
    if case == "duplicate":
        tables["sp2_country_resources"] = pl.concat([ledger, ledger])
    elif case == "missing":
        tables["sp2_country_resources"] = ledger.drop("cereals_export")
    elif case == "bad_id":
        tables["sp2_country_resources"] = ledger.cast({"id": pl.String})
    elif case == "ambiguous":
        tables["sp2_relations"] = tables["sp2_relations"].vstack(pl.DataFrame({
            "country_a": [2], "country_b": [3], "relation": [50.0],
        }))
    elif case in {"nonfinite", "negative"}:
        value = float("nan") if case == "nonfinite" else -1.0
        tables["sp2_country_resources"] = ledger.with_columns(pl.lit(value).alias("meat_import"))
    elif case == "war":
        tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[3]], "defending_side": [[2]]})
    elif case == "unfunded":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns(
            pl.Series("budget_revenue_tax", [100e6, 100e6, 60e6 - 1])
        )
    elif case == "inactive":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns((pl.col("id") != 3).alias("activated"))
    elif case == "off":
        state.globals["sp2_foreign_management"] = False
    elif case == "paused":
        state.time.is_paused = True
    elif case == "legacy":
        del state.globals["sp2_next_membership_review"]
    else:
        del state.globals["sp2_controller_countries"]["ai_fiscal_2" if case == "grant" else "ai_fiscal_3"]
    review_membership(state)
    assert state.tables["sp2_treaties"].is_empty()


@pytest.mark.parametrize("terms", [{"relation": 20.0}, {"supply": 100.0}, {"imports": 100.0}])
def test_requires_good_relations_and_shortage_after_trade(terms):
    state = shortage(**terms)
    review_membership(state)
    assert state.tables["sp2_treaties"].is_empty()


@pytest.mark.parametrize("reverse", [True, False])
def test_only_one_commitment_and_prefer_stronger_relation(reverse):
    state = shortage()
    ties = pl.DataFrame({"country_a": [1, 3], "country_b": [2, 2], "relation": [30.0, 50.0]})
    state.tables["sp2_relations"] = ties.reverse() if reverse else ties
    review_membership(state)
    treaties = state.tables["sp2_treaties"]
    assert treaties["side_a_active"].to_list() == [[2, 3]]
    assert treaties["is_active"].item()
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(treaties)


def test_public_entry_takes_priority_over_sponsoring_an_offer():
    state = public_world(relation=60.0)
    state.tables["sp2_country_resources"] = shortage().tables["sp2_country_resources"]
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1, 3, 2]]


def test_failed_consent_rolls_back_offer(monkeypatch):
    state = shortage(partner=3)
    before = state.tables["sp2_treaties"].clone()
    revisions = state._table_revisions.copy()
    calls = []

    def reject(game, action):
        calls.append(action.action_type)
        if action.action_type == "join_treaty":
            return SP2DiplomaticActionResult(False, "declined by host")
        return execute_diplomatic_action(game, action)

    monkeypatch.setattr(economic_cooperation, "execute_diplomatic_action", reject)
    review_membership(state)
    assert calls == ["create_treaty", "join_treaty"]
    assert state.tables["sp2_treaties"].equals(before)
    assert state._table_revisions == revisions
    assert state.globals["sp2_next_membership_review"] == 2 * PARTNERSHIP_INTERVAL
