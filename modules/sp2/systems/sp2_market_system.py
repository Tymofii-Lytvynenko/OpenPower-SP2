"""Two-stage ranked resource market clearing at the global cycle boundary.

Reference: SDK 1.5.7 Server/Source/sp2_world_behavior.cpp (ExecuteMarket L3198-3285):
- Stage 1: Active common-market treaty pools.
- Stage 2: Global market clearing.
- Within each pool, importers and exporters are ordered by EconomicRank (best rank first)
  and matched greedily (real_import = min(needed_import, exporter_remaining_export)),
  conserving gross deliveries separately from the import credit at each fill.
- Respects legal / gvt_ctrl resource flags when computing government trade revenues & expenses.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import Any, ClassVar, cast

import polars as pl
from sp2.public_trade import public_orders
from sp2.resource_demand import automatic_orders, refresh_demand
from sp2.systems.treaty_access import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_EMBARGO,
    active_embargoes,
    active_war_pairs,
)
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

SP2_RESOURCE_PREFIXES: tuple[str, ...] = (
    "cereals",
    "veg_fruits",
    "meat",
    "dairy",
    "tobacco",
    "drugs",
    "electricity",
    "fossile_fuels",
    "wood_paper",
    "minerals",
    "iron_steel",
    "prec_stones",
    "fabrics",
    "plastics",
    "chemicals",
    "pharma",
    "hh_appl",
    "vehicules",
    "machinery",
    "hh_comm",
    "luxury_comm",
    "construction",
    "engineering",
    "health_care",
    "retail",
    "legal_serv",
    "market_ad",
)


def market_shares(ledger: pl.DataFrame, active: pl.Series) -> pl.DataFrame | None:
    # SDK refreshes every sector, including ones whose share predates the
    # latest scheduled production change. Use ascending IDs for stable sums.
    producers = pl.col("id").is_in(active.implode())
    market = ledger.filter(producers).sort("id")
    if (
        market.is_empty()
        or market.height != len(active)
        or market["id"].n_unique() != len(active)
    ):
        return None
    updates = []
    schema = ledger.schema
    for prefix in SP2_RESOURCE_PREFIXES:
        output, share = prefix + "_export_desired", prefix + "_market_share"
        if share not in schema:
            continue
        if (
            output not in schema
            or not schema[output].is_float()
            or not schema[share].is_float()
        ):
            return None
        volumes = market[output]
        if not (volumes.is_finite() & (volumes >= 0)).fill_null(False).all():
            return None
        total = volumes.cum_sum()[-1]
        if not isfinite(total):
            return None
        updates.append(
            pl.when(producers)
            .then(pl.col(output) / (total + 1.0))
            .otherwise(pl.col(share))
            .cast(schema[share])
            .alias(share)
        )
    return ledger.with_columns(updates)


def market_availability(ledger: pl.DataFrame, active: pl.Series) -> dict[str, float]:
    """World surplus held at load and market clearing, in ascending country order.

    SDK 1.5.7 sp2_data_control_layer.cpp:7611–7632 excludes imports and
    clips each producer's residual before summing across active countries.
    """
    market = ledger.filter(pl.col("id").is_in(active.implode())).sort("id")
    if (
        market.is_empty()
        or market.height != len(active)
        or market["id"].n_unique() != len(active)
    ):
        return {}
    fields = set(ledger.columns)
    totals = []
    for prefix in SP2_RESOURCE_PREFIXES:
        names = [
            prefix + suffix
            for suffix in ("_export_desired", "_import_desired", "_export")
        ]
        if not fields.issuperset(names):
            continue
        output, demand, sold = (pl.col(name) for name in names)
        valid = pl.all_horizontal(
            [pl.col(name).is_finite() & (pl.col(name) >= 0) for name in names]
        )
        surplus = (output - (demand + sold)).clip(lower_bound=0.0)
        totals.append(
            pl.when(valid.fill_null(False).all())
            .then(surplus.cum_sum().last())
            .alias(prefix)
        )
    if not totals:
        return {}
    values = cast(dict[str, float | None], market.select(totals).row(0, named=True))
    return {
        key: float(value)
        for key, value in values.items()
        if value is not None and isfinite(value)
    }


@dataclass(slots=True)
class _ResourceOrders:
    prefix: str
    supply: list[float]
    demand: list[float]
    owned: list[bool] | None
    legal: list[bool]
    rates: list[float]
    revaluation: list[float]
    exported: list[float]
    gross: list[float]
    credited: list[float]

    def settlement_columns(self) -> list[pl.Series]:
        return [
            pl.Series(self.prefix + "_export", self.exported, dtype=pl.Float64),
            pl.Series(self.prefix + "_import_gross", self.gross, dtype=pl.Float64),
            pl.Series(self.prefix + "_import", self.credited, dtype=pl.Float64),
        ]

    def clear(
        self, ranked: list[int], capacity: list[float], excluded: list[set[int]]
    ) -> None:
        sellers = [idx for idx in ranked if self.supply[idx] > self.exported[idx]]
        if not sellers:
            return
        for buyer in ranked:
            order = self.demand[buyer]
            if order <= 0.0 or capacity[buyer] <= 0.0:
                continue
            private = (
                self.owned is not None and not self.owned[buyer] and self.legal[buyer]
            )
            blocked = excluded[buyer]
            rate = self.rates[buyer]
            for seller in sellers:
                available = self.supply[seller] - self.exported[seller]
                if available <= 0.0 or seller in blocked:
                    continue
                # SDK ExecuteMarket:3220–3247 revalues the last credited amount
                # once per successful trade, including across treaty boundaries.
                prior = self.credited[buyer] * self.revaluation[buyer]
                # At a combined rate >= 100% the credit cannot retire the
                # request. Bound those orders by gross fills to avoid buying
                # the full amount again from every remaining seller.
                remaining = order - (prior if rate < 1.0 else self.gross[buyer])
                if private:
                    remaining = min(remaining, capacity[buyer])
                if remaining <= 0.0:
                    break
                traded = min(remaining, available)
                self.exported[seller] += traded
                self.gross[buyer] += traded
                self.credited[buyer] = (
                    prior + traded * (1.0 - rate) if rate < 1.0 else 0.0
                )
                if private:
                    capacity[buyer] -= traded


def _orders(
    resources: pl.DataFrame, countries: pl.DataFrame | None
) -> list[_ResourceOrders]:
    fields = set(resources.columns)
    n = resources.height
    books = []
    zero = pl.repeat(0.0, n, dtype=pl.Float32, eager=True)
    one = pl.repeat(1.0, n, dtype=pl.Float32, eager=True)
    modifier = zero
    if countries is not None and {"id", "global_tax_mod"} <= set(countries.columns):
        modifier = (
            resources.select("id")
            .join(
                countries.select("id", "global_tax_mod"),
                on="id",
                how="left",
                maintain_order="left",
                validate="m:1",
            )["global_tax_mod"]
            .cast(pl.Float32)
            .fill_null(0.0)
        )
    for prefix in SP2_RESOURCE_PREFIXES:
        selling, buying = f"{prefix}_export_desired", f"{prefix}_import_desired"
        if selling not in fields or buying not in fields:
            continue
        owned = (
            resources[f"{prefix}_gvt_ctrl"] if f"{prefix}_gvt_ctrl" in fields else None
        )
        if owned is not None and f"{prefix}_meet_consumption" in fields:
            supply = resources[prefix + "_export_order"]
            demand = resources[prefix + "_import_order"]
        else:
            supply = (
                resources[selling].cast(pl.Float64).fill_null(0.0).clip(lower_bound=0.0)
            )
            demand = (
                resources[buying].cast(pl.Float64).fill_null(0.0).clip(lower_bound=0.0)
            )
            if f"{prefix}_legal" in fields:
                surplus = supply - demand
                supply = surplus.clip(lower_bound=0.0)
                demand = (-surplus).clip(lower_bound=0.0)
        legal, taxes = f"{prefix}_legal", f"{prefix}_taxes"
        # These two expressions round differently in REAL32 before
        # multiplication by REAL64 volumes. Legacy cash orders have no tax.
        sector = (
            resources[taxes].cast(pl.Float32).fill_null(0.0)
            if taxes in fields
            else zero
        )
        rates = sector + modifier if owned is not None else zero
        revaluation = (one + sector) + modifier if owned is not None else one
        if not rates.is_finite().all():
            raise ValueError("Invalid trade tax")
        books.append(
            _ResourceOrders(
                prefix=prefix,
                supply=supply.to_list(),
                demand=demand.to_list(),
                owned=cast(list[bool], owned.to_list()) if owned is not None else None,
                legal=cast(list[bool], resources[legal].to_list())
                if legal in fields
                else [True] * n,
                rates=rates.to_list(),
                revaluation=revaluation.to_list(),
                exported=[0.0] * n,
                gross=[0.0] * n,
                credited=[0.0] * n,
            )
        )
    return books


def _rank_market_participants(
    countries: pl.DataFrame | None, country_ids: list[int]
) -> tuple[dict[int, int], dict[int, int], pl.Series | None, list[int]]:
    id_to_idx = {cid: idx for idx, cid in enumerate(country_ids)}
    rank_by_cid: dict[int, int] = {}
    if (
        countries is not None
        and not countries.is_empty()
        and {"id", "economic_rank"}.issubset(countries.columns)
    ):
        for cid, rank in zip(
            cast(list[int], countries["id"].cast(pl.Int64).to_list()),
            cast(
                list[int],
                countries["economic_rank"].cast(pl.Int64).fill_null(9999).to_list(),
            ),
            strict=False,
        ):
            rank_by_cid[int(cid)] = int(rank)
    producers = None
    if countries is not None and {"id", "activated"} <= set(countries.columns):
        producers = countries.filter(pl.col("activated"))["id"]
        active_ids = set(producers)
        id_to_idx = {cid: idx for cid, idx in id_to_idx.items() if cid in active_ids}
    ranked_all = sorted(
        id_to_idx.values(),
        key=lambda idx: (rank_by_cid.get(country_ids[idx], 9999), country_ids[idx]),
    )
    return id_to_idx, rank_by_cid, producers, ranked_all


def _build_exclusions_and_pools(
    state: GameState,
    country_ids: list[int],
    id_to_idx: dict[int, int],
    rank_by_cid: dict[int, int],
    ranked_all: list[int],
) -> tuple[list[set[int]], list[list[int]]]:
    n = len(country_ids)
    treaties = state.tables.get("sp2_treaties")
    members = state.tables.get("sp2_treaty_members")
    # SDK ExecuteMarket checks the exporter-to-importer direction for
    # embargoes, while a war closes both routes. Resolve IDs once per wrap.
    excluded = [{i} for i in range(n)]
    restricted = active_embargoes(treaties, TREATY_ECONOMIC_EMBARGO)
    restricted.update(active_war_pairs(state.tables.get("sp2_wars")))
    for seller, buyer in restricted:
        if buyer in id_to_idx and seller in id_to_idx:
            excluded[id_to_idx[buyer]].add(id_to_idx[seller])

    treaty_pools: list[list[int]] = []
    if treaties is not None and {
        "treaty_id",
        "treaty_type",
        "is_active",
        "side_a_active",
        "side_b_active",
    }.issubset(treaties.columns):
        active = treaties.filter(
            pl.col("is_active") & (pl.col("treaty_type") == TREATY_COMMON_MARKET)
        )
        for row in active.sort("treaty_id").iter_rows(named=True):
            participants = set(row["side_a_active"] or ())
            pool = [idx for idx in ranked_all if country_ids[idx] in participants]
            if len(pool) >= 2:
                treaty_pools.append(pool)
    elif (
        treaties is not None
        and not treaties.is_empty()
        and members is not None
        and not members.is_empty()
        and {"treaty_id", "type_treaty", "activated"}.issubset(treaties.columns)
        and {"treaty_id", "country_id"}.issubset(members.columns)
    ):
        active_cm = treaties.filter(
            (
                pl.col("activated")
                .cast(pl.Utf8)
                .str.to_uppercase()
                .is_in(["T", "1", "TRUE"])
            )
            & (pl.col("type_treaty").cast(pl.Utf8).is_in(["5", "common_market"]))
        )
        for tid in sorted(
            cast(
                list[int], active_cm["treaty_id"].cast(pl.Int64).drop_nulls().to_list()
            )
        ):
            m_cids = cast(
                list[int],
                members.filter(pl.col("treaty_id").cast(pl.Int64) == tid)["country_id"]
                .cast(pl.Int64)
                .drop_nulls()
                .to_list(),
            )
            pool = sorted(
                {id_to_idx[c] for c in m_cids if c in id_to_idx},
                key=lambda idx: (
                    rank_by_cid.get(country_ids[idx], 9999),
                    country_ids[idx],
                ),
            )
            if len(pool) >= 2:
                treaty_pools.append(pool)
    return excluded, treaty_pools


def _compute_purchasing_capacity(
    countries: pl.DataFrame | None,
    resources: pl.DataFrame,
    country_ids: list[int],
    fields: set[str],
) -> list[float]:
    n = len(country_ids)
    if countries is None or "gdp_value_base" not in countries:
        return [float("inf")] * n
    base = dict(countries.select("id", "gdp_value_base").iter_rows())
    prior = [f"{k}_export" for k in SP2_RESOURCE_PREFIXES if f"{k}_export" in fields]
    previous = [resources[key].to_list() for key in prior]
    return [
        0.5 * base.get(cid, 0.0) + sum(column[i] or 0.0 for column in previous)
        for i, cid in enumerate(country_ids)
    ]


def _accumulate_book_flows(
    books: list[_ResourceOrders], n: int
) -> tuple[
    list[pl.Series], list[float], list[float], list[float], list[float], list[float]
]:
    update_cols: list[pl.Series] = []
    total_exports_by_idx = [0.0] * n
    total_imports_by_idx = [0.0] * n
    economic_activity = [0.0] * n
    traded_exports = [0.0] * n
    traded_imports = [0.0] * n
    for book in books:
        actual_exp, actual_imp = book.exported, book.gross
        owned, legal, rates = book.owned, book.legal, book.rates
        update_cols.extend(book.settlement_columns())
        for idx in range(n):
            traded_exports[idx] += actual_exp[idx]
            traded_imports[idx] += book.credited[idx]
            if not legal[idx]:
                continue
            if owned is None:
                total_exports_by_idx[idx] += actual_exp[idx]
                total_imports_by_idx[idx] += actual_imp[idx]
            elif owned[idx]:
                total_exports_by_idx[idx] += 0.25 * actual_exp[idx]
                total_imports_by_idx[idx] += 0.25 * actual_imp[idx]
            else:
                tax = rates[idx]
                total_exports_by_idx[idx] += (actual_exp[idx] + actual_imp[idx]) * tax
                # SDK ExecuteMarket (sp2_world_behavior.cpp:3247–3274).
                # Only private legal trade contributes to the next GDP refresh.
                economic_activity[idx] += (
                    actual_exp[idx] * (1.0 - tax) - actual_imp[idx]
                )
    return (
        update_cols,
        total_exports_by_idx,
        total_imports_by_idx,
        economic_activity,
        traded_exports,
        traded_imports,
    )


def _publish_market_results(
    state: GameState,
    countries: pl.DataFrame | None,
    resources: pl.DataFrame,
    country_ids: list[int],
    producers: pl.Series | None,
    fields: set[str],
    update_cols: list[pl.Series],
    total_exports_by_idx: list[float],
    total_imports_by_idx: list[float],
    economic_activity: list[float],
    traded_exports: list[float],
    traded_imports: list[float],
) -> None:
    ledger = resources.with_columns(update_cols)
    if producers is not None:
        from sp2.systems.market_oversupply import apply_oversupply_loss_pass

        ledger = apply_oversupply_loss_pass(
            state,
            countries,
            ledger,
            [int(cid) for cid in cast(list[int], producers.to_list())],
        )
        if not producers.is_empty() and any(
            name.endswith("_market_share") for name in fields
        ):
            updated = market_shares(ledger, producers)
            if updated is None:
                raise ValueError("Incomplete market share inputs")
            ledger = updated
        state.globals["sp2_market_availability"] = market_availability(
            ledger, producers
        )
    state.update_table("sp2_country_resources", ledger)
    if countries is None or countries.is_empty() or "id" not in countries.columns:
        return
    flows = {
        name: values
        for name, values in (
            ("economic_activity", economic_activity),
            ("resource_export_total", traded_exports),
            ("resource_import_total", traded_imports),
        )
        if name in countries
    }
    trade_summary = pl.DataFrame(
        {
            "id": country_ids,
            "_sim_exports": total_exports_by_idx,
            "_sim_imports": total_imports_by_idx,
            **{"_sim_" + name: values for name, values in flows.items()},
        }
    )
    updated_countries = (
        countries.with_columns(pl.col("id").cast(pl.Int64))
        .join(trade_summary, on="id", how="left")
        .with_columns(
            [
                pl.col("_sim_exports").fill_null(0.0).alias("budget_revenue_exports"),
                pl.col("_sim_imports").fill_null(0.0).alias("budget_expense_imports"),
                *(pl.coalesce("_sim_" + name, name).alias(name) for name in flows),
            ]
        )
        .drop(["_sim_exports", "_sim_imports", *("_sim_" + k for k in flows)])
    )
    state.update_table("sp2_countries", updated_countries)


class SP2MarketSystem(ISystem, ICheckpointedSystem):
    """Clears all 27 SP2 resources via rank-ordered common-market then global pools."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_country_resources",
                "sp2_countries",
                "sp2_territories",
                "sp2_treaties",
                "sp2_wars",
                "sp2_treaty_members",
            }
        ),
        writes=frozenset({"sp2_country_resources", "sp2_countries", "sp2_territories"}),
        handles=frozenset(),
        phase=SystemPhase.ECONOMY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_market_minutes": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.last_market_minutes: int = 0

    @property
    def id(self) -> str:
        return "sp2.market"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock", "sp2.scheduler", "sp2.rankings"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_market_minutes = int(data.get("last_market_minutes", 0) or 0)

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        if not state.globals.get("sp2_global_cycles_elapsed_days", ()):
            return

        resources = state.tables.get("sp2_country_resources")
        if resources is None or resources.is_empty() or "id" not in resources.columns:
            self.last_market_minutes = state.time.total_minutes
            return

        country_ids = resources["id"].cast(pl.Int64).to_list()
        countries = state.tables.get("sp2_countries")
        id_to_idx, rank_by_cid, producers, ranked_all = _rank_market_participants(
            countries, country_ids
        )
        excluded, treaty_pools = _build_exclusions_and_pools(
            state, country_ids, id_to_idx, rank_by_cid, ranked_all
        )

        fields = set(resources.columns)
        capacity = _compute_purchasing_capacity(
            countries, resources, country_ids, fields
        )
        resources = refresh_demand(resources, countries)
        resources = public_orders(state, resources, SP2_RESOURCE_PREFIXES)
        participants = resources["id"].is_in(list(id_to_idx))
        resources = automatic_orders(resources, SP2_RESOURCE_PREFIXES, participants)
        books = _orders(resources, countries)
        for pool in [*treaty_pools, ranked_all]:
            for book in books:
                book.clear(pool, capacity, excluded)

        (
            update_cols,
            total_exports_by_idx,
            total_imports_by_idx,
            economic_activity,
            traded_exports,
            traded_imports,
        ) = _accumulate_book_flows(books, len(country_ids))

        if update_cols:
            _publish_market_results(
                state,
                countries,
                resources,
                country_ids,
                producers,
                fields,
                update_cols,
                total_exports_by_idx,
                total_imports_by_idx,
                economic_activity,
                traded_exports,
                traded_imports,
            )

        self.last_market_minutes = state.time.total_minutes
