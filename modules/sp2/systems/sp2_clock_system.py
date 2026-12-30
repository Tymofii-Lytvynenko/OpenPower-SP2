"""Minimal deterministic SP2 simulation clock system for the first vertical slice."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any, ClassVar

from src.shared.actions import ActionSetGameSpeed, ActionSetPaused
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)


class SP2ClockSystem(ISystem, ICheckpointedSystem):
    """Advances SP2 simulation time deterministically without depending on OpenPower-Base."""

    access = SystemAccess(
        reads=frozenset({"sp2_world_meta"}),
        writes=frozenset(),
        handles=frozenset({ActionSetGameSpeed, ActionSetPaused}),
        phase=SystemPhase.CLOCK,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "epoch_year": SYSTEM_STATE_CHECKPOINT,
        "minute_remainder": SYSTEM_STATE_CHECKPOINT,
        "initialized_from_world_meta": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.epoch_year = 0
        self.minute_remainder = 0.0
        self.initialized_from_world_meta: bool = False

    @property
    def id(self) -> str:
        return "sp2.clock"

    @property
    def dependencies(self) -> list[str]:
        return []

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.epoch_year = int(data.get("epoch_year", 0))
        self.minute_remainder = float(data.get("minute_remainder", 0.0))
        self.initialized_from_world_meta = bool(self.epoch_year)

    def update(self, state: GameState, delta_time: float) -> None:
        if not self.initialized_from_world_meta:
            meta = state.tables.get("sp2_world_meta")
            if meta is not None and not meta.is_empty() and "starting_year" in meta.columns:
                state.time.year = int(meta["starting_year"][0])
            # Reusing the displayed year adds previous years again after January 1.
            self.epoch_year = state.time.year or 2001
            self.initialized_from_world_meta = True

        for action in state.current_actions:
            if isinstance(action, ActionSetPaused):
                state.time.is_paused = action.is_paused
            elif isinstance(action, ActionSetGameSpeed):
                state.time.speed_level = max(1, min(5, int(action.speed_level)))

        if state.time.is_paused:
            return

        # Carry rounding error so short ticks cannot manufacture elapsed time.
        elapsed = self.minute_remainder + max(0.0, delta_time) * 60.0 * state.time.speed_level
        minutes_delta = max(0, round(elapsed))
        self.minute_remainder = elapsed - minutes_delta
        state.time.total_minutes += minutes_delta
        # Downstream systems consume a continuous day, including between country turns.
        state.globals["sp2_game_time_days"] = state.time.total_minutes / 1440.0
        base_dt = datetime(self.epoch_year, 1, 1) + timedelta(
            minutes=state.time.total_minutes
        )
        state.time.year = base_dt.year
        state.time.month = base_dt.month
        state.time.day = base_dt.day
        state.time.hour = base_dt.hour
        state.time.minute = base_dt.minute
        state.time.date_str = base_dt.strftime("%Y-%m-%d %H:%M")
