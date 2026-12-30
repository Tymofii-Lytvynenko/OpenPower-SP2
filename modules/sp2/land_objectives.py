"""Land objectives after home and allied defense, SDK 1.5.7 sp2_combat_planner.cpp."""

from collections import defaultdict
from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import (
    Point,
    access_costs,
    crossing_graph,
    first_vertex,
    haversine,
)
from sp2.systems.sea_passage import passage_support
from sp2.systems.sp2_movement import settled_passage_support
from sp2.systems.sp2_random_events import real32
from src.shared.state import GameState

Origins = Mapping[int, tuple[int, Point]]


def offensive_opponents(state: GameState, actor: int, enemies: set[int]) -> set[int]:
    # SDK DeclareNewWar (sp2_data_control_layer.cpp:1668–1675) marks all
    # initial attackers as offensive. Later accessions do not prove this.
    wars = state.tables["sp2_wars"]
    required = {
        "war_id", "declared_minute", "is_active", "master_attacking", "master_defending",
        "attacker_wants_peace", "attacking_side", "defending_side",
    }
    if not required <= set(wars.columns) or wars["war_id"].n_unique() != wars.height:
        return set()
    turns = dict(state.globals.get("sp2_scheduled_countries", ()))
    if actor not in turns:
        return set()
    minute = round(turns[actor] * 1440)
    active = set(state.tables["sp2_countries"].filter("activated")["id"])
    opponents = set()
    for war in wars.iter_rows(named=True):
        opponent = war["master_defending"]
        start = war["declared_minute"]
        attacking = war["attacking_side"] or []
        defending = war["defending_side"] or []
        initial = war.get("initial_attackers") or [war["master_attacking"]]
        if (
            war["is_active"] is True and war["attacker_wants_peace"] is False
            and type(start) is int and 0 <= start <= minute <= state.time.total_minutes
            and actor in initial and war["master_attacking"] in initial and set(initial) <= set(attacking)
            and opponent in enemies and opponent in defending and opponent in active
            and not set(attacking).intersection(defending)
        ):
            opponents.add(opponent)
    return opponents


def _reachable(
    state: GameState, origins: Origins, access: set[int], opponent: int, *, crossing: bool = False,
) -> dict[int, set[int]]:
    # Filter once for the entire force before trying expensive movement
    # transactions. The server still selects and validates the exact endpoint.
    territories = state.tables["sp2_territories"].filter(
        pl.col("military_owner_id").is_in(sorted(access | {opponent}))
    )
    nodes = state.tables["sp2_regions"].join(territories.select("id", "military_owner_id"), on="id").filter(
        pl.col("id") > 0, pl.col("node_index") >= 0,
        pl.col("longitude").is_between(-180, 180), pl.col("latitude").is_between(-90, 90),
    )
    points: dict[int, dict[int, Point]] = defaultdict(dict)
    objectives = {}
    for node, region, x, y, owner in nodes.select(
        "node_index", "id", "longitude", "latitude", "military_owner_id"
    ).iter_rows():
        points[region][node] = (x, y)
        if owner == opponent:
            objectives[node] = region
    departures: dict[int, set[int]] = defaultdict(set)
    for group, (region, position) in origins.items():
        if vertices := points.get(region):
            nearest = min((haversine(position, pt), node) for node, pt in vertices.items())[1]
            departures[nearest].add(group)
    if not departures or not objectives:
        return {}
    graph = state.tables["sp2_region_adjacency"]
    allowed = nodes["node_index"].to_list()
    if crossing:
        water = state.tables["sp2_regions"].filter(pl.col("id") == 0)["node_index"].to_list()
        graph = crossing_graph(state, water)
        if graph is None:
            return {}
        allowed.extend(water)
    edges = graph.filter(
        pl.col("source_id").is_in(allowed), pl.col("target_id").is_in(allowed),
        pl.col("distance").is_finite(), pl.col("distance") > 0,
    )
    links = dict(edges.group_by("source_id").agg("target_id").iter_rows())
    # A mainland route does not make an island garrison a candidate.
    reachable: dict[int, set[int]] = defaultdict(set)
    for start, groups in departures.items():
        frontier = [start]
        visited = {start}
        while frontier:
            current = frontier.pop()
            if current in objectives:
                reachable[objectives[current]].update(groups)
            for neighbor in links.get(current, ()):
                if neighbor not in visited:
                    frontier.append(neighbor)
                    visited.add(neighbor)
    return reachable


def crossing_origins(
    state: GameState, actor: int, enemies: set[int], opponent: int, origins: Origins,
) -> dict[int, set[int]]:
    """Only consider moving ships for groups whose directed land search fell short."""
    costs = access_costs(actor, state.tables.get("sp2_treaties"), state.tables["sp2_wars"])
    access = set(costs) - enemies
    land = _reachable(state, origins, access, opponent)
    across = _reachable(state, origins, access, opponent, crossing=True)
    return {rid: groups - land.get(rid, set()) for rid, groups in across.items()}


def _with_crossings(
    state: GameState, actor: int, enemies: set[int], opponent: int, access: set[int],
    origins: Origins, regions: list[int], reachable: dict[int, set[int]],
) -> None:
    if "sp2_shore_links" not in state.tables:
        return
    missing = [rid for rid in regions if len(reachable.get(rid, ())) < len(origins)]
    if not missing:
        return
    # One roster valuation per opponent. Only inspect the much larger
    # water graph when at least one missing route has eligible support.
    support = passage_support(state.tables, actor, set(origins), enemies)
    if not support.positions:
        return
    forecast = settled_passage_support(state, actor, set(origins), enemies, set(support.positions))
    screened, settled = forecast or (set(), support)
    supported = {}
    for rid in missing:
        target = first_vertex(state.tables["sp2_regions"], rid)
        candidates = {
            gid for gid in origins.keys() - reachable.get(rid, set())
            if not isinstance(support.choices(target, gid), str)
            and (gid not in screened or not isinstance(settled.choices(target, gid), str))
        }
        if candidates:
            supported[rid] = candidates
    if not supported:
        return
    groups = set().union(*supported.values())
    departures = {gid: origins[gid] for gid in groups}
    across = _reachable(state, departures, access, opponent, crossing=True)
    for rid, candidates in supported.items():
        if arrivals := candidates & across.get(rid, set()):
            reachable.setdefault(rid, set()).update(arrivals)


def advance_targets(
    state: GameState, actor: int, enemies: set[int], origins: Origins,
    contacts: Mapping[int, set[int]], excluded: set[int],
) -> list[tuple[int, int, set[int]]]:
    """SDK lines 238–249 and 603–662. Retaking home territory already has precedence."""
    if not origins:
        return []
    opponents = offensive_opponents(state, actor, enemies)
    if not opponents:
        return []
    costs = access_costs(actor, state.tables.get("sp2_treaties"), state.tables["sp2_wars"])
    access = set(costs) - enemies
    targets = []
    for opponent in sorted(opponents):
        reachable = _reachable(state, origins, access, opponent)
        regions = state.tables["sp2_territories"].filter(
            ~pl.col("id").is_in(sorted(excluded)), pl.col("military_owner_id") == opponent,
            pl.col("country_id") == opponent, pl.col("population_15_65").is_finite(), pl.col("population_15_65") >= 0,
        )
        _with_crossings(state, actor, enemies, opponent, access, origins, regions["id"].to_list(), reachable)
        for rid, adults in regions.select("id", "population_15_65").iter_rows():
            if not reachable.get(rid):
                continue
            weight = real32(adults)
            if actor in contacts.get(rid, ()):
                weight = real32(weight * 3)
            targets.append((-weight, rid, opponent, reachable[rid]))
    return [(rid, owner, groups) for _, rid, owner, groups in sorted(targets)]
