"""Headless SP2 time adapter. Commit complete game days in deterministic order."""

from collections.abc import Mapping
from typing import Protocol, cast

from sp2.advisors import review_player_advisors
from sp2.conflict_review import review_conflicts
from sp2.defense_access import review_defense_access
from sp2.development_cooperation import review_development
from sp2.domestic_ai import review_domestic_ai
from sp2.economy_orders import review_trade_offers
from sp2.nuclear_ai import review_nuclear_ai
from sp2.open_membership import review_membership
from sp2.peacetime_ai import review_peacetime_military
from sp2.player_history import record_player_day
from sp2.resource_ai import review_resource_economy
from sp2.sovereign_bankruptcy import review_economic_failure
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from sp2.treaty_initiatives import review_treaty_initiatives
from sp2.treaty_responses import review_treaty_invitations
from src.shared.actions import GameAction
from src.shared.state import GameState


class Result(Protocol):
    @property
    def success(self) -> bool: ...


class Host(Protocol):
    @property
    def systems_map(self) -> Mapping[str, object]: ...

    def step(
        self, state: GameState, actions: list[GameAction], delta_time: float, /
    ) -> Result: ...


def _advance_day(
    host: Host,
    state: GameState,
    cursor: SP2SchedulerSystem,
    turns: list[tuple[int, float]],
) -> None:
    if state.globals.get("sp2_foreign_management") is True:
        review_trade_offers(state)
        review_treaty_invitations(state)
        review_development(state)
        membership_due = state.globals.get("sp2_next_membership_review")
        run_initiatives = (
            type(membership_due) is int and state.time.total_minutes >= membership_due
        )
        review_membership(state)
        if run_initiatives:
            review_treaty_initiatives(state)
        review_domestic_ai(state)
        review_nuclear_ai(state)
    review_player_advisors(state)
    end = state.time.total_minutes + 1440
    while state.time.total_minutes < end:
        stop = cursor.batch_stop(state, end)
        hours = (stop - state.time.total_minutes) / (60 * state.time.speed_level)
        if (
            hours <= 0
            or not host.step(state, [], hours).success
            or state.time.total_minutes != stop
        ):
            raise RuntimeError("SP2 frame did not commit at its scheduled boundary")
        # A rejected atomic order may have rebound the globals dictionary.
        scheduled = cast(
            list[tuple[int, float]], state.globals["sp2_scheduled_countries"]
        )
        turns.extend(scheduled)
        review_conflicts(state)
        review_defense_access(state)
        review_peacetime_military(state)
        review_resource_economy(state)
        review_economic_failure(state)
    record_player_day(state)


def advance(host: Host, state: GameState, minutes: int) -> list[tuple[int, float]]:
    """Accept simulated minutes. Pending fractions survive ordinary host saves."""
    if type(minutes) is not int or minutes < 0:
        raise ValueError("Expected nonnegative whole game minutes")
    turns: list[tuple[int, float]] = []
    if state.time.is_paused or not minutes:
        return turns
    cursor = host.systems_map.get("sp2.scheduler")
    if not isinstance(cursor, SP2SchedulerSystem):
        raise TypeError("Register the SP2 scheduler before advancing")
    # A native campaign may already have settled at country one. Starting
    # from epoch double-charges the elapsed part of its first rotation.
    if "sp2_import_cursor" in state.globals:
        cursor.import_persistent_state(state.globals["sp2_import_cursor"])
        del state.globals["sp2_import_cursor"]
    if cursor.callback_mode:
        raise ValueError("External callbacks cannot be combined with virtual callbacks")
    data = state.globals
    pending = data.get("sp2_pending_minutes", 0)
    if type(pending) is not int or not 0 <= pending < 1440:
        raise ValueError("Invalid pending game minutes")
    if cursor.next_hour() * 60 <= state.time.total_minutes:
        raise ValueError("Restore a current scheduler cursor before advancing")
    data["sp2_hourly_callbacks"] = True
    days, data["sp2_pending_minutes"] = divmod(pending + minutes, 1440)
    for _ in range(days):
        _advance_day(host, state, cursor, turns)
    return turns
