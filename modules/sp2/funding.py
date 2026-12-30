"""Annual funding bases shared by settlement, IMF and policy projections."""

from collections.abc import Mapping
from math import sqrt

import polars as pl

EXPENSE_COLUMNS: tuple[str, ...] = (
    "budget_expense_unit_upkeep",
    "budget_expense_security",
    "budget_expense_diplomacy",
    "budget_expense_imports",
    "budget_expense_corruption",
)

RATIO_EXPENSE_COLUMNS: tuple[str, ...] = (
    "budget_expense_ratio_research",
    "budget_expense_ratio_infra",
    "budget_expense_ratio_environ",
    "budget_expense_ratio_healthcare",
    "budget_expense_ratio_education",
    "budget_expense_ratio_government",
    "budget_expense_ratio_imf",
    "budget_expense_ratio_telecom",
    "budget_expense_ratio_tourism",
    "budget_expense_ratio_propaganda",
)

REVENUE_COLUMNS = (
    "budget_revenue_tax",
    "budget_revenue_exports",
    "budget_revenue_imf",
    "budget_revenue_tourism",
)
_PROGRAM_SHARE = 0.15
# Research and aggregate v7 observations motivate this curve. The SDK
# omits the per-program settlement getters. See docs/economic_recovery.md.
# - Above 2% ideal inflation, program expenses scale by (1 + inflation_level).
# - Above 50% funding ratio, program expenses incur a quadratic surcharge
#   ratio * (1 + max(0, ratio - 0.5)), while BudgetExpense*OnAverage evaluates at 0.5.
INFLATION_COST_THRESHOLD = 0.02
HIGH_FUNDING_THRESHOLD = 0.5

# SDK common constants (sp2_constants.h L838-848).
WEIGHTS = {
    "budget_expense_ratio_" + name: weight
    for name, weight in {
        "telecom": 0.04,
        "research": 0.09,
        "propaganda": 0.03,
        "infra": 0.07,
        "imf": 0.04,
        "healthcare": 0.25,
        "government": 0.14,
        "environ": 0.10,
        "education": 0.23,
        "tourism": 0.01,
    }.items()
}


def inflation_multiplier(row: Mapping[str, float]) -> float:
    """Return SP2 program cost inflation factor: 1 + inflation when > 2%, else 1."""
    inflation = float(row.get("inflation_level", 0.0) or 0.0)
    return (1.0 + inflation) if inflation > INFLATION_COST_THRESHOLD else 1.0


def funding_multiplier(ratio: float) -> float:
    """Return SP2 non-linear ratio curve: r * (1 + max(0, r - 0.5))."""
    clamped = min(1.0, max(0.0, float(ratio)))
    return clamped * (1.0 + max(0.0, clamped - HIGH_FUNDING_THRESHOLD))


def _inflation_multiplier_expr(columns: list[str]) -> pl.Expr:
    if "inflation_level" not in columns:
        return pl.lit(1.0)
    inf = pl.col("inflation_level").cast(pl.Float64).fill_null(0.0)
    return pl.when(inf > INFLATION_COST_THRESHOLD).then(1.0 + inf).otherwise(1.0)


def capacity(row: Mapping[str, float], field: str) -> float:
    """Annual linear base cost for a program (scaled by inflation when demand is present)."""
    if "resource_demand_total" in row:
        return (
            row["resource_demand_total"]
            * _PROGRAM_SHARE
            * WEIGHTS[field]
            * inflation_multiplier(row)
        )
    # Sparse scenarios predate decoded demand and use the tax-funded contract.
    return max(0.0, row.get("budget_revenue_tax", 0.0))


def program_cost(
    row: Mapping[str, float], field: str, ratio: float | None = None
) -> float:
    """Return exact annual spending for one program at `ratio` (or row[field])."""
    raw = row.get(field, 0.0) if ratio is None else ratio
    clamped = min(1.0, max(0.0, float(raw or 0.0)))
    base = capacity(row, field)
    if "resource_demand_total" in row:
        return base * funding_multiplier(clamped)
    return base * clamped


def ratio_for_spending(
    row: Mapping[str, float], field: str, target_spending: float
) -> float:
    """Invert program_cost(row, field, r) == target_spending on [0, 1]."""
    base = capacity(row, field)
    if base <= 0.0 or target_spending <= 0.0:
        return 0.0
    normalized = target_spending / base
    if "resource_demand_total" not in row or normalized <= HIGH_FUNDING_THRESHOLD:
        return min(1.0, normalized)
    # Solve r * (1 + r - 0.5) = r^2 + 0.5*r = normalized for r in (0.5, 1.0].
    return min(1.0, (-HIGH_FUNDING_THRESHOLD + sqrt(0.25 + 4.0 * normalized)) * 0.5)


def annual_cost(field: str, columns: list[str]) -> pl.Expr:
    ratio = pl.col(field).cast(pl.Float64).fill_null(0.0).clip(0.0, 1.0)
    if "resource_demand_total" in columns:
        base = (
            pl.col("resource_demand_total").cast(pl.Float64).fill_null(0.0)
            * _PROGRAM_SHARE
            * WEIGHTS[field]
            * _inflation_multiplier_expr(columns)
        )
        curve = ratio * (1.0 + (ratio - HIGH_FUNDING_THRESHOLD).clip(lower_bound=0.0))
        return base * curve
    return (
        pl.col("budget_revenue_tax")
        .cast(pl.Float64)
        .fill_null(0.0)
        .clip(lower_bound=0.0)
        * ratio
    )


def annual_programs(columns: list[str]) -> pl.Expr:
    if not {"resource_demand_total", "budget_revenue_tax"}.intersection(columns):
        return pl.lit(0.0)
    return sum(
        (annual_cost(key, columns) for key in RATIO_EXPENSE_COLUMNS if key in columns),
        pl.lit(0.0),
    )


def average_program_cost(columns: list[str] | None = None) -> pl.Expr:
    """Estimate the ten average program costs at ratio=0.5 (BudgetExpense*OnAverage)."""
    # At ratio=0.5 the high-funding surcharge is 0, while inflation > 2% still applies
    # (empirically verified against live SP2 IMF recipient shortfalls).
    base = (
        pl.col("resource_demand_total").cast(pl.Float64)
        * _PROGRAM_SHARE
        * (0.5 * sum(WEIGHTS.values()))
    )
    if columns is not None:
        base = base * _inflation_multiplier_expr(columns)
    return base


def annual_receipts(columns: list[str]) -> pl.Expr:
    components = [
        pl.col(k).cast(pl.Float64).fill_null(0.0)
        for k in REVENUE_COLUMNS
        if k in columns
    ]
    return pl.sum_horizontal(components) if components else pl.lit(0.0)


def current_corruption_charge(columns: list[str]) -> pl.Expr | None:
    """Build the live levy expression for eager settlement or lazy projections."""
    if "corruption_level" not in columns or not set(REVENUE_COLUMNS).intersection(
        columns
    ):
        return None
    field = "budget_expense_corruption"
    charge = annual_receipts(columns) * pl.col("corruption_level") * 0.1
    if "activated" in columns:
        prior = pl.col(field) if field in columns else pl.lit(0.0)
        charge = (
            pl.when(pl.col("activated").cast(pl.Boolean).fill_null(True))
            .then(charge)
            .otherwise(prior)
        )
    return charge.alias(field)


def with_current_corruption(countries: pl.DataFrame) -> pl.DataFrame:
    """Price the levy on live receipts for both projections and settlement."""
    charge = current_corruption_charge(countries.columns)
    return countries if charge is None else countries.with_columns(charge)
