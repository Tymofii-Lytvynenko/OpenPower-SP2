"""IMF contributions and grants between market clearing and treasury settlement.

SDK 1.5.7 sp2_world_behavior.cpp:3287–3362 splits annual funds equally
between service shortfalls and diplomatic standing. Total grants cannot
exceed the recipient's shortfall.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import polars as pl
from sp2.funding import annual_cost, annual_receipts, average_program_cost
from sp2.treaty_finance import annual_transfers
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


def _needs(columns: list[str]) -> pl.Expr:
    if "resource_demand_total" in columns:
        # The previous IMF receipt is still part of revenues when the SDK
        # assesses need. Only then does it replace the current allocation.
        shortfall = average_program_cost(columns) - annual_receipts(columns)
    elif "budget_expenses" in columns:
        # Sparse scenarios without demand explicitly supply budget totals.
        revenues = (
            pl.col("budget_revenues")
            if "budget_revenues" in columns
            else annual_receipts(columns)
        )
        shortfall = pl.col("budget_expenses") - revenues
    else:
        return pl.lit(0.0)
    return (
        pl.when(shortfall.is_finite())
        .then(shortfall.clip(lower_bound=0.0))
        .otherwise(0.0)
    )


def allocate_imf(countries: pl.DataFrame) -> tuple[float, list[float]]:
    """Return the annual pool and grants in input order, without booking aid."""
    if countries.is_empty():
        return 0.0, []
    columns = countries.columns
    active = pl.lit(True)
    if "activated" in columns:
        # The installation-only import uses Firebird CHAR flags, like the rankings system.
        flag = pl.col("activated")
        active = (
            (flag != "")
            if countries.schema["activated"] == pl.String
            else flag.cast(pl.Boolean)
        )
        active = active.fill_null(False)
    score = (
        (pl.col("overall_diplomatic_relations").fill_null(0.0) + 100.0).clip(
            lower_bound=0.0
        )
        if "overall_diplomatic_relations" in columns
        else pl.lit(100.0)
    )
    # Stable contribution and need reductions keep equivalent saves independent
    # of table order and Polars chunking. Preserve source order for settlement.
    rows = (
        countries.with_row_index("_row")
        .select(
            "_row",
            pl.col("id").alias("cid")
            if "id" in columns
            else pl.col("_row").alias("cid"),
            pl.when(active)
            .then(annual_cost("budget_expense_ratio_imf", columns))
            .otherwise(0.0)
            .alias("payment"),
            pl.when(active).then(_needs(columns)).otherwise(0.0).alias("need"),
            score.cast(pl.Float64).alias("score"),
        )
        .sort("cid")
    )
    pool = float(rows["payment"].cum_sum()[-1])
    total_need = float(rows["need"].cum_sum()[-1])
    if pool <= 0.0 or total_need <= 0.0:
        return pool, [0.0] * countries.height

    scores = pl.when(pl.col("need") > 0).then(pl.col("score")).otherwise(0.0)
    total_score = rows.select(scores.cum_sum().last()).item()
    half = pool * 0.5
    by_need = pl.col("need") / total_need * half
    by_relations = scores / total_score * half if total_score > 0.0 else pl.lit(0.0)
    grants = rows.select(
        "_row", pl.min_horizontal("need", by_need + by_relations).alias("grant")
    )
    return pool, grants.sort("_row")["grant"].to_list()


class SP2IMFSystem(ISystem, ICheckpointedSystem):
    """Collects IMF contributions and distributes aid to deficit countries."""

    access = SystemAccess(
        reads=frozenset({"sp2_countries", "sp2_treaties"}),
        writes=frozenset({"sp2_countries"}),
        handles=frozenset(),
        phase=SystemPhase.ECONOMY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "imf_funds": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.imf_funds: float = 0.0

    @property
    def id(self) -> str:
        return "sp2.imf"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock", "sp2.scheduler", "sp2.market"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.imf_funds = float(data.get("imf_funds", 0.0) or 0.0)

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        global_cycles = state.globals.get("sp2_global_cycles_elapsed_days", ())
        if not global_cycles:
            return

        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty():
            return
        if (
            "budget_expense_ratio_imf" not in countries.columns
            or "budget_revenue_tax" not in countries.columns
        ):
            return

        self.imf_funds, imf_alloc = allocate_imf(countries)
        state.update_table(
            "sp2_countries",
            annual_transfers(countries, state.tables.get("sp2_treaties"), imf_alloc),
        )
