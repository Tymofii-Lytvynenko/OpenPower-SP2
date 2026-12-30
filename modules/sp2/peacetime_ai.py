"""Coordinator for peacetime foreign movement and force-lifecycle reviews."""

from __future__ import annotations

from typing import cast

from sp2.peacetime_forces import PeacetimeForceOrder, plan_peacetime_forces
from sp2.peacetime_movement import plan_peacetime_movement
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    SP2MilitaryActionResult,
    execute_military_action,
)
from sp2.transactions import atomic
from sp2.war_procurement import Acquisition
from src.shared.state import GameState


@atomic
def _execute_peacetime_acquisition(
    state: GameState, order: Acquisition
) -> SP2MilitaryActionResult:
    draft = order.prototype
    if draft is not None:
        max_id = cast(int | None, state.tables["sp2_unit_designs"]["design_id"].max())
        serial = (max_id or 0) + 1
        created = execute_military_action(
            state,
            SP2MilitaryAction(
                order.principal,
                "create_design",
                order.actor,
                unit_type_id=draft.kind,
                design_name=f"{order.actor}-{draft.kind}-{serial}",
                design_specs=draft.specs(),
            ),
        )
        if not created.accepted:
            return created
        return execute_military_action(
            state,
            SP2MilitaryAction(
                order.principal,
                "build_units",
                order.actor,
                design_id=created.war_id,
                qty=order.qty,
            ),
        )
    return execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            "buy_used_unit" if order.lot else "build_units",
            order.actor,
            target_country_id=order.builder,
            design_id=order.design,
            unit_id=order.lot,
            qty=order.qty,
        ),
    )


def _execute_force_order(
    state: GameState, order: PeacetimeForceOrder
) -> SP2MilitaryActionResult:
    if order.acquisition is not None:
        return _execute_peacetime_acquisition(state, order.acquisition)
    return execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            order.action_type,
            order.country,
            unit_id=order.unit_id,
            design_id=order.design_id,
            qty=order.qty,
        ),
    )


def review_peacetime_military(state: GameState) -> int:
    """Execute peacetime force-management and ExamineUnitMovement orders."""
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return 0
    executed = 0
    for force in plan_peacetime_forces(state):
        if _execute_force_order(state, force).accepted:
            executed += 1
    for move in plan_peacetime_movement(state):
        result = execute_military_action(
            state,
            SP2MilitaryAction(
                move.principal,
                move.action_type,
                move.country,
                group_id=move.group_id,
                target_region_id=move.target_region_id,
                merge_with_group_id=move.merge_with_group_id,
            ),
        )
        if result.accepted:
            executed += 1
    return executed
