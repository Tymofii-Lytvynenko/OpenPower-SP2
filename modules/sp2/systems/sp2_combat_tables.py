"""SDK-verified combat data lookup tables and timing/movement formulas for OpenPower-SP2.

Verified against SDK 1.5.7:
- sp2_constants.h L1009-1018, L1158:
  * c_fSP2NormalTimeSpeed = 0.1
  * c_fSP2NormalTimeSpeedInv = 10.0
  * c_iCombatSimulationSlowDownFactor = 4
  * c_iBattleArenaSize = 100
- sp2_combat_arena.cpp L692-702: GArena::CoveredDistance
- sp2_data_control_layer.cpp L5863-5866: GDataControlLayer::MissileRearmingDelay
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from src.shared.state import GameState

# Verified SDK 1.5.7 constants
SP2_NORMAL_TIME_SPEED = 0.1
SP2_NORMAL_TIME_SPEED_INV = 10.0
COMBAT_SIMULATION_SLOWDOWN_FACTOR = 4.0
BATTLE_ARENA_SIZE = 100.0
ARENA_MOVEMENT_INTERVAL_DAYS = 0.5 / 24.0  # 30 game minutes (sp2_combat_arena.cpp L483)

UNIT_CATEGORY_INFANTRY = 0
UNIT_CATEGORY_GROUND = 1
UNIT_CATEGORY_AIR = 2
UNIT_CATEGORY_NAVAL = 3
UNIT_CATEGORY_NUCLEAR = 4

UNIT_TYPE_DESTROYER = 16
UNIT_TYPE_AIRCRAFT_CARRIER = 19
OFFSHORE_BOMBARDMENT_UNIT_TYPES = frozenset({UNIT_TYPE_DESTROYER, UNIT_TYPE_AIRCRAFT_CARRIER})


def covered_arena_distance(dt_days: float, speed: float) -> float:
    """Exact SDK GArena::CoveredDistance (sp2_combat_arena.cpp L692-702)."""
    if speed <= 0.0 or dt_days <= 0.0:
        return 0.0
    rate = SP2_NORMAL_TIME_SPEED_INV * ((math.atan(0.001 * float(speed)) * 21.0) + 0.4)
    rate /= COMBAT_SIMULATION_SLOWDOWN_FACTOR
    return rate * float(dt_days)


def missile_rearming_delay_days(raw_rearming_delay: float) -> float:
    """Exact SDK GDataControlLayer::MissileRearmingDelay (sp2_data_control_layer.cpp L5863-5866)."""
    if raw_rearming_delay < 0.0:
        return -1.0
    return SP2_NORMAL_TIME_SPEED * (math.atan(0.002 * float(raw_rearming_delay)) * 300.0 + 5.0)


@dataclass(frozen=True)
class UnitTypeDef:
    type_id: int
    hp: int = 100
    category: int = UNIT_CATEGORY_GROUND
    gun_fire_rate: float = 1.0
    missile_fire_rate: float = -1.0
    missile_rearming_delay: float = -1.0


@dataclass(frozen=True)
class UnitDesignSpec:
    design_id: int
    unit_type_id: int = 1
    cost: float = 5000.0
    speed_lvl: int = 1
    sensors_lvl: int = 1
    gun_range_lvl: int = 1
    gun_precision_lvl: int = 1
    gun_damage_lvl: int = 1
    missile_payload_lvl: int = 0
    missile_range_lvl: int = 0
    missile_precision_lvl: int = 0
    missile_damage_lvl: int = 0
    stealth_lvl: int = 0
    countermeasures_lvl: int = 0
    armor_lvl: int = 1

    @classmethod
    def from_row(cls, did: int, r: Mapping[str, Any]) -> UnitDesignSpec:
        return cls(
            design_id=did,
            unit_type_id=int(r.get("unit_type_id", r.get("type_id", 1)) or 1),
            cost=float(r.get("cost", 5000.0) or 5000.0),
            speed_lvl=int(r.get("speed_and_maneuverability", r.get("speed", 1)) or 0),
            sensors_lvl=int(r.get("sensors", 1) or 0),
            gun_range_lvl=int(r.get("gun_range", 1) or 0),
            gun_precision_lvl=int(r.get("gun_precision", 1) or 0),
            gun_damage_lvl=int(r.get("gun_damage", 1) or 0),
            missile_payload_lvl=int(r.get("missile_payload", 0) or 0),
            missile_range_lvl=int(r.get("missile_range", 0) or 0),
            missile_precision_lvl=int(r.get("missile_precision", 0) or 0),
            missile_damage_lvl=int(r.get("missile_damage", 0) or 0),
            stealth_lvl=int(r.get("stealth", 0) or 0),
            countermeasures_lvl=int(r.get("countermeasures", 0) or 0),
            armor_lvl=int(r.get("armor", 1) or 0),
        )


class CombatLookupTables:
    """Read-only lookup facade over BYOD-imported SP2 combat tables with safe fallbacks."""

    def __init__(
        self,
        unit_types: dict[int, UnitTypeDef] | None = None,
        characteristics: dict[tuple[int, int], dict[str, float]] | None = None,
        gun_efficiency: dict[tuple[int, int], float] | None = None,
        missile_efficiency: dict[tuple[int, int], float] | None = None,
        designs: dict[int, UnitDesignSpec] | None = None,
    ) -> None:
        self.unit_types: dict[int, UnitTypeDef] = unit_types or {}
        self.characteristics: dict[tuple[int, int], dict[str, float]] = characteristics or {}
        self.gun_efficiency_map: dict[tuple[int, int], float] = gun_efficiency or {}
        self.missile_efficiency_map: dict[tuple[int, int], float] = missile_efficiency or {}
        self.designs: dict[int, UnitDesignSpec] = designs or {}
        self.has_efficiency_table: bool = bool(self.gun_efficiency_map or self.missile_efficiency_map)
        self.has_characteristics_table: bool = bool(self.characteristics)

    @classmethod
    def from_state(cls, state: GameState) -> CombatLookupTables:
        """Build lookup tables from Polars tables currently loaded in GameState."""
        ut_map: dict[int, UnitTypeDef] = {}
        ut_df = state.tables.get("sp2_unit_type_defs")
        if ut_df is not None and not ut_df.is_empty():
            for r in ut_df.iter_rows(named=True):
                tid = int(r["id"])
                ut_map[tid] = UnitTypeDef(
                    type_id=tid,
                    hp=max(1, int(r.get("hp", 100) or 100)),
                    category=int(r.get("category", UNIT_CATEGORY_GROUND) or 0),
                    gun_fire_rate=float(r.get("gun_fire_rate", 1.0) or -1.0),
                    missile_fire_rate=float(r.get("missile_fire_rate", -1.0) or -1.0),
                    missile_rearming_delay=float(r.get("missile_rearming_delay", -1.0) or -1.0),
                )

        ch_map: dict[tuple[int, int], dict[str, float]] = {}
        ch_df = state.tables.get("sp2_unit_type_characteristics")
        if ch_df is not None and not ch_df.is_empty():
            for r in ch_df.iter_rows(named=True):
                key = (int(r["unit_type_id"]), int(r["level"]))
                ch_map[key] = {
                    col: float(r[col])
                    for col in r
                    if col not in ("unit_type_id", "level") and r[col] is not None
                }

        g_eff: dict[tuple[int, int], float] = {}
        m_eff: dict[tuple[int, int], float] = {}
        eff_df = state.tables.get("sp2_combat_efficiency")
        if eff_df is not None and not eff_df.is_empty():
            for r in eff_df.iter_rows(named=True):
                key = (int(r["attacker_type_id"]), int(r["target_type_id"]))
                g_eff[key] = float(r.get("gun_efficiency", 0.0) or 0.0)
                m_eff[key] = float(r.get("missile_efficiency", 0.0) or 0.0)

        des_map: dict[int, UnitDesignSpec] = {}
        des_df = state.tables.get("sp2_unit_designs")
        if des_df is not None and not des_df.is_empty():
            for r in des_df.iter_rows(named=True):
                did = int(r.get("design_id", r.get("id", 0)) or 0)
                if did <= 0:
                    continue
                des_map[did] = UnitDesignSpec.from_row(did, r)

        return cls(
            unit_types=ut_map,
            characteristics=ch_map,
            gun_efficiency=g_eff,
            missile_efficiency=m_eff,
            designs=des_map,
        )

    def design(self, design_id: int) -> UnitDesignSpec:
        return self.designs.get(int(design_id), UnitDesignSpec(design_id=int(design_id)))

    def unit_type(self, type_id: int) -> UnitTypeDef:
        return self.unit_types.get(int(type_id), UnitTypeDef(type_id=int(type_id)))

    def gun_efficiency(self, attacker_type_id: int, target_type_id: int) -> float:
        if not self.has_efficiency_table:
            return 1.0
        return float(self.gun_efficiency_map.get((int(attacker_type_id), int(target_type_id)), 0.0))

    def missile_efficiency(self, attacker_type_id: int, target_type_id: int) -> float:
        if not self.has_efficiency_table:
            return 0.0
        return float(self.missile_efficiency_map.get((int(attacker_type_id), int(target_type_id)), 0.0))

    def characteristic(self, type_id: int, level: int, field: str, default: float = 0.0) -> float:
        if level <= 0:
            return 0.0
        clamped = max(1, min(10, int(level)))
        entry = self.characteristics.get((int(type_id), clamped))
        if entry is None:
            return float(default)
        return float(entry.get(field, default))

    def is_naval_type(self, type_id: int) -> bool:
        return self.unit_type(type_id).category == UNIT_CATEGORY_NAVAL

    def is_air_type(self, type_id: int) -> bool:
        return self.unit_type(type_id).category == UNIT_CATEGORY_AIR
