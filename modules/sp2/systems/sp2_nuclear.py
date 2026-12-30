"""Abstract strategic gameplay and AMDS defense for OpenPower-SP2.

Reference points in the local SDK 1.5.7:
- sp2_constants.h L701-702, L740-741, L861:
  * c_fNuclearResearchTime = 1095.0 days
  * c_fNuclearResearchCost = 25,000,000,000.0 ($25B)
  * c_fRelationsLossInAMDSstart = 35.0
  * c_fRelationsLossInNuclearStart = 55.0
  * c_fLossOfRelationsWhenFirstUsingNukes = 40.0
- sp2_world_behavior.cpp L2022-2042: IterateNuclearResearchLevel (`0 <= nuclear_ready < 1` advances by dt/1095)
- sp2_data_control_layer.cpp L2889-2927: StartAMDSResearch ($30B, -35 global relations, amds_level -> 1e-9)
- sp2_data_control_layer.cpp L2939-3162: LaunchNuclearAttacks / LaunchNuclearAttack
  * Requires `nuclear_ready >= 1.0` and `nuclear_allowed`
  * Declares war, attacker approval -0.5, target stability -1.0 (clamped [0, 1])
  * First country to launch loses 40.0 global relations; self-targeting loses extra 1.0 approval & 50.0 relations
  * Two-stage abstract AMDS interception when `amds_level >= 1.0`:
    - Long-range check (default 0.60 from sp2_cfg_server.xml) at 75% of flight
    - Short-range check (default 0.50 from sp2_cfg_server.xml) at 87.5% of flight
- sp2_data_control_layer.cpp L3168-3456: IterateNukes & abstract impact consequences
  * Regional infrastructure *= 0.9
  * Abstract civilian & military casualties in target region
- sp2_data_control_layer.cpp L8029-8056: StartNuclearResearch ($25B, -55 global relations, nuclear_ready -> 0.0)

Evidence boundary:
- GDCLInterface::PopulationDensityBySqKM, KMLengthInDegrees, AreaOf2IntersectingCircles, and
  GNuclearMissile::FullDamageRange live in compiled `common_lib.lib` (not shipped as `.cpp` in SDK 1.5.7).
  OpenPower-SP2 applies the exact SDK infrastructure multiplier (0.9x) and a clean abstract per-missile
  regional impact fraction on target-region population, resources, and stationed units.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl
from sp2.systems.region_control import synchronize_population_change
from sp2.systems.roster_costs import (
    roster_before,
    sync_casualty_metrics,
    sync_missile_upkeep_delta,
)
from sp2.systems.sp2_manpower import (
    ADULTS,
    COHORTS,
    MANPOWER,
    apply_reserve_changes,
    eligible_change,
)
from sp2.systems.sp2_random_events import IRandomSource, SeededRandomSource
from sp2.systems.ssbn_missiles import (
    NUCLEAR_SUBMARINE_TYPE_ID,
    start_submarine_reload_clock,
)
from sp2.systems.treaty_access import active_war_pairs
from sp2.systems.unit_ids import remember_unit_ids
from sp2.treasury import balance_field
from src.shared.state import GameState

# Verified SDK 1.5.7 constants
NUCLEAR_RESEARCH_TIME_DAYS = 1095.0
NUCLEAR_RESEARCH_COST = 25_000_000_000.0
RELATIONS_LOSS_AMDS_START = 35.0
RELATIONS_LOSS_NUCLEAR_START = 55.0
RELATIONS_LOSS_FIRST_NUKE = 40.0
RELATIONS_LOSS_SELF_NUKE = 50.0
ATTACKER_APPROVAL_NUKE_DELTA = -0.5
TARGET_STABILITY_NUKE_DELTA = -1.0

DEFAULT_AMDS_LONG_RANGE_CHANCE = 0.60
DEFAULT_AMDS_SHORT_RANGE_CHANCE = 0.50
DEFAULT_NUKE_FLIGHT_DAYS = 1.5
INFRASTRUCTURE_IMPACT_MULTIPLIER = 0.90  # sp2_data_control_layer.cpp L3445
ABSTRACT_POP_IMPACT_PER_MISSILE = (
    0.15  # Abstract game fallback (common_lib circle-intersection unavailable)
)
ABSTRACT_RES_IMPACT_MULTIPLIER = 0.90
TREATY_NUCLEAR_BAN = 12  # Non-proliferation / nuclear restriction treaty type if active


def _apply_global_relation_penalty(
    state: GameState, actor_country_id: int, penalty: float
) -> None:
    """Subtract `penalty` from all bilateral relations involving `actor_country_id` (clamped [-100, 100])."""
    relations = state.tables.get("sp2_relations")
    if relations is None or relations.is_empty():
        return
    if not {"country_a", "country_b", "relation"}.issubset(set(relations.columns)):
        return
    aid = int(actor_country_id)
    updated = relations.with_columns(
        pl.when(
            (pl.col("country_a").cast(pl.Int64) == aid)
            | (pl.col("country_b").cast(pl.Int64) == aid)
        )
        .then(
            (pl.col("relation").cast(pl.Float64) - float(penalty)).clip(-100.0, 100.0)
        )
        .otherwise(pl.col("relation"))
        .cast(relations.schema["relation"])
        .alias("relation")
    )
    state.update_table("sp2_relations", updated)


def start_nuclear_research(state: GameState, country_id: int) -> tuple[bool, str]:
    """SDK GDataControlLayer::StartNuclearResearch (sp2_data_control_layer.cpp L8029-8056)."""
    if not bool(state.globals.get("sp2_nuclear_allowed", True)):
        return False, "Nuclear gameplay is disabled in game options"
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return False, "Missing sp2_countries"
    selected = countries.filter(pl.col("id") == country_id)
    if selected.height != 1:
        return False, f"Country {country_id} not found"
    row = selected.row(0, named=True)
    cur = float(
        row.get("nuclear_ready", -1.0) if row.get("nuclear_ready") is not None else -1.0
    )
    if cur >= 0.0:
        return False, "Nuclear research already started or completed"
    field = balance_field(row)
    if field is None:
        return False, "Missing treasury"
    # Rebuilding every column from dicts changes empty policy lists to List(Null).
    own = pl.col("id") == country_id
    existing = pl.col("nuclear_ready") if "nuclear_ready" in countries else pl.lit(None)
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(own)
            .then(pl.col(field).fill_null(0.0) - NUCLEAR_RESEARCH_COST)
            .otherwise(pl.col(field))
            .alias(field),
            pl.when(own).then(0.0).otherwise(existing).alias("nuclear_ready"),
        ),
    )
    _apply_global_relation_penalty(state, int(country_id), RELATIONS_LOSS_NUCLEAR_START)
    return True, "Nuclear research started"


def iterate_nuclear_research_level(state: GameState, dt_days: float) -> int:
    """Exact SDK GWorldBehavior::IterateNuclearResearchLevel (sp2_world_behavior.cpp L2022-2042)."""
    if dt_days <= 0.0:
        return 0
    countries = state.tables.get("sp2_countries")
    if (
        countries is None
        or countries.is_empty()
        or "nuclear_ready" not in countries.columns
    ):
        return 0
    delta = float(dt_days) / NUCLEAR_RESEARCH_TIME_DAYS
    level = countries["nuclear_ready"].cast(pl.Float64)
    in_progress = level.is_between(0.0, 1.0, closed="left")
    advanced = int(in_progress.sum())
    if advanced:
        next_level = (level + delta).clip(upper_bound=1.0)
        state.update_table(
            "sp2_countries",
            countries.with_columns(
                pl.when(in_progress)
                .then(next_level)
                .otherwise(level)
                .alias("nuclear_ready")
            ),
        )
    return advanced


def assign_missile_to_submarine(
    state: GameState,
    country_id: int,
    missile_id: int,
    sub_unit_id: int,
) -> tuple[bool, str]:
    """Assign an owned missile in `sp2_missiles` to a Ballistic Missile Submarine (`sub_id`)."""
    if sub_unit_id < 0:
        return False, "Invalid submarine identifier"
    missiles = state.tables.get("sp2_missiles")
    if missiles is None or missiles.is_empty():
        return False, "Missing sp2_missiles"
    match = pl.col("missile_id") == missile_id
    selected = missiles.filter(match)
    if selected.height != 1 or selected["country_id"].item() != country_id:
        return False, "Missile not found or unauthorized"
    units = state.tables.get("sp2_units")
    if sub_unit_id and units is not None and "unit_id" in units:
        matches = units.filter(pl.col("unit_id") == sub_unit_id)
        if matches.height:
            if matches.height != 1 or matches["owner_id"][0] != country_id:
                return False, "Unauthorized assignment"
            designs = state.tables.get("sp2_unit_designs")
            if designs is not None and {"design_id", "unit_type_id"} <= set(
                designs.columns
            ):
                design_id = cast(int, matches["design_id"][0])
                drow = designs.filter(pl.col("design_id") == design_id)
                if (
                    drow.height == 1
                    and drow["unit_type_id"][0] != NUCLEAR_SUBMARINE_TYPE_ID
                ):
                    return False, "Carrier must be a ballistic missile submarine"
    from_sub_dtype = missiles.schema.get("from_sub", pl.Int64)
    from_sub_val: bool | int = (
        bool(sub_unit_id > 0) if from_sub_dtype == pl.Boolean else int(sub_unit_id > 0)
    )
    state.update_table(
        "sp2_missiles",
        missiles.with_columns(
            pl.when(match)
            .then(pl.lit(value, dtype=dtype))
            .otherwise(pl.col(key) if key in missiles else pl.lit(None, dtype=dtype))
            .alias(key)
            for key, value, dtype in (
                ("from_sub", from_sub_val, from_sub_dtype),
                ("sub_id", int(sub_unit_id), missiles.schema.get("sub_id", pl.Int64)),
            )
        ),
    )
    return True, "Missile submarine assignment updated"


def resolve_amds_interception(
    target_amds_level: float,
    rng: IRandomSource,
    *,
    long_range_chance: float = DEFAULT_AMDS_LONG_RANGE_CHANCE,
    short_range_chance: float = DEFAULT_AMDS_SHORT_RANGE_CHANCE,
) -> tuple[int, int]:
    """Exact SDK two-stage AMDS check (sp2_data_control_layer.cpp L3090-3114).

    Returns `(amds_launched_mask, amds_intercepted_stage)` where:
    - stage 0 = not intercepted
    - stage 1 = intercepted at long range (75% of flight)
    - stage 2 = intercepted at short range (87.5% of flight)
    """
    if float(target_amds_level) < 1.0:
        return 0, 0
    long_roll = rng.uniform_unit()
    short_roll = rng.uniform_unit()
    if long_roll <= float(long_range_chance):
        return 1, 1
    if short_roll <= float(short_range_chance):
        return 3, 2
    return 3, 0


@dataclass(frozen=True)
class NuclearLaunchResult:
    accepted: bool
    reason: str
    intercepted_stage: int = 0
    hit_day: float = 0.0


def _missile_value(state: GameState, launched_m: Mapping[str, object]) -> float:
    designs = state.tables.get("sp2_unit_designs")
    if designs is None or not {"design_id", "cost"} <= set(designs.columns):
        return 0.0
    did = launched_m.get("design_id")
    raw_qty = launched_m.get("quantity", 1)
    qty = raw_qty if type(raw_qty) is int and raw_qty > 0 else 1
    if type(did) is not int:
        return 0.0
    matched = designs.filter(pl.col("design_id") == did)
    if matched.height != 1:
        return 0.0
    raw_cost = cast(object, matched["cost"].item())
    if isinstance(raw_cost, (int, float)) and isfinite(raw_cost) and raw_cost > 0.0:
        return float(raw_cost) * float(qty)
    return 0.0


def _validate_target_region(
    state: GameState, target_country_id: int, target_region_id: int
) -> str | None:
    if target_region_id <= 0:
        return "Invalid target region"
    territories = state.tables.get("sp2_territories")
    if territories is None or territories.is_empty() or "id" not in territories.columns:
        return None
    matched = territories.filter(pl.col("id") == target_region_id)
    if matched.height != 1:
        return "Target region not found"
    row = cast(dict[str, object], matched.row(0, named=True))
    pol_owner = row.get("country_id")
    mil_owner = row.get("military_owner_id")
    if target_country_id not in (pol_owner, mil_owner):
        return "Target region does not belong to target country"
    return None


def _nuclear_rng(
    state: GameState, rng: IRandomSource | None
) -> tuple[IRandomSource, bool]:
    if rng is not None:
        return rng, False
    stream = SeededRandomSource(3002)
    saved = state.globals.get("sp2_nuclear_order_rng")
    if isinstance(saved, Mapping):
        stream.import_state(cast(Mapping[str, object], saved))
    return stream, True


def _validate_launch_preconditions(
    state: GameState,
    attacker_country_id: int,
    target_country_id: int,
    target_region_id: int,
    missile_id: int,
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, dict[str, object]] | str:
    if state.globals.get("sp2_nuclear_allowed", True) is False:
        return "Nuclear gameplay is disabled"
    countries = state.tables.get("sp2_countries")
    missiles = state.tables.get("sp2_missiles")
    if (
        countries is None
        or countries.is_empty()
        or missiles is None
        or missiles.is_empty()
    ):
        return "Missing sp2_countries or sp2_missiles"
    attacker = countries.filter(pl.col("id") == attacker_country_id)
    target = countries.filter(pl.col("id") == target_country_id)
    if attacker.height != 1 or target.height != 1:
        return "Attacker or target country not found"
    if (
        "nuclear_ready" not in attacker
        or (attacker["nuclear_ready"].item() or 0.0) < 1.0
    ):
        return "Attacker has not completed nuclear research (nuclear_ready < 1.0)"
    region_err = _validate_target_region(state, target_country_id, target_region_id)
    if region_err is not None:
        return region_err
    selected = missiles.filter(pl.col("missile_id") == missile_id)
    if selected.height != 1 or selected["country_id"].item() != attacker_country_id:
        return f"Missile {missile_id} not owned by country {attacker_country_id}"
    return (
        countries,
        target,
        missiles,
        cast(dict[str, object], selected.row(0, named=True)),
    )


def _apply_launch_political_effects(
    state: GameState,
    countries: pl.DataFrame,
    attacker_country_id: int,
    target_country_id: int,
    player_id: str,
) -> None:
    from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action

    raw_last = cast(object, state.globals.get("sp2_last_country_that_nuked", 0))
    if not (isinstance(raw_last, int) and raw_last):
        state.globals["sp2_last_country_that_nuked"] = int(attacker_country_id)
        _apply_global_relation_penalty(
            state, int(attacker_country_id), RELATIONS_LOSS_FIRST_NUKE
        )
    self_target = attacker_country_id == target_country_id
    if self_target:
        _apply_global_relation_penalty(
            state, int(target_country_id), RELATIONS_LOSS_SELF_NUKE
        )
    changes = []
    for key, actor, shock in (
        ("gvt_approval", attacker_country_id, ATTACKER_APPROVAL_NUKE_DELTA),
        ("gvt_stability", target_country_id, TARGET_STABILITY_NUKE_DELTA),
    ):
        if key in countries:
            value = (pl.col(key).fill_null(0.0) + shock).clip(0.0, 1.0)
            if self_target and key == "gvt_approval":
                value = pl.lit(0.0)
            changes.append(
                pl.when(pl.col("id") == actor)
                .then(value)
                .otherwise(pl.col(key))
                .cast(countries.schema[key])
                .alias(key)
            )
    state.update_table("sp2_countries", countries.with_columns(changes))
    if not self_target and (
        int(attacker_country_id),
        int(target_country_id),
    ) not in active_war_pairs(state.tables.get("sp2_wars")):
        execute_military_action(
            state,
            SP2MilitaryAction(
                player_id=player_id,
                action_type="declare_war",
                actor_country_id=int(attacker_country_id),
                target_country_id=int(target_country_id),
            ),
        )


def _record_launched_nuke(
    state: GameState,
    attacker_country_id: int,
    target_country_id: int,
    target_region_id: int,
    missile_id: int,
    launched_m: Mapping[str, object],
    amds_mask: int,
    intercepted_stage: int,
    flight_days: float,
) -> float:
    raw_day = cast(object, state.globals.get("sp2_game_time_days", 0.0))
    cur_day = float(raw_day) if isinstance(raw_day, (int, float)) else 0.0
    hit_day = cur_day + max(0.01, float(flight_days))
    interception_day = (
        cur_day + float(flight_days) * (0.75 if intercepted_stage == 1 else 0.875)
        if intercepted_stage > 0
        else 0.0
    )
    raw_stats = state.globals.get("sp2_nuclear_stats")
    stats: dict[str, int] = (
        dict(cast(Mapping[str, int], raw_stats))
        if isinstance(raw_stats, Mapping)
        else {}
    )
    stats["missiles_launched"] = int(stats.get("missiles_launched", 0)) + 1
    if intercepted_stage > 0:
        stats["missiles_intercepted"] = int(stats.get("missiles_intercepted", 0)) + 1
    state.globals["sp2_nuclear_stats"] = stats

    if intercepted_stage == 0:
        raw_qty = launched_m.get("quantity", 1)
        qty_val = raw_qty if type(raw_qty) is int and raw_qty > 0 else 1
        pending = state.tables.get("sp2_launched_nukes")
        event = pl.DataFrame(
            {
                "missile_id": int(missile_id),
                "attacker_country_id": int(attacker_country_id),
                "target_country_id": int(target_country_id),
                "target_region_id": int(target_region_id),
                "qty": qty_val,
                "launch_day": cur_day,
                "hit_day": hit_day,
                "amds_launched_mask": amds_mask,
                "interception_day": interception_day,
            }
        )
        if pending is not None and not pending.is_empty():
            event = pl.concat([pending, event], how="diagonal_relaxed")
        state.update_table("sp2_launched_nukes", event)
    return hit_day


def launch_nuclear_missile(
    state: GameState,
    attacker_country_id: int,
    target_country_id: int,
    target_region_id: int,
    missile_id: int,
    rng: IRandomSource | None = None,
    *,
    flight_days: float = DEFAULT_NUKE_FLIGHT_DAYS,
    player_id: str = "",
) -> NuclearLaunchResult:
    """SDK GDataControlLayer::LaunchNuclearAttack (sp2_data_control_layer.cpp L2939-3162)."""
    checked = _validate_launch_preconditions(
        state, attacker_country_id, target_country_id, target_region_id, missile_id
    )
    if isinstance(checked, str):
        return NuclearLaunchResult(False, checked)
    countries, target, missiles, launched_m = checked

    if bool(launched_m.get("from_sub")):
        start_submarine_reload_clock(state, attacker_country_id)

    _apply_launch_political_effects(
        state, countries, attacker_country_id, target_country_id, player_id
    )
    remember_unit_ids(state)
    state.update_table(
        "sp2_missiles", missiles.remove(pl.col("missile_id") == missile_id)
    )
    sync_missile_upkeep_delta(
        state, attacker_country_id, -_missile_value(state, launched_m)
    )

    rand, persist_rng = _nuclear_rng(state, rng)
    raw_long = cast(
        object,
        state.globals.get("sp2_amds_long_range_chance", DEFAULT_AMDS_LONG_RANGE_CHANCE),
    )
    raw_short = cast(
        object,
        state.globals.get(
            "sp2_amds_short_range_chance", DEFAULT_AMDS_SHORT_RANGE_CHANCE
        ),
    )
    long_ch = (
        float(raw_long)
        if isinstance(raw_long, (int, float))
        else DEFAULT_AMDS_LONG_RANGE_CHANCE
    )
    short_ch = (
        float(raw_short)
        if isinstance(raw_short, (int, float))
        else DEFAULT_AMDS_SHORT_RANGE_CHANCE
    )
    raw_amds = (
        cast(object, target["amds_level"].item()) if "amds_level" in target else 0.0
    )
    target_amds = float(raw_amds) if isinstance(raw_amds, (int, float)) else 0.0
    amds_mask, intercepted_stage = resolve_amds_interception(
        target_amds, rand, long_range_chance=long_ch, short_range_chance=short_ch
    )
    if persist_rng:
        state.globals["sp2_nuclear_order_rng"] = rand.export_state()

    hit_day = _record_launched_nuke(
        state,
        attacker_country_id,
        target_country_id,
        target_region_id,
        missile_id,
        launched_m,
        amds_mask,
        intercepted_stage,
        flight_days,
    )
    return NuclearLaunchResult(
        accepted=True,
        reason="Intercepted by AMDS"
        if intercepted_stage > 0
        else "Nuclear missile launched",
        intercepted_stage=intercepted_stage,
        hit_day=hit_day,
    )


def _damage_regions(
    local: pl.DataFrame,
    region: int,
    qty: int,
    fraction: float,
    cohorts: list[str],
) -> pl.DataFrame:
    target = pl.col("id") == region
    changes = {key: pl.col(key) * fraction for key in cohorts}
    if "_reserve_delta" in local:
        # SDK sp2_data_control_layer.cpp:5226–5237 uses the pre-event adult
        # share and actual whole-person losses, including the last adult.
        total = pl.sum_horizontal(*COHORTS)
        survivors = pl.sum_horizontal(
            changes[key].cast(local.schema[key]) for key in COHORTS
        )
        losses = total - survivors
        adults = pl.col(ADULTS)
        share = adults.cast(pl.Float32) / total.clip(lower_bound=1).cast(pl.Float32)
        debit = (
            pl.when((adults == 1) & (losses > 0))
            .then(1)
            .otherwise(eligible_change(losses.cast(pl.Float32) * share))
        )
        changes["_reserve_delta"] = pl.col("_reserve_delta") - debit
    if "infrastructure" in local:
        changes["infrastructure"] = (
            pl.col("infrastructure") * INFRASTRUCTURE_IMPACT_MULTIPLIER**qty
        ).clip(lower_bound=0.0)
    factor = ABSTRACT_RES_IMPACT_MULTIPLIER**qty
    if "resource_production" in local:
        changes["resource_production"] = pl.col("resource_production") * factor
    for index in range(27):
        key = f"res_{index}_prod"
        if key in local:
            changes[key] = (pl.col(key) * factor).clip(lower_bound=0.0)
    return local.with_columns(
        pl.when(target)
        .then(value.cast(local.schema[key]))
        .otherwise(pl.col(key))
        .alias(key)
        for key, value in changes.items()
    )


def _apply_impacts_to_tables(
    impacts: pl.DataFrame,
    local: pl.DataFrame | None,
    groups: pl.DataFrame | None,
    units: pl.DataFrame | None,
    cohorts: list[str],
) -> tuple[pl.DataFrame | None, pl.DataFrame | None]:
    amounts = (
        pl.col("qty").fill_null(1).clip(lower_bound=1)
        if "qty" in impacts
        else pl.lit(1)
    )
    for region, qty in impacts.select("target_region_id", amount=amounts).iter_rows():
        fraction = 1.0 - min(0.95, ABSTRACT_POP_IMPACT_PER_MISSILE * qty)
        if local is not None and not local.is_empty():
            local = _damage_regions(local, region, qty, fraction, cohorts)
        if (
            groups is not None
            and not groups.is_empty()
            and units is not None
            and not units.is_empty()
        ):
            present = groups.filter(pl.col("region_id") == region)["group_id"]
            if not present.is_empty():
                count = pl.col("qty")
                survivors = (count * fraction).cast(units.schema["qty"])
                units = units.with_columns(
                    pl.when(count.gt(0) & pl.col("group_id").is_in(present.implode()))
                    .then(survivors)
                    .otherwise(count)
                    .alias("qty")
                )
    return local, units


def _commit_region_impacts(
    state: GameState,
    regions: pl.DataFrame | None,
    local: pl.DataFrame | None,
    cohorts: list[str],
    previous_population: int,
) -> int:
    if regions is None or local is None or local.is_empty():
        return 0
    casualties = previous_population - sum(int(local[key].sum()) for key in cohorts)
    countries = state.tables.get("sp2_countries")
    if countries is not None and "_reserve_delta" in local:
        countries = apply_reserve_changes(countries, local, pl.col("_reserve_delta"))
        local = local.drop("_reserve_delta")
    regions = regions.update(local, on="id")
    if countries is not None and "country_id" in local:
        owners = sorted(
            cid
            for cid in cast(list[int | None], local["country_id"].unique().to_list())
            if cid
        )
        ledger = state.tables.get("sp2_country_resources")
        countries, regions, resources = synchronize_population_change(
            countries, regions, ledger, owners
        )
        if countries is not state.tables["sp2_countries"]:
            state.update_table("sp2_countries", countries)
        if resources is not None and resources is not ledger:
            state.update_table("sp2_country_resources", resources)
    state.update_table("sp2_territories", regions)
    return casualties


def iterate_launched_nukes(state: GameState, cur_day: float) -> int:
    """SDK GDataControlLayer::IterateNukes (sp2_data_control_layer.cpp L3168-3456)."""
    if state.globals.get("sp2_nuclear_allowed", True) is False:
        return 0
    pending = state.tables.get("sp2_launched_nukes")
    if pending is None or pending.is_empty():
        return 0
    due = pl.col("hit_day") <= cur_day
    impacts = pending.filter(due)
    if impacts.is_empty():
        return 0

    regions = state.tables.get("sp2_territories")
    units = state.tables.get("sp2_units")
    groups = state.tables.get("sp2_unit_groups")
    affected = impacts["target_region_id"].unique()
    local = (
        regions.filter(pl.col("id").is_in(affected.implode()))
        if regions is not None and not regions.is_empty()
        else None
    )
    cohorts = [key for key in COHORTS if local is not None and key in local]
    countries = state.tables.get("sp2_countries")
    if (
        local is not None
        and "country_id" in local
        and len(cohorts) == len(COHORTS)
        and countries is not None
        and MANPOWER in countries
    ):
        local = local.with_columns(_reserve_delta=pl.lit(0, pl.Int64))
    previous_population = (
        sum(int(local[key].sum()) for key in cohorts) if local is not None else 0
    )
    previous_units = (
        int(units["qty"].sum()) if units is not None and not units.is_empty() else 0
    )

    local, units = _apply_impacts_to_tables(impacts, local, groups, units, cohorts)
    total_civ_casualties = _commit_region_impacts(
        state, regions, local, cohorts, previous_population
    )
    total_mil_destroyed = 0
    if units is not None and not units.is_empty():
        total_mil_destroyed = previous_units - int(units["qty"].sum())
        if total_mil_destroyed:
            before = roster_before(state)
            state.update_table("sp2_units", units.filter(pl.col("qty") > 0))
            sync_casualty_metrics(state, before)

    state.update_table("sp2_launched_nukes", pending.remove(due))
    raw_stats = state.globals.get("sp2_nuclear_stats")
    stats: dict[str, int] = (
        dict(cast(Mapping[str, int], raw_stats))
        if isinstance(raw_stats, Mapping)
        else {}
    )
    stats["impacts_resolved"] = int(stats.get("impacts_resolved", 0)) + len(impacts)
    stats["civilian_casualties"] = (
        int(stats.get("civilian_casualties", 0)) + total_civ_casualties
    )
    stats["military_casualties"] = (
        int(stats.get("military_casualties", 0)) + total_mil_destroyed
    )
    state.globals["sp2_nuclear_stats"] = stats
    return len(impacts)
