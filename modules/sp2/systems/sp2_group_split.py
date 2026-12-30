"""Validate and execute authoritative group splits."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.battle_orders import active_battle
from sp2.systems.land_routes import position
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.sp2_military_status import (
    STATUS_FORTIFIED,
    STATUS_PARKED,
    STATUS_READY,
)
from sp2.systems.unit_ids import next_unit_id, remember_unit_ids
from src.shared.state import GameState


def _hp_per_unit(tables: Mapping[str, pl.DataFrame], unit: dict) -> int | None:
    designs, types = tables.get("sp2_unit_designs"), tables.get("sp2_unit_type_defs")
    if (
        designs is None
        or types is None
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
        or not {"id", "hp"} <= set(types.columns)
    ):
        return None
    design = designs.filter(pl.col("design_id") == unit.get("design_id"))
    if design.height != 1:
        return None
    typ = types.filter(pl.col("id") == design["unit_type_id"].item())
    if typ.height != 1:
        return None
    hp = typ["hp"].item()
    return hp if type(hp) is int and hp > 0 else None


def split_blocker(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    group_id: int,
    split_units: tuple[tuple[int, int], ...] | None = None,
) -> str | None:
    groups, units = tables.get("sp2_unit_groups"), tables.get("sp2_units")
    if (
        type(actor) is not int
        or type(group_id) is not int
        or actor <= 0
        or group_id <= 0
        or groups is None
        or units is None
    ):
        return "Invalid group"
    if not {"group_id", "owner_id", "region_id", "status"} <= set(
        groups.columns
    ) or not {"unit_id", "group_id", "owner_id", "qty"} <= set(units.columns):
        return "Missing military data"
    if (
        groups["group_id"].null_count()
        or not groups["group_id"].is_unique().all()
        or units["unit_id"].null_count()
        or not units["unit_id"].is_unique().all()
    ):
        return "Ambiguous military identities"
    found = groups.filter(pl.col("group_id") == group_id)
    if found.height != 1:
        return "Group not found"
    group = found.row(0, named=True)
    if (
        group["owner_id"] != actor
        or type(group["region_id"]) is not int
        or group["region_id"] < 0
        or position(group) is None
        or group["status"] not in (STATUS_PARKED, STATUS_READY, STATUS_FORTIFIED)
    ):
        return "Group is not eligible"
    territories = tables.get("sp2_territories")
    if group["region_id"] == 0:
        if (group_id, actor) not in naval_rosters(tables, [group_id]):
            return "Group is not a deployed fleet"
    elif (
        territories is None
        or "id" not in territories
        or group["region_id"] not in territories["id"]
    ):
        return "Group is not deployed in a known territory"
    if (
        any(
            group.get(k)
            for k in (
                "deploy_due_day",
                "path_waypoints",
                "path_node_ids",
                "waypoint_count",
                "action_at_dest",
                "move_days_remaining",
            )
        )
        or group.get("readiness_target") is not None
    ):
        return "Group has an active order"
    if active_battle(tables, actor, group["region_id"], group["group_id"]):
        return "Group is in battle"
    roster = units.filter(pl.col("group_id") == group_id).to_dicts()
    if not roster or any(
        u["owner_id"] != actor
        or type(u["qty"]) is not int
        or u["qty"] <= 0
        or type(u["unit_id"]) is not int
        or u["unit_id"] <= 0
        for u in roster
    ):
        return "Invalid group roster"
    if sum(u["qty"] for u in roster) < 2:
        return "Group must contain at least two units"
    ids = {u["unit_id"] for u in roster}
    for table, column in (
        ("sp2_training_queue", "unit_id"),
        ("sp2_selling_units", "unit_id"),
    ):
        attached = tables.get(table)
        if (
            attached is not None
            and not attached.is_empty()
            and (
                column not in attached.columns
                or any(v in ids for v in attached[column])
            )
        ):
            return "Group has attached unit orders"
    if split_units is None:
        return None
    if not isinstance(split_units, (tuple, list)) or not split_units:
        return "Select units to split"
    selected = {}
    for entry in split_units:
        if not isinstance(entry, (tuple, list)) or len(entry) != 2:
            return "Invalid split selection"
        uid, qty = entry
        if (
            type(uid) is not int
            or type(qty) is not int
            or uid not in ids
            or uid in selected
            or qty <= 0
        ):
            return "Invalid split selection"
        selected[uid] = qty
    if sum(selected.values()) >= sum(u["qty"] for u in roster):
        return "Source group must retain units"
    missiles = tables.get("sp2_missiles")
    for unit in roster:
        qty = selected.get(unit["unit_id"], 0)
        if qty > unit["qty"]:
            return "Invalid split quantity"
        if not qty or qty == unit["qty"]:
            continue
        if unit.get("missile_count") not in (None, 0) or (
            missiles is not None
            and not missiles.is_empty()
            and (
                "sub_id" not in missiles.columns
                or unit["unit_id"] in missiles["sub_id"]
            )
        ):
            return "Partial stacks with missiles cannot be split"
        if "hp" in unit:
            hp, per = unit["hp"], _hp_per_unit(tables, unit)
            if (
                type(hp) is not int
                or per is None
                or not max(qty * per, (unit["qty"] - 1) * per) < hp <= unit["qty"] * per
            ):
                return "Ambiguous unit health"
    return None


def split_group(
    state: GameState,
    actor: int,
    group_id: int,
    split_units: tuple[tuple[int, int], ...],
    source_qty: int,
) -> tuple[bool, str]:
    if not split_units:
        return False, "Select units to split"
    blocker = split_blocker(state.tables, actor, group_id, split_units)
    if blocker:
        return False, blocker
    groups, units = state.tables["sp2_unit_groups"], state.tables["sp2_units"]
    source = units.filter(pl.col("group_id") == group_id).to_dicts()
    if sum(row["qty"] for row in source) != source_qty:
        return False, "Source quantity has changed"
    new_id = groups["group_id"].max() + 1
    next_unit = next_unit_id(state)
    selected = dict(split_units)
    new_group = groups.filter(pl.col("group_id") == group_id).row(0, named=True)
    new_group.update(group_id=new_id, status=STATUS_READY)
    additions = []
    updates: dict[str, dict[int, int]] = {}
    for unit in sorted(source, key=lambda row: row["unit_id"]):
        uid = unit["unit_id"]
        qty = selected.get(uid, 0)
        if not qty:
            continue
        if qty == unit["qty"]:
            # A whole stack keeps its identity and any attached references.
            updates.setdefault("group_id", {})[uid] = new_id
            continue
        new = dict(unit, unit_id=next_unit, group_id=new_id, qty=qty)
        next_unit += 1
        updates.setdefault("qty", {})[uid] = unit["qty"] - qty
        if "hp" in unit:
            # SDK sp2_data_control_layer.cpp:7461–7495 leaves damage in the
            # source stack. Training belongs to the specific selected row.
            per = _hp_per_unit(state.tables, unit)
            if per is None:
                return False, "Missing unit health"
            new["hp"] = qty * per
            updates.setdefault("hp", {})[uid] = unit["hp"] - new["hp"]
        additions.append(new)
    try:
        new_units = units.with_columns(
            pl.col("unit_id")
            .replace_strict(
                values, default=pl.col(field), return_dtype=units.schema[field]
            )
            .alias(field)
            for field, values in updates.items()
        )
        if additions:
            new_units = pl.concat(
                [new_units, pl.DataFrame(additions, schema=units.schema)]
            )
        if "unit_count" in new_group:
            new_group["unit_count"] = len(selected)
            remaining = len(source) - len(updates.get("group_id", {}))
            groups = groups.with_columns(
                pl.when(pl.col("group_id") == group_id)
                .then(pl.lit(remaining, dtype=groups.schema["unit_count"]))
                .otherwise(pl.col("unit_count"))
                .alias("unit_count")
            )
        new_groups = pl.concat(
            [groups, pl.DataFrame([new_group], schema=groups.schema)]
        )
    except (OverflowError, ValueError, TypeError, pl.exceptions.PolarsError):
        return False, "Military identity allocation failed"
    state.update_table("sp2_unit_groups", new_groups)
    state.update_table("sp2_units", new_units)
    if additions:
        remember_unit_ids(state)
    return True, "Group split"
