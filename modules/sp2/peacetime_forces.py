"""Peacetime foreign force management: disbanding, training, enrollment, and procurement.

Verified against SDK 1.5.7 Server/Source:
- sp2_ai.cpp:1579-1635 (GAI::DisbandUnits): under fiscal distress, disband cheapest
  infantry or list cheapest equipment from the country's strongest unit category.
- sp2_enroll_men.cpp:13-97, sp2_ground_forces.cpp:58-98, sp2_naval_forces.cpp:58-93:
  train non-elite units in immobile home-controlled land or naval groups; enroll
  0.2% * strength of available manpower when infantry rank > 25.
- sp2_ai.cpp:1638-1700, sp2_ai.h:28 (c_fLimitYears = 5.0): build or buy equipment
  in the weakest branch during surplus peacetime reviews.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.field_defense import available_for_defense, scheduled_defenders
from sp2.field_values import valued_units
from sp2.reserve_planner import managed_equipment
from sp2.systems.naval_routes import coastal_sites
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
)
from sp2.systems.sp2_disband import disband_blocker
from sp2.systems.sp2_production_and_market import (
    TRAINING_COST_PER_UNIT_BY_TARGET_LEVEL,
    queue_full,
    reserve_group_id,
)
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_war_pairs
from sp2.treasury import balance_field
from sp2.treaty_finance import current_budgets
from sp2.war_procurement import Acquisition, choose_order, needed_type, weakest_branch
from src.shared.state import GameState

PEACETIME_LIMIT_YEARS = 5.0
PEACETIME_STRENGTH = 0.5
_DISTRESS_EXPENSE_RATIO = 1.15
_TRAIN_SURPLUS_RATIO = 1.05
_BUILD_SURPLUS_RATIO = 1.10
_ENROLL_INFANTRY_RANK_THRESHOLD = 25
_MAX_ENROLL_QTY = 50_000
_ELITE_LEVEL = 3
_DISBAND_TIE_ORDER = (
    UNIT_CATEGORY_NAVAL,
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
)
_BUILD_SCALE = {
    UNIT_CATEGORY_GROUND: 10,
    UNIT_CATEGORY_AIR: 5,
    UNIT_CATEGORY_NAVAL: 1,
}


@dataclass(frozen=True, slots=True)
class PeacetimeForceOrder:
    principal: str
    country: int
    action_type: str
    unit_id: int = 0
    design_id: int = 0
    qty: int = 0
    acquisition: Acquisition | None = None


def _category_ranks(
    values: pl.DataFrame, active: pl.DataFrame
) -> dict[int, dict[int, int]]:
    scores = values.group_by("owner_id").agg(
        *(
            pl.col("value").filter(pl.col("category") == cat).sum().alias(str(cat))
            for cat in _DISBAND_TIE_ORDER
        )
    )
    ranked = (
        active.join(scores, left_on="id", right_on="owner_id", how="left")
        .fill_null(0.0)
        .sort("id")
        .with_columns(
            *(
                pl.col(str(cat)).rank("ordinal", descending=True).cast(pl.Int64)
                for cat in _DISBAND_TIE_ORDER
            )
        )
    )
    ids = cast(list[int], ranked["id"].to_list())
    cat_cols = {
        cat: cast(list[int], ranked[str(cat)].to_list()) for cat in _DISBAND_TIE_ORDER
    }
    return {
        cid: {cat: cat_cols[cat][index] for cat in _DISBAND_TIE_ORDER}
        for index, cid in enumerate(ids)
    }


def _disband_or_sell_order(
    state: GameState,
    principal: str,
    actor: int,
    ranks: Mapping[int, int],
) -> PeacetimeForceOrder | None:
    tables = state.tables
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    types = tables.get("sp2_unit_type_defs")
    if (
        units is None
        or designs is None
        or types is None
        or not {"unit_id", "owner_id", "design_id", "qty"} <= set(units.columns)
    ):
        return None

    owned = (
        units.filter(pl.col("owner_id") == actor, pl.col("qty") > 0)
        .join(designs.select("design_id", "unit_type_id", "cost"), on="design_id")
        .join(
            types.select(pl.col("id").alias("unit_type_id"), "category"),
            on="unit_type_id",
        )
    )
    owned_cats = {
        cat
        for cat in cast(list[int], owned["category"].unique().to_list())
        if cat in ranks
    }
    if not owned_cats:
        return None

    # SDK sp2_ai.cpp:1592-1599 picks the strongest (lowest rank number) owned category.
    category = min(
        owned_cats,
        key=lambda cat: (ranks[cat], _DISBAND_TIE_ORDER.index(cat)),
    )
    selling = set(cast(list[int], tables["sp2_selling_units"]["unit_id"].to_list()))
    training_table = tables.get("sp2_training_queue")
    training = (
        set(cast(list[int], training_table["unit_id"].to_list()))
        if training_table is not None and "unit_id" in training_table.columns
        else set()
    )
    candidates = owned.filter(pl.col("category") == category).sort("cost", "unit_id")
    uids = cast(list[int], candidates["unit_id"].to_list())
    for unit_id in uids:
        if unit_id in selling or unit_id in training:
            continue
        if disband_blocker(tables, actor, unit_id) is not None:
            continue
        action_type = (
            "disband_unit" if category == UNIT_CATEGORY_INFANTRY else "sell_unit"
        )
        return PeacetimeForceOrder(principal, actor, action_type, unit_id=unit_id)
    return None


def _eligible_training_groups(
    state: GameState,
    groups: pl.DataFrame,
    actor: int,
    home_controlled: set[int],
) -> set[int]:
    eligible: set[int] = set()
    for row in (
        groups.filter(pl.col("owner_id") == actor)
        .sort("group_id")
        .iter_rows(named=True)
    ):
        region = cast(int | None, row.get("region_id"))
        if region is None or (region > 0 and region not in home_controlled):
            continue
        if available_for_defense(state, row, actor):
            eligible.add(cast(int, row["group_id"]))
    return eligible


def _training_order(
    state: GameState,
    principal: str,
    actor: int,
    balance: float,
    home_controlled: set[int],
) -> PeacetimeForceOrder | None:
    tables = state.tables
    training_table = tables.get("sp2_training_queue")
    units = tables.get("sp2_units")
    groups = tables.get("sp2_unit_groups")
    if (
        units is None
        or groups is None
        or not {"unit_id", "owner_id", "group_id", "qty", "training"}
        <= set(units.columns)
    ):
        return None
    if training_table is not None and not training_table.is_empty():
        queued_ids = set(cast(list[int], training_table["unit_id"].to_list()))
        if units.filter(
            pl.col("owner_id") == actor, pl.col("unit_id").is_in(list(queued_ids))
        ).height:
            return None

    eligible_groups = _eligible_training_groups(state, groups, actor, home_controlled)
    if not eligible_groups:
        return None

    selling = set(cast(list[int], tables["sp2_selling_units"]["unit_id"].to_list()))
    budget_cap = balance * 0.10
    roster = units.filter(
        pl.col("owner_id") == actor,
        pl.col("group_id").is_in(sorted(eligible_groups)),
        pl.col("qty") > 0,
        pl.col("training") < _ELITE_LEVEL,
    ).sort("group_id", "unit_id")
    uids = cast(list[int], roster["unit_id"].to_list())
    qtys = cast(list[int], roster["qty"].to_list())
    levels = cast(list[int], roster["training"].to_list())
    for unit_id, qty, level in zip(uids, qtys, levels, strict=True):
        if unit_id in selling or level < 0 or level >= _ELITE_LEVEL:
            continue
        cost = qty * TRAINING_COST_PER_UNIT_BY_TARGET_LEVEL[level + 1]
        if cost <= budget_cap:
            return PeacetimeForceOrder(principal, actor, "train_unit", unit_id=unit_id)
    return None


def _has_active_production(tables: Mapping[str, pl.DataFrame], actor: int) -> bool:
    queue = tables.get("sp2_production_queue")
    if (
        queue is None
        or queue.is_empty()
        or "destination_country_id" not in queue.columns
    ):
        return False
    return queue.filter(pl.col("destination_country_id") == actor).height > 0


def _enrollment_order(
    tables: Mapping[str, pl.DataFrame],
    principal: str,
    actor: int,
    manpower: int,
    infantry_rank: int,
    surplus: float,
    balance: float,
) -> PeacetimeForceOrder | None:
    # SDK sp2_enroll_men.cpp:18-47 enrolls when manpower > 0 and infantry rank > 25.
    if (
        manpower <= 0
        or infantry_rank <= _ENROLL_INFANTRY_RANK_THRESHOLD
        or reserve_group_id(tables, actor) is None
    ):
        return None
    designs = tables.get("sp2_unit_designs")
    if designs is None or not {
        "design_id",
        "unit_type_id",
        "cost",
        "designer_id",
    } <= set(designs.columns):
        return None
    infantry = designs.filter(
        pl.col("unit_type_id") == 1,
        pl.col("designer_id").is_in([0, actor]),
        pl.col("cost").is_finite(),
        pl.col("cost") > 0,
    ).sort("cost", "design_id", descending=[True, False])
    if infantry.is_empty():
        return None
    design_id = cast(list[int], infantry["design_id"].to_list())[0]
    unit_cost = cast(list[float], infantry["cost"].to_list())[0]
    desired = int(real32(manpower * 0.002 * PEACETIME_STRENGTH))
    if desired <= 0:
        return None
    spending_cap = min(surplus * 0.15, balance * 0.10)
    max_affordable = int(spending_cap // unit_cost) if unit_cost > 0 else 0
    qty = min(desired, _MAX_ENROLL_QTY, max_affordable)
    if qty <= 0:
        return None
    return PeacetimeForceOrder(
        principal, actor, "build_units", design_id=design_id, qty=qty
    )


def _equipment_order(
    tables: Mapping[str, pl.DataFrame],
    principal: str,
    actor: int,
    values: pl.DataFrame,
    active: pl.DataFrame,
    budget: tuple[float, float],
) -> PeacetimeForceOrder | None:
    coastal = not coastal_sites(tables, [actor]).is_empty()
    category = weakest_branch(values, actor, active, coastal=coastal)
    stock_df = (
        values.filter(pl.col("owner_id") == actor)
        .group_by("unit_type_id")
        .agg(pl.col("qty").sum().cast(pl.Int64))
    )
    types_col = cast(list[int], stock_df["unit_type_id"].to_list())
    qtys_col = cast(list[int], stock_df["qty"].to_list())
    kind = needed_type(category, dict(zip(types_col, qtys_col, strict=True)))
    qty = max(1, int(real32(PEACETIME_STRENGTH * _BUILD_SCALE[category])))
    order = choose_order(
        tables,
        principal,
        actor,
        category,
        kind,
        qty,
        budget,
        limit_years=PEACETIME_LIMIT_YEARS,
    )
    if order is None:
        return None
    return PeacetimeForceOrder(principal, actor, "acquisition", acquisition=order)


def _home_controlled_by_owner(territories: pl.DataFrame) -> dict[int, set[int]]:
    if not {"id", "country_id", "military_owner_id"} <= set(territories.columns):
        return {}
    home = territories.filter(
        pl.col("id") > 0, pl.col("country_id") == pl.col("military_owner_id")
    ).select(
        pl.col("country_id").cast(pl.Int64),
        pl.col("id").cast(pl.Int64),
    )
    owners = cast(list[int], home["country_id"].to_list())
    rids = cast(list[int], home["id"].to_list())
    result: dict[int, set[int]] = {}
    for owner, rid in zip(owners, rids, strict=True):
        result.setdefault(owner, set()).add(rid)
    return result


def _actor_orders(
    state: GameState,
    principal: str,
    actor: int,
    balance: float,
    manpower: int,
    budget: tuple[float, float],
    ranks: Mapping[int, int],
    values: pl.DataFrame,
    active: pl.DataFrame,
    home_controlled: set[int],
) -> list[PeacetimeForceOrder]:
    revenue, expenses = budget
    if expenses > revenue * _DISTRESS_EXPENSE_RATIO and balance < 0.0:
        order = _disband_or_sell_order(state, principal, actor, ranks)
        return [order] if order is not None else []

    if balance <= 0.0 or revenue <= expenses * _TRAIN_SURPLUS_RATIO:
        return []

    orders: list[PeacetimeForceOrder] = []
    train = _training_order(state, principal, actor, balance, home_controlled)
    if train is not None:
        orders.append(train)

    tables = state.tables
    if queue_full(tables, actor) or _has_active_production(tables, actor):
        return orders

    enroll = _enrollment_order(
        tables,
        principal,
        actor,
        manpower,
        ranks[UNIT_CATEGORY_INFANTRY],
        revenue - expenses,
        balance,
    )
    if enroll is not None:
        orders.append(enroll)
    elif revenue > expenses * _BUILD_SURPLUS_RATIO:
        equip = _equipment_order(tables, principal, actor, values, active, budget)
        if equip is not None:
            orders.append(equip)
    return orders


def plan_peacetime_forces(state: GameState) -> tuple[PeacetimeForceOrder, ...]:
    """Plan peacetime disbanding, training, infantry enrollment, and builds."""
    if not managed_equipment(state):
        return ()
    tables = state.tables
    countries = tables.get("sp2_countries")
    territories = tables.get("sp2_territories")
    if countries is None or territories is None or "activated" not in countries.columns:
        return ()
    bal_col = balance_field(countries.columns)
    if bal_col is None:
        return ()
    at_war = {cid for cid, _ in active_war_pairs(tables.get("sp2_wars"))}
    actors = scheduled_defenders(state) - at_war
    if not actors:
        return ()
    budgets = current_budgets(countries)
    values = valued_units(tables)
    if not budgets or values is None:
        return ()

    active = countries.filter(pl.col("activated")).select("id")
    all_ranks = _category_ranks(values, active)
    home_by_owner = _home_controlled_by_owner(territories)
    has_gvt = "gvt_type" in countries.columns
    has_mp = "mili_manpower_available" in countries.columns

    subset = countries.filter(pl.col("id").is_in(sorted(actors)))
    cids = cast(list[int], subset["id"].to_list())
    bals = cast(list[float | None], subset[bal_col].to_list())
    gvts = (
        cast(list[int | None], subset["gvt_type"].to_list())
        if has_gvt
        else [2] * len(cids)
    )
    mps = (
        cast(list[int | None], subset["mili_manpower_available"].to_list())
        if has_mp
        else [0] * len(cids)
    )
    orders: list[PeacetimeForceOrder] = []
    for actor, bal, gvt, mp in zip(cids, bals, gvts, mps, strict=True):
        principal = foreign_principal(state, actor)
        if (
            not principal
            or actor not in budgets
            or actor not in all_ranks
            or gvt == 1
            or bal is None
            or not isfinite(bal)
        ):
            continue
        orders.extend(
            _actor_orders(
                state,
                principal,
                actor,
                float(bal),
                int(mp or 0),
                budgets[actor],
                all_ranks[actor],
                values,
                active,
                home_by_owner.get(actor, set()),
            )
        )
    return tuple(orders)
