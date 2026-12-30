"""Local-only fiscal diagnostics, expressed in annual currency units except stocks."""

from pathlib import Path

import polars as pl
from sp2.funding import WEIGHTS, program_cost
from sp2.pilot import ledger
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS


def report(countries: pl.DataFrame, path: Path) -> None:
    rows = []
    for row in countries.sort("id").iter_rows(named=True):
        parts = ledger(row)
        charges = parts["fixed"] + parts["allocations"] + parts["interest"]
        rows.append(
            {
                "id": row["id"],
                "cash": row["available_money"],
                **{key: row[key] for key in (*REVENUE_COLUMNS, *EXPENSE_COLUMNS)},
                **{
                    key.replace("_ratio", ""): program_cost(row, key) for key in WEIGHTS
                },
                **parts,
                "expense_model": charges,
                "expense_snapshot": row["budget_expenses"],
                "expense_residual": charges - row["budget_expenses"],
                "income_tax_model": row["gdp_value"]
                * row["human_development"]
                * row["personal_income_tax"]
                / 4,
            }
        )
    frame = pl.DataFrame(rows)
    total = frame.sum().with_columns(pl.lit(0, dtype=pl.Int64).alias("id"))
    pl.concat([frame, total]).write_csv(path)
    print(
        "Annual fiscal report",
        path,
        total.select(
            "cash", "revenues", "expense_model", "expense_snapshot", "balance"
        ).row(0),
    )


def category_report(countries: pl.DataFrame, path: Path) -> None:
    """Measure the basis correction and bound each single-category explanation."""
    rows = []
    for country in countries.sort("id").iter_rows(named=True):
        book = ledger(country)
        gap = country["budget_expenses"] - (
            book["fixed"] + book["allocations"] + book["interest"]
        )
        for field in WEIGHTS:
            limit = program_cost(country, field, 1.0)
            amount = program_cost(country, field)
            factor = country["demand_factor"]
            # The reference exposes only a combined expense. Test how much
            # remains even at full funding, without assigning it to this line.
            rows.append(
                {
                    "id": country["id"],
                    "category": field.removeprefix("budget_expense_ratio_"),
                    "annual_model": amount,
                    "annual_basis_change": amount - amount / factor if factor else None,
                    "annual_headroom": limit - amount,
                    "unexplained_shortfall_at_full_funding": max(
                        0.0, gap - (limit - amount)
                    ),
                }
            )
    frame = pl.DataFrame(rows)
    totals = (
        frame.group_by("category")
        .agg(pl.exclude("id", "category").sum())
        .with_columns(pl.lit(0, dtype=pl.Int64).alias("id"))
        .select(frame.columns)
        .sort("category")
    )
    pl.concat([frame, totals]).write_csv(path)
