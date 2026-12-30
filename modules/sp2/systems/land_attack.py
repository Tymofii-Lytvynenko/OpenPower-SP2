"""Validate the military controller named by an explicit or confirmed order."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import can_enter_territory, controller_column, position
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.sp2_military_status import can_participate

# SDK sp2_constants.h:601 and sp2_unit_mover.cpp:1581–1617.
ATTACK = 1


def controller(tables: Mapping[str, pl.DataFrame], region: int) -> int | None:
    regions = tables.get("sp2_territories")
    if (
        regions is None
        or "id" not in regions
        or controller_column(regions) not in regions
    ):
        return None
    rows = regions.filter(pl.col("id") == region)
    if rows.height != 1:
        return None
    value = rows[controller_column(regions)].item()
    return value if type(value) is int and value > 0 else None


def attack_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, region: int, enemy: int, marker: int
) -> str | None:
    # The decision is bound to the displayed country. Never redirect a
    # declaration to another controller after a change of occupation.
    if not enemy or actor == enemy or (
        controller(tables, region) != enemy if region else not marker
    ):
        return "Attack destination or military controller changed"
    countries = tables.get("sp2_countries")
    if countries is None or "id" not in countries:
        return "Missing countries"
    for cid in (actor, enemy):
        country = countries.filter(pl.col("id") == cid)
        if country.height != 1 or (
            "activated" in country and not country["activated"].item()
        ):
            return "Unknown or inactive country"
    allowed, hostile = can_enter_territory(
        actor, enemy, tables.get("sp2_treaties"), tables.get("sp2_wars")
    )
    if allowed and not hostile:
        return "Military access or alliance is in force"
    if marker:
        groups = tables.get("sp2_unit_groups")
        if groups is None or "group_id" not in groups:
            return "Missing groups"
        matches = groups.filter(pl.col("group_id") == marker)
        group = matches.row(0, named=True) if matches.height == 1 else {}
        if (
            group.get("owner_id") != enemy
            or group.get("region_id") != region
            or not can_participate(group)
            or position(group) is None
        ):
            return "Target group is no longer at the selected destination"
        if not region and (marker, enemy) not in naval_rosters(tables, [marker]):
            return "Select a deployed fleet"
    return None
