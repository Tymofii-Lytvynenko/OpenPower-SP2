"""Foreign reserve deployment on the country's existing review clock."""

from collections.abc import Iterator

import polars as pl
from sp2.authority import foreign_principal
from sp2.field_defense import scheduled_defenders
from sp2.field_values import FIELD_CATEGORIES
from sp2.systems.land_routes import Point, region_center
from sp2.systems.naval_routes import coastal_sites, naval_rosters
from sp2.systems.sp2_combat_tables import UNIT_CATEGORY_NAVAL
from sp2.systems.sp2_deployment import (
    RESERVE,
    land_receiver,
    receiving_fleets,
    reserve_origin,
    start_deployment,
)
from sp2.systems.sp2_random_events import SeededRandomSource
from sp2.war_positions import Position, confirmed_entries, review_positions
from src.shared.state import GameState


def managed_equipment(state: GameState) -> bool:
    return (
        not state.time.is_paused
        and state.globals.get("sp2_foreign_management") is True
        and state.globals.get("sp2_reserve_market_imported") is True
        and "sp2_selling_units" in state.tables
    )


def _recalling(state: GameState, entries: tuple[Position, ...]) -> set[int]:
    # SDK sp2_ai.cpp:639–730,2055–2068. A continuing primary belligerent
    # recalls its listings even when its public position did not change.
    reviews = review_positions(state, include_continuing=True)
    reviews.extend(confirmed_entries(state, entries))
    return {p.country for p in reviews if not p.peace}


def pending_deployments(
    state: GameState, *, defense_entries: tuple[Position, ...] = (),
) -> Iterator[tuple[str, int, int]]:
    if not managed_equipment(state):
        return
    tables = state.tables
    actors = sorted(scheduled_defenders(state))
    if not actors:
        return
    reserves = tables["sp2_unit_groups"].filter(
        pl.col("owner_id").is_in(actors), pl.col("status") == RESERVE, pl.col("region_id") == 0,
    )
    stock = tables["sp2_units"].join(reserves, on=["owner_id", "group_id"], how="semi")
    if stock.is_empty():
        return
    training = tables.get("sp2_training_queue")
    if training is not None and not training.is_empty():
        stock = stock.join(training, on="unit_id", how="anti")
    listings = tables["sp2_selling_units"]
    if not listings.is_empty():
        stock = stock.filter(
            ~pl.col("unit_id").is_in(listings["unit_id"].implode())
            | pl.col("owner_id").is_in(sorted(_recalling(state, defense_entries)))
        )
    if stock.is_empty():
        return
    types = tables["sp2_unit_type_defs"].filter(pl.col("category").is_in((*FIELD_CATEGORIES, UNIT_CATEGORY_NAVAL)))
    designs = tables["sp2_unit_designs"].select("design_id", "unit_type_id").join(
        types.select("id", "category"), left_on="unit_type_id", right_on="id",
    )
    eligible = stock.filter(pl.col("qty") > 0).select("owner_id", "unit_id", "design_id").join(designs, on="design_id")
    naval = pl.col("category") == UNIT_CATEGORY_NAVAL
    owners = eligible.filter(naval)["owner_id"].unique().to_list()
    if owners:
        coastal = coastal_sites(tables, owners)["country_id"].unique()
        eligible = eligible.filter(~naval | pl.col("owner_id").is_in(coastal.implode()))
    for actor, unit in eligible.select("owner_id", "unit_id").sort("owner_id", "unit_id").iter_rows():
        principal = foreign_principal(state, actor)
        if principal:
            yield principal, actor, unit


def _draw(actor: int, unit: int, size: int) -> int:
    # GQuick is unavailable. A separate per-unit draw cannot advance combat RNG.
    return int(SeededRandomSource((actor * unit) & 0xFFFFFFFF).uniform_unit() * size)


def _rank_groups(state: GameState, groups: pl.DataFrame, actor: int, kind: int) -> pl.DataFrame:
    designs = state.tables["sp2_unit_designs"].filter(pl.col("unit_type_id") == kind)
    numbers = (
        state.tables["sp2_units"].filter(pl.col("owner_id") == actor)
        .join(designs, on="design_id", how="semi")
        .group_by("group_id").agg(pl.col("qty").sum())
    )
    return groups.join(numbers, on="group_id", how="left").sort("qty", "group_id")


def _deploy_naval(state: GameState, actor: int, unit: int, kind: int, capital: Point) -> str | None:
    # SDK sp2_ai.cpp:1365,1412–1475. Retain the actual fleet coordinates
    # when reinforcing. A graph waypoint is only used for a new fleet.
    tables = state.tables
    sites = coastal_sites(tables, [actor])
    if sites.is_empty():
        return "No controlled home coast"
    fleets = tables["sp2_unit_groups"].filter(
        pl.col("owner_id") == actor, pl.col("region_id") == 0, pl.col("status") != RESERVE,
    )
    if fleets.height >= 5 and len(naval_rosters(tables, fleets["group_id"].to_list())) >= 5:
        available = receiving_fleets(tables, fleets, actor)
        if available.height:
            row = _rank_groups(state, available, actor, kind).row(0, named=True)
            point = row["longitude"], row["latitude"]
            start_deployment(state, actor, unit, 0, point, capital, fleet_id=row["group_id"])
            return None
    site = sites.row(_draw(actor, unit, sites.height), named=True)
    point = site["longitude"], site["latitude"]
    start_deployment(state, actor, unit, 0, point, capital, node=site["coastal_node"])
    return None


def _site(state: GameState, actor: int, unit: int, kind: int) -> tuple[int, Point] | None:
    # SDK sp2_ai.cpp:1482–1562. After ten groups prefer the home formation
    # with the fewest units of this type, including zero of that type.
    tables = state.tables
    home = tables["sp2_territories"].filter(
        pl.col("country_id") == actor, pl.col("military_owner_id") == actor, pl.col("id") > 0,
    ).sort("id")
    if home.is_empty():
        return None
    groups = tables["sp2_unit_groups"].filter(pl.col("owner_id") == actor, pl.col("region_id") > 0)
    if groups.height >= 10:
        targets = groups.join(home, left_on="region_id", right_on="id", how="semi")
        receiver = land_receiver(state, _rank_groups(state, targets, actor, kind), actor)
        if receiver.height:
            row = receiver.row(0, named=True)
            return row["region_id"], (row["longitude"], row["latitude"])

    region = home["id"][_draw(actor, unit, home.height)]
    center = region_center(state, region)
    return (region, center) if center is not None else None


def mobilize(
    state: GameState, principal: str, actor: int, unit: int, *, defense_entries: tuple[Position, ...] = (),
) -> str | None:
    if not managed_equipment(state) or foreign_principal(state, actor) != principal or actor not in scheduled_defenders(state):
        return "No scheduled foreign administration"
    if (
        unit in state.tables["sp2_selling_units"]["unit_id"]
        and actor not in _recalling(state, defense_entries)
    ):
        return "Unit is listed for sale"
    origin = reserve_origin(state.tables, actor, unit)
    if isinstance(origin, str):
        return origin
    if origin.naval:
        return _deploy_naval(state, actor, unit, origin.kind, origin.capital)
    site = _site(state, actor, unit, origin.kind)
    if site is None:
        return "No verified home deployment site"
    region, point = site
    start_deployment(state, actor, unit, region, point, origin.capital)
    return None
