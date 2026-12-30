"""Wartime fleet assignments for scheduled foreign countries."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import fsum

import polars as pl
from sp2.land_objectives import offensive_opponents
from sp2.systems.land_routes import Point, first_vertex, haversine, position
from sp2.systems.offshore import capable_fleets
from sp2.systems.sea_passage import passage_support
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    preparing_move,
)
from src.shared.state import GameState


@dataclass(frozen=True, slots=True)
class Fleet:
    ident: int
    owner: int
    point: Point
    value: float
    available: bool
    targetable: bool
    endpoint: Point | None
    unit_types: frozenset[int] = frozenset()


def stationary_fleet(row: dict) -> bool:
    return (
        row.get("region_id") == 0
        and row.get("status") in (STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED)
        and not row.get("deploy_due_day")
    )


def fleet_endpoint(row: dict, nodes: pl.DataFrame) -> Point | None:
    """Use the final position of a committed route, including its readiness delay."""
    path = row.get("path_node_ids")
    if not path or not (row["status"] == STATUS_MOVING or preparing_move(row)):
        return None
    for prefix in ("attack", "merge"):
        lon = row.get(prefix + "_longitude")
        if lon is not None:
            return position(
                {"longitude": lon, "latitude": row.get(prefix + "_latitude")}
            )
    end = nodes.filter((pl.col("node_index") == path[-1]) & (pl.col("id") == 0))
    return position(end.row(0, named=True)) if end.height == 1 else None


def keep_passage_support(state: GameState, fleets: list[Fleet], actor: int, enemies: set[int]) -> list[Fleet]:
    """Keep a qualifying idle fleet in place while its land orders still need it."""
    groups = state.tables["sp2_unit_groups"]
    if "wartime_passage" not in groups:
        return fleets
    active = groups.filter(
        pl.col("owner_id") == actor, pl.col("wartime_passage"), pl.col("path_waypoints").list.contains(0),
    ).sort("group_id")
    idle = {fleet.ident for fleet in fleets if fleet.owner == actor and fleet.available}
    if active.is_empty() or not idle:
        return fleets
    support = passage_support(state.tables, actor, set(active["group_id"]), enemies)
    held: set[int] = set()
    for group, region in active.select("group_id", "move_region_id").iter_rows():
        target = first_vertex(state.tables["sp2_regions"], region)
        choices = support.choices(target, group)
        if isinstance(choices, str) or held.intersection(choices):
            continue
        if eligible := idle.intersection(choices):
            held.add(min(eligible))
    # Recompute from saved orders on every scheduled turn. Other countries
    # must still see these fleets, including as potential opponents.
    return [replace(f, available=False) if f.ident in held else f for f in fleets]


def assign_fleets(
    fleets: list[Fleet],
    actor: int,
    enemies: set[int],
    friends: set[int],
    committed: dict[int, Point],
    send: Callable[[Fleet, Fleet], bool],
) -> None:
    # SDK sp2_combat_planner.cpp:843–954 ranks the enemy by value.
    # Proximity only selects which friendly fleet responds to that objective.
    available = [
        f
        for f in fleets
        if f.owner == actor and f.available and f.ident not in committed
    ]
    if not available:
        return
    targets = sorted(
        (f for f in fleets if f.owner in enemies and f.targetable),
        key=lambda f: (-f.value, f.owner, f.ident),
    )
    for target in targets:
        inbound = fsum(
            f.value
            for f in fleets
            if f.owner in friends and committed.get(f.ident, f.endpoint) == target.point
        )
        if inbound >= target.value:
            continue
        for source in sorted(
            available, key=lambda f: (haversine(f.point, target.point), f.ident)
        ):
            if send(source, target):
                committed[source.ident] = target.point
                available.remove(source)
                inbound += source.value
                if inbound >= target.value:
                    break
        if not available:
            break


def coastal_assignments(
    state: GameState, fleets: list[Fleet], actor: int, enemies: set[int],
) -> list[tuple[int, int, int]]:
    """SDK sp2_combat_planner.cpp:802–840,895–899. Only after ruling out fleet targets."""
    if any(f.owner in enemies and f.targetable for f in fleets):
        return []
    available = sorted(f.ident for f in fleets if f.owner == actor and f.available)
    points = state.tables.get("sp2_bombardment_points")
    regions = state.tables.get("sp2_territories")
    cohorts = ["population_15", "population_15_65", "population_65"]
    if (
        not available or points is None or points.is_empty() or "region_id" not in points
        or regions is None or not {"id", "country_id", "military_owner_id", *cohorts} <= set(regions.columns)
    ):
        return []
    opponents = offensive_opponents(state, actor, enemies)
    if not opponents:
        return []
    capable = capable_fleets(state.tables, actor)
    ships = [gid for gid in available if gid in capable]
    if not ships:
        return []
    # A fleet already on mission still occupies its target slot on later reviews.
    groups = state.tables["sp2_unit_groups"]
    if "bombard_region_id" in groups:
        assigned = groups.filter(
            pl.col("owner_id") == actor, pl.col("bombard_region_id") > 0
        )["bombard_region_id"]
        regions = regions.filter(~pl.col("id").is_in(assigned.implode()))
    targets = regions.filter(
        pl.col("country_id").is_in(sorted(opponents)),
        pl.col("country_id") == pl.col("military_owner_id"),
        pl.col("id").is_in(points["region_id"].implode()),
        pl.all_horizontal(pl.col(cohorts) >= 0),
    ).select(
        "id", "country_id", pl.sum_horizontal(cohorts).alias("population")
    ).sort(["population", "country_id", "id"], descending=[True, False, False])
    return [
        (gid, region, country)
        for gid, (region, country, _) in zip(ships, targets.iter_rows(), strict=False)
    ]
