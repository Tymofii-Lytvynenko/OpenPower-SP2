"""Server-owned offshore orders, arrival and shared fire intervals."""

import polars as pl
from sp2.systems.land_routes import position
from sp2.systems.offshore import BOMBARD_REGION, capable_fleets, offshore_points
from sp2.systems.region_control import synchronize_control
from sp2.systems.roster_costs import roster_before, sync_casualty_metrics
from sp2.systems.sp2_bombardment import perform_offshore_bombardment
from sp2.systems.sp2_military_status import STATUS_READY
from sp2.systems.sp2_movement import cancel_group_movement
from sp2.systems.sp2_random_events import IRandomSource
from sp2.systems.treaty_access import active_war_pairs
from src.shared.state import GameState

_NEXT = "sp2_next_bombardment_minute"


def _orders(state: GameState) -> list[dict]:
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or "bombard_region_id" not in groups:
        return []
    return groups.filter(
        (pl.col("bombard_region_id") > 0) & (pl.col("action_at_dest") == BOMBARD_REGION)
    ).sort("group_id").to_dicts()


def clear_peacetime_orders(state: GameState, hostile: set[tuple[int, int]]) -> None:
    for row in _orders(state):
        if (row["owner_id"], row["attack_country_id"]) not in hostile:
            cancel_group_movement(state, row["owner_id"], row["group_id"])
    if _NEXT in state.globals and not _orders(state):
        state.globals.pop(_NEXT)


def _stations(state: GameState, orders: list[dict]) -> list[tuple[int, int, int]]:
    tables = state.tables
    hostile = active_war_pairs(tables.get("sp2_wars"))
    capable = {actor: capable_fleets(tables, actor) for actor in {row["owner_id"] for row in orders}}
    result = []
    for row in orders:
        actor, gid = row["owner_id"], row["group_id"]
        region, enemy = row["bombard_region_id"], row["attack_country_id"]
        target = tables["sp2_territories"].filter(pl.col("id") == region)
        site = row["attack_longitude"], row["attack_latitude"]
        valid = (
            gid in capable[actor] and (actor, enemy) in hostile and target.height == 1
            and target["country_id"].item() == target["military_owner_id"].item() == enemy
            and site in offshore_points(tables, region)
        )
        if valid and row.get("path_waypoints"):
            continue
        if valid and row["status"] == STATUS_READY and position(row) == site:
            result.append((gid, region, enemy))
        else:
            cancel_group_movement(state, actor, gid)
    return result


def review_offshore_orders(state: GameState, day: float, rng: IRandomSource) -> None:
    """SDK sp2_unit_mover.cpp:2994–3177 shares the clock and draw across firing groups."""
    orders = _orders(state)
    stationed = _stations(state, orders) if orders else []
    if not stationed:
        state.globals.pop(_NEXT, None)
        return
    now = round(day * 1440)
    due = state.globals.setdefault(_NEXT, now + 1440)
    if due > now:
        return
    before = roster_before(state)
    affected: set[int] = set()
    while due <= now:
        modifier = rng.uniform_unit() + 0.2
        for gid, region, enemy in stationed:
            result = perform_offshore_bombardment(state, gid, region, rng=rng, modifier=modifier)
            if result.executed:
                affected.add(enemy)
        due += 1440
    state.globals[_NEXT] = due
    if affected:
        sync_casualty_metrics(state, before)
        tables = state.tables
        countries, ledger = synchronize_control(
            tables["sp2_countries"], tables["sp2_territories"], tables.get("sp2_country_resources"),
            {country: [] for country in sorted(affected)},
        )
        state.update_table("sp2_countries", countries)
        if ledger is not None:
            state.update_table("sp2_country_resources", ledger)
