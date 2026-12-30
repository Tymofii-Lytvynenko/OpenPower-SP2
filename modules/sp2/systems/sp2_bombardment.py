"""SDK-verified naval offshore bombardment mechanics for OpenPower-SP2.

Verified against SDK 1.5.7:
- sp2_unit_mover.cpp L56-58, L2994-3167:
  * c_fOffShoreBombardmentsFrequencyDays = 1.0
  * c_fOffshoreBombardmentImpactOnResourcePercent = 0.01
  * c_fOffshoreBombardmentImpactOnInfrastructure = 0.01
  * global_mod = max(1.0, dt_days / 1.0) * (rand + 0.2)
  * military damage = max(1, int(max(attack_score - defend_score, 1) * global_mod))
- sp2_data_control_layer.cpp L8217-8282:
  * BombardmentAttackSumCharacteristics (Destroyer=16, AircraftCarrier=19)
  * BombardmentDefendSumCharacteristics ((speed + armor) * status_modifier)
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import polars as pl
from sp2.systems.sp2_combat_tables import (
    OFFSHORE_BOMBARDMENT_UNIT_TYPES,
    CombatLookupTables,
)
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_PARKED,
    STATUS_READY,
    can_participate,
)
from sp2.systems.sp2_random_events import IRandomSource, SeededRandomSource
from sp2.systems.treaty_access import active_war_pairs
from src.shared.state import GameState

OFFSHORE_BOMBARDMENT_FREQUENCY_DAYS = 1.0
OFFSHORE_BOMBARDMENT_RESOURCE_IMPACT = 0.01
OFFSHORE_BOMBARDMENT_INFRASTRUCTURE_IMPACT = 0.01

# SDK sp2_constants.h:554–560 indexes Ready before Fortified.
_STATUS_MODIFIERS = {STATUS_PARKED: 0.25, STATUS_READY: 1.0, STATUS_FORTIFIED: 1.5}


@dataclass(frozen=True)
class BombardmentResult:
    executed: bool
    reason: str
    hp_damage_dealt: int = 0
    units_destroyed: int = 0
    infrastructure_loss: float = 0.0
    resource_index_hit: int = -1
    resource_production_loss: float = 0.0


def can_group_perform_offshore_bombardment(
    group_units: Sequence[dict[str, Any]],
    tables: CombatLookupTables,
) -> bool:
    """True when the group has at least one living Destroyer (16) or Aircraft Carrier (19)."""
    for u in group_units:
        if int(u.get("qty", 0)) <= 0:
            continue
        design = tables.design(int(u.get("design_id", 0)))
        if design.unit_type_id in OFFSHORE_BOMBARDMENT_UNIT_TYPES:
            return True
    return False


def bombardment_attack_score(
    group_units: Sequence[dict[str, Any]],
    tables: CombatLookupTables,
) -> int:
    """Exact SDK BombardmentAttackSumCharacteristics (sp2_data_control_layer.cpp L8217-8249)."""
    total_sum = 0
    precision_total = 0
    denom = 0
    for u in group_units:
        if int(u.get("qty", 0)) <= 0:
            continue
        d = tables.design(int(u.get("design_id", 0)))
        if d.unit_type_id in OFFSHORE_BOMBARDMENT_UNIT_TYPES:
            total_sum += (
                d.sensors_lvl
                + d.gun_damage_lvl
                + d.gun_range_lvl
                + d.missile_damage_lvl
                + d.missile_range_lvl
            )
            precision_total += d.gun_precision_lvl + d.missile_precision_lvl
            denom += 2
    if denom <= 0:
        return 0
    precision_avg = max(1.0, float(precision_total) / float(denom))
    return int(precision_avg * float(total_sum))


def bombardment_defend_score(
    group_units: Sequence[dict[str, Any]],
    group_status: int,
    tables: CombatLookupTables,
) -> int:
    """Exact SDK BombardmentDefendSumCharacteristics (sp2_data_control_layer.cpp L8254-8282)."""
    total_sum = 0
    for u in group_units:
        if int(u.get("qty", 0)) <= 0:
            continue
        d = tables.design(int(u.get("design_id", 0)))
        total_sum += d.speed_lvl + d.armor_lvl
    mod = _STATUS_MODIFIERS.get(int(group_status), 1.0)
    return int(float(total_sum) * mod)


def perform_offshore_bombardment(
    state: GameState,
    attacker_group_id: int,
    target_region_id: int,
    rng: IRandomSource | None = None,
    *,
    dt_days: float = OFFSHORE_BOMBARDMENT_FREQUENCY_DAYS,
    modifier: float | None = None,
) -> BombardmentResult:
    """Execute one SDK offshore bombardment pass against military and civilian targets in a region."""
    if dt_days < OFFSHORE_BOMBARDMENT_FREQUENCY_DAYS:
        return BombardmentResult(False, "Bombardment frequency interval not yet elapsed")

    groups = state.tables.get("sp2_unit_groups")
    units = state.tables.get("sp2_units")
    territories = state.tables.get("sp2_territories")
    if groups is None or groups.is_empty() or units is None or units.is_empty():
        return BombardmentResult(False, "Missing sp2_unit_groups or sp2_units")

    tables = CombatLookupTables.from_state(state)
    rand = rng or SeededRandomSource(2001)

    attacker = groups.filter(pl.col("group_id") == attacker_group_id)
    if attacker.height != 1:
        return BombardmentResult(False, f"Attacker group {attacker_group_id} not found or ambiguous")

    living = units.filter(pl.col("qty") > 0)
    atk_units = living.filter(pl.col("group_id") == attacker_group_id).to_dicts()
    if not can_group_perform_offshore_bombardment(atk_units, tables):
        return BombardmentResult(False, "Group cannot perform offshore bombardment (requires Destroyer or Carrier)")

    atk_owner = int(attacker["owner_id"].item())
    war_pairs = active_war_pairs(state.tables.get("sp2_wars"))
    time_ratio = max(1.0, float(dt_days) / OFFSHORE_BOMBARDMENT_FREQUENCY_DAYS)
    global_mod = time_ratio * (rand.uniform_unit() + 0.2) if modifier is None else modifier

    # 1. Military target damage (random hostile group in target_region_id)
    local = groups.filter(
        pl.col("region_id") == target_region_id, pl.col("group_id").is_in(living["group_id"].implode())
    )
    enemy_groups = [
        g for g in local.iter_rows(named=True)
        if can_participate(g) and (atk_owner, int(g["owner_id"])) in war_pairs
    ]

    hp_damage_dealt = 0
    units_destroyed = 0
    if enemy_groups:
        idx = min(len(enemy_groups) - 1, int(rand.uniform_unit() * len(enemy_groups)))
        target_group = enemy_groups[idx]
        tgt_gid = int(target_group["group_id"])
        indexed = units.with_row_index()
        defenders = indexed.filter(pl.col("group_id") == tgt_gid, pl.col("qty") > 0).to_dicts()
        atk_score = bombardment_attack_score(atk_units, tables)
        def_score = bombardment_defend_score(defenders, int(target_group["status"]), tables)
        rem_hp_dmg = max(1, int(max(atk_score - def_score, 1) * global_mod))

        changes_by_row = []
        for u in defenders:
            if rem_hp_dmg <= 0:
                break
            d = tables.design(int(u.get("design_id", 0)))
            unit_hp = max(1, tables.unit_type(d.unit_type_id).hp)
            prev_qty = int(u["qty"])
            cur_hp = int(u.get("hp", prev_qty * unit_hp) or (prev_qty * unit_hp))
            dmg = min(cur_hp, rem_hp_dmg)
            new_hp = cur_hp - dmg
            new_qty = (new_hp + unit_hp - 1) // unit_hp if new_hp > 0 else 0
            changes_by_row.append((u["index"], new_hp, new_qty))
            hp_damage_dealt += dmg
            units_destroyed += max(0, prev_qty - new_qty)
            rem_hp_dmg -= dmg

        if "hp" not in indexed:
            indexed = indexed.with_columns(pl.lit(None, dtype=pl.Int64).alias("hp"))
        schema = {key: indexed.schema[key] for key in ("index", "hp", "qty")}
        changes_frame = pl.DataFrame(changes_by_row, schema=schema, orient="row")
        lost = changes_frame.filter(pl.col("qty") == 0)["index"]
        remaining = indexed.update(changes_frame, on="index").filter(~pl.col("index").is_in(lost.implode()))
        state.update_table("sp2_units", remaining.drop("index"))

    # 2. Civilian damage: random resource production (-1% * global_mod) & infrastructure (-1% * global_mod)
    infra_loss = 0.0
    res_idx_hit = min(26, int(rand.uniform_unit() * 27))
    res_loss = 0.0

    if territories is not None and not territories.is_empty():
        target = pl.col("id") == target_region_id
        match = territories.filter(target)
        if match.height == 1:
            row = match.row(0, named=True)
            changes = []
            if row.get("infrastructure") is not None:
                previous = float(row["infrastructure"])
                infra_loss = previous * OFFSHORE_BOMBARDMENT_INFRASTRUCTURE_IMPACT * global_mod
                changes.append(pl.when(target).then(max(0.0, previous - infra_loss)).otherwise(
                    pl.col("infrastructure")
                ).cast(territories.schema["infrastructure"]).alias("infrastructure"))
            amounts = row.get("resource_production")
            key = f"res_{res_idx_hit}_prod"
            if amounts is not None and len(amounts) == 27:
                res_loss = amounts[res_idx_hit] * OFFSHORE_BOMBARDMENT_RESOURCE_IMPACT * global_mod
                amounts[res_idx_hit] = max(0.0, amounts[res_idx_hit] - res_loss)
                changes.append(pl.when(target).then(
                    pl.lit(amounts, dtype=territories.schema["resource_production"])
                ).otherwise(pl.col("resource_production")).alias("resource_production"))
            elif row.get(key) is not None:
                previous = float(row[key])
                res_loss = previous * OFFSHORE_BOMBARDMENT_RESOURCE_IMPACT * global_mod
                changes.append(pl.when(target).then(max(0.0, previous - res_loss)).otherwise(
                    pl.col(key)
                ).cast(territories.schema[key]).alias(key))
            if changes:
                state.update_table("sp2_territories", territories.with_columns(changes))

    return BombardmentResult(
        executed=True,
        reason="Offshore bombardment executed",
        hp_damage_dealt=hp_damage_dealt,
        units_destroyed=units_destroyed,
        infrastructure_loss=infra_loss,
        resource_index_hit=res_idx_hit,
        resource_production_loss=res_loss,
    )
