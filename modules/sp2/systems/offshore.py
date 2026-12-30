"""Route eligibility for the original Earth menu's offshore order."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_attack import attack_blocker
from sp2.systems.land_routes import Point, haversine, position
from sp2.systems.naval_routes import fleet_engagements, naval_rosters
from sp2.systems.sp2_combat_tables import OFFSHORE_BOMBARDMENT_UNIT_TYPES
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
)
from sp2.systems.treaty_access import active_war_pairs

Tables = Mapping[str, pl.DataFrame]

# SDK 1.5.7 sp2_constants.h:603.
BOMBARD_REGION = 4


def capable_fleets(tables: Tables, actor: int) -> set[int]:
    groups = tables.get("sp2_unit_groups")
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    if (
        groups is None or not {"group_id", "owner_id", "region_id", "status"} <= set(groups.columns)
        or units is None or not {"group_id", "owner_id", "design_id", "qty"} <= set(units.columns)
        or designs is None or not {"design_id", "unit_type_id"} <= set(designs.columns)
    ):
        return set()
    available = groups.filter(
        pl.col("group_id").is_unique(), pl.col("owner_id") == actor, pl.col("region_id") == 0,
        pl.col("status").is_in([STATUS_READY, STATUS_FORTIFIED, STATUS_PARKED, STATUS_MOVING]),
    )
    if "deploy_due_day" in available:
        available = available.filter(pl.col("deploy_due_day").fill_null(0) == 0)
    capable = designs.filter(
        pl.col("design_id").is_unique(), pl.col("unit_type_id").is_in(sorted(OFFSHORE_BOMBARDMENT_UNIT_TYPES))
    )["design_id"]
    ids = units.filter(
        pl.col("group_id").is_in(available["group_id"].implode()),
        pl.col("design_id").is_in(capable.implode()), pl.col("qty") > 0, pl.col("owner_id") == actor,
    )["group_id"].unique().to_list()
    busy = fleet_engagements(tables)
    return {gid for gid, owner in naval_rosters(tables, ids) if actor == owner and gid not in busy}


def offshore_points(tables: Tables, region: int) -> tuple[Point, ...]:
    sites = tables.get("sp2_bombardment_points")
    if sites is None or not {"region_id", "longitude", "latitude"} <= set(sites.columns):
        return ()
    return tuple(
        point for row in sites.filter(pl.col("region_id") == region).iter_rows(named=True)
        if (point := position(row)) is not None
    )


def offshore_target(
    tables: Tables, actor: int, group: int, region: int, enemy: int
) -> Point | str:
    territories = tables.get("sp2_territories")
    if not region or territories is None or not {"id", "country_id"} <= set(territories.columns):
        return "Select a foreign coastal region"
    match = territories.filter(pl.col("id") == region)
    if match.height != 1 or not enemy or match["country_id"].item() != enemy:
        return "Political control changed"
    # Do not redirect an explicit order to a third-party occupation force.
    if reason := attack_blocker(tables, actor, region, enemy, 0):
        return reason
    if (actor, enemy) not in active_war_pairs(tables.get("sp2_wars")):
        country = tables["sp2_countries"].filter(pl.col("id") == actor)
        if "gvt_type" not in country or country["gvt_type"].item() in (None, 1):
            return "Government cannot declare war"
    points = offshore_points(tables, region)
    if not points:
        return "No offshore position for this region"
    if group not in capable_fleets(tables, actor):
        return "Select an available fleet with a destroyer or aircraft carrier"
    source = tables["sp2_unit_groups"].filter(pl.col("group_id") == group).row(0, named=True)
    if source.get("bombard_region_id") == region and source.get("attack_country_id") == enemy:
        return "Fleet already assigned to this region"
    origin = position(source)
    if origin is None:
        return "Unknown fleet position"
    # SDK sp2_data_control_layer.cpp:8130–8144 uses an unavailable random
    # picker. Prefer the closest verified site and break ties by file order.
    return min(points, key=lambda point: haversine(origin, point))
