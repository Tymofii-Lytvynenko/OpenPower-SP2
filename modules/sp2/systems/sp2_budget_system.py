"""Vectorized Polars country budget system for OpenPower-SP2.

Reference: SDK 1.5.7 Server/Include/sp2_world_behavior.h (IterateBudget).
Integrates annual revenue and expense streams into COUNTRY.available_money
using exact elapsed simulation years.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import polars as pl
from sp2.funding import (
    EXPENSE_COLUMNS,
    REVENUE_COLUMNS,
    annual_programs,
    annual_receipts,
    with_current_corruption,
)
from sp2.treasury import annual_interest, balance_field
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)

__all__ = ["EXPENSE_COLUMNS", "MINUTES_PER_DAY", "MINUTES_PER_YEAR", "REVENUE_COLUMNS", "SP2BudgetSystem"]

MINUTES_PER_DAY = 1440
# Verified against SDK 1.5.7 sp2_world_behavior.cpp L3366: SP2 uses 365.0 days/year.
MINUTES_PER_YEAR = 365.0 * MINUTES_PER_DAY


class SP2BudgetSystem(ISystem, ICheckpointedSystem):
    """Integrates SP2 annual country budget revenues and expenses into available_money."""

    access = SystemAccess(
        reads=frozenset({"sp2_countries", "sp2_fiscal_history"}),
        writes=frozenset({"sp2_countries", "sp2_fiscal_history"}),
        handles=frozenset(),
        phase=SystemPhase.ECONOMY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_budget_minutes": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.last_budget_minutes: int = 0

    @property
    def id(self) -> str:
        return "sp2.budget"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock", "sp2.scheduler", "sp2.market", "sp2.imf"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_budget_minutes = int(data.get("last_budget_minutes", 0) or 0)

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        # Verified against SDK 1.5.7 sp2_world_behavior.cpp L1941-1994 & L3366:
        # IterateBudget runs only on global cycle wrap (internal_counter == 1)
        # using (in_fGameTime - m_fLastBudgetIteration) / 365.0.
        global_cycles: list[float] = list(
            state.globals.get("sp2_global_cycles_elapsed_days", ())
        )
        total_elapsed_days = sum(float(d) for d in global_cycles if float(d) > 0.0)
        if total_elapsed_days <= 0.0:
            return

        countries = state.tables.get("sp2_countries")
        field = balance_field(countries.columns) if countries is not None else None
        if countries is None or countries.is_empty() or field is None:
            self.last_budget_minutes = state.time.total_minutes
            return

        countries = with_current_corruption(countries)
        exp_cols = [c for c in EXPENSE_COLUMNS if c in countries.columns]

        rev_expr = annual_receipts(countries.columns)
        active = (
            pl.col("activated").cast(pl.Boolean)
            if "activated" in countries.columns
            else pl.lit(True)
        )
        fixed_exp_expr = (
            pl.sum_horizontal(
                [pl.col(c).cast(pl.Float64).fill_null(0.0) for c in exp_cols]
            )
            if exp_cols
            else pl.lit(0.0)
        )
        ratio_exp_expr = annual_programs(countries.columns)

        debt_interest_expr = annual_interest(field)

        # Debt changes at each settlement. Summing intervals undercharges interest
        # on catch-up ticks and charges it past a transition to positive reserves.
        balance = pl.col(field).cast(pl.Float64).fill_null(0.0)
        net = rev_expr - fixed_exp_expr - ratio_exp_expr
        updated = countries
        history = state.tables.get("sp2_fiscal_history")
        for days in global_cycles:
            if days > 0:
                before = updated
                updated = updated.with_columns(
                    pl.when(active)
                    .then(balance + (net - debt_interest_expr) * (days / 365.0))
                    .otherwise(balance)
                    .alias(field)
                )
                if "id" in before.columns:
                    records = before.select(
                        pl.col("id").cast(pl.Int64).alias("country_id"),
                        pl.col(field).cast(pl.Float64).alias("before"),
                        active.alias("active"),
                    ).with_columns(updated[field].cast(pl.Float64).alias("after"))
                    records = (
                        records.filter(
                            pl.col("active")
                            & pl.col("before").is_not_null()
                            & pl.col("before").is_finite()
                            & pl.col("after").is_finite()
                        )
                        .drop("active")
                        .with_columns(
                            pl.lit(float(days)).alias("elapsed_days"),
                            pl.lit(state.time.total_minutes, dtype=pl.Int64).alias("commit_minute"),
                        )
                    )
                    history = (
                        records if history is None else pl.concat([history, records], how="diagonal")
                    )
                    history = history.group_by("country_id", maintain_order=True).tail(
                        8
                    )
        if history is not None:
            state.update_table("sp2_fiscal_history", history)
        state.update_table("sp2_countries", updated)
        self.last_budget_minutes = state.time.total_minutes
