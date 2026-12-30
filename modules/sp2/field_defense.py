"""Scheduled responses to threats on the political map, SDK sp2_combat_planner.cpp."""

from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from math import asin, pi, sqrt

import polars as pl
from sp2.authority import foreign_principal
from sp2.battle_review import ineffective, matchups
from sp2.field_values import FIELD_CATEGORIES, valued_units
from sp2.fleet_planner import (
    Fleet,
    assign_fleets,
    coastal_assignments,
    fleet_endpoint,
    keep_passage_support,
    stationary_fleet,
)
from sp2.land_objectives import advance_targets
from sp2.passage_planner import Station, stations
from sp2.systems.battle_orders import active_battle, side_members
from sp2.systems.land_routes import Point, destination, haversine, position
from sp2.systems.sp2_combat import SIDE_CANT_DETERMINE, reinforcement_side
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL
from sp2.systems.sp2_group_merge import can_receive
from sp2.systems.sp2_military_status import (
    STATUS_MOVING,
    can_participate,
    preparing_move,
)
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_allies, active_war_pairs
from src.shared.state import GameState


@dataclass(frozen=True, slots=True)
class DefenseMove:
    principal: str
    country: int
    group: int
    region: int
    opponent: int = 0
    marker: int = 0
    contact: Point | None = None
    offensive: bool = False
    bombardment: bool = False
    station: Station | None = None


@dataclass(frozen=True, slots=True)
class _Group:
    ident: int
    owner: int
    region: int
    destination: int
    point: Point
    value: float
    available: bool
    unit_types: frozenset[int]


def available_for_defense(state: GameState, row: dict, owner: int) -> bool:
    return (
        can_receive(row, owner, naval=row.get("region_id") == 0) and row.get("readiness_target") is None
        and not row.get("path_waypoints") and not row.get("withdraw_from") and not row.get("bombard_region_id")
        and not active_battle(state.tables, owner, row["region_id"], row["group_id"])
    )


def _deployed(state: GameState, participants: list[int]) -> tuple[dict[int, _Group], list[Fleet]]:
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or not {
        "group_id", "owner_id", "region_id", "status", "longitude", "latitude",
    } <= set(groups.columns) or groups["group_id"].n_unique() != groups.height:
        return {}, []
    units = valued_units(state.tables)
    if units is None or "group_id" not in units:
        return {}, []
    totals = units.filter(pl.col("qty") > 0).group_by("group_id", maintain_order=True).agg(
        pl.col("owner_id").first(),
        (pl.col("owner_id").n_unique() == 1).alias("unique_owner"),
        pl.col("category").is_in(FIELD_CATEGORIES).all().alias("overland"),
        (pl.col("category") == UNIT_CATEGORY_NAVAL).all().alias("naval"),
        pl.col("value").sum(),
        pl.col("unit_type_id").unique().alias("types"),
    )
    # Keep the global uniqueness checks, then project only current belligerents.
    groups = groups.filter(pl.col("owner_id").is_in(participants))
    totals = totals.filter(pl.col("owner_id").is_in(participants))
    values = {
        gid: (owner, value, naval, types)
        for gid, owner, unique, land, naval, value, types in totals.iter_rows()
        if unique and (land or naval) and 0 < value < float("inf")
    }
    result = {}
    fleets = []
    for row in groups.sort("group_id").iter_rows(named=True):
        gid, owner, region = row["group_id"], row["owner_id"], row["region_id"]
        if (
            region is None or gid not in values or values[gid][0] != owner
            or values[gid][2] != (region == 0) or not can_participate(row)
        ):
            continue
        point = position(row)
        if point is None:
            continue
        available = available_for_defense(state, row, owner)
        if region == 0:
            fleets.append(Fleet(
                gid, owner, point, values[gid][1], available, stationary_fleet(row),
                fleet_endpoint(row, state.tables["sp2_regions"]),
                frozenset(values[gid][3]),
            ))
            continue
        moving = row["status"] == STATUS_MOVING or preparing_move(row)
        target = row.get("move_region_id") if moving else region
        result[gid] = _Group(
            gid, owner, region, target or region, point, values[gid][1], available, frozenset(values[gid][3])
        )
    return result, fleets


def _contacts(state: GameState) -> dict[int, set[int]]:
    """Map each region to neighboring political owners through directed land edges."""
    # Most installed edges are water links. Filter the graph before exposing
    # neighboring countries to the per-country planner.
    land = (
        state.tables["sp2_regions"].select("node_index", "id")
        .unique("node_index", keep="last")
        .filter(pl.col("id") != 0)
    )
    political = state.tables["sp2_territories"].select("id", "country_id").unique("id", keep="last")
    neighbors = (
        state.tables["sp2_region_adjacency"].select("source_id", "target_id")
        .join(land, left_on="source_id", right_on="node_index")
        .join(
            land.join(political, on="id").rename({"id": "destination"}),
            left_on="target_id", right_on="node_index",
        )
        .filter(pl.col("id") != pl.col("destination"))
        .group_by("id").agg(pl.col("country_id").unique())
    )
    return {rid: set(owners) for rid, owners in neighbors.iter_rows()}


def _objectives(
    state: GameState, actor: int, friends: set[int], enemies: set[int],
    hostile: dict[int, list[_Group]], contacts: dict[int, set[int]],
    candidates: dict[int, _Group],
) -> Iterator[tuple[int, int, set[int] | None]]:
    # SDK lines 125–175 and 202–237 put threatened home regions ahead
    # of standing garrisons and allied relief.
    threatened = set(hostile)
    ambiguous = set()
    arenas = state.tables.get("sp2_combat_arenas")
    if arenas is not None:
        for arena in arenas.filter("is_active").iter_rows(named=True):
            if reinforcement_side(state, arena, actor) == SIDE_CANT_DETERMINE:
                ambiguous.add(arena["region_id"])
            elif enemies & (side_members(arena, "attacker") | side_members(arena, "defender")):
                threatened.add(arena["region_id"])
    allies = active_allies(state.tables.get("sp2_treaties"), actor) - enemies
    home, aid = [], []
    columns = ("id", "country_id", "military_owner_id", "population_15_65")
    for rid, owner, holder, adults in state.tables["sp2_territories"].select(columns).iter_rows():
        if not holder or not rid or rid in ambiguous or adults is None or adults < 0:
            continue
        if owner != actor and owner not in allies and owner not in friends:
            continue
        danger = holder in enemies or rid in threatened
        weight = real32(adults)
        if actor in contacts.get(rid, ()):
            weight = real32(weight * 5)
        if owner == actor:
            home.append((-weight, rid, holder, danger))
        elif danger:
            aid.append((-real32(weight * (5 if owner in allies else 1)), rid, holder))
    home.sort()
    priorities = [(rid, holder) for _, rid, holder, danger in home if danger]
    priorities.extend((rid, holder) for _, rid, holder, danger in home[:2] if not danger)
    priorities.extend((rid, holder) for _, rid, holder in sorted(aid))
    for rid, holder in priorities:
        yield rid, holder, None

    # Only groups left after all defensive commitments can open a route.
    origins = {gid: (group.region, group.point) for gid, group in candidates.items()}
    yield from advance_targets(state, actor, enemies, origins, contacts, ambiguous)


def _score(group: _Group, point: Point, opposition: float) -> float:
    # SDK lines 344–383. Half the circumference is an angular distance of pi.
    strength = min(1.0, real32(group.value / opposition)) if opposition else 1.0
    fraction = real32(2 * asin(sqrt(min(1.0, haversine(group.point, point)))) / pi)
    return real32(0.5 * strength + 0.5 * real32(1.0 - fraction))


def _ranked(
    state: GameState, candidates: dict[int, _Group], region: int, enemy: list[_Group], value: float,
) -> list[_Group]:
    ranked = []
    for group in candidates.values():
        if group.region == region:
            continue
        if enemy:
            point = enemy[0].point
        else:
            site = destination(state, {"longitude": group.point[0], "latitude": group.point[1]}, region)
            if site is None:
                continue
            point = site[0]
        ranked.append((-_score(group, point, value), group.ident))
    return [candidates[gid] for _, gid in sorted(ranked)]


def _reinforce(
    state: GameState, actor: int, principal: str, groups: dict[int, _Group],
    enemies: set[int], friends: set[int], contacts: dict[int, set[int]], assigned: dict[int, int],
    submit: Callable[[DefenseMove], bool], matrix: dict[tuple[int, int], bool],
) -> set[int]:
    candidates = {gid: g for gid, g in groups.items() if g.owner == actor and g.available}
    if not candidates:
        return set()
    advanced = False
    hostile: dict[int, list[_Group]] = defaultdict(list)
    support: dict[int, list[_Group]] = defaultdict(list)
    for group in groups.values():
        if group.owner in enemies:
            hostile[group.region].append(group)
        elif group.owner in friends:
            support[assigned.get(group.ident, group.destination)].append(group)

    targets = _objectives(state, actor, friends, enemies, hostile, contacts, candidates)
    for rid, holder, reachable in targets:
        if not candidates:
            break
        enemy = hostile.get(rid, [])
        enemy_types = frozenset(kind for group in enemy for kind in group.unit_types)
        opposition = sum(group.value for group in enemy)
        stationed = [g for g in support.get(rid, ()) if assigned.get(g.ident, g.destination) == rid]
        # Do not strip a higher-priority post to cover the next one.
        for group in stationed:
            if group.ident in candidates:
                candidates.pop(group.ident)
                if not opposition:
                    break
        if sum(g.value for g in stationed if not ineffective(matrix, g.unit_types, enemy_types)) > 1.5 * opposition:
            continue
        opponent = holder if holder in enemies else 0
        markers = [group for group in enemy if group.owner == opponent]
        sent = 0.0
        eligible = candidates if reachable is None else {gid: candidates[gid] for gid in reachable if gid in candidates}
        for group in _ranked(state, eligible, rid, enemy, opposition):
            if ineffective(matrix, group.unit_types, enemy_types):
                continue
            marker = min(markers, key=lambda g: (haversine(group.point, g.point), g.ident)) if markers else None
            order = DefenseMove(
                principal, actor, group.ident, rid, opponent, marker.ident if marker else 0, offensive=reachable is not None,
            )
            if not submit(order):
                continue
            advanced |= order.offensive
            assigned[group.ident] = rid
            del candidates[group.ident]
            if not opposition:
                break
            sent = real32(sent + real32(group.value / opposition))
            if sent > 1.5:
                break
    return set() if advanced else set(candidates)


def scheduled_defenders(state: GameState) -> set[int]:
    return {
        cid for cid, day in state.globals.get("sp2_scheduled_countries", ())
        if 0 <= round(day * 1440) <= state.time.total_minutes
    }


def dispatch_defense(state: GameState, submit: Callable[[DefenseMove], bool]) -> int:
    """Commit at most one route per idle group, with no independent wall clock."""
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return 0
    wars = active_war_pairs(state.tables.get("sp2_wars"))
    if not wars:
        return 0
    actors = scheduled_defenders(state).intersection(cid for cid, _ in wars)
    if not actors:
        return 0
    for key, columns in (
        ("sp2_countries", {"id", "activated", "military_rank"}),
        ("sp2_territories", {"id", "country_id", "military_owner_id", "population_15_65"}),
        ("sp2_regions", {"id", "node_index", "longitude", "latitude"}),
        ("sp2_region_adjacency", {"source_id", "target_id", "distance"}),
        ("sp2_cities", {"id", "region_id", "longitude", "latitude"}),
    ):
        if key not in state.tables or not columns <= set(state.tables[key].columns):
            return 0
    countries = state.tables["sp2_countries"]
    ranked = countries.filter(pl.col("id").is_in(sorted(actors))).sort(["military_rank", "id"])
    principals = [(cid, foreign_principal(state, cid)) for cid in ranked["id"]]
    if not any(principal for _, principal in principals):
        return 0
    groups, fleets = _deployed(state, sorted({cid for cid, _ in wars}))
    matrix = matchups(state)
    contacts = _contacts(state) if groups else {}
    assigned: dict[int, int] = {}
    committed: dict[int, Point] = {}
    coastal_orders: set[int] = set()
    for actor, principal in principals:
        if not principal:
            continue
        enemies = {other for cid, other in wars if cid == actor}
        friends = {cid for cid, other in wars if other in enemies} - enemies
        reserve = _reinforce(state, actor, principal, groups, enemies, friends, contacts, assigned, submit, matrix)

        def send(source: Fleet, target: Fleet, principal: str = principal) -> bool:
            if ineffective(matrix, source.unit_types, target.unit_types):
                return False
            return submit(DefenseMove(
                principal, source.owner, source.ident, 0, target.owner, target.ident, target.point
            ))

        available = keep_passage_support(state, fleets, actor, enemies)
        assign_fleets(available, actor, enemies, friends, committed, send)
        for gid, region, country in coastal_assignments(state, available, actor, enemies):
            if submit(DefenseMove(principal, actor, gid, region, country, bombardment=True)):
                coastal_orders.add(gid)
        spare = {f.ident for f in available if f.owner == actor and f.available} - committed.keys() - coastal_orders
        for plan in stations(state, actor, enemies, reserve, spare):
            if submit(DefenseMove(principal, actor, plan.ship, plan.region, plan.opponent, station=plan)):
                coastal_orders.add(plan.ship)
                break
    return len(assigned) + len(committed) + len(coastal_orders)
