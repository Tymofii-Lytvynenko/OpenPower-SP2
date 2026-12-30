"""Temporal, non-teleporting unit-group movement lifecycle for OpenPower-SP2.

Strictly separates:
1. Movement order / route assignment (`order_group_movement`): validates military access,
   queues readiness for parked groups and starts a route without premature capture.
2. Route cancellation (`cancel_group_movement`): clears active waypoints and preserves
   parked status until readiness has completed.
3. Temporal progression & arrival (`advance_group_movements`): advances progress by `dt_days`,
   updates `region_id` on waypoint completion, initiates combat if hostile defenders occupy the
   destination, or transfers `military_owner_id` only on uncontested hostile arrival.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from functools import partial
from math import isfinite

import polars as pl
from sp2.systems.battle_orders import active_battle
from sp2.systems.fleet_contact import resolve_passages
from sp2.systems.fleet_tracks import Track
from sp2.systems.land_attack import ATTACK, controller
from sp2.systems.land_routes import (
    LandRoute,
    Point,
    access_costs,
    can_enter_territory,
    contact_midpoint,
    controller_column,
    destination,
    first_vertex,
    overland_roster,
    plan_land_route,
    position,
)
from sp2.systems.naval_routes import (
    NAVAL_STEP_FACTOR,
    coastal_sites,
    naval_rosters,
    nearest_water,
    plan_naval_route,
)
from sp2.systems.offshore import BOMBARD_REGION
from sp2.systems.region_control import field_presence, settle_field_control
from sp2.systems.sea_passage import PassageSupport, passage_blocker, passage_support
from sp2.systems.sp2_combat import create_combat_arena, join_combat_arena
from sp2.systems.sp2_group_merge import (
    MERGE_WITH,
    can_receive,
    clear_rendezvous,
    resolve_merges,
)
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    advance_readiness,
    can_participate,
    clear_readiness,
    preparing_move,
    readiness_days,
    remaining_mobilization,
)
from sp2.systems.treaty_access import active_allies, active_war_pairs
from src.shared.state import GameState

DEFAULT_STEP_TRAVEL_DAYS = 1.0


def _ensure_movement_columns(
    groups: pl.DataFrame, *, routed: bool = False, merging: bool = False, attacking: bool = False
) -> pl.DataFrame:
    adds: list[pl.Expr] = []
    if attacking and "attack_country_id" not in groups:
        adds.append(pl.lit(0, dtype=pl.Int64).alias("attack_country_id"))
        for name in ("attack_longitude", "attack_latitude"):
            adds.append(pl.lit(None, dtype=pl.Float64).alias(name))
    if (merging or attacking) and "action_at_dest" not in groups:
        adds.append(pl.lit(0, dtype=pl.Int64).alias("action_at_dest"))
    if merging:
        for name in ("merge_longitude", "merge_latitude"):
            if name not in groups:
                adds.append(pl.lit(None, dtype=pl.Float64).alias(name))
    if "move_days_remaining" not in groups.columns:
        adds.append(pl.lit(0.0, dtype=pl.Float64).alias("move_days_remaining"))
    if "path_waypoints" not in groups.columns:
        adds.append(pl.lit([], dtype=pl.List(pl.Int64)).alias("path_waypoints"))
    if "move_region_id" not in groups.columns:
        adds.append(pl.col("region_id").alias("move_region_id"))
    if routed and "path_node_ids" not in groups.columns:
        adds.append(pl.lit([], dtype=pl.List(pl.Int64)).alias("path_node_ids"))
    if routed and "move_city_id" not in groups.columns:
        adds.append(pl.lit(None, dtype=pl.Int64).alias("move_city_id"))
    return groups.with_columns(adds) if adds else groups


def _arrival(state: GameState, group: dict, region: int) -> tuple[float, float] | None:
    nodes = group.get("path_node_ids")
    merging = group.get("action_at_dest") == MERGE_WITH
    if not nodes:
        if merging or group.get("attack_country_id"):
            return None
        # Existing checkpoints and abstract scenarios may predate routing.
        result = destination(state, group, region)
        return result[0] if result else None
    if len(nodes) != len(group["path_waypoints"]):
        return None
    city = group.get("move_city_id") if len(nodes) == 1 else None
    if city is None:
        table = state.tables.get("sp2_regions")
        key, field, value = "node_index", "id", nodes[0]
    else:
        table = state.tables.get("sp2_cities")
        key, field, value = "id", "region_id", city
    if table is None or not {key, field}.issubset(table.columns):
        return None
    matches = table.filter((pl.col(key) == value) & (pl.col(field) == region))
    if matches.height != 1:
        return None
    exact_attack = group.get("attack_country_id") and group.get("attack_longitude") is not None
    if (merging or exact_attack) and len(nodes) == 1:
        if city is not None or region != group["move_region_id"]:
            return None
        prefix = "merge" if merging else "attack"
        return position({"longitude": group.get(prefix + "_longitude"), "latitude": group.get(prefix + "_latitude")})
    return position(matches.row(0, named=True))


def _waypoints(group: dict, waypoints: list[int], *, stationed: bool = False) -> None:
    group["path_waypoints"] = waypoints
    if not waypoints and not stationed:
        clear_rendezvous(group)
    if not waypoints and "path_node_ids" in group:
        group["path_node_ids"] = []
        group["move_city_id"] = None
    if "waypoint_count" in group:
        group["waypoint_count"] = len(waypoints)


def _cancel(group: dict, status_ready: int) -> None:
    parked = preparing_move(group)
    _waypoints(group, [])
    group["move_region_id"] = int(group["region_id"])
    group["move_days_remaining"] = 0.0
    group["status"] = STATUS_PARKED if parked else int(status_ready)


def cancel_ended_attacks(state: GameState, ended: set[tuple[int, int]]) -> None:
    """Revoke hostile routes before a new declaration can revive them on pause."""
    groups = state.tables.get("sp2_unit_groups")
    if not ended or groups is None or not {"action_at_dest", "attack_country_id"}.issubset(groups.columns):
        return
    # A support fleet sails to a water vertex without attacking a group.
    support = (pl.col("region_id") == 0) & (pl.col("action_at_dest") == 0) & (pl.col("attack_country_id") > 0)
    attacks = groups.filter(
        ((pl.col("action_at_dest") == ATTACK) | support) & pl.col("status").is_in([STATUS_MOVING, STATUS_PARKED])
    )
    stopped = []
    for group in attacks.iter_rows(named=True):
        if (group["owner_id"], group["attack_country_id"]) in ended and group.get("path_waypoints"):
            _cancel(group, STATUS_READY)
            stopped.append(group)
    if stopped:
        changes = pl.DataFrame(stopped, schema=groups.schema)
        state.update_table("sp2_unit_groups", groups.update(changes, on="group_id", include_nulls=True))


def _landfall(waypoints: list[int]) -> int:
    """Water vertices cost time but only a land arrival changes field presence."""
    return next((i for i, region in enumerate(waypoints) if region), len(waypoints))


def _land_order(
    state: GameState, group: dict, target: int, rendezvous: Point | None, withdraw_from: int,
) -> tuple[LandRoute, bool] | str:
    actor, gid = group["owner_id"], group["group_id"]
    if not overland_roster(state, actor, gid):
        return "Overland movement requires a deployed non-naval roster"
    route = plan_land_route(
        state, group, target, rendezvous=rendezvous, withdraw_from=withdraw_from, consider_escort=True,
    )
    if route is None:
        return "No accessible overland route to the selected region"
    if 0 not in route.regions:
        return route, False
    enemies = {b for a, b in active_war_pairs(state.tables.get("sp2_wars")) if a == actor}
    if not enemies:
        return route, False
    # A treaty withdrawal resolves its destination during route search.
    if reason := passage_blocker(state.tables, actor, gid, route.regions[-1], enemies):
        return reason
    return route, True


def _fleet_before(state: GameState, days: float, ship: dict) -> Point | None:
    """Project the last committed stop strictly before a landfall."""
    if ship["status"] != STATUS_MOVING and not preparing_move(ship):
        return position(ship)
    nodes = ship.get("path_node_ids")
    stops = ship.get("path_waypoints")
    remaining = ship.get("move_days_remaining")
    if (
        not nodes or not stops or len(nodes) != len(stops) or any(stops)
        or not remaining or not isfinite(remaining) or remaining < 0
    ):
        return None
    leg = DEFAULT_STEP_TRAVEL_DAYS * NAVAL_STEP_FACTOR
    if preparing_move(ship):
        remaining += leg
    # A tie reads the pre-arrival snapshot in _advance_to_stop.
    arrived = 0
    while arrived < len(nodes) and remaining < days - 1e-9:
        arrived += 1
        remaining += leg
    if not arrived:
        return position(ship)
    if arrived == len(nodes) and ship.get("action_at_dest") == MERGE_WITH:
        return None
    stop = dict(ship, path_node_ids=nodes[arrived - 1:], path_waypoints=stops[arrived - 1:])
    return _arrival(state, stop, 0)


def _sailing(state: GameState, actor: int) -> pl.DataFrame:
    ships = state.tables["sp2_unit_groups"]
    moving = pl.col("status") == STATUS_MOVING
    if "path_node_ids" in ships:
        moving |= (pl.col("status") == STATUS_PARKED) & (pl.col("path_node_ids").list.len() > 0)
    return ships.filter(pl.col("owner_id") == actor, pl.col("region_id") == 0, moving)


def settled_passage_support(
    state: GameState, actor: int, groups: set[int], enemies: set[int], capable: set[int],
) -> tuple[set[int], PassageSupport] | None:
    """Batch groups for which all fleet orders end before any possible landing."""
    moving = _sailing(state, actor).filter(pl.col("group_id").is_in(sorted(capable)))
    if moving.is_empty():
        return None
    last = 0.0
    for ship in moving.iter_rows(named=True):
        nodes = ship.get("path_node_ids")
        remaining = ship.get("move_days_remaining")
        if not nodes or not remaining or not isfinite(remaining) or ship.get("action_at_dest") == MERGE_WITH:
            return None
        legs = len(nodes) if preparing_move(ship) else len(nodes) - 1
        last = max(last, remaining + legs * DEFAULT_STEP_TRAVEL_DAYS * NAVAL_STEP_FACTOR)
    # Even a ready group must traverse one water vertex and one land stop.
    earliest = 2 * DEFAULT_STEP_TRAVEL_DAYS
    if last >= earliest - 1e-9:
        countries = state.tables["sp2_countries"].filter(pl.col("id") == actor)
        if countries.height != 1 or "gvt_type" not in countries or type(countries["gvt_type"].item()) is not int:
            return None
        earliest += readiness_days(countries["gvt_type"].item())
        if last >= earliest - 1e-9:
            return None
        groups = {
            row["group_id"] for row in state.tables["sp2_unit_groups"].filter(
                pl.col("group_id").is_in(sorted(groups)), pl.col("status") == STATUS_PARKED,
            ).iter_rows(named=True) if remaining_mobilization(row) is None
        }
        if not groups:
            return None
    return groups, passage_support(state.tables, actor, groups, enemies, locate_own=partial(_fleet_before, state, earliest))


def _covered_landfalls(state: GameState, actor: int, group: int, waypoints: list[int], delay: float) -> bool:
    if _sailing(state, actor).is_empty():
        return True
    enemies = {b for a, b in active_war_pairs(state.tables.get("sp2_wars")) if a == actor}
    target = first_vertex(state.tables["sp2_regions"], waypoints[-1])
    for index, region in enumerate(waypoints):
        if not region or not index or waypoints[index - 1]:
            continue
        days = delay + (index + 1) * DEFAULT_STEP_TRAVEL_DAYS
        support = passage_support(
            state.tables, actor, {group}, enemies, locate_own=partial(_fleet_before, state, days),
        )
        if isinstance(support.choices(target, group), str):
            return False
    return True


AccessCheck = Callable[[int, int, pl.DataFrame | None, pl.DataFrame | None], tuple[bool, bool]]


def _waypoint_access_failure(
    state: GameState, territories: pl.DataFrame, waypoints: list[int],
    actor: int, exits: set[int], can_enter_fn: AccessCheck | None,
) -> str | None:
    if not waypoints:
        return None
    owners = {}
    ambiguous = set()
    candidates = territories.select(
        pl.col("id").cast(pl.Int64), controller_column(territories)
    ).filter(pl.col("id").is_in(waypoints))
    for region, owner in candidates.iter_rows():
        if region in owners:
            ambiguous.add(region)
        owners[region] = owner
    checker = can_enter_fn or can_enter_territory
    costs = None
    for waypoint in waypoints:
        if waypoint not in owners or waypoint in ambiguous:
            return f"Waypoint region {waypoint} not found or ambiguous"
        owner = owners[waypoint]
        if owner is None or int(owner) <= 0:
            return f"Destination ownership unavailable for region {waypoint}"
        dest_owner = int(owner)
        treaties, wars = state.tables.get("sp2_treaties"), state.tables.get("sp2_wars")
        if can_enter_fn is None and dest_owner != actor:
            if costs is None:
                costs = access_costs(actor, treaties, wars)
            allowed = dest_owner in costs
        else:
            allowed, _ = checker(actor, dest_owner, treaties, wars)
        if not allowed and dest_owner not in exits:
            return f"Military access denied for region {waypoint}"
    return None


def order_group_movement(
    state: GameState,
    actor_country_id: int,
    group_id: int,
    target_region_id: int,
    *,
    route_waypoints: Sequence[int] | None = None,
    naval_node: int | None = None,
    merge_with_group_id: int = 0,
    attack_country_id: int = 0,
    attack_group_id: int = 0,
    withdraw_from: int = 0,
    offshore: tuple[int, int, tuple[float, float]] | None = None,
    managed: bool = False,
    support_against: int = 0,
    travel_days: float = DEFAULT_STEP_TRAVEL_DAYS,
    can_enter_fn: AccessCheck | None = None,
    status_moving: int = STATUS_MOVING,
) -> tuple[bool, str]:
    """Validate access and assign a persistent movement route without teleporting the group."""
    groups = state.tables.get("sp2_unit_groups")
    territories = state.tables.get("sp2_territories")
    if (groups is None or groups.is_empty() or territories is None or territories.is_empty()
            or not {"group_id", "owner_id", "region_id", "status"}.issubset(groups.columns)
            or not {"id", "country_id"}.issubset(territories.columns)):
        return False, "Missing sp2_unit_groups or sp2_territories"

    routed = "sp2_region_adjacency" in state.tables or "sp2_world_meta" in state.tables
    naval = naval_node is not None
    if support_against and (
        not managed or not naval
        or (actor_country_id, support_against) not in active_war_pairs(state.tables.get("sp2_wars"))
    ):
        return False, "No active support mission"
    if naval and (
        not routed or target_region_id or merge_with_group_id or attack_country_id or attack_group_id or withdraw_from
    ):
        return False, "Invalid naval destination"
    if offshore is not None:
        region, opponent, site = offshore
        if (
            not routed or naval or target_region_id or merge_with_group_id or attack_country_id
            or attack_group_id or withdraw_from or not region
            or (actor_country_id, opponent) not in active_war_pairs(state.tables.get("sp2_wars"))
        ):
            return False, "Invalid offshore destination"
        naval_node = nearest_water(state.tables, site)
        if naval_node is None:
            return False, "No offshore route available"
        naval = True
        if "bombard_region_id" not in groups:
            groups = groups.with_columns(pl.lit(0, dtype=pl.Int64).alias("bombard_region_id"))
    if withdraw_from:
        if not routed or target_region_id or merge_with_group_id or attack_country_id or attack_group_id:
            return False, "Invalid withdrawal destination"
        if "withdraw_from" not in groups:
            groups = groups.with_columns(pl.lit(0, dtype=pl.Int64).alias("withdraw_from"))
    if type(merge_with_group_id) is not int or merge_with_group_id < 0:
        return False, "Invalid merge destination"
    fleet_attack = bool(attack_group_id and not target_region_id)
    if (attack_country_id or attack_group_id) and (
        not routed or merge_with_group_id or not attack_country_id
        or (not fleet_attack and controller(state.tables, target_region_id) != attack_country_id)
        or (actor_country_id, attack_country_id) not in active_war_pairs(state.tables.get("sp2_wars"))
    ):
        return False, "No active war with the military controller"
    groups = _ensure_movement_columns(
        groups, routed=routed, merging=bool(merge_with_group_id),
        attacking=bool(attack_country_id or offshore or support_against),
    )
    matches = groups.select(pl.col("group_id").cast(pl.Int64)).with_row_index().filter(
        pl.col("group_id") == int(group_id)
    )
    if matches.height != 1:
        return False, "Unit group not found or unauthorized"
    index = matches["index"].item()
    g_row = groups.row(index, named=True)
    if int(g_row["owner_id"]) != int(actor_country_id):
        return False, "Unit group not found or unauthorized"
    if g_row.get("deploy_due_day", 0) not in (None, 0) or g_row.get("status") not in (0, 1, 2, status_moving):
        return False, "Unit group is not available to move"
    current_region = g_row.get("region_id")
    if active_battle(state.tables, actor_country_id, current_region, group_id):
        return False, "Use Battle Overview to retreat"
    naval = naval or fleet_attack or (current_region == 0 and merge_with_group_id > 0)
    if not naval and (not current_region or territories.filter(pl.col("id") == current_region).height != 1):
        return False, "Unit group is not deployed in a known territory"
    rendezvous = None
    if offshore is not None:
        rendezvous = offshore[2]
    elif merge_with_group_id:
        matches = groups.filter(pl.col("group_id") == merge_with_group_id)
        target = matches.row(0, named=True) if matches.height == 1 else None
        if (
            not routed or target_region_id or group_id == merge_with_group_id
            or target is None or not can_receive(target, actor_country_id, naval=naval)
            or (naval and active_battle(state.tables, actor_country_id, 0, merge_with_group_id))
        ):
            return False, "Select another stationary group of your country"
        target_region_id = target["region_id"]
        rendezvous = position(target)
        if naval:
            if (
                rendezvous is None or (merge_with_group_id, actor_country_id)
                not in naval_rosters(state.tables, [merge_with_group_id])
            ):
                return False, "Select another deployed fleet"
            naval_node = nearest_water(state.tables, rendezvous)
            if naval_node is None:
                return False, "No water destination available"
        elif not overland_roster(state, actor_country_id, merge_with_group_id):
            return False, "Select another stationary land group of your country"
    elif attack_group_id:
        matches = groups.filter(pl.col("group_id") == attack_group_id)
        target = matches.row(0, named=True) if matches.height == 1 else None
        if (
            target is None or target["owner_id"] != attack_country_id
            or target["region_id"] != target_region_id or not can_participate(target)
            or (not naval and not overland_roster(state, attack_country_id, attack_group_id))
        ):
            return False, "No deployed group at the attack destination"
        rendezvous = position(target)
        if rendezvous is None:
            return False, "Target position unavailable"
        if naval:
            if current_region != 0 or (attack_group_id, attack_country_id) not in naval_rosters(
                state.tables, [attack_group_id]
            ):
                return False, "Select a deployed fleet at sea"
            naval_node = nearest_water(state.tables, rendezvous)
            if naval_node is None:
                return False, "No water destination for this attack"
    elif not naval and int(current_region) == int(target_region_id):
        return False, "Select a different destination"

    if type(travel_days) not in (int, float) or not isfinite(travel_days) or travel_days <= 0:
        return False, "Invalid travel duration"
    delay = 0.0
    return_from = 0
    wartime_passage = False
    if routed:
        if route_waypoints is not None or travel_days != DEFAULT_STEP_TRAVEL_DAYS:
            return False, "The server selects the route and travel duration"
        if naval_node is not None:
            nodes = plan_naval_route(state.tables, g_row, naval_node, rendezvous=rendezvous is not None)
            if not nodes:
                return False, "No accessible water route for this fleet"
            waypoints = [0] * len(nodes)
            city = None
            travel_days *= NAVAL_STEP_FACTOR
        else:
            planned = _land_order(state, g_row, target_region_id, rendezvous, withdraw_from)
            if isinstance(planned, str):
                return False, planned
            route, wartime_passage = planned
            waypoints = route.regions
            return_from = route.return_from
            if withdraw_from:
                target_region_id = waypoints[-1]
            nodes, city = route.nodes, route.city
            travel_days *= 1 + _landfall(waypoints)
        remaining = remaining_mobilization(g_row)
        if remaining is not None or preparing_move(g_row):
            # Preserve time already earned by a route or a standing readiness order.
            if remaining is None or not isfinite(remaining) or remaining <= 0:
                return False, "Invalid pending readiness"
            delay = remaining
        elif g_row["status"] == STATUS_PARKED:
            countries = state.tables.get("sp2_countries")
            if countries is None or not {"id", "gvt_type"}.issubset(countries.columns):
                return False, "Missing government for mobilization"
            actor = countries.filter(pl.col("id") == actor_country_id)
            if actor.height != 1 or type(actor["gvt_type"].item()) is not int:
                return False, "Unknown government for mobilization"
            delay = readiness_days(actor["gvt_type"].item())
        if managed and wartime_passage and not _covered_landfalls(state, actor_country_id, group_id, waypoints, delay):
            return False, "Fleet orders leave a planned crossing without support"
        # Only the previous path counts as mobilization already in progress.
        g_row["path_node_ids"] = nodes
        g_row["move_city_id"] = city
    else:
        waypoints = [int(w) for w in route_waypoints or ()]
        if not waypoints or waypoints[-1] != int(target_region_id):
            waypoints.append(int(target_region_id))

    if not naval:
        problem = _waypoint_access_failure(
            state, territories, [wp for wp in waypoints if not routed or wp != 0],
            int(actor_country_id), {withdraw_from, return_from}, can_enter_fn,
        )
        if problem is not None:
            return False, problem

    g_row["move_region_id"] = int(target_region_id)
    clear_readiness(g_row)
    clear_rendezvous(g_row)
    if wartime_passage:
        g_row["wartime_passage"] = True
    if return_from:
        g_row["return_from"] = return_from
    if withdraw_from:
        g_row["withdraw_from"] = withdraw_from
    if offshore is not None:
        region, opponent, site = offshore
        g_row["action_at_dest"] = BOMBARD_REGION
        g_row["bombard_region_id"] = region
        g_row["attack_country_id"] = opponent
        g_row["attack_longitude"], g_row["attack_latitude"] = site
    elif support_against:
        g_row["attack_country_id"] = support_against
    elif attack_country_id:
        g_row["action_at_dest"] = ATTACK
        g_row["attack_country_id"] = attack_country_id
        if rendezvous is not None:
            g_row["attack_longitude"], g_row["attack_latitude"] = rendezvous
    elif rendezvous is not None:
        g_row["merge_longitude"], g_row["merge_latitude"] = rendezvous
        g_row["action_at_dest"] = MERGE_WITH
    _waypoints(g_row, waypoints)
    g_row["move_days_remaining"] = delay or max(0.01, float(travel_days))
    g_row["status"] = STATUS_PARKED if delay else int(status_moving)
    if wartime_passage and "wartime_passage" not in groups:
        groups = groups.with_columns(pl.lit(None, dtype=pl.Boolean).alias("wartime_passage"))
    if return_from and "return_from" not in groups:
        groups = groups.with_columns(pl.lit(None, dtype=pl.Int64).alias("return_from"))
    # One order changes one formation. Preserve the row order and all other
    # column values without materializing the rest of the roster in Python.
    replacement = pl.DataFrame([g_row], schema=groups.schema)
    state.update_table(
        "sp2_unit_groups", pl.concat([groups.slice(0, index), replacement, groups.slice(index + 1)], rechunk=True),
    )
    return True, f"Ready in {delay:g} days" if delay else "Movement route assigned"


def cancel_group_movement(
    state: GameState,
    actor_country_id: int,
    group_id: int,
    *,
    status_ready: int = STATUS_READY,
) -> tuple[bool, str]:
    """Cancel an active movement route and restore group to READY status."""
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or groups.is_empty():
        return False, "Missing sp2_unit_groups"
    groups = _ensure_movement_columns(groups)
    g_rows = groups.to_dicts()
    matches = [g for g in g_rows if int(g["group_id"]) == int(group_id)]
    g_row = matches[0] if len(matches) == 1 else None
    if g_row is None or int(g_row["owner_id"]) != int(actor_country_id):
        return False, "Unit group not found or unauthorized"
    if g_row.get("bombard_region_id"):
        _cancel(g_row, status_ready)
        state.update_table("sp2_unit_groups", pl.DataFrame(g_rows, schema=groups.schema))
        return True, "Bombardment stopped"
    active = g_row.get("status") == STATUS_MOVING or preparing_move(g_row)
    if g_row.get("deploy_due_day", 0) not in (None, 0) or not active or not g_row.get("path_waypoints"):
        return False, "Unit group is not moving"

    _cancel(g_row, status_ready)
    state.update_table("sp2_unit_groups", pl.DataFrame(g_rows, schema=groups.schema))
    return True, "Movement cancelled"


def advance_group_movements(
    state: GameState,
    dt_days: float,
    *,
    status_ready: int = STATUS_READY,
    status_moving: int = STATUS_MOVING,
    status_attacking: int = STATUS_ATTACKING,
    step_travel_days: float = DEFAULT_STEP_TRAVEL_DAYS,
) -> int:
    """Advance all moving groups by `dt_days`; resolve waypoint arrivals, combat starts, or capture."""
    if not isfinite(dt_days) or dt_days <= 0.0:
        return 0
    groups = state.tables.get("sp2_unit_groups")
    territories = state.tables.get("sp2_territories")
    if groups is None or groups.is_empty() or territories is None or territories.is_empty():
        return 0

    prepared = _ensure_movement_columns(groups)
    queued = "path_node_ids" in prepared and (
        (prepared["status"] == STATUS_PARKED) & (prepared["path_node_ids"].list.len() > 0)
    ).any()
    changing = "readiness_target" in prepared and prepared["readiness_target"].count() > 0
    if not changing and not queued and not (prepared["status"] == status_moving).any():
        # Keep the initial schema upgrade without invalidating idle snapshots.
        if prepared is not groups:
            state.update_table("sp2_unit_groups", prepared)
        return 0
    arrivals = 0
    # A scheduler split may place a border inside a frame. Settle all
    # simultaneous entries before applying the rest of the elapsed time.
    while dt_days > 1e-9:
        rows = prepared.to_dicts()
        remaining = [
            float(row["move_days_remaining"] or 0)
            for row in rows if row["status"] == status_moving or preparing_move(row)
        ]
        if changing:
            remaining.extend(
                row["readiness_days"] for row in rows if row["readiness_target"] is not None
            )
        if not remaining:
            break
        elapsed = min(dt_days, max(0.0, min(remaining)))
        arrivals += _advance_to_stop(
            state, rows, prepared.schema, elapsed, status_ready, status_moving,
            status_attacking, step_travel_days,
        )
        dt_days -= elapsed
        prepared = state.tables["sp2_unit_groups"]
    return arrivals


@dataclass(frozen=True, slots=True)
class _Arrival:
    origin: int
    target: int
    hostile: bool
    merge: bool


def _engage(
    state: GameState, region: int, groups: list[dict], incoming: set[int],
    wars: set[tuple[int, int]], status_attacking: int, status_ready: int,
) -> set[int]:
    """Start one local engagement or reinforce it, returning rejected arrivals."""
    pairs = [
        (a, b) for a in groups if a["group_id"] in incoming
        for b in groups if (a["owner_id"], b["owner_id"]) in wars
    ]
    if not pairs:
        return set()
    arenas = state.tables.get("sp2_combat_arenas")
    active = next((
        a["arena_id"] for a in arenas.iter_rows(named=True)
        if a["region_id"] == region and a["is_active"]
    ), None) if arenas is not None else None
    selected = set()
    if active is None:
        # The local controller defends even if its relief column arrives at
        # the same instant. Otherwise prefer a garrison over another arrival.
        holder = controller(state.tables, region)
        attacker, defender = min(pairs, key=lambda pair: (
            pair[1]["owner_id"] != holder, pair[1]["group_id"] in incoming,
            pair[1]["group_id"], pair[0]["group_id"],
        ))
        # SDK sp2_unit_mover.cpp:315–319 anchors combat to the initiating pair.
        a, b = position(attacker), position(defender)
        active = create_combat_arena(
            state, region, attacker["owner_id"], defender["owner_id"],
            midpoint=contact_midpoint(a, b) if a is not None and b is not None else None,
        )
        selected = {attacker["group_id"], defender["group_id"]}

    participants = {g["group_id"] for pair in pairs for g in pair}
    rejected = set()
    for group in groups:
        gid, actor = group["group_id"], group["owner_id"]
        if gid not in participants:
            continue
        if gid not in selected and (gid in incoming or not active_battle(state.tables, actor, region)):
            joined, _ = join_combat_arena(state, active, gid, actor, is_naval_group=(region == 0))
            if not joined:
                if gid in incoming:
                    rejected.add(gid)
                continue
        clear_readiness(group)
        if gid in incoming:
            _cancel(group, status_attacking)
        elif group.get("path_waypoints"):
            _cancel(group, status_ready)
    return rejected


def _advance_fleet(
    state: GameState, group: dict, waypoints: list[int],
    moving: int, ready: int, step_days: float,
) -> bool:
    gid = group["group_id"]
    if (
        group["region_id"] != 0 or group["move_region_id"] != 0 or any(waypoints)
        or not group.get("path_node_ids") or group.get("move_city_id") is not None
        or (gid, group["owner_id"]) not in naval_rosters(state.tables, [gid])
    ):
        _cancel(group, ready)
        return False
    duration = max(0.01, step_days * NAVAL_STEP_FACTOR)
    if preparing_move(group):
        group["status"] = moving
        group["move_days_remaining"] = duration
        return False
    point = _arrival(state, group, 0)
    if point is None:
        _cancel(group, ready)
        return False
    group["longitude"], group["latitude"] = point
    group["path_node_ids"] = group["path_node_ids"][1:]
    _waypoints(group, waypoints[1:], stationed=group.get("action_at_dest") == BOMBARD_REGION)
    group["move_days_remaining"] = duration if len(waypoints) > 1 else 0.0
    group["status"] = moving if len(waypoints) > 1 else ready
    return True


def _advance_to_stop(
    state: GameState,
    g_rows: list[dict],
    schema: pl.Schema,
    dt_days: float,
    status_ready: int,
    status_moving: int,
    status_attacking: int,
    step_travel_days: float,
) -> int:
    territories = state.tables["sp2_territories"]
    war_pairs = active_war_pairs(state.tables.get("sp2_wars"))
    arrivals: dict[int, _Arrival] = {}
    sea_arrivals: set[int] = set()
    tracks: dict[int, Track] = {}
    parties = {cid for cid, _ in war_pairs}
    fleet_merges: list[int] = []

    for g in g_rows:
        if g.get("readiness_target") is not None:
            if g["status"] not in (STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED) or active_battle(
                state.tables, g["owner_id"], g["region_id"], g["group_id"]
            ):
                clear_readiness(g)
            else:
                advance_readiness(g, dt_days)
        if int(g["status"]) != int(status_moving) and not preparing_move(g):
            continue
        if active_battle(state.tables, g["owner_id"], g["region_id"], g["group_id"]):
            _cancel(g, status_ready)
            continue
        wps = [int(x) for x in (g.get("path_waypoints") or ())]
        if not wps:
            _cancel(g, status_ready)
            continue

        enemy = g.get("attack_country_id")
        if enemy and (
            (g["owner_id"], enemy) not in war_pairs
            or (g["region_id"] != 0 and controller(state.tables, g["move_region_id"]) not in (enemy, g["owner_id"]))
        ):
            _cancel(g, status_ready)
            continue
        if enemy and g["region_id"] == 0 and g.get("action_at_dest") == 0:
            # A shared station remains useful while the opponent still
            # controls at least one coast served by this water vertex.
            nodes = g.get("path_node_ids")
            if not nodes or nodes[-1] not in coastal_sites(state.tables, [enemy])["coastal_node"]:
                _cancel(g, status_ready)
                continue

        crossing = bool(g["region_id"] and wps[0] == 0)
        # A peaceful order cannot acquire wartime authority after dispatch.
        if g["region_id"] and 0 in wps and (
            not g.get("move_region_id") or (g["owner_id"] in parties and not g.get("wartime_passage"))
        ):
            _cancel(g, status_ready)
            continue
        remaining = float(g.get("move_days_remaining") or 0)
        if (
            g["owner_id"] in parties and not g["region_id"] and g["status"] == status_moving
            and not g["move_region_id"] and not any(wps) and g.get("path_node_ids")
            and g.get("move_city_id") is None and remaining > 0
        ):
            start = position(g)
            end = _arrival(state, g, 0)
            if start and end:
                tracks[g["group_id"]] = Track(
                    start, end, remaining, max(0.01, step_travel_days * NAVAL_STEP_FACTOR),
                )
        rem = remaining - dt_days
        if rem > 1e-9:
            g["move_days_remaining"] = rem
            continue

        if g["region_id"] == 0:
            # Region zero is shared by every ocean. It cannot trigger territorial
            # capture or bring distant fleets into the same combat arena.
            merge = len(wps) == 1 and g.get("action_at_dest") == MERGE_WITH
            if _advance_fleet(state, g, wps, status_moving, status_ready, step_travel_days):
                sea_arrivals.add(g["group_id"])
                if merge:
                    fleet_merges.append(g["group_id"])
            continue
        if preparing_move(g):
            if not overland_roster(state, int(g["owner_id"]), int(g["group_id"])):
                _cancel(g, status_ready)
                continue
            g["status"] = status_moving
            g["move_days_remaining"] = max(0.01, float(step_travel_days)) * (1 + _landfall(wps))
            continue

        if crossing:
            # Use the pre-arrival snapshot so simultaneous fleet movement
            # cannot make support depend on group iteration order.
            landing = _landfall(wps)
            nodes = g.get("path_node_ids")
            enemies = {other for actor, other in war_pairs if actor == g["owner_id"]}
            if (
                landing == len(wps) or not nodes or len(nodes) != len(wps)
                or not overland_roster(state, g["owner_id"], g["group_id"])
                or (enemies and passage_blocker(
                    state.tables, g["owner_id"], g["group_id"], g["move_region_id"], enemies,
                ))
            ):
                _cancel(g, status_ready)
                continue
            wps = wps[landing:]
            if "wartime_passage" in g and 0 not in wps:
                g["wartime_passage"] = False
            g["path_node_ids"] = nodes[landing:]
            _waypoints(g, wps)

        # Arrived at next waypoint: re-validate military access before entering
        next_wp = wps[0]
        owner = int(g["owner_id"])
        t_match = territories.filter(pl.col("id").cast(pl.Int64) == next_wp)
        control = controller_column(territories)
        if t_match.height != 1 or t_match[control][0] is None or int(t_match[control][0]) <= 0:
            _cancel(g, status_ready)
            continue

        dest_owner = int(t_match[control][0])
        allowed, is_hostile = can_enter_territory(
            owner, dest_owner, state.tables.get("sp2_treaties"), state.tables.get("sp2_wars")
        )
        withdrawal = g.get("withdraw_from")
        departure = withdrawal or g.get("return_from")
        if departure:
            if dest_owner == departure:
                origin = territories.filter(pl.col("id") == g["region_id"])
                allowed = (
                    not crossing and len(wps) > 1 and origin.height == 1 and origin[control][0] == departure
                    and (bool(withdrawal) or not is_hostile)
                )
                is_hostile = False
            elif is_hostile:
                allowed = False
            elif withdrawal and len(wps) == 1 and dest_owner != owner:
                allowed = dest_owner in active_allies(state.tables.get("sp2_treaties"), owner)
        elif is_hostile and g.get("path_node_ids") and len(wps) > 1:
            target = territories.filter(pl.col("id") == g["move_region_id"])
            allowed = target.height == 1 and target[control][0] == dest_owner
        if not allowed:
            # Access revoked in transit -> cancel route cleanly without entering
            _cancel(g, status_ready)
            continue

        if "longitude" in schema or "latitude" in schema:
            point = _arrival(state, g, next_wp)
            if point is None:
                _cancel(g, status_ready)
                continue
            g["longitude"], g["latitude"] = point
        if g.get("path_node_ids"):
            g["path_node_ids"] = g["path_node_ids"][1:]
        origin = g["region_id"]
        g["region_id"] = next_wp
        merging = g.get("action_at_dest") == MERGE_WITH or bool(withdrawal)
        wps = wps[1:]
        _waypoints(g, wps)
        arrivals[g["group_id"]] = _Arrival(origin, next_wp, is_hostile, merging and not wps)
        if wps:
            g["move_days_remaining"] = max(0.01, float(step_travel_days)) * (1 + _landfall(wps))
        else:
            g["move_days_remaining"] = 0.0
            g["status"] = status_ready

    if (tracks or sea_arrivals) and war_pairs:
        joined = resolve_passages(state, g_rows, sea_arrivals, war_pairs, tracks, dt_days)
        fleet_merges = [gid for gid in fleet_merges if gid not in joined]
        for group in g_rows:
            if group["group_id"] in joined:
                clear_readiness(group)
                if group["group_id"] in tracks or group["group_id"] in sea_arrivals:
                    _cancel(group, status_attacking)
                elif group.get("path_waypoints"):
                    _cancel(group, status_ready)
    if fleet_merges:
        g_rows, merged_units = resolve_merges(state, g_rows, fleet_merges)
        if merged_units is not None:
            state.update_table("sp2_units", merged_units)
    return len(sea_arrivals) + _settle_arrivals(state, g_rows, schema, arrivals, war_pairs, status_ready, status_attacking)


def _settle_arrivals(
    state: GameState, g_rows: list[dict], schema: pl.Schema, arrivals: dict[int, _Arrival],
    war_pairs: set[tuple[int, int]], status_ready: int, status_attacking: int,
) -> int:
    # Freeze all validated arrivals before contact. A row processed earlier
    # must not capture a region or fight someone who leaves on this step.
    origins = state.tables["sp2_unit_groups"]
    state.update_table("sp2_unit_groups", pl.DataFrame(g_rows, schema=schema))
    if not arrivals:
        return 0
    destinations = {move.target for move in arrivals.values()}
    touched = destinations | {move.origin for move in arrivals.values()}
    present = field_presence(state, g_rows, touched)
    incoming = set(arrivals)
    rejected = set()
    for region in sorted(destinations):
        rejected.update(_engage(
            state, region, present.get(region, []), incoming, war_pairs, status_attacking, status_ready,
        ))
    if rejected:
        # A third party may be at war with both sides of an existing battle.
        previous = {g["group_id"]: g for g in origins.filter(pl.col("group_id").is_in(sorted(rejected))).to_dicts()}
        for group in g_rows:
            gid = group["group_id"]
            if gid in rejected:
                group.update(previous[gid])
                _cancel(group, status_ready)
                del arrivals[gid]
        present = field_presence(state, g_rows, touched)

    claims = {}
    for rid, groups in present.items():
        for group in groups:
            move = arrivals.get(group["group_id"])
            if move and move.hostile:
                claims[rid] = group["owner_id"]
    departed = {m.origin for m in arrivals.values() if m.origin != m.target}
    merge_arrivals = [gid for gid, move in arrivals.items() if move.merge]
    if merge_arrivals:
        g_rows, merged_units = resolve_merges(state, g_rows, merge_arrivals)
        if merged_units is not None:
            state.update_table("sp2_units", merged_units)
    if rejected or merge_arrivals or any(g["status"] == status_attacking and g["group_id"] in arrivals for g in g_rows):
        state.update_table("sp2_unit_groups", pl.DataFrame(g_rows, schema=schema))
    settle_field_control(state, present, claims, departed)
    return len(arrivals)
