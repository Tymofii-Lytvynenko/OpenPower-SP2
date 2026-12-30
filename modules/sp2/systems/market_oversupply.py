"""SDK 1.5.7 regional oversupply loss pass for global commodity markets.

Verified against SDK 1.5.7:
- Server/Source/sp2_world_behavior.cpp L3010-3092 (IterateGlobalMarket oversupply pass)
- Server/Source/sp2_data_control_layer.cpp L4509-4526 (RemoveProductionFromCountry)
"""

from __future__ import annotations

from math import isfinite
from typing import cast

import polars as pl
from sp2.country_indicators import production_modifiers
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.state import GameState

_NUM_RESOURCES = len(SP2_RESOURCE_PREFIXES)


def _compute_country_losses(
    active_ids: list[int],
    prod_by_cid: dict[int, list[float]],
    demand_by_cid: dict[int, list[float]],
    health_by_cid: dict[int, float],
) -> dict[int, list[float]]:
    """Return per-country oversupply loss vector matching SDK sp2_world_behavior.cpp:3023-3086."""
    n_active = len(active_ids)
    if n_active <= 1:
        return {}
    denom = float(n_active - 1)
    losses: dict[int, list[float]] = {}

    for k in range(_NUM_RESOURCES):
        world_prod = sum(prod_by_cid[cid][k] for cid in active_ids)
        world_demand = sum(demand_by_cid[cid][k] for cid in active_ids)
        loss_from_market = world_prod - world_demand
        if loss_from_market <= 0.0:
            continue
        sum_share = 0.0
        surplus_cids: list[int] = []
        for cid in active_ids:
            prod = prod_by_cid[cid][k]
            if prod > demand_by_cid[cid][k]:
                surplus_cids.append(cid)
                sum_share += (prod / (world_prod + 1.0)) * health_by_cid[cid]
        if sum_share <= 0.0:
            continue
        for cid in surplus_cids:
            prod = prod_by_cid[cid][k]
            can_lose = prod - demand_by_cid[cid][k]
            share = (prod / (world_prod + 1.0)) * health_by_cid[cid]
            rate = (1.0 - (share / sum_share)) / denom
            if rate <= 0.0:
                continue
            loss = min(rate * loss_from_market, can_lose)
            if loss > 0.0:
                vec = losses.setdefault(cid, [0.0] * _NUM_RESOURCES)
                vec[k] = loss
    return losses


def _extract_market_inputs(
    countries: pl.DataFrame,
    resources: pl.DataFrame,
    active_ids: list[int],
) -> tuple[dict[int, list[float]], dict[int, list[float]], dict[int, float]] | None:
    if "economic_health" not in countries.columns:
        return None
    prod_cols = [f"{p}_export_desired" for p in SP2_RESOURCE_PREFIXES]
    dem_cols = [f"{p}_import_desired" for p in SP2_RESOURCE_PREFIXES]
    if not set(prod_cols).issubset(resources.columns) or not set(dem_cols).issubset(
        resources.columns
    ):
        return None

    active_set = set(active_ids)
    health_by_cid: dict[int, float] = {}
    for cid, health in cast(
        list[tuple[int, float | None]],
        countries.select("id", "economic_health").iter_rows(),
    ):
        if cid in active_set:
            hval = float(health) if health is not None and isfinite(health) else 0.0
            health_by_cid[cid] = max(0.0, hval)

    prod_by_cid: dict[int, list[float]] = {}
    demand_by_cid: dict[int, list[float]] = {}
    for row in cast(
        list[tuple[object, ...]],
        resources.select("id", *prod_cols, *dem_cols).iter_rows(),
    ):
        cid = cast(int, row[0])
        if cid not in health_by_cid:
            continue
        prods = [
            float(v) if isinstance(v, (int, float)) and isfinite(float(v)) else 0.0
            for v in row[1 : 1 + _NUM_RESOURCES]
        ]
        dems = [
            float(v) if isinstance(v, (int, float)) and isfinite(float(v)) else 0.0
            for v in row[1 + _NUM_RESOURCES :]
        ]
        prod_by_cid[cid] = prods
        demand_by_cid[cid] = dems
    return prod_by_cid, demand_by_cid, health_by_cid


def _apply_regional_reductions(
    territories: pl.DataFrame,
    losses: dict[int, list[float]],
    prod_by_cid: dict[int, list[float]],
) -> tuple[pl.DataFrame, dict[int, list[float]]]:
    """SDK RemoveProductionFromCountry: reduce regional vectors proportionally, floored at 1.0."""
    new_vectors: list[list[float] | None] = []
    controlled_totals: dict[int, list[float]] = {
        cid: [0.0] * _NUM_RESOURCES for cid in losses
    }
    for owner, mil_owner, vec in cast(
        list[tuple[int | None, int | None, list[float] | None]],
        territories.select(
            "country_id", "military_owner_id", "resource_production"
        ).iter_rows(),
    ):
        if (
            owner is None
            or owner not in losses
            or vec is None
            or len(vec) != _NUM_RESOURCES
        ):
            new_vectors.append(vec)
            continue
        loss_vec = losses[owner]
        cty_prod = prod_by_cid[owner]
        updated = list(vec)
        for k in range(_NUM_RESOURCES):
            loss_k = loss_vec[k]
            if loss_k > 0.0 and cty_prod[k] > 0.0 and updated[k] > 1.0:
                ratio = updated[k] / cty_prod[k]
                updated[k] = max(1.0, updated[k] - (ratio * loss_k))
        new_vectors.append(updated)
        if mil_owner == owner:
            totals = controlled_totals[owner]
            for k in range(_NUM_RESOURCES):
                totals[k] += updated[k]
    updated_territories = territories.with_columns(
        pl.Series("resource_production", new_vectors, dtype=pl.List(pl.Float64))
    )
    return updated_territories, controlled_totals


def _sync_country_outputs(
    resources: pl.DataFrame,
    countries: pl.DataFrame,
    controlled_totals: dict[int, list[float]],
) -> pl.DataFrame:
    factors_df = production_modifiers(countries)
    factor_by_cid = {
        int(cid): float(factor)
        for cid, factor in cast(
            list[tuple[int, float]], factors_df.select("id", "_factor").iter_rows()
        )
        if isfinite(float(factor))
    }
    changed_cids = set(controlled_totals)
    cids = cast(list[int], resources["id"].cast(pl.Int64).to_list())
    updates: list[pl.Series] = []
    for k, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        col = f"{prefix}_export_desired"
        vals = cast(list[float], resources[col].to_list())
        for idx, cid in enumerate(cids):
            if cid in changed_cids:
                vals[idx] = controlled_totals[cid][k] * factor_by_cid.get(cid, 1.0)
        updates.append(pl.Series(col, vals, dtype=resources.schema[col]))
    return resources.with_columns(updates)


def apply_oversupply_loss_pass(
    state: GameState,
    countries: pl.DataFrame | None,
    resources: pl.DataFrame,
    active_ids: list[int],
) -> pl.DataFrame:
    """Apply SDK oversupply production reduction across regions and synchronize national output."""
    territories = state.tables.get("sp2_territories")
    if (
        countries is None
        or territories is None
        or territories.is_empty()
        or len(active_ids) <= 1
        or not {"id", "country_id", "military_owner_id", "resource_production"}
        <= set(territories.columns)
        or territories.schema["resource_production"] != pl.List(pl.Float64)
        or "production_factor" not in countries.columns
    ):
        return resources

    inputs = _extract_market_inputs(countries, resources, active_ids)
    if inputs is None:
        return resources
    prod_by_cid, demand_by_cid, health_by_cid = inputs
    valid_ids = [cid for cid in active_ids if cid in prod_by_cid]
    losses = _compute_country_losses(
        valid_ids, prod_by_cid, demand_by_cid, health_by_cid
    )
    if not losses:
        return resources

    updated_territories, controlled_totals = _apply_regional_reductions(
        territories, losses, prod_by_cid
    )
    state.update_table("sp2_territories", updated_territories)
    return _sync_country_outputs(resources, countries, controlled_totals)
