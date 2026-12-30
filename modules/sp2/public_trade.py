"""Public commodity orders at the opening of a managed Free Play market."""

import polars as pl
from sp2.authority import foreign_principal
from sp2.funding import (
    EXPENSE_COLUMNS,
    RATIO_EXPENSE_COLUMNS,
    REVENUE_COLUMNS,
    annual_programs,
    annual_receipts,
)
from sp2.treasury import annual_interest, balance_field
from src.shared.state import GameState

_INCOME = [key for key in REVENUE_COLUMNS if key != "budget_revenue_exports"]
_EXPENSES = [key for key in EXPENSE_COLUMNS if key != "budget_expense_imports"]
_BASIS = [*_INCOME, *_EXPENSES, *RATIO_EXPENSE_COLUMNS, "resource_demand_total"]
_FIELDS = (
    "_gvt_ctrl", "_meet_consumption", "_export_desired", "_import_desired",
    "_export_order", "_import_order",
)


def _budgets(
    state: GameState, resources: pl.DataFrame, prefixes: tuple[str, ...]
) -> pl.DataFrame | None:
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "activated", *_BASIS} <= set(countries.columns):
        return None
    field = balance_field(countries.columns)
    if field is None or not all(p + suffix in resources for p in prefixes for suffix in _FIELDS):
        return None
    public = pl.any_horizontal([pl.col(p + "_gvt_ctrl") for p in prefixes])
    candidates = resources.select(pl.col("id").filter(public & pl.col("id").is_unique()))["id"]
    actors = [cid for cid in candidates if foreign_principal(state, cid) is not None]
    if not actors:
        return None

    # SDK InitExportsImports clears both trade lines before planning.
    # Previous exports only contribute to the separate private import pool.
    expenses = pl.sum_horizontal(_EXPENSES) + annual_programs(countries.columns)
    budgets = countries.filter(pl.col("id").is_in(actors)).select(
        "id",
        annual_receipts(_INCOME).alias("income"),
        (expenses + annual_interest(field)).alias("expenses"),
        pl.all_horizontal(pl.col([*_BASIS, field]).is_finite()).alias("valid"),
    )
    if not budgets["valid"].fill_null(False).all():
        raise ValueError("Invalid public trade budget")
    return resources.select("id").join(budgets, on="id", how="left", maintain_order="left")


def public_orders(
    state: GameState, resources: pl.DataFrame, prefixes: tuple[str, ...]
) -> pl.DataFrame:
    """Reserve income in SDK resource order before any buyer enters a treaty pool."""
    if state.globals.get("sp2_foreign_management") is not True:
        return resources
    player = state.globals.get("sp2_player_country_id")
    if type(player) is not int or player <= 0:
        return resources
    budgets = _budgets(state, resources, prefixes)
    if budgets is None:
        return resources
    managed = budgets["valid"].fill_null(False)
    income = budgets["income"]
    expenses = budgets["expenses"]
    zero = pl.repeat(0.0, resources.height, dtype=pl.Float64, eager=True)
    balances: list[tuple[str, pl.Series, pl.Series]] = []
    # SDK sp2_data_control_layer.cpp:7635–7709 prices the whole offered
    # surplus first. The public settlement multiplier applies only to fills.
    for prefix in prefixes:
        owner = managed & resources[prefix + "_gvt_ctrl"].fill_null(False)
        if not owner.any():
            continue
        balance = resources[prefix + "_export_desired"] - resources[prefix + "_import_desired"]
        if not balance.filter(owner).is_finite().fill_null(False).all():
            raise ValueError("Invalid public resource balance")
        income = income + balance.clip(lower_bound=0.0).zip_with(owner, zero)
        balances.append((prefix, owner, balance))

    changes = []
    for prefix, owner, balance in balances:
        purchasing = owner & (balance < 0)
        room = (income - expenses).clip(lower_bound=0.0)
        imports = (-balance).zip_with(-balance < room, room)
        imports = imports.zip_with(purchasing, zero)
        expenses = expenses + imports
        for suffix, value in (
            ("_export_order", balance.clip(lower_bound=0.0)),
            ("_import_order", imports),
            ("_meet_consumption", ~owner),
        ):
            key = prefix + suffix
            changes.append(value.zip_with(owner, resources[key]).alias(key))
    return resources.with_columns(changes)
