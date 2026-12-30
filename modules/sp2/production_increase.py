"""Immediate regional investment from SDK 1.5.7 sp2_data_control_layer.cpp:5770–5811."""

from dataclasses import dataclass
from math import isfinite

import polars as pl
from sp2.authority import valid_parameters
from sp2.country_indicators import (
    country_flag,
    production_modifiers,
    synchronize_output,
)
from sp2.domestic import DomesticResult
from sp2.resource_demand import automatic_orders, refresh_demand
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, market_shares
from sp2.treasury import adjust_balance, balance_field
from src.shared.actions import GameAction
from src.shared.resource_production_policy import estimate_production_increase_cost
from src.shared.state import GameState


@dataclass
class ProductionIncreaseAction(GameAction):
    actor_country_id: int
    resource: str
    percent: int
    expected_output: float


def _expanded_regions(
    territories: pl.DataFrame, actor: int, index: int, multiplier: float, factor: float
) -> tuple[pl.DataFrame, float] | None:
    if not {"id", "country_id", "military_owner_id", "resource_production"}.issubset(
        territories.columns
    ) or territories.schema["resource_production"] != pl.List(pl.Float64):
        return None
    owned = pl.col("country_id") == actor
    raw = pl.col("resource_production")
    regions = territories.filter(owned).sort("id")
    if (
        regions.is_empty()
        or regions["id"].null_count()
        or regions["id"].n_unique() != regions.height
        or regions["military_owner_id"].null_count()
        or not regions.select(
            (raw.list.len() == len(SP2_RESOURCE_PREFIXES)).fill_null(False).all()
        ).item()
    ):
        return None

    # Occupied regions retain the investment but contribute no national supply.
    volume = raw.list.get(index, null_on_oob=True) * multiplier
    amounts = regions.select(volume.alias("new"), "military_owner_id")
    if not amounts.select(
        (pl.col("new").is_finite() & (pl.col("new") >= 0)).fill_null(False).all()
    ).item():
        return None
    held = amounts.filter(pl.col("military_owner_id") == actor)
    if held.is_empty():
        return None
    output = held["new"].cum_sum()[-1] * factor
    expanded = pl.concat_list(
        raw.list.slice(0, index), volume, raw.list.slice(index + 1)
    )
    updated = territories.with_columns(
        pl.when(owned).then(expanded).otherwise(raw).alias("resource_production")
    )
    return updated, output


def increase_production(
    state: GameState, order: ProductionIncreaseAction
) -> DomesticResult:
    """Called within execute_economy's authorization and rollback boundary."""
    if not valid_parameters(order) or order.resource not in SP2_RESOURCE_PREFIXES:
        return DomesticResult(False, "Invalid production order")
    actor = order.actor_country_id
    countries = state.tables["sp2_countries"]
    resources = state.tables.get("sp2_country_resources")
    regions = state.tables.get("sp2_territories")
    output = order.resource + "_export_desired"
    share = order.resource + "_market_share"
    field = balance_field(countries.columns)
    if (
        field is None
        or not {"activated", "production_factor"}.issubset(countries.columns)
        or resources is None
        or regions is None
        or not {"id", output, share}.issubset(resources.columns)
        or not resources.schema[output].is_float()
        or not resources.schema[share].is_float()
    ):
        return DomesticResult(False, "Incomplete production ledger")

    active = countries.filter(country_flag(countries, "activated"))
    national = resources.filter(pl.col("id") == actor)
    country = active.filter(pl.col("id") == actor)
    if national.height != 1 or country.height != 1:
        return DomesticResult(False, "Active producer required")
    current = national[output].item()
    if current != order.expected_output:
        return DomesticResult(False, "Production changed. Review the new quote.")
    # The SDK omits IncreaseProductionApproxCost. Quote the same one-year
    # estimate as the OpenPower client, always recomputed from server output.
    cost = estimate_production_increase_cost(current, order.percent)
    cash = country[field].item()
    if cost is None or cash is None or not isfinite(cash - cost) or cash - cost >= cash:
        return DomesticResult(False, "Invalid production cost or treasury")
    modifiers = production_modifiers(country)
    factor = modifiers["_factor"].item() if modifiers.height == 1 else None
    if factor is None or not isfinite(factor) or factor <= 0:
        return DomesticResult(False, "Production factor unavailable")
    result = _expanded_regions(
        regions,
        actor,
        SP2_RESOURCE_PREFIXES.index(order.resource),
        1.0 + order.percent / 100,
        factor,
    )
    if result is None:
        return DomesticResult(False, "Incomplete regional production")
    territories, increased = result
    if not isfinite(increased) or increased <= current:
        return DomesticResult(
            False, "No increase in controlled output. Wait for settlement."
        )

    updated = resources.with_columns(
        pl.when(pl.col("id") == actor)
        .then(increased)
        .otherwise(pl.col(output))
        .cast(resources.schema[output])
        .alias(output)
    )
    # IncreaseProduction synchronizes the investor before refreshing world shares.
    # A country can switch from importer to exporter without another market fill.
    updated = refresh_demand(updated, country)
    updated = automatic_orders(updated, SP2_RESOURCE_PREFIXES, updated["id"] == actor)
    updated = market_shares(updated, active["id"])
    if updated is None:
        return DomesticResult(False, "Incomplete world production")
    totals = synchronize_output(countries, updated, [actor])
    state.update_table("sp2_territories", territories)
    state.update_table("sp2_country_resources", updated)
    state.update_table("sp2_countries", totals)
    adjust_balance(state, actor, -cost)
    name = order.resource.replace("_", " ").title()
    return DomesticResult(True, f"{name} production +{order.percent}% for ${cost:,.2f}")
