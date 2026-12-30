"""Server checks for wartime water links, SDK sp2_unit_mover.cpp:1667–1756."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from math import fsum, isfinite

import polars as pl
from sp2.systems.land_routes import Point, first_vertex, great_circle_km, position
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.offshore import capable_fleets
from sp2.systems.sp2_combat_tables import OFFSHORE_BOMBARDMENT_UNIT_TYPES
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
)

Tables = Mapping[str, pl.DataFrame]
SUPPORT_RANGE_KM = 750.0
SEPARATION_KM = 1500.0
NO_SUPPORT = "Water route needs a destroyer or carrier within 750 km of the destination"
TOO_CLOSE = "No supporting fleet is more than 1,500 km from a hostile fleet"
INSUFFICIENT = "Group value exceeds available naval support for this route"


def _opponents(tables: Tables, enemies: set[int]) -> list[Point] | None:
    groups = tables["sp2_unit_groups"].filter(
        pl.col("region_id") == 0, pl.col("owner_id").is_in(sorted(enemies)),
        pl.col("status").is_in([STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED, STATUS_MOVING, STATUS_ATTACKING]),
    )
    if "deploy_due_day" in groups:
        groups = groups.filter(pl.col("deploy_due_day").fill_null(0) == 0)
    fleets = naval_rosters(tables, groups["group_id"].to_list())
    points = []
    for row in groups.iter_rows(named=True):
        if (row["group_id"], row["owner_id"]) in fleets:
            point = position(row)
            if point is None:
                return None
            points.append(point)
    return points


def _values(tables: Tables, groups: set[int], fleets: set[int]) -> tuple[dict[int, float], dict[int, float]]:
    designs = tables["sp2_unit_designs"]
    if "cost" not in designs:
        return {}, {}
    priced = tables["sp2_units"].filter(
        pl.col("group_id").is_in(sorted(groups | fleets)), pl.col("qty") > 0,
    ).join(
        designs.filter(pl.col("design_id").is_unique()).select("design_id", "unit_type_id", "cost"),
        on="design_id", how="left",
    )
    valid = (pl.col("cost").is_finite() & (pl.col("cost") > 0)).fill_null(False)
    # GUnitGroup::Value is unavailable. Keep the ledger's quantity weighting
    # and reject the entire group if any living record lacks a price.
    cargo = priced.filter(pl.col("group_id").is_in(sorted(groups))).group_by("group_id").agg(
        valid.all().alias("valid"), (pl.col("qty") * pl.col("cost").cast(pl.Float64)).alias("values"),
    ).filter("valid")
    # SDK adds one design cost per supporting record, without a multiplier.
    support = priced.filter(
        pl.col("group_id").is_in(sorted(fleets)), valid,
        pl.col("unit_type_id").is_in(sorted(OFFSHORE_BOMBARDMENT_UNIT_TYPES)),
    ).group_by("group_id").agg(pl.col("cost"))
    return (
        {gid: fsum(values) for gid, _, values in cargo.iter_rows()},
        {gid: fsum(costs) for gid, costs in support.iter_rows()},
    )


@dataclass(frozen=True, slots=True)
class PassageSupport:
    """A single decision's fleet and roster evidence. Never retained across commands."""

    positions: dict[int, Point]
    opponents: list[Point] | None
    values: dict[int, float]
    prices: dict[int, float]
    limits: dict[int, float]

    def at(self, positions: dict[int, Point]) -> "PassageSupport":
        """Reuse this review's rosters while testing alternative friendly positions."""
        # The SDK tests every pair, despite its comment about the closest ship.
        limits = {
            gid: self.prices.get(gid, 0.0) for gid, point in positions.items()
            if any(great_circle_km(point, other) > SEPARATION_KM for other in self.opponents or ())
        }
        return PassageSupport(positions, self.opponents, self.values, self.prices, limits)

    def choices(self, target: Point | None, group: int) -> tuple[int, ...] | str:
        if target is None:
            return NO_SUPPORT
        nearby = tuple(
            gid for gid, point in self.positions.items() if great_circle_km(point, target) <= SUPPORT_RANGE_KM
        )
        if not nearby:
            return NO_SUPPORT
        if self.opponents is None:
            return "Hostile fleet position unavailable"
        if not self.opponents:
            return nearby
        eligible = [gid for gid in nearby if gid in self.limits]
        if not eligible:
            return TOO_CLOSE
        value = self.values.get(group, 0.0)
        if not isfinite(value) or value <= 0:
            return INSUFFICIENT
        return tuple(gid for gid in eligible if self.limits[gid] >= value) or INSUFFICIENT


def passage_support(
    tables: Tables, actor: int, groups: set[int], enemies: set[int],
    *, locate_own: Callable[[dict], Point | None] = position,
) -> PassageSupport:
    capable = capable_fleets(tables, actor)
    if not capable:
        return PassageSupport({}, None, {}, {}, {})
    ships = tables["sp2_unit_groups"].filter(pl.col("group_id").is_in(sorted(capable))).sort("group_id")
    positions = {
        row["group_id"]: point for row in ships.iter_rows(named=True) if (point := locate_own(row)) is not None
    }
    opponents = _opponents(tables, enemies)
    if not opponents:
        return PassageSupport(positions, opponents, {}, {}, {})
    cargo, prices = _values(tables, groups, set(positions))
    return PassageSupport(positions, opponents, cargo, prices, {}).at(positions)


def passage_blocker(tables: Tables, actor: int, group: int, region: int, enemies: set[int]) -> str | None:
    """Require an eligible fleet at the final destination, even for a friendly order."""
    target = first_vertex(tables.get("sp2_regions"), region)
    choices = passage_support(tables, actor, {group}, enemies).choices(target, group)
    return choices if isinstance(choices, str) else None
