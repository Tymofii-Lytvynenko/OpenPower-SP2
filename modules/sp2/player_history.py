"""Daily player observations for the SDK History_Window graph."""

from collections.abc import Mapping
from math import isfinite

import polars as pl
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.pilot import ledger
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from src.shared.state import GameState

# SDK 1.5.7 sp2_constants.h:1334-1337 and sp2_data_access_layer.cpp:1253-1276.
HISTORY_DAYS = 730
TABLE = "sp2_player_history"
INDICATORS = {
    "gvt_approval": ("Government Approval", "percent"),
    "gvt_stability": ("Government Stability", "percent"),
    "corruption_level": ("Corruption", "percent"),
    "budget_expense_unit_upkeep": ("Unit Upkeep", "money"),
    "economic_health": ("Economic Health", "percent"),
    "gdp_per_capita": ("GDP per Capita", "money"),
    "budget": ("Budget", "money"),
    "resource_production_total": ("Resource Production", "money"),
    "population": ("Population", "number"),
    "human_development": ("Human Development", "percent"),
    "infrastructure": ("Infrastructure", "percent"),
    "telecom_level": ("Telecommunications", "percent"),
}
_BUDGET_INPUTS = {
    *REVENUE_COLUMNS,
    *EXPENSE_COLUMNS,
    *RATIO_EXPENSE_COLUMNS,
    "available_money",
    "resource_demand_total",
}
_SCHEMA = {
    "country_id": pl.Int64,
    "day": pl.Int64,
    **dict.fromkeys(INDICATORS, pl.Float64),
}


def population_cohorts(tables: Mapping[str, pl.DataFrame], country: int | None):
    territories = tables.get("sp2_territories")
    columns = ("population_15", "population_15_65", "population_65")
    if (
        country is None
        or territories is None
        or not {"country_id", *columns} <= set(territories.columns)
    ):
        return None
    rows = territories.select("country_id", *columns).filter(
        pl.col("country_id") == country
    )
    if rows.is_empty():
        return None
    # Polars sums skip nulls, which would undercount partially decoded regions.
    if any(
        rows[key].null_count()
        or not rows.schema[key].is_integer()
        or rows[key].min() < 0
        for key in columns
    ):
        return None
    return rows.select(pl.col(columns).cast(pl.Int64).sum()).row(0)


def record_player_day(state: GameState) -> None:
    player = state.globals.get("sp2_player_country_id")
    if state.globals.get("sp2_mode") != "free_play" or type(player) is not int:
        return
    day = state.time.total_minutes // 1440
    history = state.tables.get(TABLE)
    if history is not None and not history.is_empty():
        if history["country_id"][-1] != player or history["day"][-1] > day:
            raise ValueError("Invalid Free play history cursor")
        if history["day"][-1] == day:
            return
    countries = state.tables["sp2_countries"]
    fields = {"id", "gdp_value", *INDICATORS, *_BUDGET_INPUTS}
    match = countries.select(sorted(fields.intersection(countries.columns))).filter(
        pl.col("id") == player
    )
    if match.height != 1:
        raise ValueError("Unknown player country in Free play history")
    row = match.row(0, named=True)
    cohorts = population_cohorts(state.tables, player)
    if "sp2_territories" in state.tables:
        row["population"] = sum(cohorts) if cohorts is not None else None
    if row.get("population") and row.get("gdp_value") is not None:
        row["gdp_per_capita"] = row["gdp_value"] / row["population"]
    if all(row.get(key) is not None for key in _BUDGET_INPUTS):
        row["budget"] = ledger(row)["balance"]
    values = {}
    for key in INDICATORS:
        value = row.get(key)
        values[key] = value if type(value) in (int, float) and isfinite(value) else None
    if all(value is None for value in values.values()):
        return
    sample = pl.DataFrame(
        [{"country_id": player, "day": day, **values}], schema=_SCHEMA
    )
    if history is not None:
        # One small contiguous frame keeps Arrow snapshots independent of
        # the number of daily chunks accumulated since the last checkpoint.
        sample = pl.concat([history, sample]).tail(HISTORY_DAYS).rechunk()
    state.update_table(TABLE, sample)
