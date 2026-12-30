"""Read-only globe contacts and live formations shared by the two battle windows."""

import polars as pl
from sp2.systems.battle_orders import side_members
from sp2.systems.land_routes import contact_midpoint, position
from sp2.systems.sp2_military_status import COMBAT_STATUSES
from src.shared.ui_sdk import Snapshot


def _active(state: Snapshot) -> list[dict]:
    arenas = state.tables.get("sp2_combat_arenas")
    if arenas is None or arenas.is_empty():
        return []
    return arenas.filter(
        pl.col("is_active") & (pl.col("arena_id") > 0) & pl.col("arena_id").is_unique()
    ).to_dicts()


def active_arena(state: Snapshot, key: str | None) -> dict | None:
    return next((row for row in _active(state) if str(row["arena_id"]) == key), None)


def battle_markers(state: Snapshot) -> pl.DataFrame:
    arenas = _active(state)
    groups = state.tables.get("sp2_unit_groups")
    if not arenas or groups is None:
        return pl.DataFrame()
    deployed = groups.filter(
        pl.col("region_id").is_in([row["region_id"] for row in arenas])
        & pl.col("status").is_in(sorted(COMBAT_STATUSES))
        & pl.col("group_id").is_unique()
    )
    if "deploy_due_day" in deployed:
        deployed = deployed.filter(pl.col("deploy_due_day").fill_null(0) == 0)
    locations = {}
    fleet_points = {}
    for group in deployed.sort("group_id").iter_rows(named=True):
        point = position(group)
        if point is not None:
            if group["region_id"] == 0:
                fleet_points[group["group_id"]] = (group["owner_id"], point)
            locations.setdefault((group["region_id"], group["owner_id"]), point)
    markers = []
    for arena in arenas:
        region = arena["region_id"]
        sides = [sorted(side_members(arena, side)) for side in ("attacker", "defender")]
        points = [
            next(
                (locations[region, cid] for cid in side if (region, cid) in locations),
                None,
            )
            for side in sides
        ]
        if region == 0:
            members = [fleet_points[gid] for gid in arena.get("fleet_ids") or () if gid in fleet_points]
            points = [next((point for cid, point in members if cid in side), None) for side in sides]
        a, b = points
        if a is None or b is None:
            continue
        # Older regional saves lack the starting point. Only estimate it for display.
        longitude, latitude = position(arena) or contact_midpoint(a, b)
        markers.append(
            {
                "id": str(arena["arena_id"]),
                "region_id": region,
                "attacker_side": sides[0],
                "defender_side": sides[1],
                "round": arena["rounds_resolved"],
                "status": "active",
                "anchor_source": "contact",
                "anchor_latitude": latitude,
                "anchor_longitude": longitude,
            }
        )
    return pl.DataFrame(markers)


def formations(state: Snapshot, arena: dict) -> list[dict]:
    tables = state.tables
    positions = tables.get("sp2_arena_unit_positions")
    groups = tables.get("sp2_unit_groups")
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    if positions is None or groups is None or units is None or designs is None:
        return []
    deployed = groups.filter(
        (pl.col("region_id") == arena["region_id"])
        & pl.col("status").is_in(sorted(COMBAT_STATUSES))
    )
    if "deploy_due_day" in deployed:
        deployed = deployed.filter(pl.col("deploy_due_day").fill_null(0) == 0)
    if arena["region_id"] == 0:
        deployed = deployed.filter(pl.col("group_id").is_in(arena.get("fleet_ids") or []))
    roster = (
        units.join(
            deployed.select("group_id", "owner_id"),
            on=["group_id", "owner_id"],
            how="semi",
        )
        .filter(pl.col("qty") > 0)
        .join(designs.select("design_id", "unit_type_id", "cost"), on="design_id")
        .group_by("owner_id", "unit_type_id")
        .agg(
            pl.col("qty").sum(),
            (pl.col("cost") * pl.col("qty")).sum().alias("value"),
            pl.col("hp").sum() if "hp" in units else pl.lit(None).alias("hp"),
        )
        .rename({"owner_id": "country_id"})
    )
    return (
        positions.filter(pl.col("arena_id") == arena["arena_id"])
        .join(roster, on=["country_id", "unit_type_id"])
        .sort("country_id", "unit_type_id")
        .to_dicts()
    )
