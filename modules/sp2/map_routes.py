"""Project active SP2 unit-group movement paths into public MapRoute overlays."""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.country_labels import country_label
from sp2.systems.offshore import BOMBARD_REGION
from sp2.systems.sp2_group_merge import MERGE_WITH
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_PARKED,
)
from sp2.systems.treaty_access import active_allies, active_war_pairs
from src.shared.ui_sdk import MapRoute, Snapshot

_REQUIRED_GROUP_COLS = {
    "group_id",
    "owner_id",
    "longitude",
    "latitude",
    "status",
    "path_waypoints",
}


def _valid_geo(lon: object, lat: object) -> tuple[float, float] | None:
    if (
        isinstance(lon, (int, float))
        and not isinstance(lon, bool)
        and isinstance(lat, (int, float))
        and not isinstance(lat, bool)
        and isfinite(lon)
        and isfinite(lat)
        and -180.0 <= lon <= 180.0
        and -90.0 <= lat <= 90.0
    ):
        return float(lon), float(lat)
    return None


def _build_region_lookups(
    state: Snapshot,
) -> tuple[dict[int, tuple[float, float]], dict[int, tuple[float, float]]]:
    regions = state.tables.get("sp2_regions")
    if regions is None or not {"id", "longitude", "latitude"}.issubset(regions.columns):
        return {}, {}
    by_region: dict[int, tuple[float, float]] = {}
    by_node: dict[int, tuple[float, float]] = {}
    has_node = "node_index" in regions.columns
    ids = cast(list[int | None], regions["id"].to_list())
    lons = cast(list[float | None], regions["longitude"].to_list())
    lats = cast(list[float | None], regions["latitude"].to_list())
    nodes = (
        cast(list[int | None], regions["node_index"].to_list())
        if has_node
        else [None] * len(ids)
    )
    for rid, node, lon, lat in zip(ids, nodes, lons, lats, strict=True):
        pt = _valid_geo(lon, lat)
        if pt is None:
            continue
        if type(rid) is int and rid > 0 and rid not in by_region:
            by_region[rid] = pt
        if type(node) is int and node >= 0 and node not in by_node:
            by_node[node] = pt
    return by_region, by_node


def _city_point(state: Snapshot, city_id: object) -> tuple[float, float] | None:
    if type(city_id) is not int or city_id <= 0:
        return None
    cities = state.tables.get("sp2_cities")
    if cities is None or not {"id", "longitude", "latitude"}.issubset(cities.columns):
        return None
    matches = cities.filter(pl.col("id") == city_id).select("longitude", "latitude")
    if matches.height != 1:
        return None
    lon = cast(list[float | None], matches["longitude"].to_list())[0]
    lat = cast(list[float | None], matches["latitude"].to_list())[0]
    return _valid_geo(lon, lat)


def _terminal_override(
    state: Snapshot, row: Mapping[str, object]
) -> tuple[float, float] | None:
    action = row.get("action_at_dest")
    if action == MERGE_WITH:
        point = _valid_geo(row.get("merge_longitude"), row.get("merge_latitude"))
        if point is not None:
            return point
    attack_cid = row.get("attack_country_id")
    if type(attack_cid) is int and attack_cid > 0:
        point = _valid_geo(row.get("attack_longitude"), row.get("attack_latitude"))
        if point is not None:
            return point
    return _city_point(state, row.get("move_city_id"))


def _resolve_waypoints(
    state: Snapshot,
    row: Mapping[str, object],
    by_region: Mapping[int, tuple[float, float]],
    by_node: Mapping[int, tuple[float, float]],
) -> tuple[tuple[float, float], ...]:
    origin = _valid_geo(row.get("longitude"), row.get("latitude"))
    if origin is None:
        return ()
    raw_regions = cast(list[int] | None, row.get("path_waypoints")) or []
    if not raw_regions:
        return ()
    raw_nodes = cast(list[int] | None, row.get("path_node_ids")) or []
    use_nodes = len(raw_nodes) == len(raw_regions)
    points: list[tuple[float, float]] = [origin]
    last_index = len(raw_regions) - 1
    terminal = _terminal_override(state, row)

    for index, region_id in enumerate(raw_regions):
        point: tuple[float, float] | None = None
        if index == last_index and terminal is not None:
            point = terminal
        elif use_nodes:
            point = by_node.get(raw_nodes[index])
        if point is None and region_id > 0:
            point = by_region.get(region_id)
        if point is not None and point != points[-1]:
            points.append(point)
    return tuple(points)


def _affiliation(
    owner_id: int,
    player_id: int | None,
    allies: set[int],
    enemies: set[int],
) -> str:
    if player_id is not None and owner_id == player_id:
        return "own"
    if owner_id in enemies:
        return "hostile"
    if owner_id in allies:
        return "allied"
    return "neutral"


def _labels(row: Mapping[str, object]) -> tuple[str, str]:
    action_at_dest = row.get("action_at_dest")
    attack_cid = row.get("attack_country_id")
    status = row.get("status")
    if (type(attack_cid) is int and attack_cid > 0) or status == STATUS_ATTACKING:
        action = "Attack"
    elif action_at_dest == MERGE_WITH:
        action = "Merge"
    elif action_at_dest == BOMBARD_REGION:
        action = "Bombard"
    else:
        action = "Move"
    status_label = (
        "Preparing" if status in (STATUS_PARKED, STATUS_FORTIFIED) else "In transit"
    )
    return action, status_label


def selected_group_routes(
    state: Snapshot, selected_unit_ids: frozenset[str]
) -> tuple[MapRoute, ...]:
    """Build geographic movement overlays for currently selected moving SP2 groups."""
    if not selected_unit_ids:
        return ()
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or not _REQUIRED_GROUP_COLS.issubset(groups.columns):
        return ()
    group_ids = sorted(int(uid) for uid in selected_unit_ids if uid.isdecimal())
    if not group_ids:
        return ()
    subset = groups.filter(pl.col("group_id").is_in(group_ids)).sort("group_id")
    if subset.is_empty():
        return ()

    raw_player = state.globals.get("sp2_player_country_id")
    player = raw_player if type(raw_player) is int and raw_player > 0 else None
    allies = (
        active_allies(state.tables.get("sp2_treaties"), player)
        if player is not None
        else set()
    )
    enemies = (
        {
            other
            for left, other in active_war_pairs(state.tables.get("sp2_wars"))
            if left == player
        }
        if player is not None
        else set()
    )
    by_region, by_node = _build_region_lookups(state)
    routes: list[MapRoute] = []
    for row in subset.iter_rows(named=True):
        waypoints = _resolve_waypoints(state, row, by_region, by_node)
        if len(waypoints) < 2:
            continue
        owner_id = cast(int, row["owner_id"])
        group_id = cast(int, row["group_id"])
        action_label, status_label = _labels(row)
        routes.append(
            MapRoute(
                unit_id=str(group_id),
                owner=country_label(state, owner_id),
                affiliation=_affiliation(owner_id, player, allies, enemies),
                action_label=action_label,
                status_label=status_label,
                waypoints=waypoints,
            )
        )
    return tuple(routes)
