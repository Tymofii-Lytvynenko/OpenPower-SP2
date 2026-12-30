"""SDK 1.5.7 GDataControlLayer::DisbandUnits, called inside the military transaction."""

from collections.abc import Mapping
from typing import cast

import polars as pl
from sp2.systems.battle_orders import fighting
from sp2.systems.sp2_manpower import adjust_manpower
from sp2.systems.unit_ids import remember_unit_ids
from src.shared.state import GameState

DISBAND_DEFERRED = "Cannot disband during deployment or combat"


def disband_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, unit_id: int
) -> str | None:
    units = tables.get("sp2_units")
    groups = tables.get("sp2_unit_groups")
    if not unit_id or units is None or groups is None:
        return "Missing unit or group"
    selected = units.filter(pl.col("unit_id") == unit_id)
    if selected.height != 1 or selected["owner_id"].item() != actor:
        return "Missing, ambiguous or foreign unit"
    group = groups.filter(pl.col("group_id") == selected["group_id"].item())
    if group.height != 1 or group["owner_id"].item() != actor:
        return "Missing, ambiguous or foreign group"
    # The save enum uses 4 for InDeployement and 5 for Attacking.
    status = group["status"].item()
    if status not in (0, 1, 2, 3, 6, 7, 8, 9, 10) or fighting(
        tables,
        actor,
        group["region_id"].item() if "region_id" in group else None,
        status,
        cast(int, group["group_id"].item()),
    ):
        return DISBAND_DEFERRED
    missiles = tables.get("sp2_missiles")
    if missiles is not None and "sub_id" in missiles and unit_id in missiles["sub_id"]:
        return "Cannot disband a unit carrying missiles"
    return None


def disband(state: GameState, actor: int, unit_id: int) -> str | None:
    blocker = disband_blocker(state.tables, actor, unit_id)
    if blocker:
        return blocker
    units = state.tables["sp2_units"]
    groups = state.tables["sp2_unit_groups"]
    unit = units.filter(pl.col("unit_id") == unit_id).row(0, named=True)
    group_id = unit["group_id"]
    designs = state.tables.get("sp2_unit_designs")
    if designs is not None and "unit_type_id" in designs:
        design = designs.filter(pl.col("design_id") == unit["design_id"])
        if design.height != 1:
            return "Missing or ambiguous design"
        if design["unit_type_id"].item() == 1:
            # Reverse the existing infantry manpower accounting used by production.
            error = adjust_manpower(state, actor, unit["qty"])
            if error:
                return error

    remember_unit_ids(state)
    # Remove outstanding references before retiring the stack.
    for name in ("sp2_training_queue", "sp2_selling_units"):
        table = state.tables.get(name)
        if table is not None and not table.is_empty():
            state.update_table(
                name, table.filter(pl.col("unit_id").ne_missing(unit_id))
            )

    survivors = units.filter(pl.col("unit_id").ne_missing(unit_id))
    state.update_table("sp2_units", survivors)
    count = survivors.filter(pl.col("group_id") == group_id).height
    selected = pl.col("group_id") == group_id
    # Each country keeps its permanent production queue, even when empty.
    if not count and groups.filter(selected)["status"].item() != 10:
        groups = groups.filter(pl.col("group_id").ne_missing(group_id))
    elif "unit_count" in groups:
        groups = groups.with_columns(
            pl.when(selected)
            .then(count)
            .otherwise(pl.col("unit_count"))
            .alias("unit_count")
        )
    state.update_table("sp2_unit_groups", groups)
    return None
