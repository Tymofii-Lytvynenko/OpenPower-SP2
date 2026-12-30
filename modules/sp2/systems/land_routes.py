"""Route over directed map vertices, retaining one stop per region entered."""

from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import pairwise
from math import asin, cos, isfinite, radians, sin, sqrt

import polars as pl
from sp2.authority import known_country
from sp2.systems.treaty_access import (
    TREATY_ALLIANCE,
    TREATY_MILITARY_ACCESS,
    active_allies,
    active_war_pairs,
    transit_partner,
)
from src.shared.state import GameState

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class LandRoute:
    regions: list[int]
    nodes: list[int]
    city: int | None
    return_from: int = 0


def controller_column(territories: pl.DataFrame) -> str:
    # Only abstract scenarios without an occupation field use political ownership.
    return "military_owner_id" if "military_owner_id" in territories else "country_id"


def access_costs(
    actor: int, treaties: pl.DataFrame | None, wars: pl.DataFrame | None
) -> dict[int, int]:
    """SDK sp2_unit_mover.cpp lines 35–45 and 143–180, by military controller."""
    costs = {}
    if treaties is not None:
        for treaty in treaties.iter_rows(named=True):
            kind = treaty.get("treaty_type")
            if not treaty.get("is_active") or kind not in (
                TREATY_ALLIANCE,
                TREATY_MILITARY_ACCESS,
            ):
                continue
            if kind == TREATY_MILITARY_ACCESS:
                partner = transit_partner(treaty, actor)
                if partner is not None:
                    costs[partner] = 2
                continue
            members = treaty.get("side_a_active") or ()
            if actor in members:
                costs.update(dict.fromkeys(members, 2))
    for member, enemy in active_war_pairs(wars):
        if member == actor:
            costs[enemy] = 10
    costs[actor] = 1
    return costs


def can_enter_territory(
    mover_country_id: int,
    territory_owner_id: int,
    treaties_df: pl.DataFrame | None,
    wars_df: pl.DataFrame | None,
) -> tuple[bool, bool]:
    if mover_country_id == territory_owner_id:
        return True, False
    cost = access_costs(mover_country_id, treaties_df, wars_df).get(territory_owner_id)
    return cost is not None, cost == 10


def position(row: dict) -> Point | None:
    lon, lat = row.get("longitude"), row.get("latitude")
    if (
        type(lon) not in (int, float)
        or type(lat) not in (int, float)
        or not isfinite(lon)
        or not isfinite(lat)
        or not -180 <= lon <= 180
        or not -90 <= lat <= 90
    ):
        return None
    return float(lon), float(lat)


def contact_midpoint(a: Point, b: Point) -> Point:
    # Use the shorter longitude arc for contacts straddling the date line.
    dx = (b[0] - a[0] + 180) % 360 - 180
    return (a[0] + dx / 2 + 180) % 360 - 180, (a[1] + b[1]) / 2


def haversine(a: Point, b: Point) -> float:
    # The haversine preserves angular distance order across the date line.
    lon, lat = map(radians, a)
    x, y = map(radians, b)
    return sin((y - lat) / 2) ** 2 + cos(lat) * cos(y) * sin((x - lon) / 2) ** 2


def great_circle_km(a: Point, b: Point) -> float:
    return 2 * 6371.0 * asin(sqrt(min(1.0, haversine(a, b))))


def _nearest_city(origin: Point, rows: list[dict]) -> tuple[Point, int] | None:
    points: dict[int, Point] = {}
    for row in rows:
        point = position(row)
        if point is None or type(row["id"]) is not int or row["id"] in points:
            return None
        points[row["id"]] = point
    city = min(points, key=lambda i: (haversine(origin, points[i]), i))
    return points[city], city


def destination(
    state: GameState, group: dict, region: int
) -> tuple[Point, int | None] | None:
    origin = position(group)
    cities = state.tables.get("sp2_cities")
    if (
        origin is None
        or cities is None
        or not {"id", "region_id", "longitude", "latitude"}.issubset(cities.columns)
    ):
        return None
    candidates = cities.filter(pl.col("region_id") == region)
    if not candidates.is_empty():
        return _nearest_city(origin, candidates.to_dicts())
    center = region_center(state, region)
    return (center, None) if center is not None else None


def region_center(state: GameState, region: int) -> Point | None:
    return first_vertex(state.tables.get("sp2_regions"), region)


def first_vertex(nodes: pl.DataFrame | None, region: int) -> Point | None:
    """SDK GUnitMover::RegionLocation uses the first graph vertex."""
    if nodes is None or not {"id", "node_index", "longitude", "latitude"}.issubset(
        nodes.columns
    ):
        return None
    matches = nodes.filter(pl.col("id") == region).sort("node_index")
    if matches.is_empty():
        return None
    first = matches["node_index"][0]
    if type(first) is not int or first < 0 or (matches.height > 1 and first == matches["node_index"][1]):
        return None
    return position(matches.row(0, named=True))


def shortest_path(
    edges: pl.DataFrame, costs: dict[int, int], start: int, ends: dict[int, tuple[float, int]],
    exit_nodes: set[int] | None = None,
) -> list[int]:
    # Distinct vertices of a region may belong to disconnected components.
    # Collapsing before search would invent crossings between them.
    if not {"source_id", "target_id", "distance"}.issubset(edges.columns):
        return []
    allowed = list(costs)
    traversable = edges.select("source_id", "target_id", "distance").filter(
        pl.col("source_id").is_in(allowed) & pl.col("target_id").is_in(allowed)
    )
    if exit_nodes:
        exits = sorted(exit_nodes)
        traversable = traversable.filter(~pl.col("target_id").is_in(exits) | pl.col("source_id").is_in(exits))
    distances = traversable["distance"]
    if not (distances.dtype.is_float() or distances.dtype.is_integer()):
        return []
    if distances.null_count() or not distances.is_finite().all() or (distances <= 0).any():
        return []
    # Water routes can have over 100,000 links. Keep parallel lists in
    # Polars and materialize only the vertices actually visited by Dijkstra.
    neighbors = traversable.group_by("source_id").agg("target_id", "distance")
    indices = {node: index for index, node in enumerate(neighbors["source_id"])}
    targets, lengths = neighbors["target_id"], neighbors["distance"]

    queue = [(0.0, start)]
    best = {start: 0.0}
    previous: dict[int, int] = {}
    while queue:
        cost, current = heappop(queue)
        if cost != best[current]:
            continue
        if len(ends) == 1 and current in ends:
            break
        index = indices.get(current)
        if index is None:
            continue
        for target, distance in zip(targets[index], lengths[index], strict=True):
            candidate = cost + distance * costs[target]
            if candidate < best.get(target, float("inf")):
                best[target] = candidate
                previous[target] = current
                heappush(queue, (candidate, target))
    # Removal ranks reachable regions geographically, then uses the cheapest
    # legal route to the chosen vertex. Normal orders have one fixed endpoint.
    reached = best.keys() & ends.keys()
    if not reached:
        return []
    path = [min(reached, key=ends.__getitem__)]
    while path[-1] != start:
        path.append(previous[path[-1]])
    return path[::-1]


def overland_roster(state: GameState, actor: int, group_id: int) -> bool:
    units = state.tables.get("sp2_units")
    designs = state.tables.get("sp2_unit_designs")
    kinds = state.tables.get("sp2_unit_type_defs")
    if (
        units is None
        or not {"group_id", "owner_id", "qty", "design_id"}.issubset(units.columns)
        or designs is None
        or not {"design_id", "unit_type_id"}.issubset(designs.columns)
        or kinds is None
        or not {"id", "category"}.issubset(kinds.columns)
    ):
        return False
    members = units.filter((pl.col("group_id") == group_id) & (pl.col("qty") > 0))
    if members.is_empty() or not (members["owner_id"] == actor).fill_null(False).all():
        return False
    categories = (
        members.select("design_id")
        .join(designs.select("design_id", "unit_type_id"), on="design_id", how="left")
        .join(
            kinds.select("id", "category"),
            left_on="unit_type_id",
            right_on="id",
            how="left",
        )
    )
    return (
        categories.height == members.height
        and categories["category"].is_in([0, 1, 2]).fill_null(False).all()
    )


def crossing_graph(state: GameState, water: list[int]) -> pl.DataFrame | None:
    """Use the same directed graph for planning and final movement orders."""
    edges = state.tables["sp2_region_adjacency"]
    shores = state.tables.get("sp2_shore_links")
    columns = ["source_id", "target_id", "distance"]
    if not water or shores is None or shores.is_empty() or not all(set(columns) <= set(t.columns) for t in (edges, shores)):
        return None
    # Never infer a reverse link or bridge an island through a saved fleet
    # deployment point. Unclassified edges cannot grant access to the sea.
    mixed = pl.col("source_id").is_in(water) != pl.col("target_id").is_in(water)
    return pl.concat([
        edges.select(columns).filter(~mixed),
        shores.select(columns).filter(mixed),
    ], how="vertical_relaxed")


def plan_land_route(
    state: GameState, group: dict, target: int, *, rendezvous: Point | None = None,
    withdraw_from: int = 0, consider_escort: bool = False,
) -> LandRoute | None:
    nodes = state.tables.get("sp2_regions")
    edges = state.tables.get("sp2_region_adjacency")
    territories = state.tables["sp2_territories"]
    if nodes is None or edges is None or edges.is_empty():
        return None
    if not {"node_index", "id", "longitude", "latitude"}.issubset(nodes.columns):
        return None
    origin = position(group)
    if origin is None:
        return None
    control = controller_column(territories)
    owners = dict(territories.select("id", control).iter_rows())
    if len(owners) != territories.height:
        return None
    costs = access_costs(
        group["owner_id"],
        state.tables.get("sp2_treaties"),
        state.tables.get("sp2_wars"),
    )
    # SDK sp2_unit_mover.cpp:1647–1665 allows peaceful passage. Assess
    # war before assigning the blocked origin its exit-only routing cost.
    peaceful = 10 not in costs.values()
    target_owner = owners.get(target)
    source = owners.get(group["region_id"])
    return_from = 0
    homes: set[int] = set()
    if withdraw_from:
        if source != withdraw_from or withdraw_from == group["owner_id"]:
            return None
        # The host permits exit only. No third party grants transit and
        # a withdrawal must never be routed through hostile territory.
        costs[withdraw_from] = 2
        homes = active_allies(state.tables.get("sp2_treaties"), group["owner_id"])
        homes.add(group["owner_id"])
        homes.discard(withdraw_from)
    elif target_owner not in costs:
        return None
    elif source is not None and source not in costs and costs[target_owner] != 10 and known_country(state, source):
        # SDK sp2_unit_mover.cpp:1849–1864 reconnects a blocked origin at
        # enemy cost. Limit this exception to departure toward a peaceful
        # destination and never use it to enter the host again.
        return_from = source
        costs[source] = 10

    ids = nodes["node_index"]
    if not ids.dtype.is_integer() or ids.null_count() or (ids < 0).any() or ids.n_unique() != nodes.height:
        return None
    # Validate vertex IDs globally, then visit coordinates only for regions
    # the order may traverse. Foreign regions cannot open a route by omission.
    traversable = [
        region for region, owner in owners.items()
        if region and owner and owner in costs
        and (costs[owner] != 10 or owner == return_from or (not withdraw_from and owner == target_owner))
    ]
    weights: dict[int, int] = {}
    starts: list[tuple[float, int]] = []
    points: dict[int, dict[int, Point]] = defaultdict(dict)
    exit_nodes: set[int] = set()
    for node, region, lon, lat in nodes.filter(pl.col("id").is_in(traversable)).select(
        "node_index", "id", "longitude", "latitude"
    ).iter_rows():
        owner = owners[region]
        if not (
            isinstance(lon, (int, float))
            and isinstance(lat, (int, float))
            and -180 <= lon <= 180
            and -90 <= lat <= 90
        ):
            return None
        weights[node] = costs[owner]
        # A rendezvous within one region can still involve disconnected islands.
        if region == group["region_id"]:
            starts.append((haversine(origin, (lon, lat)), node))
        if owner == (withdraw_from or return_from):
            exit_nodes.add(node)
        if owner in homes or region == target:
            points[region][node] = (lon, lat)
    if not starts or not points:
        return None
    ends: dict[int, tuple[float, int]] = {}
    cities: dict[int, int | None] = {}
    by_region: dict[int, list[dict]] = defaultdict(list)
    if withdraw_from:
        # A large alliance can offer thousands of destinations. Group cities
        # once to keep the search linear in the number of candidate cities.
        table = state.tables.get("sp2_cities")
        if table is None or not {"id", "region_id", "longitude", "latitude"} <= set(table.columns):
            return None
        for row in table.filter(pl.col("region_id").is_in(list(points))).select(
            "id", "region_id", "longitude", "latitude"
        ).iter_rows(named=True):
            by_region[row["region_id"]].append(row)
    for region, vertices in points.items():
        center = vertices[min(vertices)]
        if withdraw_from:
            final = _nearest_city(origin, by_region[region]) if region in by_region else (center, None)
        else:
            final = (rendezvous, None) if rendezvous is not None else destination(state, group, region)
        if final is None:
            continue
        node = min(vertices, key=lambda n: (haversine(final[0], vertices[n]), n))
        ends[node] = (haversine(origin, center), region)
        cities[node] = final[1]
    if not ends:
        return None
    start = min(starts)[1]
    path = shortest_path(edges, weights, start, ends, exit_nodes)
    if not path and (peaceful or consider_escort):
        water = nodes.filter(pl.col("id") == 0)["node_index"].to_list()
        graph = crossing_graph(state, water)
        if graph is not None:
            path = shortest_path(graph, weights | dict.fromkeys(water, 1), start, ends, exit_nodes)
    if not path:
        return None
    regions = dict(nodes.filter(pl.col("node_index").is_in(path)).select("node_index", "id").iter_rows())
    # Retain every water vertex for timing, and one stop per land region.
    stops = [a for a, b in pairwise(path) if regions[a] == 0 or regions[a] != regions[b]]
    stops = stops[1:] + [path[-1]]
    return LandRoute([regions[node] for node in stops], stops, cities[path[-1]], return_from)
