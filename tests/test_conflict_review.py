"""Opt-in foreign declarations, clock separation and shared initial commitments."""

from itertools import product

import polars as pl
import pytest
from sp2.conflict_review import review_conflicts
from sp2.country_management import CONFLICT_CLOCK, PARTNERSHIP_INTERVAL
from sp2.land_objectives import offensive_opponents
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_player_notices import notices
from test_war_reactions import _world


def _review(*, score=-70.0, price=80.0, aggression=0.5, third=0.0, affinity=40.0):
    state = _world(strength=price, opposition=third, affinity=affinity, allied=False)
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(
        pl.lit(9).alias("gvt_type"), pl.lit(-1.0).alias("nuclear_ready"),
        pl.Series("military_strength", [100.0, price, 30.0]),
    )
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.lit(1).alias("unit_type_id"))
    t["sp2_unit_type_defs"] = pl.DataFrame({"id": [1], "category": [1]})
    t["sp2_relations"] = t["sp2_relations"].with_columns(pl.Series("relation", [score, third, affinity]))
    state.globals["sp2_controller_countries"]["ai_fiscal_2"] = 2
    state.globals["sp2_controllers"]["ai_fiscal_2"] = {
        "config": {"country_id": 2, "player_id": "ai_fiscal_2", "objective": "pilot"}
    }
    state.time.is_paused = False
    state.time.total_minutes = PARTNERSHIP_INTERVAL
    state.globals.update(
        sp2_ai_aggressiveness=aggression, sp2_player_id="player",
        sp2_scheduled_countries=[(2, 90.0)], sp2_pending_minutes=1200,
    )
    state.globals[CONFLICT_CLOCK] = {"2": PARTNERSHIP_INTERVAL, "3": PARTNERSHIP_INTERVAL}
    return state


@pytest.mark.parametrize("score,level,extra", list(product(
    [-59.999, -60.0, -60.001], [0.0, 0.5, 1.0], [-0.01, 0.0, 0.01],
)))
def test_strict_enemy_and_value_thresholds(score, level, extra):
    state = _review(score=score, aggression=level, price=100.0 * (1.25 - level) + extra)
    review_conflicts(state)
    assert ("sp2_wars" in state.tables) == (score < -60 and extra > 0)
    assert state.globals[CONFLICT_CLOCK] == {"2": 2 * PARTNERSHIP_INTERVAL, "3": PARTNERSHIP_INTERVAL}


@pytest.mark.parametrize("case", [
    "off", "paused", "early", "future", "unknown", "legacy", "no_turn", "grant", "owner",
    "missing", "duplicate", "nonfinite", "anarchy", "inactive", "alliance", "design", "rank",
    "level", "self", "readiness", "busy", "prior",
])
def test_ineligible_or_unobserved_opportunity_leaves_world_unchanged(case):
    state = _review()
    t, g = state.tables, state.globals
    if case == "off":
        g["sp2_foreign_management"] = False
    elif case == "paused":
        state.time.is_paused = True
    elif case == "early":
        g[CONFLICT_CLOCK]["2"] += 1
    elif case == "future":
        g["sp2_scheduled_countries"] = [(2, 91.0)]
    elif case == "unknown":
        g[CONFLICT_CLOCK]["2"] = True
    elif case == "legacy":
        del g[CONFLICT_CLOCK]
    elif case == "no_turn":
        g["sp2_scheduled_countries"] = []
    elif case == "grant":
        del g["sp2_controller_countries"]["ai_fiscal_2"]
    elif case == "owner":
        g["sp2_controller_countries"]["player"] = 3
    elif case == "missing":
        t["sp2_relations"] = t["sp2_relations"].slice(1)
    elif case == "duplicate":
        t["sp2_relations"] = t["sp2_relations"].vstack(pl.DataFrame({
            "country_a": [1], "country_b": [2], "relation": [45.0], "expected_relation": [1.0],
        }))
    elif case == "nonfinite":
        t["sp2_relations"] = t["sp2_relations"].with_columns(pl.lit(float("-inf")).alias("relation"))
    elif case == "anarchy":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(1).alias("gvt_type"))
    elif case == "inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [False, True, True]))
    elif case == "alliance":
        t["sp2_treaties"] = t["sp2_treaties"].with_columns(
            pl.lit(True).alias("is_active"), pl.Series("side_a_active", [[1, 2]]),
        )
    elif case == "design":
        t["sp2_unit_designs"] = t["sp2_unit_designs"].slice(1)
    elif case == "rank":
        t["sp2_countries"] = t["sp2_countries"].drop("military_strength")
    elif case == "level":
        del g["sp2_ai_aggressiveness"]
    elif case == "self":
        g["sp2_player_country_id"] = 2
        g["sp2_controller_countries"]["player"] = 2
    elif case == "readiness":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(None, dtype=pl.Float64).alias("nuclear_ready"))
    else:
        t["sp2_wars"] = pl.DataFrame({
            "war_id": [1], "attacking_side": [[2]], "defending_side": [[3 if case == "busy" else 1]],
            "is_active": [case == "busy"],
        })
    before = state.create_checkpoint()
    review_conflicts(state)
    assert before.table_revisions == state._table_revisions
    assert set(before.tables) == set(state.tables)
    for key, table in before.tables.items():
        assert table.equals(state.tables[key]), key
    if case in {"off", "paused", "early", "future", "unknown", "legacy", "no_turn", "grant", "owner", "self"}:
        assert state.globals == before.globals


@pytest.mark.parametrize("third,affinity,expected", [
    (-79.99, 40.0, [2]), (-80.0, 40.0, [2, 3]), (-80.0, -10.0, [2]),
    (-85.0, -10.0, [2, 3]), (-100.0, -20.01, [2]),
])
def test_each_candidate_decides_and_only_initial_attackers_receive_offensive_rights(third, affinity, expected):
    state = _review(third=third, affinity=affinity)
    review_conflicts(state)
    war, = state.tables["sp2_wars"].iter_rows(named=True)
    assert war["master_attacking"] == 2 and war["attacking_side"] == expected
    assert war["master_defending"] == 1 and war["defending_side"] == [1]
    assert war["declared_minute"] == PARTNERSHIP_INTERVAL
    assert not war["attacker_wants_peace"] and war["defender_wants_peace"]
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, True, 3 in expected]
    assert state.tables["sp2_relations"]["relation"].to_list() == [-100, -100 if 3 in expected else third, affinity]
    assert set(state.globals["sp2_war_opposition"]) == {str(cid) for cid in expected}
    assert any(n.subject == "War declared against us" for n in notices(state))
    assert not notices(state, "observer")
    if 3 not in expected:
        assert execute_military_action(state, SP2MilitaryAction("ai_fiscal_3", "join_attackers", 3, war_id=1)).accepted
    state.globals["sp2_scheduled_countries"] = [(2, 90.0), (3, 90.0)]
    assert offensive_opponents(state, 2, {1}) == {1}
    assert offensive_opponents(state, 3, {1}) == ({1} if 3 in expected else set())


def test_peace_survives_next_review_despite_minus_one_hundred_relation():
    state = _review()
    review_conflicts(state)
    assert execute_military_action(state, SP2MilitaryAction("ai_fiscal_2", "offer_peace", 2, war_id=1)).accepted
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    state.globals["sp2_scheduled_countries"] = [(2, 180.0)]
    review_conflicts(state)
    assert state.tables["sp2_wars"]["is_active"].to_list() == [False]
    assert not state.tables["sp2_countries"]["is_at_war"].any()


def test_player_is_never_recruited_even_with_a_forged_foreign_grant():
    state = _review(score=70.0, third=-90.0, affinity=-85.0)
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("cost", [100.0, 80.0, 100.0]),
    )
    state.globals["sp2_controller_countries"]["ai_fiscal_1"] = 1
    state.globals["sp2_controllers"]["ai_fiscal_1"] = {
        "config": {"country_id": 1, "player_id": "ai_fiscal_1", "objective": "pilot"}
    }
    review_conflicts(state)
    assert state.tables["sp2_wars"]["attacking_side"].to_list() == [[2]]
    assert not state.tables["sp2_countries"]["is_at_war"][0]
    assert "sp2_response_history" not in state.tables


def test_failed_second_country_grant_restores_the_first_alliance_and_every_table():
    state = _review()
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.Series("side_a_active", [[1, 2]]), pl.lit(True).alias("is_active"),
    )
    del state.globals["sp2_controller_countries"]["ai_fiscal_3"]
    before = state.create_checkpoint()
    result = execute_military_action(
        state, SP2MilitaryAction("ai_fiscal_2", "declare_war", 2, 1), initiators=(2, 3),
    )
    assert not result.accepted and result.reason == "Unavailable war participant"
    assert state._table_revisions == before.table_revisions and state.globals == before.globals
    assert set(before.tables) == set(state.tables)
    for key, table in before.tables.items():
        assert table.equals(state.tables[key]), key


def test_a_weak_invitation_cannot_supply_a_fictitious_coalition():
    state = _review(third=-95.0)
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("cost", [100.0, 80.0, 10.0]),
    )
    review_conflicts(state)
    assert state.tables["sp2_wars"]["attacking_side"].to_list() == [[2]]


def test_country_turn_order_precedes_severity_and_prevents_second_commitment():
    state = _review(third=-91.0, price=110.0)
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("cost", [100.0, 110.0, 130.0]),
    )
    state.time.total_minutes += 1440
    state.globals["sp2_scheduled_countries"] = [(3, 90.5), (2, 90.25)]
    review_conflicts(state)
    assert state.tables["sp2_wars"].select("master_attacking", "master_defending").rows() == [(2, 1)]
    assert state.globals[CONFLICT_CLOCK] == {
        "2": 2 * PARTNERSHIP_INTERVAL + 360, "3": 2 * PARTNERSHIP_INTERVAL + 720,
    }


def test_a_stale_country_turn_does_not_replay_a_declined_opportunity():
    state = _review(score=-59.0)
    review_conflicts(state)
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(pl.lit(-85.0).alias("relation"))
    state.time.total_minutes += 30 * 1440
    review_conflicts(state)
    assert "sp2_wars" not in state.tables
    state.globals["sp2_scheduled_countries"] = [(2, 180.0)]
    state.time.total_minutes = 2 * PARTNERSHIP_INTERVAL
    review_conflicts(state)
    assert state.tables["sp2_wars"].height == 1


def test_repeat_requires_recorded_recovery_then_new_hostility_and_survives_event_eviction():
    state = _review()
    review_conflicts(state)
    assert execute_military_action(state, SP2MilitaryAction("ai_fiscal_2", "offer_peace", 2, war_id=1)).accepted
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    state.globals["sp2_scheduled_countries"] = [(2, 180.0)]
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.when((pl.col("country_a") == 2) & (pl.col("country_b") == 1))
        .then(-50.0).otherwise(pl.col("relation")).alias("relation")
    )
    review_conflicts(state)
    assert state.globals["sp2_conflict_recovery"]["1:2"]["recovered"]
    state.globals["sp2_war_events"] = []
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.when((pl.col("country_a") == 2) & (pl.col("country_b") == 1))
        .then(-70.0).otherwise(pl.col("relation")).alias("relation")
    )
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    state.globals["sp2_scheduled_countries"] = [(2, 270.0)]
    review_conflicts(state)
    assert state.tables["sp2_wars"]["is_active"].to_list() == [False, True]


def test_new_settlement_resets_recovery_memory():
    from sp2.conflict_review import _evidence, _past_opponents
    state = _review()
    state.tables["sp2_wars"] = pl.DataFrame({
        "war_id": [1, 2], "attacking_side": [[2], [2]], "defending_side": [[1], [1]],
        "master_attacking": [2, 2], "master_defending": [1, 1], "is_active": [False, False],
    })
    state.globals["sp2_conflict_recovery"] = {"1:2": {"war_id": 1, "minute": 1, "recovered": True}}
    state.globals["sp2_war_events"] = [{"war_id": 2, "country": 2, "other": 1, "kind": "settled", "minute": 2}]
    assert (2, 1) in _past_opponents(state, _evidence(state, {2}))
    assert state.globals["sp2_conflict_recovery"]["1:2"]["war_id"] == 2


@pytest.mark.parametrize(("ally_value", "expected"), [(60.0, False), (5.0, True)])
def test_foreign_attacker_accounts_for_opposing_alliance_after_recruitment(ally_value, expected):
    state = _review(price=80.0, third=-95.0)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.Series("side_a_active", [[1, 3]]), pl.lit(True).alias("is_active"),
    )
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("cost", [100.0, 80.0, ally_value]),
    )
    before = state.tables["sp2_countries"]
    review_conflicts(state)
    assert ("sp2_wars" in state.tables) is expected
    if not expected:
        assert state.tables["sp2_countries"].equals(before)
        assert not state.globals.get("sp2_war_events")


@pytest.mark.parametrize(("forecast", "border", "expected"), [
    (15.0, False, False), (-40.0, False, False), (-40.1, False, True),
    (15.0, True, True), (None, False, False),
])
def test_distant_observer_shock_requires_long_term_hostility(forecast, border, expected):
    state = _review(score=-95.0)
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(0.0).alias("history_modifier"),
        pl.lit(forecast, dtype=pl.Float64).alias("expected_relation"),
    )
    if border:
        state.tables.update(
            sp2_territories=pl.DataFrame({"id": [10, 20], "country_id": [1, 2]}),
            sp2_regions=pl.DataFrame({"id": [10, 20], "node_index": [101, 102]}),
            sp2_region_adjacency=pl.DataFrame({"source_id": [101], "target_id": [102]}),
        )
    review_conflicts(state)
    assert ("sp2_wars" in state.tables) is expected


def test_defense_of_an_ally_retains_priority_despite_distant_observer_rule():
    from sp2.conflict_review import _evidence, _requests

    state = _review(score=-95.0)
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(0.0).alias("history_modifier"), pl.lit(35.0).alias("expected_relation"),
    )
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit(True).alias("is_active"),
    )
    state.tables["sp2_wars"] = pl.DataFrame({
        "war_id": [1], "attacking_side": [[1]], "defending_side": [[3]], "is_active": [True],
    })
    review = _evidence(state, {2})
    assert _requests(state, review, set(), {2}) == [(0, -95.0, 2, 1)]


@pytest.mark.parametrize(("forecast", "expected"), [(25.0, [2]), (-55.0, [2, 3])])
def test_co_initiator_needs_its_own_interest_in_the_conflict(forecast, expected):
    state = _review(third=-95.0)
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(0.0).alias("history_modifier"),
        pl.Series("expected_relation", [-65.0, forecast, 40.0]),
    )
    review_conflicts(state)
    assert state.tables["sp2_wars"]["attacking_side"].to_list() == [expected]
