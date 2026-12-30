"""Country orders for a single active arena, keyed by the installed strategy IDs."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.sp2_combat_tables import BATTLE_ARENA_SIZE, CombatLookupTables
from sp2.systems.sp2_group_merge import clear_rendezvous
from sp2.systems.sp2_military_status import (
    COMBAT_STATUSES,
    STATUS_ATTACKING,
    STATUS_READY,
    can_participate,
)
from src.shared.state import GameState


def battle_options(tables: Mapping[str, pl.DataFrame], region: int) -> list[dict]:
    catalog = tables.get("sp2_battle_strategies")
    if catalog is None:
        return []
    domain = "Naval" if region == 0 else "Ground"
    return [
        row for row in catalog.iter_rows(named=True) if row["domain"] in ("Any", domain)
    ]


def side_members(arena: dict, side: str) -> set[int]:
    members = arena.get(side + "_countries")
    return {arena[side + "_country_id"]} if members is None else set(members)


def in_arena(arena: dict, group: dict) -> bool:
    """Only the fleets at a contact belong to it. Region zero spans all oceans."""
    return group.get("region_id") == arena["region_id"] and (
        arena["region_id"] != 0 or group.get("group_id") in (arena.get("fleet_ids") or ())
    )


def active_battle(
    tables: Mapping[str, pl.DataFrame], actor: int, region: int, group_id: int | None = None
) -> bool:
    arenas = tables.get("sp2_combat_arenas")
    return arenas is not None and any(
        row["is_active"]
        and row["region_id"] == region
        and (region != 0 or group_id is None or group_id in (row.get("fleet_ids") or ()))
        and actor in (side_members(row, "attacker") | side_members(row, "defender"))
        for row in arenas.iter_rows(named=True)
    )


def fighting(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    region: int | None,
    status: int | None,
    group_id: int | None = None,
) -> bool:
    # Defenders can still be fortified or parked during an encounter.
    return (
        region is not None
        and status in COMBAT_STATUSES
        and active_battle(tables, actor, region, group_id)
    )


def battle_types(state: GameState, arena: dict, actor: int) -> tuple[set[int], str]:
    """Resolve surviving unit types at this contact for strategy selection and authorization."""
    groups = state.tables.get("sp2_unit_groups")
    units = state.tables.get("sp2_units")
    designs = state.tables.get("sp2_unit_designs")
    if (
        groups is None
        or not {"owner_id", "region_id", "group_id", "status"} <= set(groups.columns)
        or units is None
        or not {"group_id", "owner_id", "qty", "design_id"} <= set(units.columns)
        or designs is None
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
    ):
        return set(), "Battle roster unavailable"
    live_groups = [
        g["group_id"]
        for g in groups.filter(
            (pl.col("owner_id") == actor) & (pl.col("region_id") == arena["region_id"])
        ).iter_rows(named=True)
        if can_participate(g) and in_arena(arena, g)
    ]
    roster = units.filter(
        (pl.col("owner_id") == actor)
        & pl.col("group_id").is_in(live_groups)
        & (pl.col("qty") > 0)
    )
    types = designs.filter(pl.col("design_id").is_in(roster["design_id"].implode()))
    if (
        types.height != roster["design_id"].n_unique()
        or not types["design_id"].is_unique().all()
    ):
        return set(), "Battle design unavailable"
    return set(types["unit_type_id"]), ""


def set_strategy(
    state: GameState,
    actor: int,
    arena_id: int,
    strategy_id: int,
    unit_type: int = 0,
    posture: str = "",
) -> tuple[bool, str]:
    arenas = state.tables.get("sp2_combat_arenas")
    positions = state.tables.get("sp2_arena_unit_positions")
    if not arena_id or arenas is None or positions is None or positions.is_empty():
        return False, "No active battle formations"
    matches = arenas.filter((pl.col("arena_id") == arena_id) & pl.col("is_active"))
    if matches.height != 1:
        return False, "Battle has ended or is unavailable"
    arena = matches.row(0, named=True)
    sides = [
        side for side in ("attacker", "defender") if actor in side_members(arena, side)
    ]
    if len(sides) != 1:
        return False, "Country is not a participant"
    options = battle_options(state.tables, arena["region_id"])
    selected = [entry for entry in options if entry["strategy_id"] == strategy_id]
    if len(selected) != 1:
        return False, "Strategy unavailable for this battle"
    choice = selected[0]
    manual = not (choice["attack"] or choice["defend"] or choice["retreat"])
    if (unit_type or posture) and (
        not manual or not unit_type or posture not in ("attacking", "defending")
    ):
        return False, "Invalid manual order"
    own = (pl.col("arena_id") == arena_id) & (pl.col("country_id") == actor)
    current = positions.filter(own)
    if current.is_empty() or not (current["side"] == sides[0]).all():
        return False, "No matching formations"
    live, reason = battle_types(state, arena, actor)
    if reason:
        return False, reason
    if (
        not live
        or not live.issubset(current["unit_type_id"])
        or (unit_type and unit_type not in live)
    ):
        return False, "Battle roster changed"
    kind = pl.col("unit_type_id")
    if unit_type:
        action = (
            pl.when(kind == unit_type).then(pl.lit(posture)).otherwise(pl.col("action"))
        )
    else:
        action = (
            pl.when(kind.is_in(choice["attack"]))
            .then(pl.lit("attacking"))
            .when(kind.is_in(choice["defend"]))
            .then(pl.lit("defending"))
            .otherwise(pl.col("action"))
        )
    if "strategy_id" not in positions:
        positions = positions.with_columns(
            pl.lit(0, dtype=pl.Int64).alias("strategy_id")
        )
    state.update_table(
        "sp2_arena_unit_positions",
        positions.with_columns(
            pl.when(own).then(action).otherwise(pl.col("action")).alias("action"),
            pl.when(own)
            .then(choice["retreat"])
            .otherwise(pl.col("is_retreating"))
            .alias("is_retreating"),
            pl.when(own)
            .then(strategy_id)
            .otherwise(pl.col("strategy_id"))
            .alias("strategy_id"),
        ),
    )
    return True, f"Battle {arena_id} — {choice['name']}"


def release_group(group: dict) -> None:
    """SDK sp2_data_control_layer.cpp:6172–6195 displaces the group locally."""
    clear_rendezvous(group)
    group["status"] = STATUS_READY
    for field, value in (
        ("move_region_id", group["region_id"]),
        ("move_days_remaining", 0.0),
        ("path_waypoints", []),
        ("waypoint_count", 0),
        ("path_node_ids", []),
        ("move_city_id", None),
    ):
        if field in group:
            group[field] = value
    offset = 0.25**2 * 1.1
    if group.get("longitude") is not None and group.get("latitude") is not None:
        group["longitude"] += offset
        if group["longitude"] > 180:
            group["longitude"] -= 360
        group["latitude"] = min(90.0, group["latitude"] + offset)


def _remove_positions(state: GameState, departures: dict[int, set[int]]) -> None:
    positions = state.tables.get("sp2_arena_unit_positions")
    if departures and positions is not None and not positions.is_empty():
        remove = pl.any_horizontal(
            (pl.col("arena_id") == ident) & pl.col("country_id").is_in(sorted(actors))
            for ident, actors in departures.items()
        )
        state.update_table("sp2_arena_unit_positions", positions.filter(~remove))


def reconcile_fleet_contacts(state: GameState) -> None:
    """Keep live naval contacts separate from historical participants (SDK GArena::RemoveGroup)."""
    arenas = state.tables.get("sp2_combat_arenas")
    groups = state.tables.get("sp2_unit_groups")
    if arenas is None or "fleet_ids" not in arenas or groups is None:
        return
    contacts = arenas.filter(pl.col("is_active") & (pl.col("region_id") == 0))
    if contacts.is_empty():
        return
    owners = dict(groups.filter(pl.col("region_id") == 0).select("group_id", "owner_id").iter_rows())
    changed = []
    departures: dict[int, set[int]] = {}
    for arena in contacts.iter_rows(named=True):
        attackers = side_members(arena, "attacker")
        defenders = side_members(arena, "defender")
        members = attackers | defenders
        fleets = sorted({gid for gid in arena["fleet_ids"] or () if owners.get(gid) in members})
        departed = members - {owners[gid] for gid in fleets}
        if fleets == arena["fleet_ids"] and not departed:
            continue
        arena["fleet_ids"] = fleets
        if departed:
            departures[arena["arena_id"]] = departed
            for side, countries in (("attacker", attackers), ("defender", defenders)):
                remaining = countries - departed
                arena[side + "_countries"] = sorted(remaining)
                if remaining and arena[side + "_country_id"] in departed:
                    arena[side + "_country_id"] = min(remaining)
        changed.append(arena)
    if changed:
        updates = pl.DataFrame(changed, schema=arenas.schema)
        state.update_table("sp2_combat_arenas", arenas.update(updates, on="arena_id", include_nulls=True))
        _remove_positions(state, departures)


def disengage_after_peace(state: GameState, ended: set[tuple[int, int]]) -> None:
    """SDK DeclarePeace (sp2_data_control_layer.cpp:1967–1993) withdraws the arena attacker."""
    arenas = state.tables.get("sp2_combat_arenas")
    if arenas is None or arenas.is_empty() or not ended:
        return
    rows = arenas.to_dicts()
    withdrawals: dict[int, set[int]] = {}
    releases: list[tuple[dict, set[int]]] = []
    stood_down: list[tuple[dict, set[int]]] = []
    for arena in rows:
        if not arena["is_active"]:
            continue
        attackers = side_members(arena, "attacker")
        defenders = side_members(arena, "defender")
        leaving = {a for a in attackers if any((a, d) in ended for d in defenders)}
        if not leaving:
            continue
        withdrawals[arena["arena_id"]] = leaving
        releases.append((arena, leaving))
        remaining = attackers - leaving
        arena["attacker_countries"] = sorted(remaining)
        if remaining:
            if arena["attacker_country_id"] in leaving:
                arena["attacker_country_id"] = min(remaining)
        else:
            # A ceasefire transfers neither ownership nor battle losses.
            arena["is_active"] = False
            stood_down.append((arena, defenders))
    if not withdrawals:
        return
    state.update_table("sp2_combat_arenas", pl.DataFrame(rows, infer_schema_length=None))
    _remove_positions(state, withdrawals)
    reconcile_fleet_contacts(state)
    groups = state.tables.get("sp2_unit_groups")
    if groups is not None and not groups.is_empty():
        group_rows = groups.to_dicts()
        for group in group_rows:
            if can_participate(group) and any(
                group["owner_id"] in actors and in_arena(arena, group) for arena, actors in releases
            ):
                release_group(group)
            elif group["status"] == STATUS_ATTACKING and any(
                group["owner_id"] in actors and in_arena(arena, group) for arena, actors in stood_down
            ):
                group["status"] = STATUS_READY
        state.update_table("sp2_unit_groups", pl.DataFrame(group_rows, schema=groups.schema))


def complete_retreats(
    arena: dict,
    positions: list[dict],
    groups: dict[int, dict],
    units: list[dict],
    indices: list[int],
    tables: CombatLookupTables,
) -> set[int]:
    """SDK sp2_combat_arena.cpp:1193–1240 waits only for surviving types."""
    pending = {
        (p["country_id"], p["unit_type_id"]): p
        for p in positions
        if p["arena_id"] == arena["arena_id"] and p["is_retreating"]
    }
    if not pending:
        return set()
    ready: dict[int, set[int]] = {}
    waiting: set[int] = set()
    for index in indices:
        unit = units[index]
        if unit["qty"] <= 0:
            continue
        actor = unit["owner_id"]
        position = pending.get((actor, tables.design(unit["design_id"]).unit_type_id))
        if position is None or position["position"] != (
            BATTLE_ARENA_SIZE if position["side"] == "attacker" else 0.0
        ):
            waiting.add(actor)
        else:
            ready.setdefault(actor, set()).add(unit["group_id"])
    leaving = ready.keys() - waiting
    for actor in sorted(leaving):
        for group_id in sorted(ready[actor]):
            release_group(groups[group_id])
    if leaving:
        positions[:] = [
            p
            for p in positions
            if p["arena_id"] != arena["arena_id"] or p["country_id"] not in leaving
        ]
    return leaving
