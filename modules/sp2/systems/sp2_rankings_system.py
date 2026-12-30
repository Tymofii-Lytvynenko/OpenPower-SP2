"""Authoritative SuperPower 2 runtime country rankings system.

Verified against SDK 1.5.7 Server/Source/sp2_data_access_layer.cpp (CalculateCountryInfo L84-160,
TotalMissileValue L2352-2356, UpdateCountryUnitValues L3556-3560):
- PoliticScore = ((gvt_stability + gvt_approval) / 2.0) * (1.0 - corruption_level) * gvt_type (0 if inactive)
- EconomicScore uses REAL32 GDP times REAL32 economic health (rank score 0 if inactive)
- MilitaryScore = TotalUnitsValue(cid) + TotalMissileValue(cid) (0 if inactive)
- Ranked descending (rank 1 = highest score) with deterministic country_id tie-breaking.
- Runs after SP2SchedulerSystem and before SP2MarketSystem / SP2IMFSystem / SP2MigrationSystem.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar

import polars as pl
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CACHE,
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)


def _float_col(name: str, default: float = 0.0) -> pl.Expr:
    return pl.col(name).cast(pl.Float64).fill_null(default)


def _rank_expr(score: pl.Expr) -> pl.Expr:
    # SDK CalculateCountryInfo inserts (score, country_id) into a multimap in
    # ascending country_id order, then walks begin()..end() assigning rank N..1,
    # so ties break toward higher country_id getting the better (lower) rank.
    order = pl.arg_sort_by(
        [score, pl.col("id").cast(pl.Int64)],
        descending=[True, True],
        maintain_order=True,
    )
    return order.arg_sort().cast(pl.Int64) + 1


def _active_mask(countries: pl.DataFrame) -> pl.Expr:
    if "activated" not in countries:
        return pl.lit(True)
    # Legacy rankings treated non-empty Firebird CHAR flags as active.
    if countries["activated"].dtype == pl.String:
        return pl.col("activated") != ""
    return pl.col("activated").cast(pl.Boolean)


def _design_value_map(designs: pl.DataFrame | None) -> pl.DataFrame | None:
    if designs is None or designs.is_empty() or "design_id" not in designs.columns:
        return None
    val_col = (
        "unit_value"
        if "unit_value" in designs.columns
        else ("cost" if "cost" in designs.columns else None)
    )
    if val_col is None:
        return None
    return (
        designs.filter(
            pl.col("design_id").is_not_null() & pl.col(val_col).is_not_null()
        )
        .with_columns(
            pl.col(val_col).cast(pl.Float64).clip(lower_bound=0.0).alias("_dval")
        )
        .group_by("design_id")
        .agg(pl.col("_dval").last())
    )


def _unit_totals(units: pl.DataFrame, dmap: pl.DataFrame | None) -> pl.DataFrame | None:
    has_unit_val = "unit_value" in units.columns
    has_design = "design_id" in units.columns
    cols = ["owner_id", "qty"]
    if has_unit_val:
        cols.append("unit_value")
    if has_design:
        cols.append("design_id")

    # Order-preserving reduction reproduces sequential float additions per owner.
    sel = units.select(cols).with_columns(
        pl.arange(0, units.height, eager=True).alias("_seq")
    )
    sel = sel.filter(
        pl.col("owner_id").is_not_null()
        & pl.col("qty").is_not_null()
        & (pl.col("qty") >= 1)
    )
    if has_design and dmap is not None:
        sel = sel.join(dmap, on="design_id", how="left")

    per_unit = _resolve_unit_price(has_unit_val, has_design and dmap is not None)
    if not sel.height:
        return None
    return (
        sel.sort("_seq")
        .with_columns((pl.col("qty").cast(pl.Float64) * per_unit).alias("_contrib"))
        .group_by("owner_id")
        .agg(pl.col("_contrib").cum_sum().over("owner_id").last().alias("_uval"))
        .select(pl.col("owner_id").cast(pl.Int64).alias("id"), "_uval")
    )


def _resolve_unit_price(has_unit_val: bool, has_design_val: bool) -> pl.Expr:
    if has_unit_val and has_design_val:
        return (
            pl.when(pl.col("unit_value").is_not_null())
            .then(pl.col("unit_value").cast(pl.Float64).clip(lower_bound=0.0))
            .when(pl.col("design_id").is_not_null())
            .then(pl.col("_dval"))
            .otherwise(pl.lit(1.0))
            .fill_null(1.0)
        )
    if has_unit_val:
        return (
            pl.when(pl.col("unit_value").is_not_null())
            .then(pl.col("unit_value").cast(pl.Float64).clip(lower_bound=0.0))
            .otherwise(pl.lit(1.0))
            .fill_null(1.0)
        )
    if has_design_val:
        return (
            pl.when(pl.col("design_id").is_not_null())
            .then(pl.col("_dval"))
            .otherwise(pl.lit(1.0))
            .fill_null(1.0)
        )
    return pl.lit(1.0)


def _missile_totals(
    missiles: pl.DataFrame | None, dmap: pl.DataFrame | None
) -> pl.DataFrame | None:
    """Compute SDK TotalMissileValue(cid) from sp2_missiles and design costs."""
    if (
        missiles is None
        or missiles.is_empty()
        or dmap is None
        or not {"country_id", "design_id", "quantity"}.issubset(missiles.columns)
    ):
        return None
    sel = (
        missiles.select(["country_id", "design_id", "quantity"])
        .filter(
            pl.col("country_id").is_not_null()
            & pl.col("design_id").is_not_null()
            & pl.col("quantity").is_not_null()
            & (pl.col("quantity") >= 1)
        )
        .join(dmap, on="design_id", how="left")
    )
    if not sel.height:
        return None
    return (
        sel.with_columns(
            (
                pl.col("quantity").cast(pl.Float64) * pl.col("_dval").fill_null(0.0)
            ).alias("_mval")
        )
        .group_by("country_id")
        .agg(pl.col("_mval").sum())
        .select(pl.col("country_id").cast(pl.Int64).alias("id"), "_mval")
    )


def _economic_columns(countries: pl.DataFrame, active: pl.Expr) -> list[pl.Expr]:
    if "gdp_value" not in countries:
        return []
    health = (
        _float_col("economic_health", 1.0)
        if "economic_health" in countries
        else pl.lit(1.0)
    )
    # SDK CalculateCountryInfo casts GDP before multiplying. Persist the
    # same score used by the market so treaty dues follow the live economy.
    score = _float_col("gdp_value").cast(pl.Float32) * health.cast(pl.Float32)
    economic = pl.when(active).then(score).otherwise(pl.lit(0.0, dtype=pl.Float32))
    cols: list[pl.Expr] = [_rank_expr(economic).alias("economic_rank")]
    if "economic_strength" in countries and "economic_health" in countries:
        cols.append(
            pl.when(active)
            .then(score)
            .otherwise(pl.col("economic_strength"))
            .cast(countries.schema["economic_strength"])
            .alias("economic_strength")
        )
    return cols


def _political_columns(countries: pl.DataFrame, active: pl.Expr) -> list[pl.Expr]:
    required = {"gvt_stability", "gvt_approval", "corruption_level", "gvt_type"}
    if not required.issubset(countries.columns):
        return []
    score = (
        (_float_col("gvt_stability") + _float_col("gvt_approval"))
        * 0.5
        * (1.0 - _float_col("corruption_level"))
        * _float_col("gvt_type", 1.0)
    )
    political = pl.when(active).then(score).otherwise(0.0)
    return [
        political.alias("politic_strength"),
        _rank_expr(political).alias("politic_rank"),
    ]


_MilitaryCacheKey = tuple[int, int, int, int, int, int, tuple[int, ...]]


@dataclass
class _MilitaryStrengthCache:
    key: _MilitaryCacheKey | None = None
    series: pl.Series | None = None


def _military_strength_series(
    state: GameState,
    countries: pl.DataFrame,
    cache: _MilitaryStrengthCache | None = None,
) -> pl.Series | None:
    units = state.tables.get("sp2_units")
    missiles = state.tables.get("sp2_missiles")
    designs = state.tables.get("sp2_unit_designs")
    has_units = (
        units is not None
        and not units.is_empty()
        and {"owner_id", "qty"}.issubset(units.columns)
    )
    has_missiles = missiles is not None and not missiles.is_empty()
    if not has_units and not has_missiles:
        return None
    ids = countries["id"].cast(pl.Int64)
    cache_key: _MilitaryCacheKey = (
        id(units) if units is not None else 0,
        state.table_revisions.get("sp2_units", 0),
        id(designs) if designs is not None else 0,
        state.table_revisions.get("sp2_unit_designs", 0),
        id(missiles) if missiles is not None else 0,
        state.table_revisions.get("sp2_missiles", 0),
        tuple(ids.to_list()),
    )
    if cache is not None and cache.key == cache_key:
        return cache.series

    dmap = _design_value_map(designs)
    unit_df = _unit_totals(units, dmap) if has_units and units is not None else None
    missile_df = _missile_totals(missiles, dmap)
    if not has_units and missile_df is None:
        if cache is not None:
            cache.key = cache_key
            cache.series = None
        return None

    base = countries.select(ids.alias("id"))
    total_expr = pl.lit(0.0, dtype=pl.Float64)
    if unit_df is not None:
        base = base.join(unit_df, on="id", how="left")
        total_expr = total_expr + pl.col("_uval").fill_null(0.0)
    if missile_df is not None:
        base = base.join(missile_df, on="id", how="left")
        total_expr = total_expr + pl.col("_mval").fill_null(0.0)
    # SDK CalculateCountryInfo sums TotalUnitsValue + TotalMissileValue.
    strength = base.select(total_expr.alias("_strength"))["_strength"]
    if cache is not None:
        cache.key = cache_key
        cache.series = strength
    return strength


def _military_columns(
    state: GameState,
    countries: pl.DataFrame,
    active: pl.Expr,
    cache: _MilitaryStrengthCache | None = None,
) -> list[pl.Expr]:
    strength = _military_strength_series(state, countries, cache=cache)
    mil_scores: pl.Expr | None = None
    if strength is not None:
        mil_scores = pl.when(active).then(strength).otherwise(0.0)
    elif "military_strength" in countries:
        mil_scores = (
            pl.when(active).then(_float_col("military_strength")).otherwise(0.0)
        )

    if mil_scores is None:
        return []
    return [
        mil_scores.alias("military_strength"),
        _rank_expr(mil_scores).alias("military_rank"),
    ]


class SP2RankingsSystem(ISystem, ICheckpointedSystem):
    """Computes authoritative runtime economic, political, and military rankings."""

    access = SystemAccess(
        reads=frozenset(
            {"sp2_countries", "sp2_units", "sp2_unit_designs", "sp2_missiles"}
        ),
        writes=frozenset({"sp2_countries"}),
        handles=frozenset(),
        phase=SystemPhase.CLOCK,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_ranked_count": SYSTEM_STATE_CHECKPOINT,
        "_mil_cache": SYSTEM_STATE_CACHE,
    }

    def __init__(self) -> None:
        self.last_ranked_count: int = 0
        self._mil_cache: _MilitaryStrengthCache = _MilitaryStrengthCache()

    @property
    def id(self) -> str:
        return "sp2.rankings"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock", "sp2.scheduler"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_ranked_count = int(data.get("last_ranked_count", 0) or 0)

    def update(self, state: GameState, delta_time: float) -> None:
        _ = delta_time
        if state.time.is_paused:
            return
        if not state.globals.get("sp2_scheduled_countries"):
            return

        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty() or "id" not in countries.columns:
            return

        active = _active_mask(countries)
        write_cols = [
            *_economic_columns(countries, active),
            *_political_columns(countries, active),
            *_military_columns(state, countries, active, cache=self._mil_cache),
        ]
        if write_cols:
            # Independent column additions batch into one collect; append order
            # matches the previous sequential writes.
            countries = countries.with_columns(write_cols)

        self.last_ranked_count = countries.height
        state.update_table("sp2_countries", countries)
