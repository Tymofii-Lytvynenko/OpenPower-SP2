"""Regression tests for dynamic military_rank, comparison guards, and diplomatic AI."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.diplomatic_pilot import (
    DiplomaticProfile,
    enable_diplomatic,
)
from sp2.pilot import Profile, enable
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_CULTURAL_EXCHANGES,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_WAR,
    SP2DiplomacySystem,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.shared.state import GameState

from sp2_importer.comparison import require_diplomatic_comparison_inputs


def test_dynamic_military_rank_drives_treaty_condition_reevaluation() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "gdp_value": [100.0, 100.0, 100.0],
                    "economic_health": [0.8, 0.8, 0.8],
                    "gvt_stability": [0.8, 0.8, 0.8],
                    "gvt_approval": [0.8, 0.8, 0.8],
                    "corruption_level": [0.1, 0.1, 0.1],
                    "gvt_type": [9, 9, 9],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {"design_id": [10, 20], "cost": [100.0, 50.0]}
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2, 3],
                    "owner_id": [1, 2, 3],
                    "qty": [10, 8, 2],
                    "design_id": [10, 10, 20],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "treaty_type": [TREATY_ECONOMIC_PARTNERSHIP],
                    "is_active": [True],
                    "is_private": [False],
                    "side_a_active": [[1]],
                    "side_b_active": [[2]],
                    "side_a_suspended": [[]],
                    "side_b_suspended": [[]],
                    # Slot 1 = Top10 (1): all 3 countries are in top 10 initially
                    "conditions": [[0, 1, 0, 0, 0, 0]],
                    "eligible_countries": [[1, 2, 3]],
                }
            ),
        },
        globals={"sp2_scheduled_countries": [(1, 1.0)], "sp2_game_time_days": 1.0},
    )

    rankings = SP2RankingsSystem()
    rankings.update(state, 1.0)
    c = state.tables["sp2_countries"].sort("id")
    assert c["military_strength"].to_list() == [1000.0, 800.0, 100.0]
    assert c["military_rank"].to_list() == [1, 2, 3]

    # Country 2 loses all units and becomes inactive -> military_rank drops, treaty suspends it.
    state.update_table(
        "sp2_units",
        pl.DataFrame({"unit_id": [1, 3], "owner_id": [1, 3], "qty": [10, 2], "design_id": [10, 20]}),
    )
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 2).then(False).otherwise(pl.col("activated")).alias("activated")
        ),
    )
    rankings.update(state, 1.0)
    c2 = state.tables["sp2_countries"].sort("id")
    assert c2["military_strength"].to_list() == [1000.0, 0.0, 100.0]
    assert c2["military_rank"].to_list() == [1, 3, 2]

    dip = SP2DiplomacySystem()
    dip.update(state, 1.0)
    t = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(t["side_b_active"]) == []
    assert list(t["side_b_suspended"]) == [2]
    assert bool(t["is_active"]) is False


def test_require_diplomatic_comparison_inputs_prevents_silent_noop() -> None:
    rels_no_hist = pl.DataFrame({"country_a": [1], "country_b": [2], "relation": [10.0]})
    with pytest.raises(ValueError, match="history_modifier"):
        require_diplomatic_comparison_inputs(rels_no_hist)

    rels_no_exp = rels_no_hist.with_columns(pl.lit(5.0).alias("history_modifier"))
    require_diplomatic_comparison_inputs(rels_no_exp)
    with pytest.raises(ValueError, match="expected_relation"):
        require_diplomatic_comparison_inputs(rels_no_exp, require_expected=True)

    terr_no_geo = pl.DataFrame({"id": [1], "country_id": [1]})
    with pytest.raises(ValueError, match="geographic metadata"):
        require_diplomatic_comparison_inputs(rels_no_exp, territories=terr_no_geo, require_geography=True)

    terr_ok = terr_no_geo.with_columns(
        pl.lit(2).alias("continent_id"), pl.lit(1).alias("geo_group_id")
    )
    require_diplomatic_comparison_inputs(rels_no_exp, territories=terr_ok, require_geography=True)


def test_diplomatic_profile_rejects_restricted_categories() -> None:
    for forbidden in (TREATY_WAR, TREATY_ALLIANCE, TREATY_ECONOMIC_EMBARGO):
        with pytest.raises(ValueError, match="allowlist"):
            DiplomaticProfile(allowed_treaty_types=(forbidden,))


def _multi_country_state() -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "available_money": [500.0, 500.0, 500.0],
                    "budget_revenue_tax": [100.0, 100.0, 100.0],
                    "economic_health": [0.4, 0.5, 0.6],
                    "human_development": [0.5, 0.7, 0.8],
                    "gvt_approval": [0.6, 0.6, 0.6],
                    "gvt_stability": [0.7, 0.7, 0.7],
                    "gvt_type": [9, 9, 9],
                    "budget_expense_ratio_research": [0.4, 0.5, 0.6],
                    "ai_individualism": [0.3, 0.4, 0.5],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [20.0, -60.0, 15.0],
                    "expected_relation": [20.0, -60.0, 15.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [10],
                    "name": ["Old Embargo"],
                    "treaty_type": [TREATY_ECONOMIC_EMBARGO],
                    "is_active": [True],
                    "is_private": [False],
                    "side_a_active": [[1]],
                    "side_b_active": [[3]],
                    "side_b_pending": [[]],
                    "side_a_originals": [[1]],
                    "side_b_originals": [[3]],
                    "pressure_members": [[]],
                    "conditions": [[0, 0, 0, 0, 0, 0]],
                }
            ),
        },
        globals={
            "sp2_controller_countries": {
                "pilot1": 1,
                "dip1": 1,
                "dip2": 2,
                "dip3": 3,
            },
            "sp2_game_time_days": 1.0,
        },
    )


def test_diplomatic_ai_proposes_accepts_declines_deescalates_and_coexists_with_fiscal() -> None:
    state = _multi_country_state()
    # Country 1 runs BOTH fiscal pilot and diplomatic pilot simultaneously.
    enable(state, "pilot1", 1, Profile(), interval_days=1)
    enable_diplomatic(state, "dip1", 1, DiplomaticProfile(cooldown_days=30), interval_days=1)
    enable_diplomatic(state, "dip2", 2, DiplomaticProfile(cooldown_days=30), interval_days=1)
    enable_diplomatic(state, "dip3", 3, DiplomaticProfile(cooldown_days=30), interval_days=1)

    # Pre-seed an incoming invitation to country 3 from country 1 (relation -60 < -25 -> should decline)
    inv_bad = execute_diplomatic_action(
        state,
        SP2DiplomaticAction("dip1", "create_treaty", 1, treaty_type=TREATY_CULTURAL_EXCHANGES, target_country_id=3),
    )
    assert inv_bad.accepted

    sched = SP2SchedulerSystem()
    dip = SP2DiplomacySystem()

    # Step to day 1 (1440 min): due controllers review and execute via GameAction contracts
    state.time.total_minutes = 1440
    state.globals["sp2_game_time_days"] = 1.0
    sched.update(state, 1440.0)
    dip.update(state, 1440.0)
    state.current_actions.clear()

    # Country 3 declined the unfriendly invitation from country 1
    row_bad = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == inv_bad.treaty_id).to_dicts()[0]
    assert list(row_bad["side_b_pending"]) == []
    assert list(row_bad["side_b_active"]) == []

    # Country 1 de-escalated the active embargo (or proposed cooperation) and recorded feedback
    d1 = state.globals["sp2_controllers"]["dip1"]["diplomatic_pilot"]
    assert d1["reviews"] == 1
    assert d1["actions"] == 1
    assert d1["last"]["result"]["accepted"] is True

    # JSON round-trip equality for checkpoint continuation
    import json

    serialized = json.loads(json.dumps(state.globals["sp2_controllers"]))
    assert serialized == state.globals["sp2_controllers"]

    # Anti-churn: country 1 must not re-propose CulturalExchanges to country 3 after country 3 declined
    # even after cooldown expires (originals memory prevents repetitive proposals).
    from sp2.diplomatic_pilot import (
        DiplomaticContext,
        evaluate_diplomatic,
        provide_diplomatic,
    )

    c1_row = state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    ctx1 = DiplomaticContext(
        country_id=1,
        country_row=c1_row,
        relations_by_partner={2: 20.0, 3: 20.0},
        overall_relation=20.0,
        treaty_rows=tuple(state.tables["sp2_treaties"].to_dicts()),
        hostile_pairs=frozenset(),
        active_country_ids=(1, 2, 3),
    )
    prof = DiplomaticProfile(allowed_treaty_types=(TREATY_CULTURAL_EXCHANGES,))
    cands = provide_diplomatic(ctx1, prof, evaluate_diplomatic(ctx1, prof))
    assert not any(
        c.action_type == "create_treaty"
        and c.treaty_type == TREATY_CULTURAL_EXCHANGES
        and c.target_country_id == 3
        for c in cands
    )


def _empty_treaties() -> pl.DataFrame:
    return pl.DataFrame(
        {
            "treaty_id": [],
            "name": [],
            "treaty_type": [],
            "is_active": [],
            "is_private": [],
            "side_a_active": [],
            "side_b_active": [],
            "side_b_pending": [],
            "side_a_originals": [],
            "side_b_originals": [],
            "pressure_members": [],
            "conditions": [],
        }
    )


def _two_country_equilibrium(relation: float = 60.0) -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "available_money": [500.0, 500.0],
                    "budget_revenue_tax": [100.0, 100.0],
                    "economic_health": [0.9, 0.9],
                    "human_development": [0.9, 0.9],
                    "gvt_approval": [0.9, 0.9],
                    "gvt_stability": [0.8, 0.8],
                    "gvt_type": [9, 9],
                    "budget_expense_ratio_research": [0.5, 0.5],
                    "ai_individualism": [0.4, 0.4],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [relation]}
            ),
            "sp2_treaties": _empty_treaties(),
        },
        globals={
            "sp2_controller_countries": {"dip1": 1},
            "sp2_game_time_days": 1.0,
        },
    )


def _run_cycle(state: GameState, minute: int) -> None:
    from sp2.systems.sp2_diplomacy import SP2DiplomacySystem
    from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem

    state.time.total_minutes = minute
    state.globals["sp2_game_time_days"] = minute / 1440.0
    SP2SchedulerSystem().update(state, 1440.0)
    SP2DiplomacySystem().update(state, 1440.0)
    state.current_actions.clear()


def test_diplomatic_equilibrium_is_candidate_exhaustion_then_adapts_to_relation_collapse() -> None:
    state = _two_country_equilibrium()
    enable_diplomatic(state, "dip1", 1, DiplomaticProfile(max_actions=24), interval_days=1)

    # Reach equilibrium: viable proposals exhaust (historical pair memory, inertia floor,
    # and treaty conditions remove the remaining candidates) and reviews go silent.
    for cycle in range(3):
        _run_cycle(state, 1440 * (cycle + 1))
    plateau = state.globals["sp2_controllers"]["dip1"]["diplomatic_pilot"]["actions"]
    for cycle in range(3, 6):
        _run_cycle(state, 1440 * (cycle + 1))
    assert state.globals["sp2_controllers"]["dip1"]["diplomatic_pilot"]["actions"] == plateau
    diag = state.globals["sp2_diplomatic_review_diagnostics"]
    assert diag["no_choice"] >= 1  # equilibrium: no viable candidate remains

    # Material change: the relationship collapses below the withdrawal floor.
    # The outstanding invitations are resolved as accepted first, so the treaties carry
    # active memberships whose deterioration the controller must answer.
    accepted_rows = [
        {**r, "side_b_active": [2], "side_b_pending": []} for r in state.tables["sp2_treaties"].to_dicts()
    ]
    state.update_table("sp2_treaties", pl.DataFrame(accepted_rows))
    state.update_table(
        "sp2_relations",
        pl.DataFrame({"country_a": [1], "country_b": [2], "relation": [-80.0]}),
    )
    _run_cycle(state, 1440 * 8)
    results = state.globals["sp2_diplomatic_action_results"]
    assert any(r["accepted"] for r in results)
    treaties = state.tables["sp2_treaties"]
    withdrawn = any(list(r["side_a_active"]) == [] for r in treaties.to_dicts())
    assert withdrawn  # controller withdrew from at least one deteriorated treaty


def test_diplomatic_action_budget_refreshes_after_idle_cooldown() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "available_money": [500.0, 500.0, 500.0],
                    "budget_revenue_tax": [100.0, 100.0, 100.0],
                    "economic_health": [0.5, 0.5, 0.5],
                    "human_development": [0.5, 0.5, 0.5],
                    "gvt_approval": [0.5, 0.5, 0.5],
                    "gvt_stability": [0.8, 0.8, 0.8],
                    "gvt_type": [9, 9, 9],
                    "budget_expense_ratio_research": [0.5, 0.5, 0.5],
                    "ai_individualism": [0.4, 0.4, 0.4],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1],
                    "country_b": [2, 3],
                    "relation": [10.0, 10.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1, 2],
                    "name": ["Embargo A", "Embargo B"],
                    "treaty_type": [TREATY_ECONOMIC_EMBARGO, TREATY_ECONOMIC_EMBARGO],
                    "is_active": [True, True],
                    "is_private": [False, False],
                    "side_a_active": [[1], [1]],
                    "side_b_active": [[2], [3]],
                    "side_b_pending": [[], []],
                    "side_a_originals": [[1], [1]],
                    "side_b_originals": [[2], [3]],
                    "pressure_members": [[], []],
                    "conditions": [[0] * 6, [0] * 6],
                }
            ),
        },
        globals={"sp2_controller_countries": {"dip1": 1}, "sp2_game_time_days": 1.0},
    )
    enable_diplomatic(
        state, "dip1", 1, DiplomaticProfile(max_actions=1, cooldown_days=2), interval_days=1
    )
    _run_cycle(state, 1440)  # withdraws embargo A; budget now exhausted
    assert state.globals["sp2_controllers"]["dip1"]["diplomatic_pilot"]["actions"] == 1

    _run_cycle(state, 1440 + 1440)  # inside the idle cooldown window: silent, explained
    diag = state.globals["sp2_diplomatic_review_diagnostics"]
    assert diag["skipped_budget_exhausted"] >= 1
    assert state.globals["sp2_controllers"]["dip1"]["diplomatic_pilot"]["last_skip"]["reason"] == "budget_exhausted"

    _run_cycle(state, 1440 + 2880)  # full idle window elapsed: budget refreshes, adapts
    assert diag["budget_refreshed"] >= 1
    left = [r["treaty_id"] for r in state.tables["sp2_treaties"].to_dicts() if list(r["side_a_active"]) == []]
    assert 2 in left  # second embargo withdrawn after refresh


def test_pending_invitation_lifecycle_survives_until_invitee_can_act() -> None:
    # SDK semantics: invited members stay pending until acceptance or decline (no expiry).
    # A saturated invitee controller must not drain or expire the invitation; once its
    # budget refreshes it resolves the pending invitation explicitly.
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "available_money": [500.0, 500.0],
                    "budget_revenue_tax": [100.0, 100.0],
                    "economic_health": [0.5, 0.5],
                    "human_development": [0.5, 0.5],
                    "gvt_approval": [0.5, 0.5],
                    "gvt_stability": [0.8, 0.8],
                    "gvt_type": [9, 9],
                    "budget_expense_ratio_research": [0.5, 0.5],
                    "ai_individualism": [0.4, 0.4],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [-60.0]}
            ),
            "sp2_treaties": _empty_treaties(),
        },
        globals={
            "sp2_controller_countries": {"dip1": 1, "dip2": 2},
            "sp2_game_time_days": 1.0,
        },
    )
    enable_diplomatic(state, "dip1", 1, DiplomaticProfile(max_actions=24), interval_days=1)
    enable_diplomatic(
        state, "dip2", 2, DiplomaticProfile(max_actions=1, cooldown_days=2), interval_days=1
    )

    inv = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "dip1", "create_treaty", 1, treaty_type=TREATY_CULTURAL_EXCHANGES, target_country_id=2
        ),
    )
    assert inv.accepted
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_pending"]) == [2]

    # Saturate the invitee controller inside its cooldown window.
    data2 = state.globals["sp2_controllers"]["dip2"]["diplomatic_pilot"]
    data2["actions"] = 1
    data2["last_accepted_minute"] = 1440

    _run_cycle(state, 1440)  # invitee skipped: invitation must persist (no expiry)
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_pending"]) == [2]
    assert state.globals["sp2_diplomatic_review_diagnostics"]["skipped_budget_exhausted"] >= 1

    _run_cycle(state, 1440 + 2880)  # budget refreshes; invitee declines (relation -60 < -25)
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_pending"]) == []
    assert list(row["side_b_active"]) == []
    assert state.globals["sp2_diplomatic_review_diagnostics"]["budget_refreshed"] >= 1


def test_atomic_rolls_back_nested_globals_mutations_without_aliasing() -> None:
    from dataclasses import dataclass

    from sp2.transactions import atomic

    @dataclass(frozen=True)
    class _Res:
        accepted: bool

    @atomic
    def _mutate_and_reject(st: GameState) -> _Res:
        st.globals["nested_list"].append("leaked")
        st.globals["nested_dict"]["k"] = "mutated"
        return _Res(accepted=False)

    @atomic
    def _mutate_and_raise(st: GameState) -> _Res:
        st.globals["nested_list"].append("boom")
        raise RuntimeError("injected failure")

    controllers_sentinel = {"dip1": {"config": {"country_id": 1}}}
    state = GameState(
        globals={
            "nested_list": ["orig"],
            "nested_dict": {"k": "orig"},
            "sp2_controllers": controllers_sentinel,
        }
    )

    res = _mutate_and_reject(state)
    assert res.accepted is False
    assert state.globals["nested_list"] == ["orig"]
    assert state.globals["nested_dict"] == {"k": "orig"}
    # Controller registry stays shallowly bound (no per-action deep copy).
    assert state.globals["sp2_controllers"] is controllers_sentinel

    with pytest.raises(RuntimeError, match="injected failure"):
        _mutate_and_raise(state)
    assert state.globals["nested_list"] == ["orig"]


def test_compute_overall_relations_preserves_exact_row_order_float_addition() -> None:
    from sp2.systems.sp2_diplomacy import compute_overall_relations

    # Non-associative float sequence: (1e16 + 1.0) + (-1e16) == 0.0 != 1.0
    df = pl.DataFrame(
        {
            "country_a": [1, 1, 1],
            "country_b": [2, 3, 4],
            "relation": [1e16, 1.0, -1e16],
        }
    )
    overall = compute_overall_relations(df, [1, 2, 3, 4])
    expected_1 = ((0.0 + 1e16) + 1.0 + (-1e16)) / 3.0
    assert overall[1] == expected_1
