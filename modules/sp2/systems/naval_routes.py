"""Fleet navigation over directed water vertices from the installed region graph."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import Point, haversine, position, shortest_path
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL

Tables = Mapping[str, pl.DataFrame]

# SDK sp2_unit_mover.cpp:232 scales MilitarySpeed by 0.25. Its implementation
# is unavailable, so use the existing abstract travel step as the baseline.
NAVAL_STEP_FACTOR = 4.0


def fleet_engagements(tables: Tables) -> dict[int, int]:
    arenas = tables.get("sp2_combat_arenas")
    if arenas is None:
        return {}
    return {
        gid: arena["arena_id"] for arena in arenas.iter_rows(named=True)
        if arena["is_active"] and arena["region_id"] == 0
        for gid in arena.get("fleet_ids") or ()
    }


def near_contact(a: Point, b: Point) -> bool:
    # SDK sp2_constants.h:714 and sp2_unit_mover.cpp:937–973 use squared
    # coordinate distance. Treat the date line as a single meridian.
    dx = (a[0] - b[0] + 180) % 360 - 180
    return dx * dx + (a[1] - b[1]) ** 2 <= 0.25**2


def naval_rosters(tables: Tables, group_ids: list[int]) -> set[tuple[int, int]]:
    """Only living, unambiguous, exclusively naval groups can use water routes."""
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    types = tables.get("sp2_unit_type_defs")
    if (
        not group_ids or units is None or designs is None or types is None
        or not {"group_id", "owner_id", "design_id", "qty"} <= set(units.columns)
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
        or not {"id", "category"} <= set(types.columns)
    ):
        return set()
    naval_types = types.filter(
        pl.col("id").is_unique(), pl.col("category") == UNIT_CATEGORY_NAVAL
    )["id"]
    naval_designs = designs.filter(
        pl.col("design_id").is_unique(), pl.col("unit_type_id").is_in(naval_types.implode())
    )["design_id"]
    eligible = (
        units.filter(pl.col("group_id").is_in(group_ids), pl.col("qty") > 0)
        .group_by("group_id")
        .agg(
            pl.col("owner_id").first(),
            pl.col("owner_id").n_unique().alias("owners"),
            pl.col("design_id").is_in(naval_designs.implode()).fill_null(False).all().alias("naval"),
        )
        .filter(pl.col("naval") & (pl.col("owners") == 1))
    )
    return set(eligible.select("group_id", "owner_id").iter_rows())


def _water(tables: Tables) -> pl.DataFrame | None:
    nodes = tables.get("sp2_regions")
    if nodes is None or not {"node_index", "id", "longitude", "latitude"} <= set(nodes.columns):
        return None
    return nodes.filter(
        (pl.col("id") == 0) & pl.col("node_index").is_unique() & (pl.col("node_index") >= 0)
        & pl.col("longitude").is_between(-180, 180) & pl.col("latitude").is_between(-90, 90)
    )


def coastal_sites(tables: Tables, actors: list[int]) -> pl.DataFrame:
    """One verified sea vertex per controlled home region in SDK region order."""
    nodes = tables.get("sp2_regions")
    territories = tables.get("sp2_territories")
    water = _water(tables)
    if (
        water is None or nodes is None or "coastal_node" not in nodes or territories is None
        or not {"id", "country_id", "military_owner_id"} <= set(territories.columns)
    ):
        return pl.DataFrame(schema={
            "country_id": pl.Int64, "id": pl.Int64, "coastal_node": pl.Int64,
            "longitude": pl.Float64, "latitude": pl.Float64,
        })
    # Several regions may lead to the same vertex. Retain their separate
    # entries for the per-region draw in sp2_ai.cpp:1397,1463–1473.
    coast = nodes.filter(pl.col("id") > 0).select("id", "coastal_node").unique()
    if coast.schema["coastal_node"] == pl.Null:
        coast = coast.with_columns(pl.col("coastal_node").cast(water.schema["node_index"]))
    return (
        territories.filter(
            pl.col("id").is_unique(), pl.col("country_id").is_in(actors),
            pl.col("country_id") == pl.col("military_owner_id"),
        )
        .select("country_id", "id")
        .join(coast.filter(pl.col("id").is_unique()), on="id")
        .join(water.select("node_index", "longitude", "latitude"), left_on="coastal_node", right_on="node_index")
        .sort("country_id", "id")
    )


def nearest_water(tables: Tables, point: Point) -> int | None:
    water = _water(tables)
    if water is None or water.is_empty() or position({"longitude": point[0], "latitude": point[1]}) is None:
        return None
    return min(
        (haversine(point, (lon, lat)), node)
        for node, lon, lat in water.select("node_index", "longitude", "latitude").iter_rows()
    )[1]


def plan_naval_route(tables: Tables, group: dict, target: int, *, rendezvous: bool = False) -> list[int]:
    """Choose the nearest origin and follow water-only links, never a transit across land."""
    edges = tables.get("sp2_region_adjacency")
    water = _water(tables)
    origin = position(group)
    if (
        type(target) is not int or origin is None or group.get("region_id") != 0
        or edges is None or edges.is_empty() or water is None
        or (group["group_id"], group["owner_id"]) not in naval_rosters(tables, [group["group_id"]])
    ):
        return []
    costs = dict.fromkeys(water["node_index"], 1)
    if target not in costs:
        return []
    start = nearest_water(tables, origin)
    if start is None:
        return []
    if start == target:
        end = water.filter(pl.col("node_index") == target).row(0, named=True)
        return [] if not rendezvous and position(end) == origin else [target]
    # SDK sp2_unit_mover.cpp:103–128,1832–1899 uses distance with unit water cost.
    path = shortest_path(edges, costs, start, {target: (0.0, target)})
    return path[1:]
