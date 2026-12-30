"""Read-only country and territory inspection adapter for OpenPower-SP2 presentation."""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl
from src.shared.state import GameState


@dataclass(frozen=True)
class SP2CountrySummary:
    country_id: int
    code: str
    name: str
    capital_id: int
    territory_count: int
    city_count: int
    total_city_population: int


@dataclass(frozen=True)
class SP2TerritorySummary:
    territory_id: int
    owner_country_id: int
    owner_code: str
    owner_name: str
    military_owner_id: int
    has_graph_node: bool
    city_count: int


def inspect_sp2_country(state: GameState, country_code: str) -> SP2CountrySummary | None:
    """Return an inspection summary for an imported SP2 country by ISO/SP2 code."""
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return None
    matches = countries.filter(pl.col("code").str.to_uppercase() == country_code.strip().upper())
    if matches.is_empty():
        return None
    row = matches.row(0, named=True)
    cid = int(row["id"])

    territories = state.tables.get("sp2_territories")
    territory_ids: set[int] = set()
    if territories is not None and not territories.is_empty() and "country_id" in territories.columns:
        owned = territories.filter(pl.col("country_id").cast(pl.Int64) == cid)
        territory_ids = set(owned["id"].cast(pl.Int64).drop_nulls().to_list())

    cities = state.tables.get("sp2_cities")
    city_count = 0
    total_pop = 0
    if cities is not None and not cities.is_empty() and territory_ids:
        owned_cities = cities.filter(pl.col("region_id").cast(pl.Int64).is_in(list(territory_ids)))
        city_count = owned_cities.height
        pop_col = "pop" if "pop" in owned_cities.columns else "population"
        if pop_col in owned_cities.columns:
            total_pop = int(owned_cities[pop_col].cast(pl.Int64).fill_null(0).sum())

    return SP2CountrySummary(
        country_id=cid,
        code=str(row.get("code") or ""),
        name=str(row.get("name") or ""),
        capital_id=int(row.get("capital_id") or 0),
        territory_count=len(territory_ids),
        city_count=city_count,
        total_city_population=total_pop,
    )


@dataclass(frozen=True)
class SP2EconomySummary:
    country_id: int
    code: str
    name: str
    available_money: float
    budget_revenue_tax: float
    budget_revenue_exports: float
    budget_expense_imports: float
    inflation_level: float
    interest_level: float
    gdp_growth: float | None


def inspect_sp2_country_economy(state: GameState, country_code: str) -> SP2EconomySummary | None:
    """Return authoritative economic & fiscal inspection summary for an SP2 country."""
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return None
    matches = countries.filter(pl.col("code").str.to_uppercase() == country_code.strip().upper())
    if matches.is_empty():
        return None
    row = matches.row(0, named=True)
    return SP2EconomySummary(
        country_id=int(row["id"]),
        code=str(row.get("code") or ""),
        name=str(row.get("name") or ""),
        available_money=float(row.get("available_money") or 0.0),
        budget_revenue_tax=float(row.get("budget_revenue_tax") or 0.0),
        budget_revenue_exports=float(row.get("budget_revenue_exports") or 0.0),
        budget_expense_imports=float(row.get("budget_expense_imports") or 0.0),
        inflation_level=float(row.get("inflation_level") or 0.0),
        interest_level=float(row.get("interest_level") or 0.0),
        gdp_growth=row.get("gdp_growth"),
    )


def inspect_sp2_territory(state: GameState, territory_id: int) -> SP2TerritorySummary | None:
    """Return an inspection summary for an imported SP2 political territory."""
    territories = state.tables.get("sp2_territories")
    if territories is None or territories.is_empty():
        return None
    matches = territories.filter(pl.col("id").cast(pl.Int64) == int(territory_id))
    if matches.is_empty():
        return None
    row = matches.row(0, named=True)
    owner_id = int(row.get("country_id") or 0)
    mil_owner_id = int(row.get("military_owner_id") or owner_id)

    owner_code = ""
    owner_name = ""
    countries = state.tables.get("sp2_countries")
    if countries is not None and not countries.is_empty():
        c_match = countries.filter(pl.col("id").cast(pl.Int64) == owner_id)
        if not c_match.is_empty():
            c_row = c_match.row(0, named=True)
            owner_code = str(c_row.get("code") or "")
            owner_name = str(c_row.get("name") or "")

    graph_nodes = state.tables.get("sp2_regions")
    has_graph = False
    if graph_nodes is not None and not graph_nodes.is_empty():
        has_graph = not graph_nodes.filter(pl.col("id").cast(pl.Int64) == int(territory_id)).is_empty()

    cities = state.tables.get("sp2_cities")
    city_count = 0
    if cities is not None and not cities.is_empty():
        city_count = cities.filter(pl.col("region_id").cast(pl.Int64) == int(territory_id)).height

    return SP2TerritorySummary(
        territory_id=int(territory_id),
        owner_country_id=owner_id,
        owner_code=owner_code,
        owner_name=owner_name,
        military_owner_id=mil_owner_id,
        has_graph_node=has_graph,
        city_count=city_count,
    )
