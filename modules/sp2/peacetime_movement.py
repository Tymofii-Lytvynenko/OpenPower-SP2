"""Peacetime foreign unit movement, stance, and 5-degree consolidation.

Verified against SDK 1.5.7 Server/Source/sp2_ai.cpp:748-938 (GAI::ExamineUnitMovement):
- Only runs for scheduled non-human administrations that are NOT at war.
- Returns land groups home when less than 50% of land unit value sits inside
  politically owned regions, distributing into home regions by population.
- Sets peacetime stance on remaining immobile groups:
  * Naval fleets -> Parked (0.10 upkeep)
  * Land in own political & military region -> Parked
  * Land in contested/occupied own or foreign military region -> Fortified
  * Land in foreign political & foreign military region -> Ready
- Consolidates same-domain immobile groups within 5.0 degrees via MergeWith.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import hypot
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.field_defense import available_for_defense, scheduled_defenders
from sp2.field_values import FIELD_CATEGORIES, valued_units
from sp2.systems.land_routes import Point, position
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
)
from sp2.systems.treaty_access import active_war_pairs
from src.shared.state import GameState

HOME_VALUE_RATIO = 0.5
MERGE_RADIUS_DEG = 5.0
_ACTIVE_STATUSES = {STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED, STATUS_MOVING}


@dataclass(frozen=True, slots=True)
class PeacetimeMoveOrder:
    principal: str
    country: int
    action_type: str
    group_id: int
    target_region_id: int = 0
    merge_with_group_id: int = 0


@dataclass(frozen=True, slots=True)
class _PeacetimeGroup:
    group_id: int
    owner_id: int
    region_id: int
    status: int
    naval: bool
    point: Point
    value: float
    immobile: bool


def _lat_lon_distance(a: Point, b: Point) -> float:
    # Wrap longitude across the antimeridian to mirror spherical proximity.
    dx = (a[0] - b[0] + 180.0) % 360.0 - 180.0
    dy = a[1] - b[1]
    return hypot(dx, dy)


def _territory_control(
    territories: pl.DataFrame,
) -> tuple[dict[int, tuple[int, int]], dict[int, list[int]]]:
    has_pop = {"population_15", "population_15_65", "population_65"}.issubset(
        territories.columns
    )
    pop_expr = (
        (
            pl.col("population_15").fill_null(0)
            + pl.col("population_15_65").fill_null(0)
            + pl.col("population_65").fill_null(0)
        )
        if has_pop
        else pl.lit(0)
    )
    frame = territories.select(
        pl.col("id").cast(pl.Int64),
        pl.col("country_id").cast(pl.Int64).fill_null(0),
        pl.col("military_owner_id").cast(pl.Int64).fill_null(0),
        pop_expr.cast(pl.Int64).alias("_pop"),
    )
    rids = cast(list[int], frame["id"].to_list())
    pols = cast(list[int], frame["country_id"].to_list())
    mils = cast(list[int], frame["military_owner_id"].to_list())
    pops = cast(list[int], frame["_pop"].to_list())

    control: dict[int, tuple[int, int]] = {}
    by_owner: dict[int, list[tuple[int, int]]] = {}
    for rid, pol, mil, pop in zip(rids, pols, mils, pops, strict=True):
        if rid <= 0:
            continue
        control[rid] = (pol, mil)
        if pol > 0:
            by_owner.setdefault(pol, []).append((-pop, rid))

    home_regions = {
        owner: [rid for _, rid in sorted(entries)]
        for owner, entries in by_owner.items()
    }
    return control, home_regions


def _collect_groups(
    state: GameState, actors: set[int]
) -> dict[int, list[_PeacetimeGroup]]:
    groups = state.tables.get("sp2_unit_groups")
    if (
        groups is None
        or not {"group_id", "owner_id", "region_id", "status", "longitude", "latitude"}
        <= set(groups.columns)
        or groups["group_id"].n_unique() != groups.height
    ):
        return {}
    units = valued_units(state.tables)
    if units is None or "group_id" not in units.columns:
        return {}
    totals = (
        units.filter(pl.col("qty") > 0, pl.col("owner_id").is_in(sorted(actors)))
        .group_by("group_id")
        .agg(
            pl.col("owner_id").first().cast(pl.Int64).alias("owner_id"),
            (pl.col("owner_id").n_unique() == 1).alias("unique_owner"),
            pl.col("category").is_in(FIELD_CATEGORIES).all().alias("overland"),
            (pl.col("category") == UNIT_CATEGORY_NAVAL).all().alias("naval"),
            pl.col("value").sum().cast(pl.Float64).alias("value"),
        )
    )
    gids = cast(list[int], totals["group_id"].to_list())
    owners = cast(list[int], totals["owner_id"].to_list())
    uniques = cast(list[bool], totals["unique_owner"].to_list())
    lands = cast(list[bool], totals["overland"].to_list())
    navals = cast(list[bool], totals["naval"].to_list())
    vals = cast(list[float], totals["value"].to_list())
    meta: dict[int, tuple[int, float, bool]] = {}
    for index, gid in enumerate(gids):
        val = vals[index]
        if (
            uniques[index]
            and (lands[index] or navals[index])
            and 0.0 < val < float("inf")
        ):
            meta[gid] = (owners[index], val, navals[index])
    if not meta:
        return {}

    by_actor: dict[int, list[_PeacetimeGroup]] = {}
    subset = groups.filter(pl.col("owner_id").is_in(sorted(actors))).sort("group_id")
    for row in subset.iter_rows(named=True):
        gid = cast(int, row["group_id"])
        owner = cast(int, row["owner_id"])
        region = cast(int | None, row["region_id"])
        status = cast(int, row["status"])
        info = meta.get(gid)
        if (
            info is None
            or region is None
            or info[0] != owner
            or info[2] != (region == 0)
            or status not in _ACTIVE_STATUSES
            or row.get("deploy_due_day")
        ):
            continue
        pt = position(row)
        if pt is None:
            continue
        immobile = available_for_defense(state, row, owner)
        by_actor.setdefault(owner, []).append(
            _PeacetimeGroup(gid, owner, region, status, info[2], pt, info[1], immobile)
        )
    return by_actor


def _plan_return_home(
    principal: str,
    actor: int,
    actor_groups: list[_PeacetimeGroup],
    control: Mapping[int, tuple[int, int]],
    home_regions: list[int],
) -> tuple[list[PeacetimeMoveOrder], set[int]]:
    total_value = 0.0
    inside_value = 0.0
    outside: list[_PeacetimeGroup] = []
    for grp in actor_groups:
        if grp.naval:
            continue
        total_value += grp.value
        pol = control.get(grp.region_id, (0, 0))[0]
        if pol == actor:
            inside_value += grp.value
        elif grp.immobile and grp.region_id > 0:
            outside.append(grp)

    if (
        total_value <= 0.0
        or inside_value / total_value >= HOME_VALUE_RATIO
        or not outside
        or not home_regions
    ):
        return [], set()

    per_region = len(outside) // len(home_regions) + 1
    orders: list[PeacetimeMoveOrder] = []
    moved: set[int] = set()
    idx = 0
    for region_id in home_regions:
        if idx >= len(outside) or inside_value / total_value >= HOME_VALUE_RATIO:
            break
        for _ in range(per_region):
            if idx >= len(outside) or inside_value / total_value >= HOME_VALUE_RATIO:
                break
            grp = outside[idx]
            orders.append(
                PeacetimeMoveOrder(
                    principal,
                    actor,
                    "move_unit_group",
                    grp.group_id,
                    target_region_id=region_id,
                )
            )
            moved.add(grp.group_id)
            inside_value += grp.value
            idx += 1
    return orders, moved


def _plan_merges(
    principal: str,
    actor: int,
    actor_groups: list[_PeacetimeGroup],
    excluded: set[int],
) -> tuple[list[PeacetimeMoveOrder], set[int]]:
    immobile = [
        grp for grp in actor_groups if grp.immobile and grp.group_id not in excluded
    ]
    orders: list[PeacetimeMoveOrder] = []
    sources: set[int] = set()
    targets: set[int] = set()
    for grp in immobile:
        if grp.group_id in targets:
            continue
        for other in immobile:
            if (
                other.group_id == grp.group_id
                or other.naval != grp.naval
                or other.group_id in sources
            ):
                continue
            if _lat_lon_distance(grp.point, other.point) <= MERGE_RADIUS_DEG:
                targets.add(other.group_id)
                sources.add(grp.group_id)
                orders.append(
                    PeacetimeMoveOrder(
                        principal,
                        actor,
                        "move_unit_group",
                        grp.group_id,
                        merge_with_group_id=other.group_id,
                    )
                )
                break
    return orders, sources | targets


def _desired_stance(
    actor: int, grp: _PeacetimeGroup, control: Mapping[int, tuple[int, int]]
) -> tuple[int, str] | None:
    if grp.naval:
        return STATUS_PARKED, "park_group"
    if grp.region_id <= 0 or grp.region_id not in control:
        return None
    pol, mil = control[grp.region_id]
    if pol == actor and mil == actor:
        return STATUS_PARKED, "park_group"
    if pol == actor or mil == actor:
        return STATUS_FORTIFIED, "fortify_group"
    return STATUS_READY, "ready_group"


def _plan_stances(
    principal: str,
    actor: int,
    actor_groups: list[_PeacetimeGroup],
    control: Mapping[int, tuple[int, int]],
    busy: set[int],
) -> list[PeacetimeMoveOrder]:
    orders: list[PeacetimeMoveOrder] = []
    for grp in actor_groups:
        if not grp.immobile or grp.group_id in busy:
            continue
        desired = _desired_stance(actor, grp, control)
        if desired is None:
            continue
        target_status, action_type = desired
        if grp.status != target_status:
            orders.append(
                PeacetimeMoveOrder(principal, actor, action_type, grp.group_id)
            )
    return orders


def plan_peacetime_movement(state: GameState) -> tuple[PeacetimeMoveOrder, ...]:
    """Compute SDK ExamineUnitMovement orders for peaceful scheduled administrations."""
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return ()
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"id", "country_id", "military_owner_id"} <= set(
        territories.columns
    ):
        return ()
    at_war = {cid for cid, _ in active_war_pairs(state.tables.get("sp2_wars"))}
    actors = scheduled_defenders(state) - at_war
    if not actors:
        return ()

    control, home_by_owner = _territory_control(territories)
    groups_by_actor = _collect_groups(state, actors)
    orders: list[PeacetimeMoveOrder] = []
    for actor in sorted(actors):
        principal = foreign_principal(state, actor)
        actor_groups = groups_by_actor.get(actor)
        if not principal or not actor_groups:
            continue
        return_orders, moved = _plan_return_home(
            principal, actor, actor_groups, control, home_by_owner.get(actor, [])
        )
        merge_orders, merging = _plan_merges(principal, actor, actor_groups, moved)
        stance_orders = _plan_stances(
            principal, actor, actor_groups, control, moved | merging
        )
        orders.extend(return_orders)
        orders.extend(stance_orders)
        orders.extend(merge_orders)
    return tuple(orders)
