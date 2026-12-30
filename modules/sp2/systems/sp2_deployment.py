"""Field deployment from the permanent reserve group, SDK 1.5.7 GUnitMover."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import cast

import polars as pl
from sp2.capital_location import REGION_CAPITAL, capital_position
from sp2.systems.land_routes import (
    Point,
    great_circle_km,
    haversine,
    overland_roster,
    position,
)
from sp2.systems.naval_routes import (
    coastal_sites,
    fleet_engagements,
    naval_rosters,
    nearest_water,
)
from sp2.systems.roster_costs import roster_before, sync_upkeep, transfer_upkeep
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL, UNIT_CATEGORY_NUCLEAR
from sp2.systems.sp2_group_merge import can_receive
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY_TO_DEPLOY
from sp2.systems.sp2_production_and_market import reserve_group_id
from sp2.systems.ssbn_missiles import create_missiles_for_submarine
from sp2.systems.strategic_reserve import inventory_blocker, transfer_to_inventory
from src.shared.state import GameState

RESERVE = STATUS_READY_TO_DEPLOY
DEPLOYING = STATUS_DEPLOYING


def _one(tables: Mapping[str, pl.DataFrame], name: str, key: str, value: int):
    table = tables.get(name)
    if table is None or key not in table or not value:
        return {}
    selected = table.filter(pl.col(key) == value)
    return selected.row(0, named=True) if selected.height == 1 else {}


def _controlled(tables: Mapping[str, pl.DataFrame], actor: int, region: int) -> bool:
    territory = _one(tables, "sp2_territories", "id", region)
    return actor == territory.get("country_id") == territory.get("military_owner_id")


@dataclass(frozen=True, slots=True)
class ReserveOrigin:
    capital: Point
    region: int
    kind: int
    naval: bool


def _capital_site(
    tables: Mapping[str, pl.DataFrame], actor: int
) -> tuple[Point, int] | str:
    country = _one(tables, "sp2_countries", "id", actor)
    capital = country.get("capital_id")
    if type(capital) is int and capital & REGION_CAPITAL:
        # A country without cities can retain a regional capital after
        # territorial transfers. The bare flag means it has no capital.
        region = capital ^ REGION_CAPITAL
        point = capital_position(tables, capital)
    else:
        city = _one(tables, "sp2_cities", "id", capital)
        region = city.get("region_id", 0)
        point = position(city)
    if not region or not _controlled(tables, actor, region):
        return "Capital is missing or outside national control"
    if point is None:
        return "Invalid capital coordinates"
    return point, region


def reserve_origin(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    unit_id: int,
    *,
    nuclear: bool = False,
) -> ReserveOrigin | str:
    unit = _one(tables, "sp2_units", "unit_id", unit_id)
    if (
        unit.get("owner_id") != actor
        or type(unit.get("qty")) is not int
        or unit["qty"] <= 0
    ):
        return "Missing or foreign unit"
    reserve = reserve_group_id(tables, actor)
    if reserve is None or unit.get("group_id") != reserve:
        return "Unit is not in a unique permanent reserve"
    design = _one(tables, "sp2_unit_designs", "design_id", unit["design_id"])
    definition = _one(tables, "sp2_unit_type_defs", "id", design.get("unit_type_id", 0))
    category = definition.get("category")
    if category == UNIT_CATEGORY_NUCLEAR and definition["id"] == 20:
        if nuclear is not True:
            return "Strategic deployment disabled"
        if error := inventory_blocker(tables, actor, unit_id, unit["qty"]):
            return error
    elif category not in (0, 1, 2, UNIT_CATEGORY_NAVAL) or definition.get("id") == 20:
        return "Unsupported reserve type"
    training = tables.get("sp2_training_queue")
    if (
        training is not None
        and not training.is_empty()
        and unit_id in training["unit_id"]
    ):
        return "Unit is training"
    resolved = _capital_site(tables, actor)
    if isinstance(resolved, str):
        return resolved
    point, region = resolved
    return ReserveOrigin(
        point, region, definition["id"], category == UNIT_CATEGORY_NAVAL
    )


def capital_destination(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    unit_id: int,
    *,
    nuclear: bool = True,
) -> ReserveOrigin | str:
    origin = reserve_origin(tables, actor, unit_id, nuclear=nuclear)
    if isinstance(origin, ReserveOrigin) and origin.naval:
        return "Choose water for naval units"
    return origin


def nearest_site(
    tables: Mapping[str, pl.DataFrame], region: int, point: Point
) -> int | None:
    if region == 0:
        return nearest_water(tables, point)
    nodes = tables.get("sp2_regions")
    if nodes is None or not {"node_index", "id", "longitude", "latitude"} <= set(
        nodes.columns
    ):
        return None
    candidates = nodes.filter(pl.col("id") == region, pl.col("node_index") >= 0)
    choices = (
        (haversine(point, site), row["node_index"])
        for row in candidates.iter_rows(named=True)
        if (site := position(row)) is not None
    )
    return min(choices, default=(0.0, None))[1]


def _site(
    tables: Mapping[str, pl.DataFrame], actor: int, region: int, node: int
) -> Point | None:
    nodes = tables.get("sp2_regions")
    if nodes is None or not {"node_index", "id", "longitude", "latitude"} <= set(
        nodes.columns
    ):
        return None
    match = nodes.filter(pl.col("node_index") == node)
    if match.height != 1 or match["id"].item() != region:
        return None
    if region:
        allowed = _controlled(tables, actor, region)
    else:
        # The SDK's player drop predicate is compiled. Only accept sites
        # evidenced by the installed graph beside a controlled home coast.
        allowed = node in coastal_sites(tables, [actor])["coastal_node"]
    return position(match.row(0, named=True)) if allowed else None


def map_destination(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    unit_id: int,
    region: int,
    node: int | None,
    *,
    nuclear: bool = True,
) -> tuple[Point, ReserveOrigin] | str:
    if type(node) is not int or node < 0:
        return "Missing map waypoint"
    origin = reserve_origin(tables, actor, unit_id, nuclear=nuclear)
    if isinstance(origin, str):
        return origin
    if origin.naval != (region == 0):
        return "Choose water for naval units and land for other units"
    point = _site(tables, actor, region, node)
    if point is None:
        return (
            "Choose a controlled home region"
            if region
            else "Choose water next to a controlled home coast"
        )
    return point, origin


def deploy_reserve(
    state: GameState,
    actor: int,
    unit_id: int,
    *,
    region: int | None = None,
    node: int | None = None,
) -> str | None:
    nuclear = state.globals.get("sp2_nuclear_allowed", True) is not False
    if region is None:
        origin = capital_destination(state.tables, actor, unit_id, nuclear=nuclear)
        if isinstance(origin, str):
            return origin
        region, point = origin.region, origin.capital
    else:
        site = map_destination(
            state.tables, actor, unit_id, region, node, nuclear=nuclear
        )
        if isinstance(site, str):
            return site
        point, origin = site
    if origin.kind == 20:
        return transfer_to_inventory(state, actor, unit_id, region, point)
    start_deployment(state, actor, unit_id, region, point, origin.capital, node=node)
    return None


def start_deployment(
    state: GameState,
    actor: int,
    unit_id: int,
    region: int,
    point: Point,
    capital: Point,
    *,
    node: int | None = None,
    fleet_id: int | None = None,
) -> None:
    """Commit a validated reserve transfer with the server's travel deadline."""
    groups = state.tables["sp2_unit_groups"]
    units = state.tables["sp2_units"]
    before = roster_before(state)
    reserve_id = units.filter(pl.col("unit_id") == unit_id)["group_id"].item()
    next_id = int(groups["group_id"].max()) + 1
    if "deploy_due_day" not in groups:
        groups = groups.with_columns(pl.lit(0.0).alias("deploy_due_day"))
    # GUnitMover::DeployUnit uses 1 + distance from the capital / 2000 km.
    distance_km = great_circle_km(capital, point)
    day = state.globals.get("sp2_game_time_days", state.time.total_minutes / 1440.0)
    group = groups.filter(pl.col("group_id") == reserve_id).with_columns(
        group_id=pl.lit(next_id, dtype=groups.schema["group_id"]),
        status=pl.lit(DEPLOYING, dtype=groups.schema["status"]),
        region_id=pl.lit(region, dtype=groups.schema["region_id"]),
        longitude=pl.lit(point[0]),
        latitude=pl.lit(point[1]),
        deploy_due_day=pl.lit(day + 1.0 + distance_km / 2000.0),
    )
    if node is not None:
        group = group.with_columns(pl.lit(node, dtype=pl.Int64).alias("deploy_node"))
    if fleet_id is not None:
        group = group.with_columns(
            pl.lit(fleet_id, dtype=pl.Int64).alias("deploy_fleet_id")
        )
    if "unit_count" in groups:
        group = group.with_columns(
            pl.lit(1, dtype=groups.schema["unit_count"]).alias("unit_count")
        )
        groups = groups.with_columns(
            pl.when(pl.col("group_id") == reserve_id)
            .then(units.filter(pl.col("group_id") == reserve_id).height - 1)
            .otherwise(pl.col("unit_count"))
            .alias("unit_count")
        )
    state.update_table(
        "sp2_unit_groups", pl.concat([groups, group], how="diagonal_relaxed")
    )
    state.update_table(
        "sp2_units",
        units.with_columns(
            pl.when(pl.col("unit_id") == unit_id)
            .then(next_id)
            .otherwise(pl.col("group_id"))
            .alias("group_id")
        ),
    )
    sales = state.tables.get("sp2_selling_units")
    if sales is not None and not sales.is_empty():
        state.update_table(
            "sp2_selling_units", sales.filter(pl.col("unit_id").ne_missing(unit_id))
        )
    sync_upkeep(state, before, {actor})


def receiving_fleets(
    tables: Mapping[str, pl.DataFrame], groups: pl.DataFrame, actor: int
) -> pl.DataFrame:
    """Only idle friendly fleets may take a reinforcement at their current position."""
    ids = tables["sp2_unit_groups"]["group_id"]
    groups = groups.filter(
        pl.col("group_id").is_in(ids.filter(ids.is_unique()).implode())
    )
    valid = naval_rosters(tables, groups["group_id"].to_list())
    busy = fleet_engagements(tables)
    return groups.filter(
        pl.col("group_id").is_in(
            [
                row["group_id"]
                for row in groups.iter_rows(named=True)
                if (row["group_id"], actor) in valid
                and row["group_id"] not in busy
                and can_receive(row, actor, naval=True)
                and row.get("readiness_target") is None
                and not row.get("path_waypoints")
                and not row.get("withdraw_from")
                and not row.get("bombard_region_id")
            ]
        )
    )


def land_receiver(
    state: GameState, candidates: pl.DataFrame, actor: int
) -> pl.DataFrame:
    """Select the first valid formation in the caller's priority order."""
    if candidates.is_empty():
        return candidates
    ids = state.tables["sp2_unit_groups"]["group_id"]
    candidates = candidates.filter(
        pl.col("group_id").is_in(ids.filter(ids.is_unique()).implode())
    )
    for index, group in enumerate(candidates.iter_rows(named=True)):
        # A parked formation may already have orders to leave. Reinforcements
        # sent to its position must not silently inherit that route.
        if can_receive(group, actor) and overland_roster(
            state, actor, cast(int, group["group_id"])
        ):
            return candidates.slice(index, 1)
    return candidates.clear()


def _same_position(row: dict) -> pl.Expr:
    # Save coordinates are REAL32 while the city database stores decimals.
    return (
        pl.col("longitude").cast(pl.Float32)
        == pl.lit(row["longitude"], dtype=pl.Float32)
    ) & (
        pl.col("latitude").cast(pl.Float32) == pl.lit(row["latitude"], dtype=pl.Float32)
    )


def _at_position(state: GameState, own: pl.DataFrame, row: dict) -> pl.DataFrame:
    candidates = own.filter(
        pl.col("region_id") == row["region_id"],
        pl.col("group_id") != row["group_id"],
        _same_position(row),
    ).sort("group_id")
    if row["region_id"]:
        return land_receiver(state, candidates, row["owner_id"])
    return (
        receiving_fleets(state.tables, candidates, row["owner_id"])
        if candidates.height
        else candidates
    )


def _resolve_deployment_target(
    state: GameState, own: pl.DataFrame, row: dict[str, object]
) -> tuple[bool, pl.DataFrame]:
    actor = cast(int, row["owner_id"])
    source = cast(int, row["group_id"])
    region = cast(int, row["region_id"])
    node = row.get("deploy_node")
    fleet_id = row.get("deploy_fleet_id")
    point = (cast(float, row["longitude"]), cast(float, row["latitude"]))
    target: pl.DataFrame | None = None
    if fleet_id is not None:
        # Imported fleets often sit between graph vertices. A reinforcement
        # must still find its intended receiver at the original position.
        target = receiving_fleets(
            state.tables, own.filter(pl.col("group_id") == fleet_id), actor
        )
        allowed = (
            not region
            and node is None
            and target.height == 1
            and position(target.row(0, named=True)) == point
            and not coastal_sites(state.tables, [actor]).is_empty()
        )
    elif type(node) is int:
        allowed = _site(state.tables, actor, region, node) == point
    elif region == 0:
        # A v7 deployment stores the destination as a group position.
        # Require a controlled coast and an exact site or receiver there.
        coast = coastal_sites(state.tables, [actor])
        target = _at_position(state, own, row)
        allowed = not coast.is_empty() and (
            not target.is_empty() or not coast.filter(_same_position(row)).is_empty()
        )
    else:
        allowed = _controlled(state.tables, actor, region)
    if not region:
        allowed = allowed and (source, actor) in naval_rosters(state.tables, [source])
    if not allowed:
        # SDK CancelDeployement returns the units to the production queue.
        target = own.filter(pl.col("status") == RESERVE)
        if target.height != 1:
            raise ValueError("No unique deployment reserve")
    elif target is None:
        target = _at_position(state, own, row)
    return allowed, target


def _settle_arrived_group(
    groups: pl.DataFrame,
    units: pl.DataFrame,
    source: int,
    node: object,
    target: pl.DataFrame,
    ready: int,
) -> tuple[pl.DataFrame, pl.DataFrame]:
    if target.is_empty():
        if node is not None:
            groups = groups.with_columns(
                pl.when(pl.col("group_id") == source)
                .then(None)
                .otherwise(pl.col("deploy_node"))
                .alias("deploy_node")
            )
        groups = groups.with_columns(
            pl.when(pl.col("group_id") == source)
            .then(ready)
            .otherwise(pl.col("status"))
            .alias("status"),
            pl.when(pl.col("group_id") == source)
            .then(0.0)
            .otherwise(pl.col("deploy_due_day"))
            .alias("deploy_due_day"),
        )
        return groups, units
    dest = cast(int, target["group_id"][0])
    units = units.with_columns(
        pl.when(pl.col("group_id") == source)
        .then(dest)
        .otherwise(pl.col("group_id"))
        .alias("group_id")
    )
    groups = groups.filter(pl.col("group_id").ne_missing(source))
    if "unit_count" in groups:
        groups = groups.with_columns(
            pl.when(pl.col("group_id") == dest)
            .then(units.filter(pl.col("group_id") == dest).height)
            .otherwise(pl.col("unit_count"))
            .alias("unit_count")
        )
    return groups, units


def finish_deployments(state: GameState, day: float, ready: int) -> None:
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or "deploy_due_day" not in groups:
        return
    due = groups.filter(
        (pl.col("status") == DEPLOYING)
        & (pl.col("deploy_due_day") > 0)
        & (pl.col("deploy_due_day") <= day)
    )
    if due.is_empty():
        return
    units = state.tables["sp2_units"]
    deployed_unit_ids: list[int] = []
    for row in due.sort("group_id").iter_rows(named=True):
        actor = cast(int, row["owner_id"])
        source = cast(int, row["group_id"])
        own = groups.filter(pl.col("owner_id") == actor)
        allowed, target = _resolve_deployment_target(state, own, row)
        arriving = units.filter(
            (pl.col("group_id") == source) & (pl.col("owner_id") == actor)
        )
        if allowed and "unit_id" in arriving.columns:
            deployed_unit_ids.extend(cast(list[int], arriving["unit_id"].to_list()))
        transfer_upkeep(
            state,
            arriving,
            DEPLOYING,
            ready if target.is_empty() else target["status"][0],
        )
        groups, units = _settle_arrived_group(
            groups, units, source, row.get("deploy_node"), target, ready
        )
    state.update_table("sp2_unit_groups", groups)
    state.update_table("sp2_units", units)
    for uid in deployed_unit_ids:
        create_missiles_for_submarine(state, uid)
