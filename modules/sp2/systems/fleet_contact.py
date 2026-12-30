"""Local sea encounters on simultaneous water tracks and at their endpoints."""

import polars as pl
from sp2.systems.fleet_tracks import Passage, Track, closest_passage
from sp2.systems.land_routes import Point, contact_midpoint, position
from sp2.systems.naval_routes import fleet_engagements, naval_rosters, near_contact
from sp2.systems.sp2_combat import create_combat_arena, join_combat_arena
from sp2.systems.sp2_military_status import can_participate
from src.shared.state import GameState


def _publish_positions(state: GameState, points: dict[int, Point]) -> None:
    # Reinforcement checks read the group table. Retain the pre-move land
    # rows until territory settlement has resolved disputed arrivals.
    groups = state.tables["sp2_unit_groups"]
    state.update_table("sp2_unit_groups", groups.with_columns(
        pl.col("group_id").replace_strict(
            {gid: point[i] for gid, point in points.items()},
            default=pl.col(name), return_dtype=groups.schema[name],
        ).alias(name)
        for i, name in enumerate(("longitude", "latitude"))
    ))


def _engage_fleets(
    state: GameState, arrivals: set[int], wars: set[tuple[int, int]],
    owners: dict[int, int], points: dict[int, Point],
) -> set[int]:
    """Resolve contact in group ID order and return newly committed fleets."""
    # SDK sp2_unit_mover.cpp:315–363,913–1094 checks hostile ships near
    # a moving group, then admits reinforcements near the arena midpoint.
    active = fleet_engagements(state.tables)
    joined: set[int] = set()
    published = False

    def reinforce(gid: int, arena_id: int) -> bool:
        nonlocal published
        if not published:
            _publish_positions(state, points)
            published = True
        accepted, _ = join_combat_arena(
            state, arena_id, gid, owners[gid], is_naval_group=True
        )
        if accepted:
            active[gid] = arena_id
            joined.add(gid)
        return accepted

    for gid in sorted(arrivals):
        if gid in active or gid not in points:
            continue
        opponents = [
            other
            for other in points
            if (owners[gid], owners[other]) in wars
            and near_contact(points[gid], points[other])
        ]
        if any(reinforce(gid, active[other]) for other in opponents if other in active):
            continue
        target = next((other for other in opponents if other not in active), None)
        if target is None:
            continue
        center = contact_midpoint(points[gid], points[target])
        arena_id = create_combat_arena(
            state, 0, owners[gid], owners[target], fleets=(gid, target), midpoint=center
        )
        active[gid] = active[target] = arena_id
        joined.update((gid, target))
        for other, point in points.items():
            if other in active or not near_contact(center, point):
                continue
            if any((owners[other], owners[side]) in wars for side in (gid, target)):
                reinforce(other, arena_id)
    return joined


def _next_passage(
    groups: dict[int, dict], tracks: dict[int, Track], wars: set[tuple[int, int]],
    after: float, elapsed: float,
) -> tuple[Passage, set[int]]:
    closest = Passage(elapsed, 0.0)
    moving: set[int] = set()
    for gid, leg in sorted(tracks.items()):
        owner = groups[gid]["owner_id"]
        for other, row in groups.items():
            if (owner, row["owner_id"]) not in wars or (other in tracks and other < gid):
                continue
            target = tracks.get(other) or position(row)
            if target is None:
                continue
            passage = closest_passage(leg, target, after, closest.elapsed)
            if passage is None:
                continue
            if passage.elapsed < closest.elapsed - 1e-9:
                moving.clear()
            if not moving:
                closest = passage
            moving.add(gid)
            if other in tracks:
                moving.add(other)
    return closest, moving


def resolve_passages(
    state: GameState, rows: list[dict], arrivals: set[int], wars: set[tuple[int, int]],
    tracks: dict[int, Track], elapsed: float,
) -> set[int]:
    """Settle interior passes in time order, then all simultaneous waypoint arrivals."""
    parties = {cid for cid, _ in wars}
    water = {
        g["group_id"]: g for g in rows
        if not g["region_id"] and g["owner_id"] in parties and can_participate(g)
    }
    owners = dict(naval_rosters(state.tables, sorted(water)))
    groups = {gid: water[gid] for gid in sorted(water) if owners.get(gid) == water[gid]["owner_id"]}
    sailing = {gid: leg for gid, leg in tracks.items() if gid in groups}
    committed: set[int] = set()
    after = 0.0
    while sailing or arrivals:
        passage, passing = _next_passage(groups, sailing, wars, after, elapsed)
        at_end = passage.elapsed >= elapsed - 1e-9
        if at_end:
            passing.update(arrivals)
        if not passing:
            break
        points = {}
        for gid, group in groups.items():
            point = sailing[gid].at(passage) if gid in sailing else position(group)
            if point is not None:
                points[gid] = point
        joined = _engage_fleets(state, passing, wars, owners, points)
        for gid in joined:
            if leg := sailing.pop(gid, None):
                groups[gid]["longitude"], groups[gid]["latitude"] = leg.at(passage)
                if not at_end:
                    arrivals.discard(gid)
        committed.update(joined)
        if at_end:
            break
        after = passage.elapsed
    return committed
