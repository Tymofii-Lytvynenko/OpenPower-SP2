"""Authentic SuperPower 2 global migration system (Stage 4 of global economic cycle).

Verified against SDK 1.5.7 Server/Source/sp2_world_behavior.cpp (IterateEmigrationImmigration L2044-2102):
- Runs ONLY on global cycle wrap (sp2_global_cycles_elapsed_days non-empty).
- Orders source countries by worst PoliticRank first and open-immigration hosts by best PoliticRank first.
- Computes total emigrants capped by total host capacity (MaxImmigrationLevel = 0.01 * host_pop).
- Greedily allocates emigrants to best-ranked open hosts and writes `immigration_level = allocated / pop`
  (without directly mutating `population` during the global pass; population changes apply in CountryIterate).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import polars as pl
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

MAX_IMMIGRATION_LEVEL = 0.01


class SP2MigrationSystem(ISystem, ICheckpointedSystem):
    """Computes PoliticRank-ordered immigration_level for open hosts from world emigration pool."""

    access = SystemAccess(
        reads=frozenset({"sp2_countries"}),
        writes=frozenset({"sp2_countries"}),
        handles=frozenset(),
        phase=SystemPhase.ECONOMY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_cycle_migrants": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.last_cycle_migrants: int = 0

    @property
    def id(self) -> str:
        return "sp2.migration"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock", "sp2.scheduler", "sp2.market", "sp2.imf", "sp2.budget"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_cycle_migrants = int(data.get("last_cycle_migrants", 0) or 0)

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        global_cycles = state.globals.get("sp2_global_cycles_elapsed_days", ())
        if not global_cycles:
            return

        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty():
            return
        if "population" not in countries.columns or "emigration_level" not in countries.columns:
            self.last_cycle_migrants = 0
            return

        n = countries.height
        activated = (
            [bool(v) for v in countries["activated"].to_list()]
            if "activated" in countries.columns
            else [True] * n
        )
        pops = [
            max(0, int(v or 0))
            for v in countries["population"].cast(pl.Int64).fill_null(0).to_list()
        ]
        emig_rates = [
            max(0.0, float(v or 0.0))
            for v in countries["emigration_level"].cast(pl.Float64).fill_null(0.0).to_list()
        ]
        politic_ranks = (
            [
                int(v or n)
                for v in countries["politic_rank"].cast(pl.Int64).fill_null(n).to_list()
            ]
            if "politic_rank" in countries.columns
            else list(range(1, n + 1))
        )
        immig_closed = (
            [bool(v) for v in countries["immigration_closed"].to_list()]
            if "immigration_closed" in countries.columns
            else [False] * n
        )

        # Open hosts sorted by best PoliticRank ascending; emigrant sources by worst PoliticRank descending.
        open_hosts = sorted(
            [i for i in range(n) if activated[i] and not immig_closed[i]],
            key=lambda i: (politic_ranks[i], i),
        )
        total_capacity = sum(int(pops[i] * MAX_IMMIGRATION_LEVEL) for i in open_hosts)

        emig_sources = sorted(
            [i for i in range(n) if activated[i]],
            key=lambda i: (-politic_ranks[i], i),
        )
        total_emigrants = 0
        for i in emig_sources:
            if total_emigrants >= total_capacity:
                break
            wanted = int(pops[i] * emig_rates[i])
            total_emigrants += min(total_capacity - total_emigrants, wanted)

        self.last_cycle_migrants = total_emigrants
        immig_levels = [0.0] * n
        remaining = total_emigrants
        for i in open_hosts:
            if remaining <= 0 or pops[i] <= 0:
                immig_levels[i] = 0.0
                continue
            cap = int(pops[i] * MAX_IMMIGRATION_LEVEL)
            allocated = min(cap, remaining)
            immig_levels[i] = allocated / float(pops[i])
            remaining -= allocated

        state.update_table(
            "sp2_countries",
            countries.with_columns(pl.Series("immigration_level", immig_levels, dtype=pl.Float64)),
        )
