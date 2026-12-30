"""Standing readiness orders for deployed groups, SDK sp2_unit_mover.cpp:1372–1545."""

from collections.abc import Mapping
from math import isfinite

import polars as pl
from sp2.systems.battle_orders import active_battle
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.sp2_military_status import (
    FORTIFY_DAYS,
    PARK_DAYS,
    READINESS_ORDERS,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    preparing_move,
    readiness_days,
    remaining_mobilization,
)
from sp2.systems.sp2_movement import cancel_group_movement
from src.shared.state import GameState


def _one(table: pl.DataFrame | None, key: str, value: int) -> dict:
    if table is None or key not in table:
        return {}
    rows = table.filter(pl.col(key) == value)
    return rows.row(0, named=True) if rows.height == 1 else {}


def status_plan(
    tables: Mapping[str, pl.DataFrame], actor: int, group_id: int, order: str
) -> float | str:
    """Return days to the requested status or the reason for refusing it."""
    group = _one(tables.get("sp2_unit_groups"), "group_id", group_id)
    if group_id <= 0 or group.get("owner_id") != actor:
        return "Unit group not found or unauthorized"
    current = group.get("status")
    region = group.get("region_id")
    if (
        current not in (STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED, STATUS_MOVING)
        or group.get("deploy_due_day")
        or (region == 0 and (group_id, actor) not in naval_rosters(tables, [group_id]))
        or (region != 0 and not _one(tables.get("sp2_territories"), "id", region))
        or active_battle(tables, actor, region, group_id)
    ):
        return "Group is not available to change status"
    units = tables.get("sp2_units")
    if units is None or not {"group_id", "owner_id", "qty"}.issubset(units.columns):
        return "Missing unit roster"
    members = units.filter(pl.col("group_id") == group_id)
    if (
        not (members["qty"] > 0).any()
        or not (members["owner_id"] == actor).fill_null(False).all()
    ):
        return "No authorized units in group"
    target = READINESS_ORDERS[order]
    moving = current == STATUS_MOVING or preparing_move(group)
    if moving and not group.get("path_waypoints"):
        return "Missing movement route"
    pending = group.get("readiness_target")
    if group.get("bombard_region_id") and target == STATUS_READY and current == target:
        return 0.0
    if not moving and target == (pending if pending is not None else current):
        return "Group already has this status or order"
    if target == current:
        return 0.0
    if target == STATUS_PARKED:
        return PARK_DAYS
    delay = 0.0
    if current == STATUS_PARKED:
        remaining = remaining_mobilization(group)
        if remaining is None:
            government = _one(tables.get("sp2_countries"), "id", actor).get("gvt_type")
            if type(government) is not int:
                return "Missing government for mobilization"
            delay = readiness_days(government)
        elif not isfinite(remaining) or remaining <= 0:
            return "Invalid pending readiness"
        else:
            delay = remaining
    return delay + (FORTIFY_DAYS if target == STATUS_FORTIFIED else 0.0)


def change_status(
    state: GameState, actor: int, group_id: int, order: str
) -> tuple[bool, str]:
    delay = status_plan(state.tables, actor, group_id, order)
    if isinstance(delay, str):
        return False, delay
    group = _one(state.tables["sp2_unit_groups"], "group_id", group_id)
    if group["status"] == STATUS_MOVING or preparing_move(group) or group.get("bombard_region_id"):
        ok, reason = cancel_group_movement(state, actor, group_id)
        if not ok:
            return False, reason
    groups = state.tables["sp2_unit_groups"]
    if "readiness_target" not in groups:
        groups = groups.with_columns(
            pl.lit(None, pl.Int64).alias("readiness_target"),
            pl.lit(None, pl.Float64).alias("readiness_days"),
        )
    selected = pl.col("group_id") == group_id
    target = READINESS_ORDERS[order]
    changes = {
        "readiness_target": target if delay else None,
        "readiness_days": delay or None,
    }
    if not delay:
        changes["status"] = target
    state.update_table(
        "sp2_unit_groups",
        groups.with_columns(
            pl.when(selected)
            .then(pl.lit(value, groups.schema[key]))
            .otherwise(pl.col(key))
            .alias(key)
            for key, value in changes.items()
        ),
    )
    title = ("Parked", "Ready", "Fortified")[target]
    return True, f"Group {group_id}: {title}" + (f" in {delay:g} days" if delay else "")
