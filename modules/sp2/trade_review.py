"""Recipient review of player-proposed noncash and mixed trade packages."""

from math import isfinite

import polars as pl
from sp2.systems.sp2_random_events import real32
from sp2.trade_regions import valid_ids, validate_regions
from sp2.trade_technology import (
    REFERENCE_COSTS,
    RESEARCH,
    research_updates,
    valid_technologies,
)
from sp2.trade_values import priced_regions
from sp2.treasury import annual_interest
from src.shared.state import GameState


def favorable_exchange(state: GameState, row: dict, field: str) -> bool:
    """Check for an improvement the recipient can afford, using current holdings."""
    source, target = row["proposer"], row["recipient"]
    give, request = row.get("give_regions", ()), row.get("request_regions", ())
    if not valid_ids(give) or not valid_ids(request) or validate_regions(state.tables, source, target, give, request):
        return False
    supply, demand = row.get("give_technologies", ()), row.get("request_technologies", ())
    if not valid_technologies(supply) or not valid_technologies(demand):
        return False
    if research_updates(state.tables.get(RESEARCH), source, target, supply, demand) is None:
        return False
    receiving = row["give_cash"] + sum(REFERENCE_COSTS[item[2] - 1] for item in supply)
    ceding = row["request_cash"] + sum(REFERENCE_COSTS[item[2] - 1] for item in demand)
    if give or request:
        regions = state.tables["sp2_territories"]
        prices = priced_regions(regions.filter(pl.col("id").is_in([*give, *request])))
        receiving += prices.filter(pl.col("country_id") == source)["price"].sum()
        ceding += prices.filter(pl.col("country_id") == target)["price"].sum()
    # The SDK only declares EvaluateTrade. Use the existing strict benefit
    # comparison on both packages, never the cash leg alone.
    if not (isfinite(receiving) and isfinite(ceding) and receiving > ceding):
        return False
    countries = state.tables["sp2_countries"]
    if "budget_revenues" not in countries:
        return False
    recipient = countries.filter(pl.col("id") == target)
    if recipient.height != 1:
        return False
    balance, revenue, interest = recipient.select(field, "budget_revenues", annual_interest(field).alias("interest")).row(0)
    if any(value is None or not isfinite(value) for value in (balance, revenue, interest)):
        return False
    # GAI::HandleTradeOffer, sp2_ai.cpp:3655–3672.
    due = row["request_cash"] - row["give_cash"]
    return (due <= 0 or balance >= due) and row["request_cash"] + interest <= revenue * real32(0.9)
