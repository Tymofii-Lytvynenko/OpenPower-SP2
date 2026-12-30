"""Regroup units after reaching a server-selected meeting position."""

import polars as pl
from sp2.systems.land_attack import ATTACK
from sp2.systems.land_routes import overland_roster, position
from sp2.systems.naval_routes import fleet_engagements, naval_rosters
from sp2.systems.offshore import BOMBARD_REGION
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_PARKED,
    STATUS_READY,
    clear_readiness,
    preparing_move,
)
from src.shared.state import GameState

# SDK sp2_constants.h:602 and sp2_unit_mover.cpp:53,625–629,1185–1246.
MERGE_WITH = 2
_MAX_DISTANCE_SQUARED = 0.0001


def can_receive(group: dict, actor: int, *, naval: bool = False) -> bool:
    return (
        group.get("owner_id") == actor
        and (group.get("group_id") or 0) > 0
        and (group.get("region_id") == 0 if naval else (group.get("region_id") or 0) > 0)
        and group.get("status") in (STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED)
        and not group.get("deploy_due_day")
        and not preparing_move(group)
        and position(group) is not None
    )


def clear_rendezvous(group: dict) -> None:
    if "wartime_passage" in group:
        group["wartime_passage"] = False
    if "return_from" in group:
        group["return_from"] = 0
    if "withdraw_from" in group:
        group["withdraw_from"] = 0
    if "attack_country_id" in group:
        group["attack_country_id"] = 0
        group["attack_longitude"] = group["attack_latitude"] = None
    if "merge_longitude" in group:
        group["merge_longitude"] = group["merge_latitude"] = None
    if "bombard_region_id" in group:
        group["bombard_region_id"] = 0
    if group.get("action_at_dest") in (MERGE_WITH, ATTACK, BOMBARD_REGION):
        group["action_at_dest"] = 0


def _nearby(source: dict, target: dict) -> bool:
    # An order records the position at issue time. A group that has since
    # moved away cannot pull the arriving roster across the map.
    return (
        target["group_id"] != source["group_id"]
        and target["region_id"] == source["region_id"]
        and can_receive(target, source["owner_id"], naval=source["region_id"] == 0)
        and (target["longitude"] - source["longitude"]) ** 2
        + (target["latitude"] - source["latitude"]) ** 2
        < _MAX_DISTANCE_SQUARED
    )


def resolve_merges(
    state: GameState, rows: list[dict], arrivals: list[int]
) -> tuple[list[dict], pl.DataFrame | None]:
    """Resolve simultaneous arrivals in ID order without mutating published tables."""
    units = state.tables.get("sp2_units")
    if units is None or not {"group_id", "owner_id", "unit_id", "qty"}.issubset(
        units.columns
    ):
        return rows, None
    groups = {g["group_id"]: g for g in rows}
    if (
        len(groups) != len(rows)
        or units["unit_id"].null_count()
        or not units["unit_id"].is_unique().all()
    ):
        return rows, None
    # Retain individual records, including training, HP and listing references.
    # The SDK does not publish CanMergeWith's compatibility predicate.
    valid: dict[int, bool] = {}
    fighting = fleet_engagements(state.tables)

    def eligible(group: dict) -> bool:
        gid = group["group_id"]
        if gid in fighting:
            return False
        if gid not in valid:
            roster = units.filter(pl.col("group_id") == gid)
            valid[gid] = (roster["owner_id"] == group["owner_id"]).fill_null(
                False
            ).all() and (
                (gid, group["owner_id"]) in naval_rosters(state.tables, [gid])
                if group["region_id"] == 0 else overland_roster(state, group["owner_id"], gid)
            )
        return valid[gid]

    result = units
    for source_id in sorted(arrivals):
        source = groups.get(source_id)
        if (
            not source
            or not can_receive(source, source["owner_id"], naval=source["region_id"] == 0)
            or not eligible(source)
        ):
            continue
        candidates = sorted(
            (gid for gid, target in groups.items() if _nearby(source, target))
        )
        target_id = next((gid for gid in candidates if eligible(groups[gid])), None)
        if target_id is None:
            continue
        clear_readiness(groups[target_id])
        result = result.with_columns(
            pl.when(pl.col("group_id") == source_id)
            .then(pl.lit(target_id, dtype=units.schema["group_id"]))
            .otherwise(pl.col("group_id"))
            .alias("group_id")
        )
        if "unit_count" in groups[target_id]:
            groups[target_id]["unit_count"] = (result["group_id"] == target_id).sum()
        del groups[source_id]
    return list(groups.values()), result if result is not units else None
