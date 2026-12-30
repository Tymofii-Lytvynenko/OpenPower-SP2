"""SDK-verified SP2 military research progression and custom unit design for OpenPower-SP2.

Verified against SDK 1.5.7:
- sp2_country_data_holder.cpp L1137-1245: GResearchInformation::Update & ComputeProgression
- sp2_data_control_layer.cpp L2764-2821: CreateUnitDesign
- sp2_data_control_layer.cpp L2827-2927: IterateResearch, ResearchPartnership (+1%), StartAMDSResearch
- sp2_data_control_layer.cpp L5873-5900: CanBuildUnitDesign
- sp2_constants.h L763: c_fResearchBonusInResearchPartnerships = 0.01
- data/config/common.xml: NormalResearchBudget = 600M, NbDays Lvl0..9 = (100..12800),
  InfantryValue = 5000, AMDS_RESEARCH_COST = 30B, AMDS_RESEARCH_TIME = 730d.

Design pricing uses the same per-type contract as the v7 importer.
The SDK ships CalculateUnitCost in a compiled library.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import cast

import numpy as np
import numpy.typing as npt
import polars as pl
from sp2.design_pricing import DESIGN_FIELDS, design_price
from sp2.research_orders import BRANCHES, allocation_keys, research_spending
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
    UNIT_CATEGORY_NUCLEAR,
)
from sp2.systems.treaty_access import TREATY_RESEARCH_PARTNERSHIP
from sp2.treasury import balance_field
from src.shared.state import GameState

# Verified SDK 1.5.7 & common.xml defaults
DEFAULT_NORMAL_RESEARCH_BUDGET = 600_000_000.0
DEFAULT_RESEARCH_LEVEL_DAYS: tuple[float, ...] = (
    100.0,
    125.0,
    150.0,
    200.0,
    400.0,
    800.0,
    1600.0,
    3200.0,
    6400.0,
    12800.0,
)
MAX_RESEARCH_LEVEL = 10.0
RESEARCH_PARTNERSHIP_BONUS = (
    0.01  # c_fResearchBonusInResearchPartnerships (sp2_constants.h L763)
)
DEFAULT_INFANTRY_VALUE = 5_000.0
DEFAULT_AMDS_COST = 30_000_000_000.0
DEFAULT_AMDS_TIME_DAYS = 730.0

RESEARCH_CATEGORIES: tuple[tuple[int, str], ...] = (
    (UNIT_CATEGORY_GROUND, "ground"),
    (UNIT_CATEGORY_AIR, "air"),
    (UNIT_CATEGORY_NAVAL, "naval"),
    (UNIT_CATEGORY_NUCLEAR, "nuclear"),
)

DESIGN_CHARACTERISTICS = tuple(DESIGN_FIELDS)

# Mapping from canonical characteristic name -> RESEARCH.tsv suffix
_CHAR_TO_RESEARCH_SUFFIX: dict[str, str] = {
    "speed_and_maneuverability": "speed",
    "sensors": "sensors",
    "gun_range": "gunrange",
    "gun_precision": "gunprecision",
    "gun_damage": "gundamage",
    "missile_payload": "missilepayload",
    "missile_range": "missilerange",
    "missile_precision": "missileprecision",
    "missile_damage": "missiledamage",
    "stealth": "stealth",
    "countermeasures": "countermeasures",
    "armor": "armor",
}


def compute_research_progression(
    budget: float,
    actual_level: float,
    dt_days: float,
    *,
    normal_budget: float = DEFAULT_NORMAL_RESEARCH_BUDGET,
    level_days: Sequence[float] = DEFAULT_RESEARCH_LEVEL_DAYS,
) -> float:
    """SDK GResearchInformation::ComputeProgression (sp2_country_data_holder.cpp L1163-1244)."""
    return float(
        cast(
            float,
            _advance_tracks(
                np.array([budget], dtype=np.float64),
                np.array([actual_level], dtype=np.float64),
                dt_days,
                normal_budget,
                level_days,
            )[0],
        )
    )


def _advance_tracks(
    budgets: npt.NDArray[np.float64],
    levels: npt.NDArray[np.float64],
    elapsed: float,
    normal: float,
    days: Sequence[float],
) -> npt.NDArray[np.float64]:
    updated = levels.copy()
    if elapsed <= 0:
        return updated
    funded = budgets > 0
    updated[funded & (levels >= MAX_RESEARCH_LEVEL)] = MAX_RESEARCH_LEVEL
    moving = funded & (levels < MAX_RESEARCH_LEVEL)
    if not moving.any():
        return updated
    current = levels[moving]
    indices = np.floor(current).clip(0, len(days) - 1).astype(np.intp)
    duration = np.maximum(1.0, np.asarray(days, dtype=np.float64))[indices]
    argument = (budgets[moving] / max(1.0, normal) + 0.1) * 0.08
    # Keep the scalar libm operation: SIMD log10 may differ by one ULP,
    # which can move the turn at which a design unlocks.
    logs = np.fromiter(map(math.log10, argument), dtype=np.float64, count=current.size)
    progress = current + (elapsed / duration) * np.maximum(0.05, logs + 2.12)
    updated[moving] = np.minimum(
        np.minimum(progress, indices + 1.0), MAX_RESEARCH_LEVEL
    )
    return updated


def _load_research_config(
    state: GameState,
) -> tuple[float, tuple[float, ...], float, float]:
    normal_budget = DEFAULT_NORMAL_RESEARCH_BUDGET
    amds_cost = DEFAULT_AMDS_COST
    amds_days = DEFAULT_AMDS_TIME_DAYS
    cfg = state.tables.get("sp2_common_config")
    if cfg is not None and not cfg.is_empty():
        r = cfg.row(0, named=True)
        normal_budget = float(
            r.get("normal_research_budget", normal_budget) or normal_budget
        )
        amds_cost = float(r.get("amds_research_cost", amds_cost) or amds_cost)
        amds_days = float(r.get("amds_research_time_days", amds_days) or amds_days)

    days = list(DEFAULT_RESEARCH_LEVEL_DAYS)
    rcfg = state.tables.get("sp2_research_config")
    if rcfg is not None and not rcfg.is_empty():
        rcfg_rows = cast(
            list[tuple[int, float]],
            rcfg.select("level", "days_to_complete").rows(),
        )
        for lvl, dtc in rcfg_rows:
            if 0 <= lvl < len(days):
                days[lvl] = float(dtc)
    return normal_budget, tuple(days), amds_cost, amds_days


def _research_spending(countries: pl.DataFrame | None) -> dict[int, float]:
    if countries is None or countries.is_empty():
        return {}
    cols = set(countries.columns)
    # Vectorized NumPy path for standard full worlds (matches program_cost bit-for-bit).
    if (
        "id" in cols
        and "budget_expense_ratio_research" in cols
        and "resource_demand_total" in cols
        and countries["resource_demand_total"].null_count() == 0
    ):
        from sp2.funding import (
            _PROGRAM_SHARE,
            HIGH_FUNDING_THRESHOLD,
            INFLATION_COST_THRESHOLD,
            WEIGHTS,
        )

        ids = cast(list[int], countries["id"].to_list())
        dem = countries["resource_demand_total"].cast(pl.Float64).to_numpy()
        ratio = np.clip(
            countries["budget_expense_ratio_research"]
            .cast(pl.Float64)
            .fill_null(0.0)
            .to_numpy(),
            0.0,
            1.0,
        )
        if "inflation_level" in cols:
            inf = (
                countries["inflation_level"].cast(pl.Float64).fill_null(0.0).to_numpy()
            )
            infl_mult = np.where(inf > INFLATION_COST_THRESHOLD, 1.0 + inf, 1.0)
        else:
            infl_mult = 1.0
        curve = ratio * (1.0 + np.maximum(0.0, ratio - HIGH_FUNDING_THRESHOLD))
        weight = WEIGHTS["budget_expense_ratio_research"]
        costs = cast(
            list[float],
            np.maximum(
                0.0, (dem * _PROGRAM_SHARE * weight * infl_mult) * curve
            ).tolist(),
        )
        return dict(zip(ids, costs, strict=True))
    fields = [
        "id",
        "budget_expense_research",
        "budget_expense_ratio_research",
        "resource_demand_total",
        "budget_revenue_tax",
        "inflation_level",
    ]
    rows = countries.select(k for k in fields if k in cols).iter_rows(named=True)
    return {
        row["id"]: value
        for row in rows
        if (value := research_spending(row)) is not None
    }


def _compute_research_partnership_bonuses(
    state: GameState, spending: Mapping[int, float]
) -> dict[int, float]:
    """SDK sp2_data_control_layer.cpp L2827-2855, sp2_constants.h L763."""
    bonuses: dict[int, float] = {}
    treaties = state.tables.get("sp2_treaties")
    if treaties is None or treaties.is_empty() or not spending:
        return bonuses
    if not {"is_active", "treaty_type", "side_a_active"}.issubset(treaties.columns):
        return bonuses
    participating = treaties["side_a_active"].filter(
        treaties["is_active"].cast(pl.Boolean)
        & (treaties["treaty_type"] == TREATY_RESEARCH_PARTNERSHIP)
    )
    for members in participating.to_list():
        if not members:
            continue
        total = sum(spending.get(cid, 0.0) for cid in members)
        for cid in members:
            partners = max(0.0, total - spending.get(cid, 0.0))
            bonuses[cid] = bonuses.get(cid, 0.0) + RESEARCH_PARTNERSHIP_BONUS * partners
    return bonuses


def _track_budgets(
    research: pl.DataFrame,
    expenses: list[str],
    spending: Mapping[int, float],
    bonuses: Mapping[int, float],
) -> npt.NDArray[np.float64]:
    """Batch the same branch and track ratios used by funded_allocations."""
    id_key = "id" if "id" in research else "country_id"
    exp_df = research.select(expenses)
    if all(
        exp_df[c].dtype == pl.Float64 and exp_df[c].null_count() == 0 for c in expenses
    ):
        budgets = cast(npt.NDArray[np.float64], exp_df.to_numpy(writable=True))
    else:
        budgets = cast(
            npt.NDArray[np.float64],
            exp_df.select(pl.col(expenses).cast(pl.Float64).fill_null(0.0)).to_numpy(
                writable=True
            ),
        )
    if id_key not in research:
        return np.zeros_like(budgets)
    ids = cast(list[int], research[id_key].cast(pl.Int64).fill_null(0).to_list())
    base = np.array([spending.get(cid, np.nan) for cid in ids], dtype=np.float64)
    branches = allocation_keys("")
    if all(key in research for key in branches):
        weights = research.select(branches)
        # Python's compensated sum must match the editable research projection.
        totals = np.fromiter(
            map(sum, weights.iter_rows()), dtype=np.float64, count=len(ids)
        )
        funded = ~np.isnan(base)
        for branch, key in zip(BRANCHES, branches, strict=True):
            fields = allocation_keys(branch)
            indices = [i for i, name in enumerate(expenses) if name in fields]
            if not indices:
                continue
            weight = cast(npt.NDArray[np.float64], weights[key].to_numpy())
            share = np.divide(
                weight,
                totals,
                out=np.full_like(base, 0.25),
                where=np.not_equal(totals, 0),
            )
            amounts = base * share
            tracks = budgets[:, indices]
            ratios = np.divide(
                tracks,
                weight[:, None],
                out=np.full_like(tracks, 1.0 / len(fields)),
                where=weight[:, None] != 0,
            )
            budgets[:, indices] = np.where(
                funded[:, None], amounts[:, None] * ratios, tracks
            )
    modifiers = np.array(
        [1.0 + bonuses.get(cid, 0.0) / (spending.get(cid) or 1.0) for cid in ids]
    )
    budgets *= modifiers[:, None]
    budgets[(np.asarray(ids) <= 0) | (base == 0)] = 0.0
    return budgets


def iterate_country_research(state: GameState, dt_days: float) -> int:
    """Advance sp2_country_research technology levels and AMDS research by `dt_days`."""
    if dt_days <= 0.0:
        return 0
    normal_budget, level_days, _, amds_days = _load_research_config(state)
    countries = state.tables.get("sp2_countries")

    # 1. Advance AMDS progression for countries with 0 < amds_level < 1
    if (
        countries is not None
        and not countries.is_empty()
        and "amds_level" in countries.columns
    ):
        amds_series = countries["amds_level"]
        if amds_series.dtype in (pl.Float64, pl.Float32):
            amds_arr = amds_series.to_numpy()
            has_in_progress = bool(((amds_arr > 0.0) & (amds_arr < 1.0)).any())
        else:
            has_in_progress = True
        if has_in_progress:
            level = amds_series.cast(pl.Float64)
            in_progress = level.is_between(0.0, 1.0, closed="none")
            if in_progress.any():
                delta = float(dt_days) / max(1.0, amds_days)
                next_level = (level + delta).clip(upper_bound=1.0)
                countries = countries.with_columns(
                    pl.when(in_progress)
                    .then(next_level)
                    .otherwise(level)
                    .alias("amds_level")
                )
                state.update_table("sp2_countries", countries)

    research = state.tables.get("sp2_country_research")
    if research is None or research.is_empty():
        return 0

    spending = _research_spending(countries)
    bonuses = _compute_research_partnership_bonuses(state, spending)
    tracks = [
        (expense, maximum)
        for _, category in RESEARCH_CATEGORIES
        for suffix in _CHAR_TO_RESEARCH_SUFFIX.values()
        if (expense := f"expense_{category}_{suffix}") in research
        and expense in allocation_keys(category)
        and (maximum := f"max_{category}_{suffix}") in research
    ]
    if not tracks:
        return 0
    budgets = _track_budgets(
        research, [expense for expense, _ in tracks], spending, bonuses
    )
    names = [maximum for _, maximum in tracks]
    levels_raw = research.select(names)
    schema_map = dict(zip(levels_raw.columns, levels_raw.dtypes, strict=True))
    has_nulls = any(levels_raw[name].null_count() > 0 for name in names)
    levels = cast(
        npt.NDArray[np.float64],
        levels_raw.select(pl.col(names).cast(pl.Float64).fill_null(0.0)).to_numpy()
        if has_nulls or any(dt != pl.Float64 for dt in schema_map.values())
        else levels_raw.to_numpy(),
    )
    advanced = _advance_tracks(budgets, levels, dt_days, normal_budget, level_days)
    changed: npt.NDArray[np.bool_] = advanced != levels
    count = int(changed.any(axis=1).sum())
    if count:
        # _advance_tracks copies `levels` and only mutates moving entries; preserve
        # nulls/unchanged rows by overwriting only columns with actual changes.
        col_changed = cast(list[bool], changed.any(axis=0).tolist())
        updates = [
            pl.when(pl.Series(changed[:, i]))
            .then(pl.Series(advanced[:, i], dtype=schema_map[name]))
            .otherwise(pl.col(name))
            .alias(name)
            if has_nulls and research[name].null_count()
            else pl.Series(name, advanced[:, i], dtype=schema_map[name])
            for i, name in enumerate(names)
            if col_changed[i]
        ]
        state.update_table("sp2_country_research", research.with_columns(updates))
    return count


def start_amds_research(state: GameState, country_id: int) -> tuple[bool, str]:
    """SDK GDataControlLayer::StartAMDSResearch (sp2_data_control_layer.cpp L2889-2927)."""
    from sp2.systems.sp2_nuclear import (
        RELATIONS_LOSS_AMDS_START,
        _apply_global_relation_penalty,
    )

    if not bool(state.globals.get("sp2_nuclear_allowed", True)):
        return False, "Nuclear gameplay is disabled"
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return False, "Missing sp2_countries"
    _, _, amds_cost, _ = _load_research_config(state)
    c_rows = countries.to_dicts()
    row = next((c for c in c_rows if int(c["id"]) == int(country_id)), None)
    if row is None:
        return False, f"Country {country_id} not found"
    if float(row.get("amds_level", 0.0) or 0.0) > 0.0:
        return True, "AMDS research already started or completed"
    field = balance_field(row)
    if field is None:
        return False, "Missing treasury"
    # Rebuilding every column from dicts changes empty policy lists to List(Null).
    own = pl.col("id") == country_id
    existing = pl.col("amds_level") if "amds_level" in countries else pl.lit(None)
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(own)
            .then(pl.col(field).fill_null(0.0) - amds_cost)
            .otherwise(pl.col(field))
            .alias(field),
            pl.when(own).then(1e-9).otherwise(existing).alias("amds_level"),
        ),
    )
    _apply_global_relation_penalty(state, int(country_id), RELATIONS_LOSS_AMDS_START)
    return True, "AMDS research started"


def country_research_levels(
    state: GameState, country_id: int, category: int
) -> dict[str, float]:
    return research_levels(
        state.tables.get("sp2_country_research"), country_id, category
    )


def research_levels(
    research: pl.DataFrame | None, country_id: int, category: int
) -> dict[str, float]:
    """Return the unlocked design levels for one country in the supplied snapshot."""
    if category == UNIT_CATEGORY_INFANTRY:
        return dict.fromkeys(DESIGN_CHARACTERISTICS, 1.0)
    cat_name = next(
        (name for cid, name in RESEARCH_CATEGORIES if cid == int(category)), None
    )
    if cat_name is None:
        return dict.fromkeys(DESIGN_CHARACTERISTICS, 0.0)
    if research is None or research.is_empty():
        return dict.fromkeys(DESIGN_CHARACTERISTICS, 1.0)
    id_col = "id" if "id" in research.columns else "country_id"
    match = research.filter(pl.col(id_col).cast(pl.Int64) == int(country_id))
    if match.is_empty():
        return dict.fromkeys(DESIGN_CHARACTERISTICS, 0.0)
    row = match.row(0, named=True)
    return {
        ch: float(row.get(f"max_{cat_name}_{suffix}", 0.0) or 0.0)
        for ch, suffix in _CHAR_TO_RESEARCH_SUFFIX.items()
    }


def can_build_unit_category(state: GameState, country_id: int, category: int) -> bool:
    """SDK GDataControlLayer::CanBuildUnitDesign (sp2_data_control_layer.cpp L5873-5900)."""
    if category == UNIT_CATEGORY_INFANTRY:
        return True
    levels = country_research_levels(state, country_id, category)
    return all(val >= 1.0 for val in levels.values())


@dataclass(frozen=True)
class DesignCreationResult:
    accepted: bool
    reason: str
    design_id: int = 0
    cost: float = 0.0


def _validate_design_specs(
    unlocked: Mapping[str, float], specs: Mapping[str, int]
) -> tuple[dict[str, int], str | None]:
    normalized: dict[str, int] = {}
    for ch in DESIGN_CHARACTERISTICS:
        req = int(specs.get(ch, 0))
        if req < 0 or req > int(MAX_RESEARCH_LEVEL):
            return {}, f"Characteristic '{ch}' level {req} out of bounds [0, 10]"
        level = unlocked.get(ch, 0.0)
        if not math.isfinite(level):
            return {}, "Invalid research level"
        max_allowed = math.floor(level)
        if req > max_allowed:
            return (
                {},
                f"Characteristic '{ch}' requires level {req}, country only unlocked level {max_allowed}",
            )
        normalized[ch] = req
    return normalized, None


def _resolve_design_infantry_value(state: GameState) -> float:
    cfg = state.tables.get("sp2_common_config")
    if cfg is not None and not cfg.is_empty() and "infantry_value" in cfg.columns:
        return float(cfg["infantry_value"][0] or DEFAULT_INFANTRY_VALUE)
    return DEFAULT_INFANTRY_VALUE


def _next_design_id(designs: pl.DataFrame | None) -> int:
    if designs is None or not designs.height:
        return 1
    key = "design_id" if "design_id" in designs else "id"
    max_id = cast(int | None, designs[key].max())
    return 1 + (max_id or 0)


def create_custom_unit_design(
    state: GameState,
    designer_country_id: int,
    unit_type_id: int,
    name: str,
    specs: Mapping[str, int],
    *,
    category: int = UNIT_CATEGORY_GROUND,
) -> DesignCreationResult:
    """Validate tech unlocks, compute cost, and register a custom unit design in sp2_unit_designs."""
    if int(designer_country_id) <= 0 or int(unit_type_id) <= 0:
        return DesignCreationResult(
            False, "Invalid designer_country_id or unit_type_id"
        )
    if not name.strip():
        return DesignCreationResult(False, "Design name must not be empty")
    if unit_type_id > 20 or specs.keys() - DESIGN_FIELDS.keys():
        return DesignCreationResult(False, "Unknown unit type or characteristic")

    ut_df = state.tables.get("sp2_unit_type_defs")
    resolved_cat = int(category)
    if ut_df is not None:
        match = ut_df.filter(pl.col("id") == unit_type_id)
        if match.height != 1 or match["category"].item() is None:
            return DesignCreationResult(False, "Unit type unavailable")
        resolved_cat = int(match["category"].item())

    unlocked = country_research_levels(state, int(designer_country_id), resolved_cat)
    normalized_specs, err = _validate_design_specs(unlocked, specs)
    if err is not None:
        return DesignCreationResult(False, err)

    cost = design_price(
        unit_type_id,
        tuple(normalized_specs.values()),
        _resolve_design_infantry_value(state),
    )
    designs = state.tables.get("sp2_unit_designs")
    next_id = _next_design_id(designs)

    # In the v7 projection the legacy unit_type byte is countermeasures.
    # Only display_type_id and unit_type_id identify the equipment type.
    row = pl.DataFrame(
        {
            "design_id": next_id,
            "designer_id": designer_country_id,
            "unit_type_id": unit_type_id,
            "display_type_id": unit_type_id,
            "unit_type": normalized_specs["countermeasures"],
            "name": name.strip(),
            "cost": cost,
            **normalized_specs,
        }
    )
    if designs is not None:
        if (
            designs.columns
            and "display_type_id" not in designs
            and "unit_type_id" in designs
        ):
            designs = designs.with_columns(
                pl.col("unit_type_id").alias("display_type_id")
            )
        row = pl.concat([designs, row], how="diagonal_relaxed")
    state.update_table("sp2_unit_designs", row)
    return DesignCreationResult(
        True, "Custom unit design created", design_id=next_id, cost=cost
    )
