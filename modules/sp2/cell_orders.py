"""Interactive constraints on the existing abstract cell lifecycle."""

from collections.abc import Mapping
from typing import cast

import polars as pl
from sp2.authority import valid_parameters
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_DORMANT,
    CELL_STATE_PREPARING_MISSION,
    CELL_STATE_READY_TO_EXECUTE,
    MISSION_ASSASSINATION,
    MISSION_COUP_ETAT,
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
    MISSION_TERRORISM,
    TRAINING_ELITE,
    SP2CovertAction,
    mission_blocker,
    normalize_training_tier,
)

_INTERACTIVE_MISSIONS = (
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
    MISSION_ASSASSINATION,
    MISSION_TERRORISM,
    MISSION_COUP_ETAT,
)


def cell_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2CovertAction
) -> str | None:
    if not valid_parameters(action) or action.action_type not in (
        "create_cell",
        "train_cell",
        "disband_cell",
        "deploy_cell",
        "set_dormant",
        "activate_cell",
        "prepare_mission",
        "execute_mission",
        "cancel_mission",
    ):
        return "Unsupported cell order"
    orders = action.orders()
    if not orders:
        return "Invalid cell selection"
    for order in orders:
        reason = _single_blocker(tables, order)
        if reason:
            return reason
    return None


def _target_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2CovertAction
) -> str | None:
    op = action.action_type
    if op != "prepare_mission" and (
        action.country_to_frame or action.specific_target != -1 or action.target_sector
    ):
        return "Unexpected mission settings"
    if not action.target_country_id:
        return None
    if op not in ("create_cell", "deploy_cell", "prepare_mission"):
        return "Unexpected target"
    countries = tables.get("sp2_countries")
    if countries is None or not {"id", "activated"} <= set(countries.columns):
        return "Missing country roster"
    target = countries.filter(pl.col("id") == action.target_country_id)
    if target.height != 1 or not target["activated"].item():
        return "Country unavailable"
    return None


def _deployment_or_mission_blocker(
    tables: Mapping[str, pl.DataFrame],
    selected: pl.DataFrame,
    action: SP2CovertAction,
) -> str | None:
    if "assigned_country" not in selected or not action.target_country_id:
        return "Missing assignment"
    assigned = cast(list[int | None], selected["assigned_country"].to_list())[0]
    same = action.target_country_id == assigned
    if action.action_type == "deploy_cell":
        return "Already assigned" if same else None
    if not same:
        return "Assignment changed"
    if action.mission_type not in _INTERACTIVE_MISSIONS:
        return "Unavailable mission"
    if (
        action.mission_type in (MISSION_ESPIONAGE, MISSION_SABOTAGE)
        and action.specific_target < 0
    ):
        return "Select a target"
    return mission_blocker(
        tables,
        action.actor_country_id,
        action.target_country_id,
        action.mission_type,
        action.mission_complexity,
        action.target_sector,
        action.specific_target,
        action.country_to_frame,
    )


def _state_action_blocker(selected: pl.DataFrame, status: int, op: str) -> str | None:
    if op == "cancel_mission":
        return (
            None
            if status in (CELL_STATE_PREPARING_MISSION, CELL_STATE_READY_TO_EXECUTE)
            else "No mission"
        )
    if op == "execute_mission":
        return None if status == CELL_STATE_READY_TO_EXECUTE else "Mission not ready"
    if status not in (CELL_STATE_ACTIVE, CELL_STATE_DORMANT):
        return "Cell unavailable"
    if op == "set_dormant" and status != CELL_STATE_ACTIVE:
        return "Cell already dormant"
    if op == "activate_cell" and status != CELL_STATE_DORMANT:
        return "Cell already active"
    training = cast(list[int], selected["training"].to_list())[0]
    if op == "train_cell" and normalize_training_tier(training) >= TRAINING_ELITE:
        return "Already elite"
    return None


def _single_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2CovertAction
) -> str | None:
    op = action.action_type
    cells = tables.get("sp2_covert_cells")
    if cells is None or not {
        "training",
        "actual_status",
        "owner_id",
        "cell_id",
        "name",
    } <= set(cells.columns):
        return "Missing cell records"
    target_err = _target_blocker(tables, action)
    if target_err:
        return target_err
    if op == "create_cell":
        name = action.cell_name.strip()
        if (
            action.cell_id
            or not 1 <= len(name) <= 96
            or not name.isprintable()
            or "##" in name
        ):
            return "Invalid cell name"
        return None
    selected = cells.filter(pl.col("cell_id") == action.cell_id)
    if selected.height != 1 or selected["owner_id"].item() != action.actor_country_id:
        return "Invalid cell"
    status = cast(list[int], selected["actual_status"].to_list())[0]
    state_err = _state_action_blocker(selected, status, op)
    if state_err or op not in ("deploy_cell", "prepare_mission"):
        return state_err
    return _deployment_or_mission_blocker(tables, selected, action)
