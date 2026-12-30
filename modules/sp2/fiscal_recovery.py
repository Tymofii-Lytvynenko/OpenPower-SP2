"""Observed settlement history shared by budget and resource decisions."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite

import polars as pl
from sp2.treasury import annual_interest

INCOME_TAX_CEILING = 0.4


def settlement_signals(
    history: pl.DataFrame | None,
) -> tuple[set[int], dict[int, float], set[int], set[int]]:
    if history is None or not {"country_id", "before", "after", "elapsed_days"} <= set(
        history.columns
    ):
        return set(), {}, set(), set()
    # Settlement appends in order. A bulk step can record several cycles at
    # the same commit minute, each with its own opening debt.
    days = pl.col("elapsed_days")
    interest_only = pl.col("before") - annual_interest("before") * (days / 365.0)
    valid = (
        (days > 0)
        & days.is_finite()
        & pl.col("before").is_finite()
        & pl.col("after").is_finite()
    )
    loss = (valid & (pl.col("after") < interest_only)).fill_null(False)
    # Test recovery after interest, including the weakest settlement. A
    # single windfall or sparse history cannot finance a recurring expense.
    net = (pl.col("after") - pl.col("before")) * 365.0 / days
    positive = (days > 0) & days.is_finite() & net.is_finite() & (net > 0)
    slow_repayment = (
        valid & (pl.col("before") < 0) & (net < annual_interest("before"))
    ).fill_null(False)
    recent = history.group_by("country_id").agg(
        loss.tail(2).sum().alias("losses"),
        loss.tail(8).sum().alias("sustained_losses"),
        slow_repayment.tail(8).sum().alias("slow_repayments"),
        positive.fill_null(False).tail(8).sum().alias("surpluses"),
        net.tail(8).min().alias("floor"),
    )
    deficits = set(recent.filter(pl.col("losses") == 2)["country_id"])
    funded = recent.filter(pl.col("surpluses") == 8).select("country_id", "floor")
    sustained = set(recent.filter(pl.col("sustained_losses") == 8)["country_id"])
    repayment = set(recent.filter(pl.col("slow_repayments") == 8)["country_id"])
    return deficits, dict(funded.iter_rows()), sustained, repayment


def beyond_tax_capacity(row: Mapping[str, float], book: Mapping[str, float]) -> bool:
    """Check whether the primary shortfall would survive a full personal tax increase."""
    rate = row.get("personal_income_tax", -1.0)
    gdp = row.get("gdp_value", 0.0)
    hdi = row.get("human_development", 0.0)
    tax = row.get("budget_revenue_tax", -1.0)
    corruption = row.get("corruption_level", -1.0)
    if not all(type(x) in (int, float) for x in (rate, gdp, hdi, tax, corruption)):
        return False
    if not (
        isfinite(gdp)
        and gdp > 0
        and 0 < hdi <= 1
        and 0 <= rate <= 1
        and isfinite(tax)
        and tax >= 0
        and 0 <= corruption <= 1
    ):
        return False
    possible = gdp * hdi * INCOME_TAX_CEILING / 4.0
    room = max(0.0, possible - tax) if rate < INCOME_TAX_CEILING else 0.0
    return book["balance"] + book["interest"] + room * (1 - 0.1 * corruption) < 0
