"""Foreign war intervention on a country turn, after the initial declaration."""

from dataclasses import replace

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.reserve_planner import pending_deployments
from sp2.systems.sp2_military import (
    _join_defense,
    execute_military_action,
)
from sp2.war_positions import Position
from sp2.war_procurement import wartime_orders
from sp2.war_reactions import scheduled_interventions
from test_reserve_planner import ORDER, managed
from test_war_procurement import belligerent
from test_war_reactions import _declare, _world


def late_defense():
    state = _world(opposition=0.0)
    state.time.total_minutes = 0
    assert _declare(state) == [2]
    assert state.globals["sp2_war_opposition"] == {"1": 100.0}
    state.time.total_minutes = 1440
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(3, 1.0)]
    relations = state.tables["sp2_relations"]
    state.update_table("sp2_relations", relations.with_columns(pl.Series("relation", [-100.0, -80.0, 31.0])))
    return state


def test_new_support_is_committed_once_without_changing_principals_or_consent():
    state = late_defense()
    assert _join_defense(state) == [Position("ai_fiscal_3", 3, 1, False)]
    war = state.tables["sp2_wars"].row(0, named=True)
    assert (war["master_attacking"], war["master_defending"]) == (1, 2)
    assert war["defending_side"] == [2, 3]
    assert not war["attacker_wants_peace"] and war["defender_wants_peace"]
    assert state.tables["sp2_relations"]["relation"].to_list() == [-100.0, -100.0, 31.0]
    assert state.tables["sp2_relations"]["expected_relation"].to_list() == [-100.0, -100.0, 3.0]
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True] * 3
    assert state.globals["sp2_war_opposition"] == {"1": 100.0, "3": 100.0}
    assert not _join_defense(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["joined_defense"]


@pytest.mark.parametrize("case", [
    "manual", "disabled", "missing_grant", "paused", "different_turn", "future_turn", "before_war",
    "settled", "legacy", "no_date", "inactive", "unknown_side", "overlap", "missing_price",
    "duplicate_pair", "missing_relation", "no_strength", "invalid_strength", "below_threshold",
])
def test_invalid_data_or_no_decision_preserves_the_entire_war(case):
    state = late_defense()
    t = state.tables
    g = state.globals
    if case == "manual":
        g["sp2_player_country_id"] = 3
    elif case == "disabled":
        g["sp2_foreign_management"] = False
    elif case == "missing_grant":
        del g["sp2_controller_countries"]["ai_fiscal_3"]
    elif case == "paused":
        state.time.is_paused = True
    elif case in ("different_turn", "future_turn"):
        g["sp2_scheduled_countries"] = [(2, 1)] if case == "different_turn" else [(3, 2)]
    elif case == "before_war":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(1441).alias("declared_minute"))
    elif case == "settled":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    elif case == "legacy":
        del g["sp2_war_opposition"]
    elif case == "no_date":
        t["sp2_wars"] = t["sp2_wars"].drop("declared_minute")
    elif case == "inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [True, True, False]))
    elif case in ("unknown_side", "overlap"):
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.Series("attacking_side", [[1, 4 if case == "unknown_side" else 2]]))
    elif case == "missing_price":
        del t["sp2_unit_designs"]
    elif case == "duplicate_pair":
        t["sp2_relations"] = pl.concat([t["sp2_relations"], t["sp2_relations"].tail(1)])
    elif case == "missing_relation":
        t["sp2_relations"] = t["sp2_relations"].head(2)
    else:
        g["sp2_war_opposition"]["1"] = {"no_strength": None, "invalid_strength": float("nan"), "below_threshold": 62.5}[case]
    before = state.create_checkpoint()
    assert not _join_defense(state)
    assert t.keys() == before.tables.keys() and all(t[name].equals(df) for name, df in before.tables.items())
    assert state._table_revisions == before.table_revisions
    assert "sp2_response_history" not in state.tables


def coalition(first, second):
    state = late_defense()
    t = state.tables
    t["sp2_countries"] = pl.concat([
        t["sp2_countries"], t["sp2_countries"].tail(1).with_columns(pl.lit(4, dtype=pl.Int64).alias("id")),
    ])
    t["sp2_wars"] = t["sp2_wars"].with_columns(pl.Series("attacking_side", [[4, 1]]))
    t["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 2, 4], "country_b": [3, 3, 3], "relation": [float(first), 31.0, float(second)],
    })
    return state


@settings(max_examples=120, deadline=None, derandomize=True)
@given(
    st.integers(-100, -60), st.integers(-100, -60),
    st.integers(0, 125), st.integers(0, 200),
)
def test_two_attacker_mean_and_combined_strength(first, second, other, opposition):
    state = coalition(first, second)
    state.globals["sp2_war_opposition"]["1"] = float(opposition)
    values = {1: 100.0, 2: 100.0, 3: 30.0, 4: float(other)}
    decision = scheduled_interventions(state, values)
    # At default aggression the strict strength threshold is exactly 5/8.
    assert bool(decision) == (first + second <= -160 and opposition * 8 > (100 + other) * 5)
    assert scheduled_interventions(state, values) == decision


def test_coalition_uses_both_pairs_and_only_harms_the_opposing_side():
    state = coalition(-60, -100)
    t = state.tables
    assert _join_defense(state)
    assert t["sp2_relations"]["relation"].to_list() == [-100.0, 31.0, -100.0]
    other = coalition(-100, -100)
    other.tables["sp2_relations"] = other.tables["sp2_relations"].head(2)
    assert not _join_defense(other)


def test_membership_without_a_new_entry_does_not_reauthorize_purchases():
    state = belligerent()
    t = state.tables
    t["sp2_wars"] = t["sp2_wars"].with_columns(
        pl.Series("attacking_side", [[1]]), pl.Series("defending_side", [[3, 2]]),
        pl.lit(1).alias("master_attacking"), pl.lit(3).alias("master_defending"),
    )
    assert not list(wartime_orders(state))
    entry = Position("ai_fiscal_2", 2, 1, False)
    order, = wartime_orders(state, (entry,))
    assert (order.actor, order.qty) == (2, 50)
    assert not list(wartime_orders(state))


def test_current_entries_can_recall_listings_but_cannot_impersonate_the_player():
    state = managed()
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [1]})
    entries = (Position(ORDER.player_id, 1, 1, False),)
    assert not execute_military_action(state, ORDER, defense_entries=entries).accepted
    countries = state.tables["sp2_countries"]
    state.tables["sp2_countries"] = pl.concat([
        countries, countries.tail(1).with_columns(pl.lit(3, dtype=countries.schema["id"]).alias("id")),
    ])
    state.tables["sp2_wars"] = pl.DataFrame({
        "war_id": [1], "is_active": [True], "declared_minute": [0],
        "master_attacking": [2], "master_defending": [3], "attacking_side": [[2]], "defending_side": [[1, 3]],
    })
    assert not execute_military_action(state, ORDER).accepted
    assert not execute_military_action(state, replace(ORDER, player_id="human"), defense_entries=entries).accepted
    assert (ORDER.player_id, 1, 1) in pending_deployments(state, defense_entries=entries)
    assert execute_military_action(state, ORDER, defense_entries=entries).accepted
    assert state.tables["sp2_selling_units"].is_empty()
