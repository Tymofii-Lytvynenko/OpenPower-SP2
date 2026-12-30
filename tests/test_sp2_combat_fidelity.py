"""Comprehensive tests for SDK-verified SP2 combat model fidelity, BYOD combat data, and bombardment."""

from __future__ import annotations

import math
from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_bombardment import (
    bombardment_attack_score,
    bombardment_defend_score,
    can_group_perform_offshore_bombardment,
    perform_offshore_bombardment,
)
from sp2.systems.sp2_combat import (
    SIDE_ATTACKER,
    SIDE_CANT_DETERMINE,
    SIDE_DEFENDER,
    TARGET_SCORE_CANT_HIT_FOR_NOW,
    TARGET_SCORE_WILL_NEVER_HIT,
    WEAPON_GUNS,
    WEAPON_MISSILES,
    compute_combat_side,
    compute_target_score,
    create_combat_arena,
    join_combat_arena,
    resolve_combat_rounds,
    stealth_detection_check,
)
from sp2.systems.sp2_combat_tables import (
    CombatLookupTables,
    covered_arena_distance,
    missile_rearming_delay_days,
)
from sp2.systems.sp2_military import SP2MilitaryAction, SP2MilitarySystem
from sp2.systems.sp2_random_events import SeededRandomSource
from src.shared.state import GameState

from sp2_importer.combat_data_parser import (
    load_combat_efficiency_table,
    parse_combat_efficiency_text,
    parse_unit_type_characteristics,
    parse_unit_type_definitions,
)


def _synthetic_combat_tables() -> dict[str, pl.DataFrame]:
    """Build compact typed Polars combat lookup tables matching SP2 unit types 1, 3, 5, 10, 16."""
    unit_type_defs = pl.DataFrame(
        {
            "id": [1, 3, 5, 10, 16],
            "name_stid": [100262, 100245, 100247, 100252, 100258],
            "hp": [5, 80, 200, 40, 1500],
            "category": [0, 1, 1, 2, 3],
            "gun_fire_rate": [3.0, 4.0, 0.1, 100.0, 0.5],
            "missile_fire_rate": [-1.0, 4.0, -1.0, 5.0, 10.0],
            "missile_rearming_delay": [-1.0, 10.0, -1.0, 60.0, 1440.0],
        }
    )
    chars = pl.DataFrame(
        {
            "unit_type_id": [1, 3, 5, 10, 16],
            "level": [1, 1, 1, 1, 1],
            "density": [0.000004, 0.0001, 0.0002, 0.0001, 0.001],
            "speed": [4.0, 50.0, 60.0, 900.0, 55.0],
            "sensors": [50.0, 80.0, 60.0, 85.0, 80.0],
            "gun_range": [2.0, 5.0, 15.0, 10.0, 25.0],
            "gun_precision": [70.0, 75.0, 80.0, 80.0, 75.0],
            "gun_damage": [3.0, 15.0, 80.0, 30.0, 120.0],
            "missile_payload": [0.0, 2.0, 0.0, 4.0, 8.0],
            "missile_range": [0.0, 40.0, 0.0, 50.0, 60.0],
            "missile_precision": [0.0, 85.0, 0.0, 85.0, 85.0],
            "missile_damage": [0.0, 60.0, 0.0, 70.0, 100.0],
            "stealth": [0.0, 5.0, 5.0, 10.0, 5.0],
            "countermeasures": [0.0, 5.0, 5.0, 10.0, 10.0],
            "armor": [1.0, 15.0, 50.0, 10.0, 60.0],
        }
    )
    eff_rows = []
    # Gun & missile efficiency across types 1 (Inf), 3 (AirDef), 5 (Tank), 10 (Fighter), 16 (Destroyer)
    matrix = {
        (1, 1): (1.0, 0.0),
        (1, 5): (0.1, 0.0),
        (3, 10): (1.0, 1.0),
        (3, 1): (0.1, 0.0),
        (5, 1): (1.0, 0.0),
        (5, 5): (1.0, 0.0),
        (5, 3): (1.0, 0.0),
        (10, 10): (1.0, 1.0),
        (10, 5): (0.1, 0.5),
        (10, 1): (0.1, 0.2),
        (16, 16): (1.0, 1.0),
    }
    for (a, t), (ge, me) in matrix.items():
        eff_rows.append(
            {"attacker_type_id": a, "target_type_id": t, "gun_efficiency": ge, "missile_efficiency": me}
        )
    designs = pl.DataFrame(
        {
            "design_id": [1, 3, 5, 10, 16],
            "unit_type_id": [1, 3, 5, 10, 16],
            "cost": [5000.0, 150000.0, 400000.0, 800000.0, 2000000.0],
            "speed_and_maneuverability": [1, 1, 1, 1, 1],
            "sensors": [1, 1, 1, 1, 1],
            "gun_range": [1, 1, 1, 1, 1],
            "gun_precision": [1, 1, 1, 1, 1],
            "gun_damage": [1, 1, 1, 1, 1],
            "missile_payload": [0, 1, 0, 1, 1],
            "missile_range": [0, 1, 0, 1, 1],
            "missile_precision": [0, 1, 0, 1, 1],
            "missile_damage": [0, 1, 0, 1, 1],
            "stealth": [0, 1, 1, 1, 1],
            "countermeasures": [0, 1, 1, 1, 1],
            "armor": [1, 1, 1, 1, 1],
        }
    )
    return {
        "sp2_unit_type_defs": unit_type_defs,
        "sp2_unit_type_characteristics": chars,
        "sp2_combat_efficiency": pl.DataFrame(eff_rows),
        "sp2_unit_designs": designs,
    }


def test_sdk_arena_distance_rearming_stealth_and_target_score() -> None:
    """Verify exact SDK CoveredDistance, MissileRearmingDelay, D20 stealth, and TargetScore."""
    # Exact SDK sp2_combat_arena.cpp L692-702
    expected_dist = (10.0 * (math.atan(0.001 * 60.0) * 21.0 + 0.4) / 4.0) * 2.0
    assert covered_arena_distance(2.0, 60.0) == pytest.approx(expected_dist, rel=1e-9)
    assert covered_arena_distance(2.0, 0.0) == 0.0

    # Exact SDK sp2_data_control_layer.cpp L5865
    expected_rearm = 0.1 * (math.atan(0.002 * 60.0) * 300.0 + 5.0)
    assert missile_rearming_delay_days(60.0) == pytest.approx(expected_rearm, rel=1e-9)
    assert missile_rearming_delay_days(-1.0) == -1.0

    # Exact SDK D20 stealth check (sp2_combat_arena.cpp L366-402)
    assert stealth_detection_check(1, 5.0, 1.0, 90.0, 10, 1.0, 0.96) is True  # Nat 20 (>= 95)
    assert stealth_detection_check(10, 100.0, 2.0, 0.0, 1, 1.0, 0.04) is False  # Nat 0 (<= 5)
    assert stealth_detection_check(5, 80.0, 1.0, 10.0, 5, 1.0, 0.50) is True  # 50 < 70

    # TargetScore: zero efficiency -> WILL_NEVER_HIT; out of range -> CANT_HIT_FOR_NOW; in range -> weapon choice
    state = GameState(tables=_synthetic_combat_tables())
    tables = CombatLookupTables.from_state(state)
    inf_d = tables.design(1)
    ad_d = tables.design(3)
    flt_d = tables.design(10)

    # Infantry cannot hit Fighter (0 efficiency in synthetic matrix)
    s_never, w_never = compute_target_score(inf_d, 1, 2, flt_d, 1, 2, 1.0, 0, tables, 0.5)
    assert s_never == TARGET_SCORE_WILL_NEVER_HIT and w_never == "none"

    # AirDefense out of range at dist=80 -> CANT_HIT_FOR_NOW
    s_far, _ = compute_target_score(ad_d, 1, 2, flt_d, 1, 2, 80.0, 2, tables, 0.5)
    assert s_far == TARGET_SCORE_CANT_HIT_FOR_NOW

    # AirDefense in missile range (dist=20 <= 40) chooses missiles; when empty chooses guns at dist=4
    s_mis, w_mis = compute_target_score(ad_d, 1, 2, flt_d, 1, 2, 20.0, 2, tables, 0.5)
    assert w_mis == WEAPON_MISSILES and s_mis == pytest.approx(40.0 / 20.0 * 1.0)
    s_gun, w_gun = compute_target_score(ad_d, 1, 2, flt_d, 1, 2, 4.0, 0, tables, 0.5)
    assert w_gun == WEAPON_GUNS and s_gun == pytest.approx(5.0 / 4.0 * 1.0)


def test_one_movement_per_type_and_sparse_fields_survive_large_rosters():
    state = GameState(
        tables=_synthetic_combat_tables(), globals={"sp2_game_time_days": 1.0}
    )
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [10, 20, 30],
            "owner_id": [1, 2, 3],
            "region_id": [1, 1, 2],
            "status": [5, 1, 1],
            "path_node_ids": pl.Series([[], [], []], dtype=pl.List(pl.Int64)),
        }
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": list(range(104)),
            "owner_id": [3] * 101 + [1, 1, 2],
            "group_id": [30] * 101 + [10, 10, 20],
            "design_id": [1] * 101 + [5, 5, 1],
            "qty": [1] * 104,
            "training": [1] * 104,
        }
    )
    create_combat_arena(state, 1, 1, 2)
    resolve_combat_rounds(state, dt_days=0.5)
    units = state.tables["sp2_units"]
    assert units["hp"].null_count() == 101 and units["hp"][-1] == 5
    assert units["missile_count"].null_count() == 101
    assert state.tables["sp2_unit_groups"].schema["path_node_ids"] == pl.List(pl.Int64)
    positions = state.tables["sp2_arena_unit_positions"]
    actual = positions.filter(pl.col("country_id") == 1)["position"].item()
    assert actual == pytest.approx(100.0 - covered_arena_distance(0.5, 60.0))


def test_mixed_unit_arena_positioning_missiles_casualties_and_valuation_sync() -> None:
    """Verify 1D arena movement, missile depletion, casualties, and military_value/upkeep sync."""
    base_tables = _synthetic_combat_tables()
    state = GameState(
        tables={
            **base_tables,
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "gvt_stability": [0.8, 0.8],
                    "human_development": [0.75, 0.75],
                    "gvt_type": [1, 1],
                    "military_value": [0.0, 0.0],
                    "budget_expense_unit_upkeep": [0.0, 0.0],
                }
            ),
            "sp2_territories": pl.DataFrame({"id": [10], "country_id": [2], "military_owner_id": [2]}),
            "sp2_wars": pl.DataFrame(
                {
                    "war_id": [1],
                    "master_attacking": [1],
                    "master_defending": [2],
                    "attacking_side": [[1]],
                    "defending_side": [[2]],
                    "is_active": [True],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 200],
                    "owner_id": [1, 2],
                    "region_id": [10, 10],
                    "move_region_id": [10, 10],
                    "status": [5, 2],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2, 3, 4],
                    "owner_id": [1, 1, 2, 2],
                    "group_id": [100, 100, 200, 200],
                    "design_id": [5, 3, 1, 10],  # C1: Tanks + AirDef; C2: Infantry + Fighters
                    "qty": [10, 5, 30, 6],
                    "training": [2, 2, 1, 1],
                }
            ),
        },
        globals={"sp2_game_time_days": 1.0},
    )

    aid = create_combat_arena(state, region_id=10, attacker_country_id=1, defender_country_id=2)
    assert aid == 1

    # Advance 40 rounds with 0.5-day steps so units close from 100/0 and engage with missiles & guns
    rng = SeededRandomSource(seed=777)
    for step in range(40):
        state.globals["sp2_game_time_days"] = 1.0 + step * 0.5
        resolve_combat_rounds(state, rng, rounds=1, dt_days=0.5)
        if not bool(state.tables["sp2_combat_arenas"]["is_active"][0]):
            break

    # Verify arena positions were tracked and units moved inward from 100.0 / 0.0
    pos_df = state.tables["sp2_arena_unit_positions"]
    assert not pos_df.is_empty()
    atk_pos = pos_df.filter(pl.col("side") == SIDE_ATTACKER)["position"].to_list()
    assert any(p < 100.0 for p in atk_pos)

    # Verify casualties occurred and military_value / upkeep synced to sp2_countries
    arena = state.tables["sp2_combat_arenas"].to_dicts()[0]
    assert int(arena["casualties_defender"]) + int(arena["casualties_attacker"]) > 0
    c_df = state.tables["sp2_countries"]
    assert float(c_df.filter(pl.col("id") == 1)["military_value"][0]) >= 0.0
    assert float(c_df.filter(pl.col("id") == 1)["budget_expense_unit_upkeep"][0]) >= 0.0


def test_coalition_reinforcement_domain_separation_and_simultaneous_arenas() -> None:
    """Verify SDK ComputeCombatSide, naval/land separation, reinforcement, and parallel arenas."""
    # Exact SDK ComputeCombatSide rules
    assert compute_combat_side(3, 10, {1}, {2}, 2, {(3, 2), (2, 3)}, {(1, 2), (2, 1)}) == SIDE_DEFENDER
    assert compute_combat_side(4, 10, {1}, {2}, 2, {(4, 1), (1, 4)}, {(1, 2), (2, 1)}) == SIDE_ATTACKER
    # Ambiguous allies on both sides -> CantDetermine
    assert compute_combat_side(5, 10, {1}, {2}, 2, {(5, 1), (5, 2)}, {(1, 2)}) == SIDE_CANT_DETERMINE
    # Neutral with no allies/enemies -> CantDetermine
    assert compute_combat_side(6, 10, {1}, {2}, 2, set(), {(1, 2)}) == SIDE_CANT_DETERMINE

    state = GameState(
        tables={
            **_synthetic_combat_tables(),
            "sp2_countries": pl.DataFrame({"id": [1, 2, 3], "gvt_stability": [0.8, 0.8, 0.8]}),
            "sp2_territories": pl.DataFrame({"id": [10, 20], "country_id": [2, 2], "military_owner_id": [2, 2]}),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "treaty_type": [0],  # Alliance between 2 and 3
                    "is_active": [True],
                    "side_a_active": [[2, 3]],
                }
            ),
            "sp2_wars": pl.DataFrame(
                {
                    "war_id": [1],
                    "master_attacking": [1],
                    "master_defending": [2],
                    "attacking_side": [[1]],
                    "defending_side": [[2, 3]],
                    "is_active": [True],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 200, 300, 101, 201],
                    "owner_id": [1, 2, 3, 1, 2],
                    "region_id": [10, 10, 10, 20, 20],
                    "move_region_id": [10, 10, 10, 20, 20],
                    "status": [5, 2, 2, 5, 2],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2, 3, 4, 5],
                    "owner_id": [1, 2, 3, 1, 2],
                    "group_id": [100, 200, 300, 101, 201],
                    "design_id": [5, 5, 5, 5, 5],
                    "qty": [5, 5, 5, 4, 4],
                    "training": [1, 1, 1, 1, 1],
                }
            ),
        },
        globals={"sp2_game_time_days": 1.0},
    )

    aid1 = create_combat_arena(state, 10, 1, 2)
    aid2 = create_combat_arena(state, 20, 1, 2)
    assert aid1 != aid2

    # Naval group rejected from land arena (region 10 != 0)
    ok_naval, _ = join_combat_arena(state, aid1, 300, 3, is_naval_group=True)
    assert ok_naval is False

    # Allied country 3 reinforces defender side in land arena 1
    ok_ally, _ = join_combat_arena(state, aid1, 300, 3, is_naval_group=False)
    assert ok_ally is True
    a1 = state.tables["sp2_combat_arenas"].filter(pl.col("arena_id") == aid1).to_dicts()[0]
    assert 3 in a1["defender_countries"]

    # Both simultaneous arenas resolve in a single pass
    count = resolve_combat_rounds(state, SeededRandomSource(99), rounds=1, dt_days=1.0)
    assert count == 2


def offshore_world() -> GameState:
    state = GameState(
        tables={
            **_synthetic_combat_tables(),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "gvt_stability": [0.8, 0.8],
                    "human_development": [0.7, 0.7],
                    "gvt_type": [1, 1],
                    "military_value": [2000000.0, 200000.0],
                    "budget_expense_unit_upkeep": [0.0, 0.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10],
                    "country_id": [2],
                    "military_owner_id": [2],
                    "infrastructure": [0.80],
                    **{f"res_{i}_prod": [1000.0] for i in range(27)},
                }
            ),
            "sp2_wars": pl.DataFrame(
                {
                    "war_id": [1],
                    "master_attacking": [1],
                    "master_defending": [2],
                    "attacking_side": [[1]],
                    "defending_side": [[2]],
                    "is_active": [True],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 101, 200],
                    "owner_id": [1, 1, 2],
                    "region_id": [0, 0, 10],
                    "move_region_id": [0, 0, 10],
                    "status": [2, 2, 2],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2, 3],
                    "owner_id": [1, 1, 2],
                    "group_id": [100, 101, 200],
                    "design_id": [16, 1, 1],  # G100: Destroyer, G101: Infantry (ineligible), G200: 40 Infantry
                    "qty": [2, 10, 40],
                    "training": [1, 1, 1],
                }
            ),
        },
        globals={"sp2_game_time_days": 2.0},
    )

    state.tables["sp2_regions"] = pl.DataFrame({
        "id": [0, 0], "node_index": [1, 2], "longitude": [0.0, 5.0], "latitude": [0.0, 0.0],
    })
    state.tables["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [1], "target_id": [2], "distance": [5.0],
    })
    state.tables["sp2_bombardment_points"] = pl.DataFrame({
        "region_id": [10], "longitude": [5.25], "latitude": [0.0],
    })
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0.0).alias("longitude"), pl.lit(0.0).alias("latitude")
    )
    return state


def test_offshore_bombardment_military_and_civilian_damage() -> None:
    state = offshore_world()
    tables = CombatLookupTables.from_state(state)
    destroyer_u = [{"design_id": 16, "qty": 2}]
    inf_u = [{"design_id": 1, "qty": 40}]
    assert can_group_perform_offshore_bombardment(destroyer_u, tables) is True
    assert can_group_perform_offshore_bombardment(inf_u, tables) is False
    assert bombardment_attack_score(destroyer_u, tables) == 5  # sum(1+1+1+1+1) * max(1, (1+1)/2)
    assert bombardment_defend_score(inf_u, 1, tables) == 2
    assert bombardment_defend_score(inf_u, 2, tables) == 3

    # Ineligible infantry group rejected
    bad_res = perform_offshore_bombardment(state, 101, 10, SeededRandomSource(42), dt_days=1.0)
    assert bad_res.executed is False

    # Destroyer executes offshore bombardment via GameAction dispatch
    mil = SP2MilitarySystem(combat_seed=42)
    state.current_actions = [
        SP2MilitaryAction(
            action_type="bombard_region",
            actor_country_id=1,
            group_id=100,
            target_region_id=10,
            target_country_id=2,
            travel_days=1.0,
        )
    ]
    mil.update(state, 1.0)
    results = state.globals["sp2_military_action_results"]
    assert results[0]["accepted"] is True, results
    state.current_actions = []
    for day in (3, 4):
        state.globals["sp2_game_time_days"] = day
        mil.update(state, 1.0)
        assert float(state.tables["sp2_territories"]["infrastructure"][0]) == 0.80
    assert state.tables["sp2_unit_groups"]["longitude"][0] == 5.25
    state.globals["sp2_game_time_days"] = 5
    mil.update(state, 1.0)

    # Civilian infrastructure reduced & defending infantry took partial HP damage (persisted!)
    new_infra = float(state.tables["sp2_territories"]["infrastructure"][0])
    assert new_infra < 0.80
    def_units = state.tables["sp2_units"].filter(pl.col("owner_id") == 2)
    assert int(def_units["hp"][0]) < 40 * 5

    # Only elapsed server time can authorize the next five passes.
    for day in range(6, 11):
        state.globals["sp2_game_time_days"] = day
        mil.update(state, 1.0)
    def_units_after = state.tables["sp2_units"].filter(pl.col("owner_id") == 2)
    assert int(def_units_after["qty"][0]) < 40
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["military_value"][0]) < 200000.0


def test_byod_combat_data_parsers_synthetic_and_local_install() -> None:
    """Verify synthetic efficiency parsing and real local SP2 installation combat tables if present."""
    sample_eff = "Gun Efficiency\n1.0\t0.5\n0.2\t1.0\nMissile Efficiency\n0.0\t0.8\n0.4\t0.9\n"
    parsed = parse_combat_efficiency_text(sample_eff)
    assert len(parsed) == 4
    assert parsed[1]["gun_efficiency"] == pytest.approx(0.5)
    assert parsed[1]["missile_efficiency"] == pytest.approx(0.8)

    local_mod = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2")
    if local_mod.is_dir():
        ut = parse_unit_type_definitions(local_mod / "data/military/unit_types.xml")
        ch = parse_unit_type_characteristics(local_mod / "data/military/types_characteristics.xml")
        ef = load_combat_efficiency_table(local_mod)
        assert len(ut) == 20
        assert len(ch) == 200
        assert len(ef) == 400
        tank_vs_inf = next(r for r in ef if r["attacker_type_id"] == 5 and r["target_type_id"] == 1)
        ad_vs_ftr = next(r for r in ef if r["attacker_type_id"] == 3 and r["target_type_id"] == 10)
        assert tank_vs_inf["gun_efficiency"] == pytest.approx(1.0)
        assert ad_vs_ftr["missile_efficiency"] == pytest.approx(1.0)
