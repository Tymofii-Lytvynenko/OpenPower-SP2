"""One treasury balance per country, including legacy scenario schemas."""

from collections.abc import Collection, Iterator
from contextlib import contextmanager
from struct import pack, unpack

import polars as pl
from src.shared.state import GameState

# SDK 1.5.7 sp2_constants.h:732 widens 0.1f to REAL64. The central bank
# policy rate affects economic health separately from sovereign debt.
DEBT_INTEREST_RATE: float = unpack("<f", pack("<f", 0.1))[0]


def balance_field(columns: Collection[str]) -> str | None:
    # The save decoder renames monetary_supply_amount to available_money.
    for name in ("available_money", "monetary_supply_amount"):
        if name in columns:
            return name
    return None


def annual_interest(field: str) -> pl.Expr:
    """Annual debt service on the current negative balance only."""
    balance = pl.col(field).cast(pl.Float64).fill_null(0.0)
    return (-balance).clip(lower_bound=0.0) * DEBT_INTEREST_RATE


def refresh_income_tax(countries: pl.DataFrame, selected: pl.Expr) -> pl.DataFrame:
    """Reprice annual personal tax receipts without posting cash before settlement."""
    fields = {"gdp_value", "human_development", "personal_income_tax", "budget_revenue_tax"}
    if not fields.issubset(countries.columns):
        return countries
    if "activated" in countries:
        selected = selected & pl.col("activated")
    # SDK 1.5.7 sp2_data_control_layer.cpp:7712–7720, sp2_constants.h:729.
    revenue = (
        pl.col("gdp_value").cast(pl.Float64)
        * pl.col("human_development")
        * pl.col("personal_income_tax")
        / 4.0
    )
    return countries.with_columns(
        pl.when(selected)
        .then(revenue)
        .otherwise(pl.col("budget_revenue_tax"))
        .alias("budget_revenue_tax")
    )


def adjust_balance(state: GameState, country_id: int, delta: float) -> None:
    countries = state.tables["sp2_countries"]
    field = balance_field(countries.columns)
    if field is None:
        raise ValueError("Missing treasury")
    balance = pl.col(field).cast(pl.Float64)
    updated = (
        pl.when(pl.col("id") == country_id).then(balance + delta).otherwise(balance)
    )
    state.update_table("sp2_countries", countries.with_columns(updated.alias(field)))


def balance_changes(
    before: pl.DataFrame,
    after: pl.DataFrame,
    *,
    day: float,
    category: str,
    event: str,
) -> pl.DataFrame:
    """Observe committed net postings at a command or system boundary, without writing state."""

    def stocks(frame: pl.DataFrame, name: str) -> pl.DataFrame:
        field = balance_field(frame.columns)
        if not field:
            raise ValueError("Missing treasury")
        return frame.select("id", pl.col(field).cast(pl.Float64).alias(name))

    frame = stocks(before, "opening").join(
        stocks(after, "closing"), on="id", how="full", coalesce=True, validate="1:1"
    )
    if frame["id"].null_count() or not all(
        frame[k].is_finite().fill_null(False).all() for k in ("opening", "closing")
    ):
        raise ValueError("Unmatched or invalid treasury")
    return (
        frame.filter(pl.col("opening") != pl.col("closing"))
        .with_columns(
            pl.lit(day).alias("day"),
            pl.lit(category).alias("category"),
            pl.lit(event).alias("event"),
            (pl.col("closing") - pl.col("opening")).alias("delta"),
        )
        .with_columns(
            pl.col("delta").abs().alias("amount"),
            pl.when(pl.col("delta") < 0).then(pl.col("id")).alias("source"),
            pl.when(pl.col("delta") > 0).then(pl.col("id")).alias("recipient"),
        )
        .sort("id")
    )


@contextmanager
def trace_event(
    state: GameState, *, category: str, event: str
) -> Iterator[list[pl.DataFrame]]:
    """Scope a diagnostic to one command or event. Keep it outside persisted state."""
    opening = state.tables["sp2_countries"]
    postings = []
    try:
        yield postings
    finally:
        closing = state.tables["sp2_countries"]
        entries = balance_changes(
            opening,
            closing,
            day=state.time.total_minutes / 1440,
            category=category,
            event=event,
        )
        # A balanced, two-party movement has an unambiguous counterparty.
        if entries.height == 2 and abs(entries["delta"].sum()) < 1e-8:
            entries = entries.with_columns(
                pl.col("source").max().alias("source"),
                pl.col("recipient").max().alias("recipient"),
            )
        postings.append(entries)
