"""Round-robin scheduler with explicit callback and accelerated host semantics.

SDK 1.5.7 GWorldBehavior::Iterate schedules once at actual callback time.
Accelerated steps instead replay nominal deadlines for headless bulk stepping.
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import Any, ClassVar

from sp2.controllers import advance_controllers
from sp2.diplomatic_pilot import DiplomaticPolicy, review_diplomatic
from sp2.domestic import BudgetAction, DomesticAction, dispatch_domestic
from sp2.economic_events import apply_turn_events, event_draws
from sp2.pilot import Policy, feedback, review
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CHECKPOINT,
    SYSTEM_STATE_HELPER,
    export_declared_checkpoint_state,
)

SP2_ITERATION_STEP_DAYS = 0.0705
MINUTES_PER_DAY = 1440.0


class SP2SchedulerSystem(ISystem, ICheckpointedSystem):
    """Authoritative SP2 round-robin country and global economic cycle scheduler."""

    access = SystemAccess(
        reads=frozenset({
            "sp2_countries", "sp2_country_resources", "sp2_parties",
            "sp2_territories", "sp2_treaties", "sp2_fiscal_history", "sp2_relations", "sp2_wars",
        }),
        writes=frozenset({
            "sp2_countries", "sp2_country_resources", "sp2_parties",
            "sp2_territories", "sp2_relations",
        }),
        handles=frozenset({DomesticAction, BudgetAction}),
        phase=SystemPhase.CLOCK,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "pilot_policy": SYSTEM_STATE_HELPER,
        "diplomatic_policy": SYSTEM_STATE_HELPER,
        "internal_counter": SYSTEM_STATE_CHECKPOINT,
        "next_iteration_days": SYSTEM_STATE_CHECKPOINT,
        "last_budget_iteration_days": SYSTEM_STATE_CHECKPOINT,
        "iteration_step_days": SYSTEM_STATE_CHECKPOINT,
        "callback_mode": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(
        self,
        *,
        pilot_policy: Policy | None = None,
        diplomatic_policy: DiplomaticPolicy | None = None,
        callback_mode: bool = False,
        internal_counter: int = 1,
        next_iteration_days: float = 0.0,
        last_budget_iteration_days: float = 0.0,
        iteration_step_days: float = SP2_ITERATION_STEP_DAYS,
    ) -> None:
        if type(callback_mode) is not bool:
            raise ValueError("Expected boolean callback_mode")
        self.callback_mode = callback_mode
        self.pilot_policy = pilot_policy or Policy()
        self.diplomatic_policy = diplomatic_policy or DiplomaticPolicy()
        self.internal_counter: int = max(1, int(internal_counter))
        self.next_iteration_days: float = float(next_iteration_days)
        self.last_budget_iteration_days: float = float(last_budget_iteration_days)
        self.iteration_step_days: float = float(iteration_step_days)
        self._validate_cursor()

    def _validate_cursor(self) -> None:
        # A corrupt interval used to fall back to a million iterations per day.
        if (
            not all(
                isfinite(t) and t >= 0
                for t in (
                    self.next_iteration_days,
                    self.last_budget_iteration_days,
                    self.iteration_step_days,
                )
            )
            or self.iteration_step_days < 1e-6
        ):
            raise ValueError("Invalid scheduler checkpoint")

    @property
    def id(self) -> str:
        return "sp2.scheduler"

    @property
    def dependencies(self) -> list[str]:
        return ["sp2.clock"]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        cursor = SP2SchedulerSystem(
            callback_mode=data.get("callback_mode", False),
            internal_counter=int(data.get("internal_counter", 1)),
            next_iteration_days=float(data.get("next_iteration_days", 0)),
            last_budget_iteration_days=float(data.get("last_budget_iteration_days", 0)),
            iteration_step_days=float(
                data.get("iteration_step_days", SP2_ITERATION_STEP_DAYS)
            ),
        )
        self.callback_mode = cursor.callback_mode
        self.internal_counter = cursor.internal_counter
        self.next_iteration_days = cursor.next_iteration_days
        self.last_budget_iteration_days = cursor.last_budget_iteration_days
        self.iteration_step_days = cursor.iteration_step_days

    def next_hour(self) -> int:
        # The deadline is exclusive even when it falls on an exact hour.
        return int(self.next_iteration_days * 24) + 1

    def following_hour(self, hour: int) -> int:
        return int((hour / 24 + self.iteration_step_days) * 24) + 1

    def batch_stop(self, state: GameState, end: int) -> int:
        """Keep cycle settlement and each event at the start of a batch."""
        ids = state.tables["sp2_countries"]["id"].sort().to_list()
        start = self.internal_counter - 1 if self.internal_counter <= len(ids) else 0
        hour = self.next_hour()
        turns = []
        for cid in ids[start:]:
            if hour * 60 > end:
                break
            turns.append((cid, hour / 24))
            hour = self.following_hour(hour)
        if not turns:
            return end
        # Earlier countries must settle before the next shock can alter
        # production across treaty partners. Never mutate during lookahead.
        events = event_draws(state, turns[1:])
        if events:
            first_day = events[0].day
            return round(max(day for _, day in turns if day < first_day) * MINUTES_PER_DAY)
        if hour * 60 <= end:
            return round(turns[-1][1] * MINUTES_PER_DAY)
        return end

    def update(self, state: GameState, delta_time: float) -> None:
        scheduled_countries: list[tuple[int, float]] = []
        global_cycle_elapsed_days: list[float] = []

        if state.time.is_paused:
            state.globals["sp2_scheduled_countries"] = scheduled_countries
            state.globals["sp2_global_cycles_elapsed_days"] = global_cycle_elapsed_days
            return

        # IMF contributions and budget debits must see the same policy in a tick.
        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty():
            state.globals["sp2_scheduled_countries"] = scheduled_countries
            state.globals["sp2_global_cycles_elapsed_days"] = global_cycle_elapsed_days
            return

        # The cursor is an ordinal. Imported IDs can be sparse or reordered.
        if "id" not in countries or not countries.schema["id"].is_integer():
            raise ValueError("Country IDs must be integers")
        ids = countries["id"]
        nb_country = countries.height
        if ids.null_count() or ids.n_unique() != nb_country:
            raise ValueError("Country IDs must be unique and non-null")
        review(state, self.pilot_policy)
        review_diplomatic(state, self.diplomatic_policy)
        advance_controllers(state)
        dispatch_domestic(state)
        feedback(state)
        country_ids = ids.sort().to_list()
        if self.internal_counter > nb_country:
            self.internal_counter = 1
        game_time_days = state.time.total_minutes / MINUTES_PER_DAY
        step = self.iteration_step_days

        while game_time_days > self.next_iteration_days:
            # Late callbacks must not replay missed turns or carry their lateness
            # into the next deadline. Bulk stepping has no callback timestamps.
            iter_time = (
                game_time_days if self.callback_mode else self.next_iteration_days
            )
            if state.globals.get("sp2_hourly_callbacks"):
                iter_time = self.next_hour() / 24
                if iter_time > game_time_days:
                    break
            if self.internal_counter == 1:
                elapsed = max(0.0, iter_time - self.last_budget_iteration_days)
                global_cycle_elapsed_days.append(elapsed)
                self.last_budget_iteration_days = iter_time

            scheduled_countries.append(
                (country_ids[self.internal_counter - 1], iter_time)
            )
            self.internal_counter += 1
            if self.internal_counter > nb_country:
                self.internal_counter = 1
            self.next_iteration_days = iter_time + step

        state.globals["sp2_scheduled_countries"] = scheduled_countries
        state.globals["sp2_global_cycles_elapsed_days"] = global_cycle_elapsed_days
        apply_turn_events(state, scheduled_countries)
