"""SDK-verified abstract combat arena (GArena) and casualty accounting for OpenPower-SP2.

Verified against SDK 1.5.7:
- sp2_constants.h L53-59: c_TrainingModifiers = (0.5, 1.0, 1.25, 2.0) for Recruit..Elite
- sp2_constants.h L554-560: c_GroupMilitaryStatusModifiers = (0.25 Parked, 1.0 Ready, 1.5 Fortified, 1.0 Moving)
- sp2_constants.h L818: c_fStabilityCombatStarted = -0.01
- sp2_constants.h L1158: c_iBattleArenaSize = 100
- sp2_combat_arena.cpp L36-184: AddGroup (naval/land separation, actor initialization at 0/100)
- sp2_combat_arena.cpp L191-441: SelectTarget, TargetScore, range check, D20 stealth detection, weapon score
- sp2_combat_arena.cpp L450-591: MoveUnit (30-min cadence, CoveredDistance, furthest-enemy frontline clamp)
- sp2_combat_arena.cpp L880-933: OnUnitsHit (ceiling division (new_hp + unit_hp - 1) // unit_hp)
- sp2_combat_arena.cpp L1053-1067: RefillMissiles (MissileRearmingDelay)
- sp2_combat_arena.cpp L1072-1171: ComputeCombatSide (coalition/alliance/hostility side resolution)
- sp2_combat_arena.cpp L1193-1242: OnIterate (retreat edge completion)

Evidence boundary:
- SP2::GUnit::HitCheck, Damage, DamageReductionRatio, and FiringDelay live in compiled `common_lib.lib`
  and are not shipped as C++ source in SDK 1.5.7. OpenPower-SP2 implements clean, documented formulas
  grounded strictly in the SDK-exposed unit attributes (GunPrecision, MissilePrecision, CounterMesures,
  GunDamage, MissileDamage, Armor, HP, training/status modifiers, and efficiency tables).
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Any

import polars as pl
from sp2.systems.battle_orders import (
    active_battle,
    complete_retreats,
    in_arena,
    reconcile_fleet_contacts,
    side_members,
)
from sp2.systems.land_routes import position
from sp2.systems.naval_routes import naval_rosters, near_contact
from sp2.systems.region_control import settle_battle_control
from sp2.systems.roster_costs import roster_before, sync_casualty_metrics
from sp2.systems.sp2_combat_tables import (
    ARENA_MOVEMENT_INTERVAL_DAYS,
    BATTLE_ARENA_SIZE,
    CombatLookupTables,
    UnitDesignSpec,
    covered_arena_distance,
    missile_rearming_delay_days,
)
from sp2.systems.sp2_group_merge import clear_rendezvous
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    can_participate,
)
from sp2.systems.sp2_random_events import IRandomSource, SeededRandomSource
from sp2.systems.treaty_access import active_war_pairs
from src.shared.state import GameState

# Verified SDK 1.5.7 sp2_constants.h L53-59, L554-560, L818
TRAINING_COMBAT_MODIFIERS: tuple[float, ...] = (0.5, 1.0, 1.25, 2.0)  # Recruit, Regular, Veteran, Elite
STATUS_COMBAT_MODIFIERS: dict[int, float] = {
    STATUS_PARKED: 0.25,
    STATUS_READY: 1.00,
    STATUS_FORTIFIED: 1.50,
    STATUS_MOVING: 1.00,
    STATUS_ATTACKING: 1.00,
}
STABILITY_COMBAT_STARTED_DELTA = -0.01

# Verified SDK 1.5.7 sp2_combat_arena.h L21-22
TARGET_SCORE_CANT_HIT_FOR_NOW = -1.0
TARGET_SCORE_WILL_NEVER_HIT = -2.0

SIDE_ATTACKER = "attacker"
SIDE_DEFENDER = "defender"
SIDE_CANT_DETERMINE = "cant_determine"

WEAPON_GUNS = "guns"
WEAPON_MISSILES = "missiles"
WEAPON_NONE = "none"

DEFAULT_UNIT_ATTACK = 10.0
DEFAULT_UNIT_HP = 100.0


def training_and_status_modifier(training: int, group_status: int) -> float:
    """Combined SDK c_TrainingModifiers[training] * c_GroupMilitaryStatusModifiers[status]."""
    t_idx = max(0, min(len(TRAINING_COMBAT_MODIFIERS) - 1, int(training)))
    return TRAINING_COMBAT_MODIFIERS[t_idx] * STATUS_COMBAT_MODIFIERS.get(int(group_status), 1.0)


def compute_unit_combat_power(
    qty: int,
    training: int,
    group_status: int,
    base_attack: float = DEFAULT_UNIT_ATTACK,
    efficiency: float = 1.0,
) -> float:
    """Compute effective per-round firepower using SDK training & status modifiers."""
    if qty <= 0 or efficiency <= 0.0:
        return 0.0
    return float(qty) * float(base_attack) * float(efficiency) * training_and_status_modifier(training, group_status)


def stealth_detection_check(
    attacker_sensors_lvl: int,
    attacker_sensors_val: float,
    attacker_mod: float,
    target_stealth_val: float,
    target_speed_lvl: int,
    target_mod: float,
    rand_unit: float,
) -> bool:
    """Exact SDK D20 stealth detection check (sp2_combat_arena.cpp L366-402)."""
    atk_sensors = float(attacker_sensors_val) * float(attacker_mod) if attacker_sensors_lvl > 0 else 0.0
    def_stealth = float(target_stealth_val) * float(target_mod)
    def_speed_eff = int(float(target_speed_lvl) * float(target_mod))
    chances = atk_sensors - def_stealth - ((def_speed_eff - int(attacker_sensors_lvl)) * 5.0)
    roll = float(rand_unit) * 100.0
    if roll >= 95.0:
        return True  # Natural 20 always detects
    if roll <= 5.0:
        return False  # Natural 0 always fails
    return roll < chances


def select_weapon(
    gun_eff: float,
    gun_range: float,
    missile_eff: float,
    missile_range: float,
    missile_count: int,
    distance: float,
) -> tuple[str, float]:
    """Select the best in-range weapon (`guns` or `missiles`) and return `(weapon, score)`."""
    dist_denom = max(0.1, float(distance))
    gun_score = (gun_range / dist_denom) * gun_eff if (gun_eff > 0.0 and gun_range >= distance) else -1.0
    mis_score = (
        (missile_range / dist_denom) * missile_eff
        if (missile_eff > 0.0 and missile_range >= distance and missile_count > 0)
        else -1.0
    )
    if mis_score <= 0.0 and gun_score <= 0.0:
        return WEAPON_NONE, TARGET_SCORE_CANT_HIT_FOR_NOW
    if mis_score >= gun_score:
        return WEAPON_MISSILES, mis_score
    return WEAPON_GUNS, gun_score


def compute_target_score(
    attacker_design: UnitDesignSpec,
    attacker_training: int,
    attacker_status: int,
    target_design: UnitDesignSpec,
    target_training: int,
    target_status: int,
    distance: float,
    missile_count: int,
    tables: CombatLookupTables,
    rand_unit: float,
) -> tuple[float, str]:
    """SDK GArena::TargetScore (sp2_combat_arena.cpp L271-441) returning `(score, weapon)`."""
    gun_eff = tables.gun_efficiency(attacker_design.unit_type_id, target_design.unit_type_id)
    mis_eff = tables.missile_efficiency(attacker_design.unit_type_id, target_design.unit_type_id)
    if gun_eff <= 0.0 and mis_eff <= 0.0:
        return TARGET_SCORE_WILL_NEVER_HIT, WEAPON_NONE

    gun_range = tables.characteristic(
        attacker_design.unit_type_id, attacker_design.gun_range_lvl, "gun_range", default=BATTLE_ARENA_SIZE
    )
    mis_range = tables.characteristic(
        attacker_design.unit_type_id, attacker_design.missile_range_lvl, "missile_range", default=0.0
    )
    if gun_range <= 0.0 and mis_range <= 0.0:
        return TARGET_SCORE_WILL_NEVER_HIT, WEAPON_NONE

    if distance > gun_range and distance > mis_range:
        if attacker_design.speed_lvl > 0 or target_design.speed_lvl > 0:
            return TARGET_SCORE_CANT_HIT_FOR_NOW, WEAPON_NONE
        return TARGET_SCORE_WILL_NEVER_HIT, WEAPON_NONE

    # Stealth detection check when characteristics table is loaded
    if tables.has_characteristics_table:
        atk_mod = training_and_status_modifier(attacker_training, attacker_status)
        tgt_mod = training_and_status_modifier(target_training, target_status)
        atk_sensors = tables.characteristic(attacker_design.unit_type_id, attacker_design.sensors_lvl, "sensors")
        tgt_stealth = tables.characteristic(target_design.unit_type_id, target_design.stealth_lvl, "stealth")
        if not stealth_detection_check(
            attacker_design.sensors_lvl,
            atk_sensors,
            atk_mod,
            tgt_stealth,
            target_design.speed_lvl,
            tgt_mod,
            rand_unit,
        ):
            return TARGET_SCORE_CANT_HIT_FOR_NOW, WEAPON_NONE

    weapon, score = select_weapon(gun_eff, gun_range, mis_eff, mis_range, missile_count, distance)
    return score, weapon


def compute_combat_side(
    country_id: int,
    arena_region_id: int,
    existing_attackers: set[int],
    existing_defenders: set[int],
    region_military_owner: int,
    allied_pairs: set[tuple[int, int]],
    war_pairs: set[tuple[int, int]],
) -> str:
    """Exact SDK GArena::ComputeCombatSide (sp2_combat_arena.cpp L1072-1171)."""
    cid = int(country_id)
    if cid in existing_attackers:
        return SIDE_ATTACKER
    if cid in existing_defenders:
        return SIDE_DEFENDER

    if not existing_attackers and not existing_defenders:
        if (cid, int(region_military_owner)) in war_pairs:
            return SIDE_ATTACKER
        return SIDE_DEFENDER

    allies_atk = any((cid, a) in allied_pairs for a in existing_attackers)
    allies_def = any((cid, d) in allied_pairs for d in existing_defenders)
    enemies_atk = any((cid, a) in war_pairs for a in existing_attackers)
    enemies_def = any((cid, d) in war_pairs for d in existing_defenders)

    if allies_atk and allies_def:
        return SIDE_CANT_DETERMINE
    if enemies_atk and enemies_def:
        return SIDE_CANT_DETERMINE
    if not (allies_atk or allies_def or enemies_atk or enemies_def):
        return SIDE_CANT_DETERMINE

    if allies_atk:
        return SIDE_ATTACKER
    if allies_def:
        return SIDE_DEFENDER
    if enemies_atk:
        return SIDE_DEFENDER
    return SIDE_ATTACKER


def _active_alliance_pairs(treaties_df: pl.DataFrame | None) -> set[tuple[int, int]]:
    pairs: set[tuple[int, int]] = set()
    if treaties_df is None or treaties_df.is_empty():
        return pairs
    for row in treaties_df.iter_rows(named=True):
        if bool(row.get("is_active", False)) and int(row.get("treaty_type", -1)) == 0:
            members = [int(x) for x in (row.get("side_a_active") or ())]
            for a in members:
                for b in members:
                    if a != b:
                        pairs.add((a, b))
    return pairs


def _init_arena_positions_for_country(
    pos_rows: list[dict[str, Any]],
    arena_id: int,
    country_id: int,
    side: str,
    unit_type_ids: set[int],
    cur_day: float,
) -> None:
    """Initialize per-(country, unit_type) GArena positions at 100.0 (attacker) or 0.0 (defender)."""
    existing = {
        (int(p["arena_id"]), int(p["country_id"]), int(p["unit_type_id"]))
        for p in pos_rows
    }
    start_pos = BATTLE_ARENA_SIZE if side == SIDE_ATTACKER else 0.0
    withdrawing = next((
        p for p in pos_rows if p["arena_id"] == arena_id and p["country_id"] == country_id
        and p.get("is_retreating")
    ), None)
    for tid in sorted(unit_type_ids):
        key = (int(arena_id), int(country_id), int(tid))
        if key not in existing:
            pos_rows.append(
                {
                    "arena_id": int(arena_id),
                    "country_id": int(country_id),
                    "unit_type_id": int(tid),
                    "side": side,
                    "position": start_pos,
                    "action": "defending" if withdrawing else "attacking",
                    "is_retreating": withdrawing is not None,
                    "strategy_id": withdrawing.get("strategy_id", 0) if withdrawing else 0,
                    "last_movement_day": float(cur_day),
                }
            )


def create_combat_arena(
    state: GameState,
    region_id: int,
    attacker_country_id: int,
    defender_country_id: int,
    *,
    fleets: tuple[int, int] | None = None,
    midpoint: tuple[float, float] | None = None,
) -> int:
    """Create or join an active GArena in `region_id` and apply SDK stability combat hit (-0.01)."""
    arenas = state.tables.get("sp2_combat_arenas")
    rows = arenas.to_dicts() if (arenas is not None and not arenas.is_empty()) else []
    for r in rows:
        if region_id and bool(r["is_active"]) and int(r["region_id"]) == int(region_id):
            return int(r["arena_id"])

    arena_id = max((int(r["arena_id"]) for r in rows), default=0) + 1
    rows.append(
        {
            "arena_id": arena_id,
            "region_id": int(region_id),
            "attacker_country_id": int(attacker_country_id),
            "defender_country_id": int(defender_country_id),
            "attacker_countries": [int(attacker_country_id)],
            "defender_countries": [int(defender_country_id)],
            "attacker_participants": [int(attacker_country_id)],
            "defender_participants": [int(defender_country_id)],
            "attacker_losses": [0, 0, 0, 0],
            "defender_losses": [0, 0, 0, 0],
            "rounds_resolved": 0,
            "casualties_attacker": 0,
            "casualties_defender": 0,
            "is_active": True,
            "winner_country_id": 0,
        }
    )
    if midpoint is not None:
        rows[-1].update(longitude=midpoint[0], latitude=midpoint[1])
        if fleets is not None:
            rows[-1]["fleet_ids"] = sorted(fleets)
    state.update_table("sp2_combat_arenas", pl.DataFrame(rows, infer_schema_length=None))

    # SDK sp2_constants.h L818: c_fStabilityCombatStarted = -0.01
    countries = state.tables.get("sp2_countries")
    if countries is not None and not countries.is_empty() and "gvt_stability" in countries.columns:
        belligerents = [int(attacker_country_id), int(defender_country_id)]
        countries = countries.with_columns(
            pl.when(pl.col("id").cast(pl.Int64).is_in(belligerents))
            .then((pl.col("gvt_stability").cast(pl.Float64) + STABILITY_COMBAT_STARTED_DELTA).clip(0.0, 1.0))
            .otherwise(pl.col("gvt_stability").cast(pl.Float64))
            .alias("gvt_stability")
        )
        state.update_table("sp2_countries", countries)
    return arena_id


def reinforcement_side(state: GameState, arena: dict, country_id: int) -> str:
    return compute_combat_side(
        country_id, arena["region_id"], side_members(arena, "attacker"), side_members(arena, "defender"),
        arena["defender_country_id"], _active_alliance_pairs(state.tables.get("sp2_treaties")),
        active_war_pairs(state.tables.get("sp2_wars")),
    )


def join_combat_arena(
    state: GameState,
    arena_id: int,
    group_id: int,
    country_id: int,
    *,
    is_naval_group: bool = False,
) -> tuple[bool, str]:
    """Reinforce an active GArena using exact SDK AddGroup/ComputeCombatSide rules."""
    arenas = state.tables.get("sp2_combat_arenas")
    if arenas is None or arenas.is_empty():
        return False, "No active combat arenas"
    a_rows = arenas.to_dicts()
    arena = next((a for a in a_rows if int(a["arena_id"]) == int(arena_id) and bool(a["is_active"])), None)
    if arena is None:
        return False, f"Active arena {arena_id} not found"

    reg_id = int(arena["region_id"])
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or not {"group_id", "owner_id", "region_id", "status"}.issubset(groups.columns):
        return False, "Missing combat group"
    matches = groups.filter(pl.col("group_id") == group_id)
    if matches.height != 1:
        return False, "Missing or ambiguous combat group"
    group = matches.row(0, named=True)
    if group["owner_id"] != country_id or group["region_id"] != reg_id or not can_participate(group):
        return False, "Group cannot participate in combat"
    # SDK sp2_combat_arena.cpp L42-47: naval units cannot join land combat and vice versa
    if (reg_id == 0 and not is_naval_group) or (reg_id != 0 and is_naval_group):
        return False, "Naval/land domain mismatch for arena"

    if not reg_id:
        center, point = position(arena), position(group)
        if (
            center is None or point is None or not near_contact(center, point)
            or (group_id, country_id) not in naval_rosters(state.tables, [group_id])
            or active_battle(state.tables, country_id, 0, group_id)
        ):
            return False, "Fleet unavailable at this contact"
        arena["fleet_ids"] = sorted({*arena["fleet_ids"], group_id})
    side = reinforcement_side(state, arena, country_id)
    if side == SIDE_CANT_DETERMINE:
        return False, "Country cannot determine combat side (ambiguous or neutral)"

    atk_set = side_members(arena, "attacker")
    def_set = side_members(arena, "defender")
    if side == SIDE_ATTACKER:
        atk_set.add(int(country_id))
    else:
        def_set.add(int(country_id))
    arena["attacker_countries"] = sorted(atk_set)
    arena["defender_countries"] = sorted(def_set)
    for team, members in (("attacker", atk_set), ("defender", def_set)):
        # Keep withdrawn countries in the summary, separate from active combatants.
        history = team + "_participants"
        if arena.get(history) is not None:
            arena[history] = sorted(set(arena[history]) | members)
    state.update_table("sp2_combat_arenas", pl.DataFrame(a_rows, infer_schema_length=None))

    # Initialize arena unit-type positions for reinforcing country if positions table exists
    tables = CombatLookupTables.from_state(state)
    units = state.tables.get("sp2_units")
    if units is not None and "design_id" in units and not units.is_empty():
        tids = {
            tables.design(int(u["design_id"])).unit_type_id
            for u in units.iter_rows(named=True)
            if int(u["group_id"]) == int(group_id) and int(u["qty"]) > 0
        }
        if tids:
            pos_tbl = state.tables.get("sp2_arena_unit_positions")
            pos_rows = pos_tbl.to_dicts() if (pos_tbl is not None and not pos_tbl.is_empty()) else []
            cur_day = float(state.globals.get("sp2_game_time_days", 0.0))
            _init_arena_positions_for_country(pos_rows, int(arena_id), int(country_id), side, tids, cur_day)
            state.update_table("sp2_arena_unit_positions", pl.DataFrame(pos_rows, infer_schema_length=None))

    return True, f"Joined arena {arena_id} as {side}"


def _apply_unit_hp_damage(unit_row: dict[str, Any], hp_damage: int, unit_hp: int) -> int:
    """Exact SDK GArena::OnUnitsHit HP -> Qty ceiling division (sp2_combat_arena.cpp L896-902)."""
    if hp_damage <= 0:
        return 0
    prev_qty = int(unit_row["qty"])
    if prev_qty <= 0:
        return 0
    u_hp = max(1, int(unit_hp))
    cur_hp = int(unit_row.get("hp", prev_qty * u_hp) or (prev_qty * u_hp))
    dmg = min(cur_hp, int(hp_damage))
    new_hp = cur_hp - dmg
    new_qty = (new_hp + u_hp - 1) // u_hp if new_hp > 0 else 0
    unit_row["hp"] = new_hp
    unit_row["qty"] = new_qty
    return max(0, prev_qty - new_qty)


def _apply_side_damage(
    unit_rows: list[dict[str, Any]],
    target_indices: list[int],
    total_damage: float,
    unit_hp: float = DEFAULT_UNIT_HP,
) -> int:
    """Distribute aggregate firepower across target units (fallback when detailed tables absent)."""
    if total_damage <= 0.0 or not target_indices:
        return 0
    rem_kills = math.floor(total_damage / max(1.0, float(unit_hp)))
    if rem_kills <= 0:
        return 0
    casualties = 0
    for idx in target_indices:
        if rem_kills <= 0:
            break
        q = int(unit_rows[idx]["qty"])
        if q <= 0:
            continue
        lost = min(q, rem_kills)
        unit_rows[idx]["qty"] = q - lost
        rem_kills -= lost
        casualties += lost
    return casualties


def _fall_back(position: float, distance: float, attacker: bool) -> float:
    # Equal outward and return steps can leave a rounding residual at
    # the edge, delaying a completed withdrawal by one combat interval.
    edge = BATTLE_ARENA_SIZE if attacker else 0.0
    if distance > 0 and abs(edge - position) - distance <= math.ulp(BATTLE_ARENA_SIZE):
        return edge
    return position + distance if attacker else position - distance


def _resolve_detailed_arena_round(
    arena: dict[str, Any],
    u_rows: list[dict[str, Any]],
    group_by_id: dict[int, dict[str, Any]],
    atk_u_idx: list[int],
    def_u_idx: list[int],
    pos_rows: list[dict[str, Any]],
    tables: CombatLookupTables,
    rand: IRandomSource,
    cur_day: float,
    dt_days: float,
) -> tuple[int, int]:
    """Execute one SDK-backed GArena round with positioning, stealth, weapons, missiles, and armor."""
    arena_id = int(arena["arena_id"])
    atk_cids = {int(x) for x in (arena.get("attacker_countries") or [arena["attacker_country_id"]])}

    # Ensure every participating (country, unit_type) has an arena position record
    for side_label, u_indices in ((SIDE_ATTACKER, atk_u_idx), (SIDE_DEFENDER, def_u_idx)):
        by_country: dict[int, set[int]] = {}
        for i in u_indices:
            cid = int(u_rows[i]["owner_id"])
            tid = tables.design(int(u_rows[i]["design_id"])).unit_type_id
            by_country.setdefault(cid, set()).add(tid)
        for cid, tids in by_country.items():
            _init_arena_positions_for_country(pos_rows, arena_id, cid, side_label, tids, cur_day)

    pos_lookup: dict[tuple[int, int], dict[str, Any]] = {
        (int(p["country_id"]), int(p["unit_type_id"])): p
        for p in pos_rows
        if int(p["arena_id"]) == arena_id
    }

    # Initialize per-unit missile payload & HP if missing
    for i in (*atk_u_idx, *def_u_idx):
        u = u_rows[i]
        d = tables.design(int(u["design_id"]))
        ut = tables.unit_type(d.unit_type_id)
        if "hp" not in u or u["hp"] is None:
            u["hp"] = int(u["qty"]) * max(1, ut.hp)
        if "missile_count" not in u or u["missile_count"] is None:
            payload = int(tables.characteristic(d.unit_type_id, d.missile_payload_lvl, "missile_payload"))
            u["missile_count"] = payload
        if "no_more_missiles_day" not in u or u["no_more_missiles_day"] is None:
            u["no_more_missiles_day"] = -1.0

    # Refill missiles when rearming delay elapsed (sp2_combat_arena.cpp L1053-1067)
    for i in (*atk_u_idx, *def_u_idx):
        u = u_rows[i]
        d = tables.design(int(u["design_id"]))
        ut = tables.unit_type(d.unit_type_id)
        if int(u["missile_count"]) == 0 and d.missile_payload_lvl > 0 and ut.missile_rearming_delay >= 0.0:
            rearm_days = missile_rearming_delay_days(ut.missile_rearming_delay)
            if float(u["no_more_missiles_day"]) >= 0.0 and (cur_day - float(u["no_more_missiles_day"])) >= rearm_days:
                u["missile_count"] = int(
                    tables.characteristic(d.unit_type_id, d.missile_payload_lvl, "missile_payload")
                )
                u["no_more_missiles_day"] = -1.0

    # Compute furthest enemy frontline positions (sp2_combat_arena.cpp L947-989)
    furthest_atk = min(
        (float(pos_lookup[(int(u_rows[i]["owner_id"]), tables.design(int(u_rows[i]["design_id"])).unit_type_id)]["position"])
         for i in atk_u_idx),
        default=BATTLE_ARENA_SIZE,
    )
    furthest_def = max(
        (float(pos_lookup[(int(u_rows[i]["owner_id"]), tables.design(int(u_rows[i]["design_id"])).unit_type_id)]["position"])
         for i in def_u_idx),
        default=0.0,
    )

    # SDK sp2_combat_arena.cpp:450–591,711–749 shares one movement
    # clock per country and type. Dividing a stack cannot speed it up.
    speeds: dict[tuple[int, int], list[float]] = {}
    for i in (*atk_u_idx, *def_u_idx):
        design = tables.design(int(u_rows[i]["design_id"]))
        key = int(u_rows[i]["owner_id"]), design.unit_type_id
        if design.speed_lvl:
            speeds.setdefault(key, []).append(
                tables.characteristic(design.unit_type_id, design.speed_lvl, "speed")
            )
    for i in (*atk_u_idx, *def_u_idx):
        u = u_rows[i]
        d = tables.design(int(u["design_id"]))
        cid = int(u["owner_id"])
        values = speeds.pop((cid, d.unit_type_id), None)
        if not values:
            continue
        p = pos_lookup[(cid, d.unit_type_id)]
        step_dt = max(float(dt_days), cur_day - float(p["last_movement_day"]))
        if step_dt < ARENA_MOVEMENT_INTERVAL_DAYS:
            continue
        speed = math.fsum(values) / len(values)
        delta_pos = covered_arena_distance(step_dt, speed)
        p["last_movement_day"] = cur_day
        is_atk = cid in atk_cids

        if p["action"] == "defending" or bool(p.get("is_retreating", False)):
            p["position"] = _fall_back(float(p["position"]), delta_pos, is_atk)
        else:
            # Advance only if no enemy is currently in weapon range
            enemies = def_u_idx if is_atk else atk_u_idx
            gun_r = tables.characteristic(d.unit_type_id, d.gun_range_lvl, "gun_range")
            mis_r = tables.characteristic(d.unit_type_id, d.missile_range_lvl, "missile_range") if int(u["missile_count"]) > 0 else 0.0
            max_r = max(gun_r, mis_r)
            has_in_range = any(
                abs(
                    float(p["position"])
                    - float(pos_lookup[(int(u_rows[j]["owner_id"]), tables.design(int(u_rows[j]["design_id"])).unit_type_id)]["position"])
                )
                <= max_r
                for j in enemies
            )
            if not has_in_range and max_r > 0.0:
                if is_atk:
                    new_p = max(0.0, float(p["position"]) - delta_pos)
                    if not tables.is_air_type(d.unit_type_id):
                        new_p = max(new_p, furthest_def)
                    p["position"] = new_p
                else:
                    new_p = min(BATTLE_ARENA_SIZE, float(p["position"]) + delta_pos)
                    if not tables.is_air_type(d.unit_type_id):
                        new_p = min(new_p, furthest_atk)
                    p["position"] = new_p

    # Phase 2: Simultaneous target selection & damage calculation
    pending_damage: dict[int, int] = {}
    for shooter_idx in (*atk_u_idx, *def_u_idx):
        shooter = u_rows[shooter_idx]
        qty = int(shooter["qty"])
        if qty <= 0:
            continue
        s_cid = int(shooter["owner_id"])
        s_design = tables.design(int(shooter["design_id"]))
        s_status = int(group_by_id[int(shooter["group_id"])]["status"])
        s_pos = float(pos_lookup[(s_cid, s_design.unit_type_id)]["position"])
        enemies = def_u_idx if s_cid in atk_cids else atk_u_idx

        best_score = 0.0
        best_target_idx = -1
        best_weapon = WEAPON_NONE
        for tgt_idx in enemies:
            tgt = u_rows[tgt_idx]
            if int(tgt["qty"]) <= 0:
                continue
            t_design = tables.design(int(tgt["design_id"]))
            t_status = int(group_by_id[int(tgt["group_id"])]["status"])
            t_pos = float(pos_lookup[(int(tgt["owner_id"]), t_design.unit_type_id)]["position"])
            dist = abs(s_pos - t_pos)
            score, weapon = compute_target_score(
                s_design,
                int(shooter["training"]),
                s_status,
                t_design,
                int(tgt["training"]),
                t_status,
                dist,
                int(shooter["missile_count"]),
                tables,
                rand.uniform_unit(),
            )
            if score > best_score and weapon != WEAPON_NONE:
                best_score = score
                best_target_idx = tgt_idx
                best_weapon = weapon

        if best_target_idx < 0:
            continue

        tgt = u_rows[best_target_idx]
        t_design = tables.design(int(tgt["design_id"]))
        t_status = int(group_by_id[int(tgt["group_id"])]["status"])
        s_mod = training_and_status_modifier(int(shooter["training"]), s_status)
        t_mod = training_and_status_modifier(int(tgt["training"]), t_status)

        if best_weapon == WEAPON_MISSILES:
            eff = tables.missile_efficiency(s_design.unit_type_id, t_design.unit_type_id)
            prec = tables.characteristic(s_design.unit_type_id, s_design.missile_precision_lvl, "missile_precision", default=50.0)
            base_dmg = tables.characteristic(s_design.unit_type_id, s_design.missile_damage_lvl, "missile_damage", default=10.0)
            # Consume missile payload
            shooter["missile_count"] = max(0, int(shooter["missile_count"]) - 1)
            if int(shooter["missile_count"]) == 0:
                shooter["no_more_missiles_day"] = cur_day
        else:
            eff = tables.gun_efficiency(s_design.unit_type_id, t_design.unit_type_id)
            prec = tables.characteristic(s_design.unit_type_id, s_design.gun_precision_lvl, "gun_precision", default=50.0)
            base_dmg = tables.characteristic(s_design.unit_type_id, s_design.gun_damage_lvl, "gun_damage", default=10.0)

        # Precision vs countermeasures hit check (D20-bounded roll)
        cm = tables.characteristic(t_design.unit_type_id, t_design.countermeasures_lvl, "countermeasures", default=0.0)
        hit_chance = (prec * s_mod) - (cm * t_mod)
        hit_roll = rand.uniform_unit() * 100.0
        if hit_roll < 95.0 and (hit_roll <= 5.0 or hit_roll >= hit_chance):
            continue

        # Armor damage reduction (documented bounded reduction from SDK Armor characteristic)
        armor = tables.characteristic(t_design.unit_type_id, t_design.armor_lvl, "armor", default=0.0)
        armor_factor = 100.0 / (100.0 + max(0.0, armor * t_mod))
        dmg_hp = math.floor(float(qty) * base_dmg * eff * s_mod * armor_factor)
        if dmg_hp > 0:
            pending_damage[best_target_idx] = pending_damage.get(best_target_idx, 0) + dmg_hp

    # Phase 3: Apply HP damage using exact SDK OnUnitsHit ceiling division
    atk_lost = 0
    def_lost = 0
    for tgt_idx, dmg_hp in pending_damage.items():
        u = u_rows[tgt_idx]
        d = tables.design(int(u["design_id"]))
        unit_hp = tables.unit_type(d.unit_type_id).hp
        lost = _apply_unit_hp_damage(u, dmg_hp, unit_hp)
        if lost:
            side = "attacker" if int(u["owner_id"]) in atk_cids else "defender"
            losses = arena.get(side + "_losses")
            definition = tables.unit_types.get(d.unit_type_id)
            if losses is not None and definition is not None and 0 <= definition.category < 4:
                losses[definition.category] += lost
        if int(u["owner_id"]) in atk_cids:
            atk_lost += lost
        else:
            def_lost += lost

    return atk_lost, def_lost


def _publish_survivors(
    state: GameState,
    groups: list[dict],
    roster: list[dict],
    destroyed: set[int],
    detailed: bool,
) -> None:
    units = state.tables["sp2_units"]
    group_table = state.tables["sp2_unit_groups"]
    # A world roster can have thousands of noncombatants before the first
    # fighter. Schema inference on the first 100 rows loses HP and ammunition.
    schema = dict(units.schema)
    if detailed:
        for field, dtype in (
            ("hp", pl.Int64),
            ("missile_count", pl.Int64),
            ("no_more_missiles_day", pl.Float64),
        ):
            if field not in schema or schema[field] == pl.Null:
                schema[field] = dtype
    if destroyed:
        removed = [roster[i] for i in sorted(destroyed)]
        roster = [unit for i, unit in enumerate(roster) if i not in destroyed]
        affected = {unit["group_id"] for unit in removed}
        counts = Counter(unit["group_id"] for unit in roster)
        groups = [
            g for g in groups if g["group_id"] not in affected or counts[g["group_id"]]
        ]
        if "unit_count" in group_table:
            for group in groups:
                if group["group_id"] in affected:
                    group["unit_count"] = counts[group["group_id"]]
        extinct = [
            unit["unit_id"] for unit in removed if unit.get("unit_id") is not None
        ]
        for name in ("sp2_training_queue", "sp2_selling_units"):
            table = state.tables.get(name)
            if extinct and table is not None and "unit_id" in table:
                state.update_table(
                    name,
                    table.filter(~pl.col("unit_id").is_in(extinct).fill_null(False)),
                )
    state.update_table(
        "sp2_unit_groups", pl.DataFrame(groups, schema=group_table.schema)
    )
    state.update_table("sp2_units", pl.DataFrame(roster, schema=schema))


def resolve_combat_rounds(
    state: GameState,
    rng: IRandomSource | None = None,
    *,
    rounds: int = 1,
    status_ready: int = STATUS_READY,
    dt_days: float = 0.25,
) -> int:
    """Resolve `rounds` of combat across all active arenas, updating units, casualties, and control."""
    arenas = state.tables.get("sp2_combat_arenas")
    groups = state.tables.get("sp2_unit_groups")
    units = state.tables.get("sp2_units")
    if (
        arenas is None
        or arenas.is_empty()
        or not arenas["is_active"].any()
        or groups is None
        or units is None
    ):
        return 0

    rand = rng or SeededRandomSource(2001)
    tables = CombatLookupTables.from_state(state)
    use_detailed = tables.has_efficiency_table or tables.has_characteristics_table
    cur_day = float(state.globals.get("sp2_game_time_days", 0.0))

    a_rows = arenas.to_dicts()
    g_rows = groups.to_dicts()
    u_rows = units.to_dicts()
    pos_tbl = state.tables.get("sp2_arena_unit_positions")
    pos_rows = pos_tbl.to_dicts() if (pos_tbl is not None and not pos_tbl.is_empty()) else []

    group_by_id = {int(g["group_id"]): g for g in g_rows}
    news: list[dict[str, Any]] = list(state.globals.get("sp2_combat_news", ()))
    resolved_count = 0
    finished: list[dict] = []
    any_casualties = False
    destroyed: set[int] = set()
    fleet_departure = False

    for arena in a_rows:
        if not bool(arena["is_active"]):
            continue
        atk_cid = int(arena["attacker_country_id"])
        def_cid = int(arena["defender_country_id"])
        atk_cids = side_members(arena, "attacker")
        def_cids = side_members(arena, "defender")

        for _ in range(max(1, int(rounds))):
            atk_u_idx = [
                i
                for i, u in enumerate(u_rows)
                if int(u["qty"]) > 0
                and int(u["owner_id"]) in atk_cids
                and can_participate(group_by_id.get(int(u["group_id"]), {}))
                and group_by_id[int(u["group_id"])].get("owner_id") == u["owner_id"]
                and in_arena(arena, group_by_id[int(u["group_id"])])
            ]
            def_u_idx = [
                i
                for i, u in enumerate(u_rows)
                if int(u["qty"]) > 0
                and int(u["owner_id"]) in def_cids
                and can_participate(group_by_id.get(int(u["group_id"]), {}))
                and group_by_id[int(u["group_id"])].get("owner_id") == u["owner_id"]
                and in_arena(arena, group_by_id[int(u["group_id"])])
            ]
            if not atk_u_idx or not def_u_idx:
                arena["is_active"] = False
                survivors = {u_rows[i]["owner_id"] for i in atk_u_idx + def_u_idx}
                if atk_u_idx and atk_cid not in survivors:
                    arena["attacker_country_id"] = atk_cid = min(survivors)
                if def_u_idx and def_cid not in survivors:
                    arena["defender_country_id"] = def_cid = min(survivors)
                arena["winner_country_id"] = atk_cid if atk_u_idx else (def_cid if def_u_idx else 0)
                break

            if use_detailed:
                atk_lost, def_lost = _resolve_detailed_arena_round(
                    arena, u_rows, group_by_id, atk_u_idx, def_u_idx, pos_rows, tables, rand, cur_day, dt_days
                )
            else:
                atk_var = 0.9 + 0.2 * rand.uniform_unit()
                def_var = 0.9 + 0.2 * rand.uniform_unit()
                atk_power = sum(
                    compute_unit_combat_power(
                        int(u_rows[i]["qty"]),
                        int(u_rows[i]["training"]),
                        int(group_by_id[int(u_rows[i]["group_id"])]["status"]),
                    )
                    for i in atk_u_idx
                ) * atk_var
                def_power = sum(
                    compute_unit_combat_power(
                        int(u_rows[i]["qty"]),
                        int(u_rows[i]["training"]),
                        int(group_by_id[int(u_rows[i]["group_id"])]["status"]),
                    )
                    for i in def_u_idx
                ) * def_var
                def_lost = _apply_side_damage(u_rows, def_u_idx, atk_power)
                atk_lost = _apply_side_damage(u_rows, atk_u_idx, def_power)

            if atk_lost > 0 or def_lost > 0:
                any_casualties = True
                previous = len(destroyed)
                destroyed.update(i for i in (*atk_u_idx, *def_u_idx) if u_rows[i]["qty"] <= 0)
                if arena["region_id"] == 0 and len(destroyed) > previous:
                    fleet_departure = True
            arena["casualties_defender"] = int(arena["casualties_defender"]) + def_lost
            arena["casualties_attacker"] = int(arena["casualties_attacker"]) + atk_lost
            arena["rounds_resolved"] = int(arena["rounds_resolved"]) + 1
            resolved_count += 1

            leaving = complete_retreats(
                arena, pos_rows, group_by_id, u_rows, atk_u_idx + def_u_idx, tables
            ) if use_detailed else set()
            if leaving:
                if arena["region_id"] == 0:
                    fleet_departure = True
                atk_cids.difference_update(leaving)
                def_cids.difference_update(leaving)
                arena["attacker_countries"] = sorted(atk_cids)
                arena["defender_countries"] = sorted(def_cids)
            atk_alive = {u_rows[i]["owner_id"] for i in atk_u_idx if u_rows[i]["qty"] > 0} - leaving
            def_alive = {u_rows[i]["owner_id"] for i in def_u_idx if u_rows[i]["qty"] > 0} - leaving
            if atk_alive and atk_cid not in atk_alive:
                arena["attacker_country_id"] = atk_cid = min(atk_alive)
            if def_alive and def_cid not in def_alive:
                arena["defender_country_id"] = def_cid = min(def_alive)
            if not atk_alive or not def_alive:
                arena["is_active"] = False
                arena["winner_country_id"] = atk_cid if atk_alive else (def_cid if def_alive else 0)
                break

        if not arena["is_active"]:
            finished.append(arena)
            participants = atk_cids | def_cids
            for g in g_rows:
                if can_participate(g) and in_arena(arena, g) and g["owner_id"] in participants:
                    g["status"] = int(status_ready)
            news.append({
                key: int(arena[key]) for key in (
                    "arena_id", "region_id", "winner_country_id", "casualties_attacker", "casualties_defender"
                )
            })

    state.update_table("sp2_combat_arenas", pl.DataFrame(a_rows, infer_schema_length=None))
    before = roster_before(state) if any_casualties else None
    _publish_survivors(state, g_rows, u_rows, destroyed, use_detailed)
    if pos_rows:
        state.update_table("sp2_arena_unit_positions", pl.DataFrame(pos_rows, infer_schema_length=None))
    elif pos_tbl is not None and not pos_tbl.is_empty():
        state.update_table("sp2_arena_unit_positions", pos_tbl.clear())
    if fleet_departure:
        reconcile_fleet_contacts(state)
    if news:
        state.globals["sp2_combat_news"] = news

    settle_battle_control(state, finished)

    if before is not None:
        sync_casualty_metrics(state, before)

    return resolved_count


def retreat_group_from_arena(
    state: GameState,
    actor_country_id: int,
    group_id: int,
    retreat_region_id: int,
    *,
    status_ready: int = STATUS_READY,
) -> tuple[bool, str]:
    """Compatibility for abstract scenarios without a map graph or tactical positions."""
    if any(key in state.tables for key in (
        "sp2_region_adjacency", "sp2_world_meta", "sp2_unit_type_characteristics",
        "sp2_shore_links",
        "sp2_combat_efficiency", "sp2_arena_unit_positions",
    )):
        return False, "Use a battle strategy to withdraw"
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or groups.is_empty():
        return False, "Missing sp2_unit_groups"
    g_rows = groups.to_dicts()
    g_row = next((g for g in g_rows if int(g["group_id"]) == int(group_id)), None)
    if g_row is None or int(g_row["owner_id"]) != int(actor_country_id):
        return False, "Unit group not found or unauthorized"

    arenas = state.tables.get("sp2_combat_arenas")
    territories = state.tables.get("sp2_territories")
    if arenas is None or territories is None or "military_owner_id" not in territories:
        return False, "Missing arena or military control"
    region = g_row["region_id"]
    if not region:
        return False, "Use the battle strategy to withdraw a fleet"
    candidates = [
        (a, side) for a in arenas.iter_rows(named=True)
        if a["is_active"] and a["region_id"] == region
        for side in ("attacker", "defender") if actor_country_id in side_members(a, side)
    ]
    if len(candidates) != 1 or not can_participate(g_row):
        return False, "Group is not fighting"
    if retreat_region_id == region or territories.filter(
        (pl.col("id") == retreat_region_id) & (pl.col("military_owner_id") == actor_country_id)
    ).height != 1:
        return False, "Withdrawal requires another controlled region"
    g_row["region_id"] = int(retreat_region_id)
    g_row["move_region_id"] = int(retreat_region_id)
    clear_rendezvous(g_row)
    g_row["status"] = int(status_ready)
    if "path_waypoints" in g_row:
        g_row["path_waypoints"] = []
    if "waypoint_count" in g_row:
        g_row["waypoint_count"] = 0
    if "path_node_ids" in g_row:
        g_row["path_node_ids"] = []
        g_row["move_city_id"] = None
    if "move_days_remaining" in g_row:
        g_row["move_days_remaining"] = 0.0
    state.update_table("sp2_unit_groups", pl.DataFrame(g_rows, schema=groups.schema))
    arena, side = candidates[0]
    members = side_members(arena, side)
    if not any(g["region_id"] == region and g["owner_id"] in members and can_participate(g) for g in g_rows):
        winner = arena["attacker_country_id" if side == "defender" else "defender_country_id"]
        target = pl.col("arena_id") == arena["arena_id"]
        state.update_table("sp2_combat_arenas", arenas.with_columns(
            (pl.col("is_active") & ~target).alias("is_active"),
            pl.when(target).then(winner).otherwise(pl.col("winner_country_id")).alias("winner_country_id"),
        ))
        settle_battle_control(state, [{**arena, "winner_country_id": winner}])
        state.update_table("sp2_unit_groups", pl.DataFrame([
            {**g, "status": status_ready} if g["region_id"] == region
            and g["status"] == STATUS_ATTACKING and g["owner_id"] == winner else g for g in g_rows
        ], schema=groups.schema))
    return True, "Group retreated"
