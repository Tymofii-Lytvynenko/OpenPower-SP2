"""Prospective returns on paid expansion for a managed country."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cached_property
from math import fsum, isfinite
from typing import cast

import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.treaty_access import (
    TREATY_ECONOMIC_EMBARGO,
    active_embargoes,
    active_war_pairs,
)
from src.shared.resource_production_policy import estimate_production_increase_cost
from src.shared.state import GameState

Row = Mapping[str, object]
TIERS = (25, 10, 5, 2)


def number(row: Row, key: str) -> float | None:
    value = row.get(key)
    if type(value) not in (int, float):
        return None
    result = float(cast(int | float, value))
    return result if isfinite(result) else None


@dataclass(frozen=True, slots=True)
class Expansion:
    resource: str
    output: float
    percent: int
    cost: float
    annual_gain: float

    @property
    def payback(self) -> float:
        return self.cost / self.annual_gain

    @property
    def score(self) -> float:
        # Weigh recurring cash by capital efficiency. A tiny high-yield project
        # should not always displace a larger project with a similar return.
        return self.annual_gain / self.payback


def _buyer_capacity(
    resources: pl.DataFrame, countries: pl.DataFrame
) -> dict[int, float]:
    """Estimate remaining purchasing power after observed private gross fills."""
    if not {"id", "gdp_value_base", "resource_export_total"} <= set(countries.columns):
        return {}
    spending = []
    fields = set(resources.columns)
    for key in SP2_RESOURCE_PREFIXES:
        gross, public, legal = (
            key + s for s in ("_import_gross", "_gvt_ctrl", "_legal")
        )
        if not {gross, public, legal} <= fields:
            return {}
        spent = (
            pl.when(pl.col(legal) & ~pl.col(public)).then(pl.col(gross)).otherwise(0.0)
        )
        spending.append(spent)
    balances = resources.select(
        "id", pl.sum_horizontal(spending, ignore_nulls=False).alias("spent")
    ).join(countries.select("id", "gdp_value_base", "resource_export_total"), on="id")
    result = {}
    rows = cast(
        Iterator[tuple[int, float | None, float | None, float | None]],
        balances.iter_rows(),
    )
    for cid, spent, base, exports in rows:
        if spent is None or base is None or exports is None:
            continue
        if all(isfinite(v) and v >= 0 for v in (spent, base, exports)):
            result[cid] = max(0.0, 0.5 * base + exports - spent)
    return result


@dataclass
class InvestmentMarket:
    """One decision's read-only view. Discard it before the market can change."""

    state: GameState
    actor: int
    country: Row

    @cached_property
    def blocked(self) -> set[int]:
        pairs = active_embargoes(
            self.state.tables.get("sp2_treaties"), TREATY_ECONOMIC_EMBARGO
        )
        pairs.update(active_war_pairs(self.state.tables.get("sp2_wars")))
        return {self.actor} | {buyer for seller, buyer in pairs if seller == self.actor}

    @cached_property
    def capacity(self) -> dict[int, float]:
        return _buyer_capacity(
            self.state.tables["sp2_country_resources"],
            self.state.tables["sp2_countries"],
        )

    @cached_property
    def active(self) -> pl.DataFrame:
        countries = self.state.tables["sp2_countries"]
        ledger = self.state.tables["sp2_country_resources"]
        ids = countries.filter(pl.col("activated"))["id"]
        return ledger.filter(pl.col("id").is_in(ids.implode())).sort("id")

    def export_room(self, key: str) -> float:
        """Bound sales by open, accessible purchases and the global shortage."""
        columns = [
            key + suffix
            for suffix in (
                "_export_desired",
                "_import_desired",
                "_import_order",
                "_import_gross",
                "_legal",
                "_gvt_ctrl",
            )
        ]
        if not set(columns).issubset(self.active.columns):
            return 0.0
        demand = []
        gaps = []
        rows = cast(
            Iterator[
                tuple[
                    int,
                    float | None,
                    float | None,
                    float | None,
                    float | None,
                    bool | None,
                    bool | None,
                ]
            ],
            self.active.select("id", *columns).iter_rows(),
        )
        for cid, output, need, order, gross, legal, public in rows:
            if (
                output is None
                or need is None
                or not all(isfinite(v) and v >= 0 for v in (output, need))
            ):
                return 0.0
            gaps.append(need - output)
            if not legal or cid in self.blocked or public is None:
                continue
            if (
                order is None
                or gross is None
                or not all(isfinite(v) and v >= 0 for v in (order, gross))
            ):
                continue
            # Prior gross deliveries are a conservative proxy for filled orders.
            # Tax-adjusted credits and partner priority may change at clearing.
            request = max(0.0, min(order, need - output) - gross)
            if request > 0 and self.capacity.get(cid, 0.0) > 0:
                demand.append(request if public else min(request, self.capacity[cid]))
        return max(0.0, min(fsum(gaps), fsum(demand)))

    def _return_rate(self, row: Row, key: str, replace: bool) -> float | None:
        personal = number(self.country, "personal_income_tax")
        hdi = number(self.country, "human_development")
        corruption = number(self.country, "corruption_level")
        if personal is None or hdi is None or corruption is None:
            return None
        if not all(0 <= v <= 1 for v in (personal, hdi, corruption)):
            return None
        income = personal * hdi / 4
        kept = 1 - 0.1 * corruption
        public = row.get(key + "_gvt_ctrl")
        if public is True:
            # Avoided public import expenses are not receipts subject to corruption.
            return income * kept + 0.25 * (1.0 if replace else kept)
        sector = number(row, key + "_taxes")
        modifier = number(self.country, "global_tax_mod")
        if public is not False or sector is None or modifier is None:
            return None
        tax = sector + modifier
        if not (0 <= sector <= 1 and 0 <= tax <= 1):
            return None
        # Private trade also enters GDP at half its net value. Replacing a
        # gross import forfeits import tax, even when national output rises.
        activity = 1.0 if replace else 1.0 - tax
        return (income * (1.0 + 0.5 * activity) + (-tax if replace else tax)) * kept

    def _opportunity(self, row: Row, key: str, cap: float) -> Expansion | None:
        if row.get(key + "_legal") is not True:
            return None
        output = number(row, key + "_export_desired")
        demand = number(row, key + "_import_desired")
        if (
            output is None
            or output < 1
            or demand is None
            or demand < 0
            or output == demand
        ):
            return None
        minimum = estimate_production_increase_cost(output, TIERS[-1])
        if minimum is None or minimum > cap:
            return None
        replace = demand > output
        rate = self._return_rate(row, key, replace)
        filled = number(row, key + ("_import_gross" if replace else "_export"))
        if rate is None or rate <= 0 or filled is None or filled <= 0:
            return None
        if replace:
            order = number(row, key + "_import_order")
            room = min(filled, demand - output, order or 0.0)
        else:
            unsold = max(0.0, output - demand - filled)
            room = min(filled, self.export_room(key) - unsold)
        # All tiers for this resource have the same marginal rate. Take the
        # largest fully supported step, and never book a forecast as cash.
        for pct in TIERS:
            added = output * pct / 100
            cost = estimate_production_increase_cost(output, pct)
            if cost is not None and cost <= cap and added <= room:
                return Expansion(key, output, pct, cost, added * rate)
        return None

    def choose(self, row: Row, cap: float, order: tuple[str, ...]) -> Expansion | None:
        candidates = (self._opportunity(row, key, cap) for key in order)
        return max(
            (p for p in candidates if p is not None),
            key=lambda p: p.score,
            default=None,
        )
