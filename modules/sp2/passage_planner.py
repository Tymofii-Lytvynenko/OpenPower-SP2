"""Prepare a sea crossing with a spare fleet after the regular SDK objectives."""

from collections.abc import Iterator
from dataclasses import dataclass

import polars as pl
from sp2.fleet_planner import fleet_endpoint
from sp2.land_objectives import crossing_origins, offensive_opponents
from sp2.systems.land_routes import (
    first_vertex,
    haversine,
    overland_roster,
    plan_land_route,
    position,
)
from sp2.systems.naval_routes import coastal_sites
from sp2.systems.sea_passage import passage_support
from src.shared.state import GameState


@dataclass(frozen=True, slots=True)
class Station:
    ship: int
    army: int
    region: int
    opponent: int
    node: int


def stations(
    state: GameState, actor: int, enemies: set[int], armies: set[int], spare: set[int],
    *, region: int | None = None,
) -> Iterator[Station]:
    """A station is a water destination, never permission to cross a shore."""
    tables = state.tables
    if not armies or not spare or "sp2_shore_links" not in tables:
        return
    opponents = offensive_opponents(state, actor, enemies)
    if not opponents:
        return
    groups = tables["sp2_unit_groups"].filter(pl.col("owner_id") == actor)
    if "wartime_passage" in groups and groups["wartime_passage"].any():
        return
    if "attack_country_id" in groups and "action_at_dest" in groups and groups.filter(
        pl.col("region_id") == 0, pl.col("attack_country_id") > 0, pl.col("action_at_dest") == 0,
    ).height:
        return
    support = passage_support(tables, actor, armies, enemies)
    ships = spare.intersection(support.positions)
    if not ships or support.opponents is None:
        return
    nodes = tables["sp2_regions"]
    inbound = support.at({
        row["group_id"]: point
        for row in groups.filter(pl.col("group_id").is_in(sorted(support.positions))).iter_rows(named=True)
        if (point := fleet_endpoint(row, nodes)) is not None
    })
    troops = {
        row["group_id"]: row
        for row in groups.filter(pl.col("group_id").is_in(sorted(armies)), pl.col("region_id") > 0).iter_rows(named=True)
    }
    origins = {
        gid: (row["region_id"], point) for gid, row in troops.items() if (point := position(row)) is not None
    }
    reachable: dict[int, dict[int, set[int]]] = {}
    sites = coastal_sites(tables, sorted(opponents))
    if region is not None:
        sites = sites.filter(pl.col("id") == region)
    arenas = tables.get("sp2_combat_arenas")
    if arenas is not None:
        sites = sites.filter(~pl.col("id").is_in(arenas.filter("is_active")["region_id"].implode()))
    population = tables["sp2_territories"].select("id", "population_15_65")
    sites = sites.join(population, on="id").filter(
        pl.col("population_15_65").is_finite(), pl.col("population_15_65") >= 0,
    ).sort(["population_15_65", "id"], descending=[True, False])
    for opponent, rid, node, x, y in sites.select(
        "country_id", "id", "coastal_node", "longitude", "latitude",
    ).iter_rows():
        target = first_vertex(nodes, rid)
        point = (x, y)
        projected = support.at(dict.fromkeys(sorted(ships), point))
        for gid in sorted(origins):
            choices = projected.choices(target, gid)
            if isinstance(choices, str) or not isinstance(support.choices(target, gid), str):
                continue
            if not isinstance(inbound.choices(target, gid), str):
                continue
            if opponent not in reachable:
                reachable[opponent] = crossing_origins(state, actor, enemies, opponent, origins)
            if gid not in reachable[opponent].get(rid, ()) or not overland_roster(state, actor, gid):
                continue
            route = plan_land_route(state, troops[gid], rid, consider_escort=True)
            if route is None or 0 not in route.regions:
                continue
            for ship in sorted(choices, key=lambda sid: (haversine(support.positions[sid], point), sid)):
                yield Station(ship, gid, rid, opponent, node)
            break
