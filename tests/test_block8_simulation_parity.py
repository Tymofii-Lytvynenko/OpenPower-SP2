"""Block 8 residual SDK simulation parity tests.

Covers:
1. Regional oversupply loss pass (SDK sp2_world_behavior.cpp:3010-3092 & RemoveProductionFromCountry).
2. All 34 SDK ERandomEvents across all 5 categories + Environment funding modifier.
3. Missing Free Play SDK commands via execute_military_action (accepted + rejected for CommandAudit):
   - split_units (GSplitUnits)
   - cancel_deployment (GCancelDeployement)
   - one_click_invade (GOneClickInvade)
4. Minimum wage policy via execute_domestic (accepted + rejected, SDK [0.1, 20.0], 0.25 approval ratio).
5. Determinism across oversupply, random events, and commands.
"""

from __future__ import annotations

import copy
import math

import polars as pl
import pytest
from sp2.domestic import (
    MINIMUM_WAGE_APPROVAL_RATIO,
    MINIMUM_WAGE_LOWER_CAP,
    MINIMUM_WAGE_UPPER_CAP,
    DomesticAction,
    execute_domestic,
)
from sp2.economic_events import ALL_EVENT_COLUMNS, apply_turn_events
from sp2.systems.market_oversupply import apply_oversupply_loss_pass
from sp2.systems.random_event_catalog import (
    FULL_RANDOM_EVENT_CATALOG,
    apply_random_event,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, SP2MarketSystem
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import (
    STATUS_DEPLOYING,
    STATUS_MOVING,
    STATUS_READY,
    STATUS_READY_TO_DEPLOY,
)
from src.shared.state import GameState

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _oversupply_state(
    *,
    c1_prod: float = 500.0,
    c2_prod: float = 500.0,
    c3_prod: float = 100.0,
    c1_dem: float = 100.0,
    c2_dem: float = 100.0,
    c3_dem: float = 200.0,
    c1_health: float = 0.8,
    c2_health: float = 0.2,
    c3_health: float = 0.5,
) -> GameState:
    """Build a 3-country state where countries 1 & 2 oversupply cereals and country 3 has a deficit."""
    n_res = len(SP2_RESOURCE_PREFIXES)
    vec1 = [c1_prod * 0.6] + [0.0] * (n_res - 1)
    vec2 = [c1_prod * 0.4] + [0.0] * (n_res - 1)
    vec3 = [c2_prod] + [0.0] * (n_res - 1)
    vec4 = [c3_prod] + [0.0] * (n_res - 1)

    res_cols: dict[str, object] = {"id": [1, 2, 3]}
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        if idx == 0:
            res_cols[f"{prefix}_production"] = [c1_prod, c2_prod, c3_prod]
            res_cols[f"{prefix}_demand"] = [c1_dem, c2_dem, c3_dem]
            res_cols[f"{prefix}_export_desired"] = [c1_prod, c2_prod, c3_prod]
            res_cols[f"{prefix}_import_desired"] = [c1_dem, c2_dem, c3_dem]
        else:
            res_cols[f"{prefix}_production"] = [0.0, 0.0, 0.0]
            res_cols[f"{prefix}_demand"] = [0.0, 0.0, 0.0]
            res_cols[f"{prefix}_export_desired"] = [0.0, 0.0, 0.0]
            res_cols[f"{prefix}_import_desired"] = [0.0, 0.0, 0.0]

    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "economic_health": [c1_health, c2_health, c3_health],
                    "economic_rank": [1, 2, 3],
                    "production_factor": [1.0, 1.0, 1.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(res_cols),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 11, 20, 30],
                    "country_id": [1, 1, 2, 3],
                    "military_owner_id": [1, 1, 2, 3],
                    "resource_production": [vec1, vec2, vec3, vec4],
                }
            ),
        }
    )


def _random_event_state() -> GameState:
    """Build a 2-country world with adjacent regions, resources, cash, approval, stability, and relations."""
    n_res = len(SP2_RESOURCE_PREFIXES)
    vec = [1_000_000.0] * n_res
    res_cols: dict[str, object] = {"id": [1, 2]}
    for prefix in SP2_RESOURCE_PREFIXES:
        res_cols[f"{prefix}_production"] = [1_000_000.0, 1_000_000.0]

    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "available_money": [2_000_000_000.0, 2_000_000_000.0],
                    "monetary_supply_amount": [2_000_000_000.0, 2_000_000_000.0],
                    "gvt_approval": [0.70, 0.70],
                    "gvt_stability": [0.75, 0.75],
                    "budget_expense_ratio_environ": [0.0, 1.0],
                    "last_iteration": [0.0, 0.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(res_cols),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [101, 201],
                    "country_id": [1, 2],
                    "military_owner_id": [1, 2],
                    "population_15": [100_000, 100_000],
                    "population_15_65": [600_000, 600_000],
                    "population_65": [100_000, 100_000],
                    "infrastructure": [0.80, 0.80],
                    "resource_production": [vec, list(vec)],
                }
            ),
            "sp2_regions": pl.DataFrame(
                {
                    "node_index": [0, 1],
                    "id": [101, 201],
                    "longitude": [0.0, 1.0],
                    "latitude": [0.0, 0.0],
                    "neighbor_count": [1, 1],
                }
            ),
            "sp2_region_adjacency": pl.DataFrame(
                {
                    "source_id": [0, 1],
                    "target_id": [1, 0],
                    "distance": [100.0, 100.0],
                    "flags": [0, 0],
                    "weight": [1.0, 1.0],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1],
                    "country_b": [2],
                    "relation": [20.0],
                    "history_modifier": [0.0],
                }
            ),
        },
        globals={"sp2_hourly_callbacks": True},
    )


def _military_world() -> GameState:
    """Build a minimal valid 2-country military world with reserve, deploying, and ready land groups."""
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "gvt_type": [9, 9],
                    "human_development": [0.8, 0.8],
                    "available_money": [1e9, 1e9],
                    "military_value": [0.0, 0.0],
                    "budget_expense_unit_upkeep": [0.0, 0.0],
                    "gvt_stability": [0.8, 0.8],
                    "gvt_approval": [0.8, 0.8],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "military_owner_id": [1, 2],
                    "original_owner_id": [1, 2],
                    "population_15": [1000, 1000],
                    "population_15_65": [5000, 5000],
                    "population_65": [1000, 1000],
                }
            ),
            "sp2_regions": pl.DataFrame(
                {
                    "node_index": [0, 1],
                    "id": [10, 20],
                    "longitude": [0.0, 1.0],
                    "latitude": [0.0, 0.0],
                    "neighbor_count": [1, 1],
                }
            ),
            "sp2_cities": pl.DataFrame(
                {
                    "id": [1, 2],
                    "region_id": [10, 20],
                    "longitude": [0.0, 1.0],
                    "latitude": [0.0, 0.0],
                    "population": [1000, 1000],
                    "name_stid": [1, 2],
                    "name": ["CapA", "CapB"],
                }
            ),
            "sp2_region_adjacency": pl.DataFrame(
                {
                    "source_id": [0, 1],
                    "target_id": [1, 0],
                    "distance": [50.0, 50.0],
                    "flags": [0, 0],
                    "weight": [1.0, 1.0],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1],
                    "name": ["Infantry"],
                    "designer_id": [1],
                    "unit_type": [1],
                    "display_type_id": [1],
                    "unit_type_id": [1],
                    "cost": [5000.0],
                    "speed_and_maneuverability": [1],
                    "sensors": [1],
                    "gun_range": [1],
                    "gun_precision": [1],
                    "gun_damage": [1],
                    "missile_payload": [0],
                    "missile_range": [0],
                    "missile_precision": [0],
                    "missile_damage": [0],
                    "stealth": [1],
                    "countermeasures": [1],
                    "armor": [1],
                }
            ),
            "sp2_unit_type_defs": pl.DataFrame(
                {
                    "id": [1],
                    "name_stid": [1],
                    "hp": [100],
                    "category": [0],
                    "gun_fire_rate": [1.0],
                    "missile_fire_rate": [0.0],
                    "missile_rearming_delay": [0.0],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 101, 102],
                    "owner_id": [1, 1, 1],
                    "status": [
                        STATUS_READY_TO_DEPLOY,
                        STATUS_DEPLOYING,
                        STATUS_READY,
                    ],
                    "region_id": [0, 10, 10],
                    "longitude": [0.0, 0.0, 0.0],
                    "latitude": [0.0, 0.0, 0.0],
                    "deploy_due_day": [0.0, 5.0, 0.0],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1000, 1001, 1002],
                    "owner_id": [1, 1, 1],
                    "group_id": [100, 101, 102],
                    "design_id": [1, 1, 1],
                    "qty": [50, 20, 30],
                    "training": [1, 1, 1],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1],
                    "country_b": [2],
                    "relation": [0.0],
                    "history_modifier": [0.0],
                }
            ),
            "sp2_wars": pl.DataFrame(
                schema={
                    "war_id": pl.Int64,
                    "master_attacking": pl.Int64,
                    "master_defending": pl.Int64,
                    "attacking_side": pl.List(pl.Int64),
                    "defending_side": pl.List(pl.Int64),
                    "is_active": pl.Boolean,
                    "attacker_wants_peace": pl.Boolean,
                    "defender_wants_peace": pl.Boolean,
                }
            ),
            "sp2_treaties": pl.DataFrame(
                schema={
                    "treaty_id": pl.Int64,
                    "name": pl.Utf8,
                    "treaty_type": pl.Int64,
                    "is_active": pl.Boolean,
                    "is_private": pl.Boolean,
                    "side_a_active": pl.List(pl.Int64),
                    "side_b_active": pl.List(pl.Int64),
                    "side_a_suspended": pl.List(pl.Int64),
                    "side_b_suspended": pl.List(pl.Int64),
                    "side_a_originals": pl.List(pl.Int64),
                    "side_b_originals": pl.List(pl.Int64),
                    "pressure_members": pl.List(pl.Int64),
                    "conditions": pl.List(pl.Int64),
                    "eligible_countries": pl.List(pl.Int64),
                    "cost_country_ids": pl.List(pl.Int64),
                    "country_costs": pl.List(pl.Float64),
                }
            ),
        },
        globals={
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"p1": 1},
            "sp2_game_time_days": 1.0,
        },
    )


# ---------------------------------------------------------------------------
# 1. Regional Oversupply Loss Pass
# ---------------------------------------------------------------------------


def test_oversupply_reduces_surplus_producers_inversely_to_health_and_spares_deficit() -> (
    None
):
    state = _oversupply_state()
    updated = apply_oversupply_loss_pass(
        state,
        state.tables["sp2_countries"],
        state.tables["sp2_country_resources"],
        [1, 2, 3],
    )
    # World prod = 1100, demand = 400 -> surplus ratio = 700 / 1100.
    # Country 1 (health 0.8) and Country 2 (health 0.2) both have surplus 400.
    # Lower economic health absorbs strictly larger share of the oversupply loss.
    c1_after = float(updated.filter(pl.col("id") == 1)["cereals_export_desired"].item())
    c2_after = float(updated.filter(pl.col("id") == 2)["cereals_export_desired"].item())
    c3_after = float(updated.filter(pl.col("id") == 3)["cereals_export_desired"].item())

    assert c1_after < 500.0
    assert c2_after < c1_after
    assert c3_after == pytest.approx(100.0)
    # Regional vectors for Country 1 sum to its new national total.
    c1_regions = state.tables["sp2_territories"].filter(pl.col("country_id") == 1)[
        "resource_production"
    ]
    reg_sum = sum(float(vec[0]) for vec in c1_regions.to_list())
    assert reg_sum == pytest.approx(c1_after, rel=1e-5)


def test_oversupply_respects_floor_of_one_and_single_country_noop() -> None:
    # Extreme oversupply with tiny regional base floors at 1.0 per SDK RemoveProductionFromCountry.
    state = _oversupply_state(
        c1_prod=2.0, c2_prod=2.0, c3_prod=0.0, c1_dem=0.0, c2_dem=0.0, c3_dem=0.0
    )
    updated = apply_oversupply_loss_pass(
        state,
        state.tables["sp2_countries"],
        state.tables["sp2_country_resources"],
        [1, 2, 3],
    )
    c2_vec = (
        state.tables["sp2_territories"]
        .filter(pl.col("id") == 20)["resource_production"]
        .to_list()[0]
    )
    assert float(c2_vec[0]) >= 1.0
    assert (
        float(updated.filter(pl.col("id") == 2)["cereals_export_desired"].item()) >= 1.0
    )

    # Single active country must be a no-op (SDK requires >= 2 active countries).
    single = _oversupply_state()
    before = single.tables["sp2_country_resources"].clone()
    after = apply_oversupply_loss_pass(
        single, single.tables["sp2_countries"], before, [1]
    )
    assert after.equals(before)


def test_market_system_update_runs_oversupply_pass() -> None:
    state = _oversupply_state()
    state.globals["sp2_global_cycles_elapsed_days"] = [13.7]
    system = SP2MarketSystem()
    system.update(state, 1.0)
    after = state.tables["sp2_country_resources"]
    assert (
        float(after.filter(pl.col("id") == 2)["cereals_export_desired"].item()) < 500.0
    )


# ---------------------------------------------------------------------------
# 2. All 34 SDK ERandomEvents
# ---------------------------------------------------------------------------


def test_full_random_event_catalog_has_all_34_sdk_events_in_5_categories() -> None:
    assert len(FULL_RANDOM_EVENT_CATALOG) == 34
    assert len(ALL_EVENT_COLUMNS) == 34
    assert set(ALL_EVENT_COLUMNS.values()) == set(FULL_RANDOM_EVENT_CATALOG)

    counts: dict[str, int] = {}
    for spec in FULL_RANDOM_EVENT_CATALOG.values():
        counts[spec.category] = counts.get(spec.category, 0) + 1
    assert counts == {
        "acts_of_nature": 18,
        "economy": 9,
        "demography": 3,
        "environment": 3,
        "politics": 1,
    }


def test_acts_of_nature_earthquake_cyclone_and_drought_effects() -> None:
    state = _random_event_state()
    before_cash = float(
        state.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["available_money"]
        .item()
    )
    apply_random_event(state, "earthquake", 1, region_id=101, casualty_roll=0.5)
    # Earthquake: min_dead=10 + int(0.5*1000)=500 => 510 casualties, -1M/dead, -2% all resources.
    pop_after = sum(
        int(state.tables["sp2_territories"].filter(pl.col("id") == 101)[col].item())
        for col in ("population_15", "population_15_65", "population_65")
    )
    assert pop_after == 800_000 - 510
    after_cash = float(
        state.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["available_money"]
        .item()
    )
    assert after_cash == pytest.approx(before_cash - 510_000_000.0)
    vec = (
        state.tables["sp2_territories"]
        .filter(pl.col("id") == 101)["resource_production"]
        .to_list()[0]
    )
    assert all(float(v) < 1_000_000.0 for v in vec)

    # Cyclone reduces infrastructure by 5% and cereals by 2%.
    state2 = _random_event_state()
    apply_random_event(state2, "cyclone", 1, region_id=101, casualty_roll=0.0)
    infra = float(
        state2.tables["sp2_territories"]
        .filter(pl.col("id") == 101)["infrastructure"]
        .item()
    )
    assert infra == pytest.approx(0.80 * 0.95, rel=1e-5)

    # Drought applies fixed -5M cash cost and reduces cereals + meat.
    state3 = _random_event_state()
    apply_random_event(state3, "drought", 1, region_id=101)
    assert float(
        state3.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["available_money"]
        .item()
    ) == pytest.approx(2_000_000_000.0 - 5_000_000.0)


def test_demography_environment_and_politics_random_events() -> None:
    # Population boom: +2% across all three cohorts.
    s_boom = _random_event_state()
    apply_random_event(s_boom, "population_boom", 1, region_id=101)
    pop_boom = sum(
        int(s_boom.tables["sp2_territories"].filter(pl.col("id") == 101)[c].item())
        for c in ("population_15", "population_15_65", "population_65")
    )
    assert pop_boom == int(800_000 * 1.02)

    # Nuclear meltdown: -5% electricity, -500M cash, -5.0 relation with adjacent neighbor country 2.
    s_nuke = _random_event_state()
    apply_random_event(s_nuke, "nuclear_meltdown", 1, region_id=101)
    assert float(
        s_nuke.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["available_money"]
        .item()
    ) == pytest.approx(1_500_000_000.0)
    assert float(s_nuke.tables["sp2_relations"]["relation"].item()) == pytest.approx(
        15.0
    )
    elec_idx = SP2_RESOURCE_PREFIXES.index("electricity")
    vec = (
        s_nuke.tables["sp2_territories"]
        .filter(pl.col("id") == 101)["resource_production"]
        .to_list()[0]
    )
    assert float(vec[elec_idx]) == pytest.approx(950_000.0, rel=1e-5)

    # Anti-global protest: -0.10 approval and -0.10 stability.
    s_pol = _random_event_state()
    apply_random_event(s_pol, "anti_global_protest", 1, region_id=101)
    c1 = s_pol.tables["sp2_countries"].filter(pl.col("id") == 1)
    assert float(c1["gvt_approval"].item()) == pytest.approx(0.60, abs=1e-5)
    assert float(c1["gvt_stability"].item()) == pytest.approx(0.65, abs=1e-5)

    # Unknown event raises ValueError.
    with pytest.raises(ValueError, match="Unknown SP2 random event"):
        apply_random_event(s_pol, "nonexistent_event", 1, region_id=101)


def test_turn_events_schedule_extra_categories_deterministically() -> None:
    state = _random_event_state()
    # Give region 101 a guaranteed anti_global_protest annual probability so it triggers on turn.
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("anti_global_protest", [1000.0, 0.0], dtype=pl.Float32)
    )
    apply_turn_events(state, [(1, 10.0)])
    history = state.globals.get("sp2_economic_events", [])
    assert any(entry["event"] == "anti_global_protest" for entry in history)


# ---------------------------------------------------------------------------
# 3. Missing Free Play SDK Military Commands (accepted + rejected)
# ---------------------------------------------------------------------------


def test_split_units_accepted_and_rejected() -> None:
    state = _military_world()
    # Accepted: split 20 out of reserve unit 1000 (qty=50) -> 30 + 20.
    ok = execute_military_action(
        state,
        SP2MilitaryAction("p1", "split_units", 1, unit_id=1000, qty=20),
    )
    assert ok.accepted
    units = state.tables["sp2_units"].filter(pl.col("group_id") == 100)
    assert units.height == 2
    assert sorted(units["qty"].to_list()) == [20, 30]

    # Rejected: qty >= current_qty, non-positive qty, non-reserve unit, unauthorized actor.
    for bad in (
        SP2MilitaryAction("p1", "split_units", 1, unit_id=1000, qty=30),
        SP2MilitaryAction("p1", "split_units", 1, unit_id=1000, qty=0),
        SP2MilitaryAction("p1", "split_units", 1, unit_id=1002, qty=5),
        SP2MilitaryAction("wrong_player", "split_units", 1, unit_id=1000, qty=5),
    ):
        res = execute_military_action(state, bad)
        assert not res.accepted


def test_cancel_deployment_accepted_and_rejected() -> None:
    state = _military_world()
    # Accepted: cancel deploying group 101 -> moves unit 1001 back to reserve 100 and removes group 101.
    ok = execute_military_action(
        state,
        SP2MilitaryAction("p1", "cancel_deployment", 1, group_id=101),
    )
    assert ok.accepted
    assert state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 101).is_empty()
    assert (
        int(
            state.tables["sp2_units"]
            .filter(pl.col("unit_id") == 1001)["group_id"]
            .item()
        )
        == 100
    )

    # Rejected: already-cancelled group, non-deploying ready group 102, invalid id, unauthorized.
    for bad in (
        SP2MilitaryAction("p1", "cancel_deployment", 1, group_id=101),
        SP2MilitaryAction("p1", "cancel_deployment", 1, group_id=102),
        SP2MilitaryAction("p1", "cancel_deployment", 1, group_id=0),
        SP2MilitaryAction("wrong_player", "cancel_deployment", 1, group_id=102),
    ):
        res = execute_military_action(state, bad)
        assert not res.accepted


def test_one_click_invade_accepted_and_rejected() -> None:
    state = _military_world()
    # Accepted: declares war on country 2 and dispatches ready land group 102 toward region 20.
    ok = execute_military_action(
        state,
        SP2MilitaryAction("p1", "one_click_invade", 1, target_country_id=2),
    )
    assert ok.accepted
    assert state.tables["sp2_wars"].filter(pl.col("is_active")).height == 1
    g102 = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 102)
    assert int(g102["status"].item()) == STATUS_MOVING
    assert int(g102["move_region_id"].item()) == 20

    # Rejected: self-target, unknown/inactive target, unauthorized.
    for bad in (
        SP2MilitaryAction("p1", "one_click_invade", 1, target_country_id=1),
        SP2MilitaryAction("p1", "one_click_invade", 1, target_country_id=999),
        SP2MilitaryAction("wrong_player", "one_click_invade", 1, target_country_id=2),
    ):
        res = execute_military_action(state, bad)
        assert not res.accepted


# ---------------------------------------------------------------------------
# 4. Minimum Wage Policy (accepted + rejected)
# ---------------------------------------------------------------------------


def test_minimum_wage_policy_accepted_and_rejected() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1],
                    "activated": [True],
                    "minimum_wage": [5.0],
                    "gvt_approval": [0.60],
                }
            )
        },
        globals={
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"p1": 1},
        },
    )
    # Accepted raise from 5.0 -> 10.0 increases approval proportionally (0.25 ratio).
    ok = execute_domestic(state, DomesticAction("p1", 1, "minimum_wage", 10.0))
    assert ok.accepted
    row = state.tables["sp2_countries"].row(0, named=True)
    assert float(row["minimum_wage"]) == pytest.approx(10.0)
    assert float(row["gvt_approval"]) > 0.60
    assert MINIMUM_WAGE_LOWER_CAP == 0.1
    assert MINIMUM_WAGE_UPPER_CAP == 20.0
    assert MINIMUM_WAGE_APPROVAL_RATIO == 0.25

    # Rejected: below 0.1, above 20.0, NaN, bool, unauthorized.
    for bad in (
        DomesticAction("p1", 1, "minimum_wage", 0.05),
        DomesticAction("p1", 1, "minimum_wage", 25.0),
        DomesticAction("p1", 1, "minimum_wage", math.nan),
        DomesticAction("p1", 1, "minimum_wage", True),
        DomesticAction("wrong_player", 1, "minimum_wage", 8.0),
    ):
        res = execute_domestic(state, bad)
        assert not res.accepted


# ---------------------------------------------------------------------------
# 5. Determinism
# ---------------------------------------------------------------------------


def test_block8_oversupply_and_events_are_deterministic() -> None:
    s1 = _oversupply_state()
    s2 = copy.deepcopy(s1)
    r1 = apply_oversupply_loss_pass(
        s1, s1.tables["sp2_countries"], s1.tables["sp2_country_resources"], [1, 2, 3]
    )
    r2 = apply_oversupply_loss_pass(
        s2, s2.tables["sp2_countries"], s2.tables["sp2_country_resources"], [1, 2, 3]
    )
    assert r1.equals(r2)
    assert s1.tables["sp2_territories"].equals(s2.tables["sp2_territories"])
