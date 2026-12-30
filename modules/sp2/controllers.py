"""Opt-in controller contracts. No autonomous system is registered."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from types import MappingProxyType

import polars as pl
from sp2.authority import authorized, foreign_principal, valid_parameters
from sp2.domestic import (
    FLAGS,
    RATES,
    RATIO_EXPENSE_COLUMNS,
    RESOURCE_FIELDS,
    BudgetAction,
    DomesticAction,
)
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.actions import GameAction
from src.shared.state import GameState


@dataclass(frozen=True)
class Objective:
    name: str
    command: type[GameAction]
    fields: tuple[str, ...]


def register_objectives(*entries: Objective) -> Mapping[str, Objective]:
    registry: dict[str, Objective] = {}
    for entry in entries:
        if not entry.name.strip() or entry.name in registry or not entry.fields:
            raise ValueError("Missing or duplicate objective")
        if not issubclass(entry.command, GameAction):
            raise TypeError("Expected a GameAction")
        registry[entry.name] = entry
    return MappingProxyType(registry)


OBJECTIVES = register_objectives(
    Objective(
        "pilot",
        DomesticAction,
        (
            "budget_expense_ratio_propaganda",
            "budget_expense_ratio_tourism",
            "budget_expense_ratio_government",
            "budget_expense_ratio_healthcare",
            "budget_expense_ratio_education",
            "personal_income_tax",
            "freedom_of_speech",
            "cereals_taxes",
        ),
    ),
    Objective(
        "treaties",
        SP2DiplomaticAction,
        (
            "create_treaty",
            "join_treaty",
            "leave_treaty",
            "suspend_member",
            "terminate_treaty",
        ),
    ),
    Objective("settlement", SP2MilitaryAction, ("offer_peace",)),
    Objective("research", SP2MilitaryAction, ("start_amds", "start_nuclear_research")),
    Objective("fiscal", DomesticAction, RATES),
    Objective("resources", DomesticAction, RESOURCE_FIELDS),
    Objective("laws", DomesticAction, FLAGS),
    Objective("parties", DomesticAction, ("party_banned",)),
)


@dataclass(frozen=True)
class Controller:
    player_id: str
    country_id: int
    objective: str
    interval_minutes: int
    next_minute: int = 0
    decisions: int = 0

    def __post_init__(self) -> None:
        if (
            not isinstance(self.player_id, str)
            or not self.player_id.strip()
            or self.objective not in OBJECTIVES
        ):
            raise ValueError("Invalid controller identity or objective")
        for number, minimum in (
            (self.country_id, 1),
            (self.interval_minutes, 1),
            (self.next_minute, 0),
            (self.decisions, 0),
        ):
            if type(number) is not int or number < minimum:
                raise ValueError("Invalid controller counter")

    def consume(self, minute: int) -> tuple[range, Controller]:
        """Return due simulation minutes and a new JSON-serializable dataclass checkpoint."""
        if type(minute) is not int or minute < 0:
            raise ValueError("Invalid simulation minute")
        due = range(self.next_minute, minute + 1, self.interval_minutes)
        return due, replace(
            self,
            next_minute=self.next_minute + len(due) * self.interval_minutes,
            decisions=self.decisions + len(due),
        )

    def snapshot(self, state: GameState) -> Mapping[str, pl.DataFrame]:
        if not authorized(state, self.player_id, self.country_id):
            raise PermissionError("Unauthorized controller")
        return MappingProxyType(
            {
                name: state.tables[name].filter(pl.col(key) == self.country_id)
                for name, key in (
                    ("sp2_countries", "id"),
                    ("sp2_country_resources", "id"),
                    ("sp2_parties", "country_id"),
                )
                if name in state.tables and key in state.tables[name]
            }
        )


def register_controller(state: GameState, config: Controller) -> None:
    """Only the host can register a controller against a pre-existing grant."""
    grants = state.globals.get("sp2_controller_countries")
    if not isinstance(grants, dict) or not authorized(
        state, config.player_id, config.country_id
    ):
        raise PermissionError("Controller requires an explicit country grant")
    registry = state.globals.setdefault("sp2_controllers", {})
    if config.player_id in registry:
        raise ValueError("Controller already registered")
    registry[config.player_id] = {"config": asdict(config), "pending": []}


def queue_command(state: GameState, command: GameAction) -> None:
    """Persist intent until the next due tick. Domain validation stays in the handler."""
    entry = state.globals.get("sp2_controllers", {}).get(command.player_id)
    if entry is None:
        raise PermissionError("Unknown controller")
    config = Controller(**entry["config"])
    _validate_intent(state, config, command)
    entry["pending"].append(asdict(command))


def _validate_intent(state: GameState, config: Controller, command: GameAction) -> None:
    if command.player_id != config.player_id or not isinstance(
        state.globals.get("sp2_controller_countries"), dict
    ):
        raise PermissionError("Missing or mismatched grant")
    objective = OBJECTIVES[config.objective]
    if not valid_parameters(command):
        raise ValueError("Invalid command transport fields")
    if type(command) is BudgetAction:
        if (
            config.objective != "pilot"
            or config.country_id != command.actor_country_id
            or foreign_principal(state, config.country_id) != config.player_id
        ):
            raise PermissionError("Budget requires a foreign administration")
        _validate_programs(command.changes)
        return
    if type(command) is not objective.command:
        raise ValueError("Command outside objective")
    payload = asdict(command)
    # The host serializes pending payloads with the rest of GameState.
    if isinstance(command, DomesticAction):
        if type(command.value) not in (int, float, bool) or not 0 <= command.value <= 1:
            raise ValueError("Invalid policy payload")
        if command.party_id is not None and type(command.party_id) is not int:
            raise ValueError("Invalid party identifier")
    operation = payload.get("field", payload.get("action_type"))
    if operation not in objective.fields:
        raise ValueError("Operation outside objective")
    if payload["actor_country_id"] != config.country_id or not authorized(
        state, config.player_id, config.country_id
    ):
        raise PermissionError("Unauthorized controller")


def _validate_programs(changes: tuple[tuple[str, float], ...]) -> None:
    if type(changes) is not tuple or not 1 <= len(changes) <= len(RATIO_EXPENSE_COLUMNS):
        raise ValueError("Invalid program count")
    seen: set[str] = set()
    for pair in changes:
        if type(pair) is not tuple or len(pair) != 2:
            raise ValueError("Invalid program entry")
        key, value = pair
        if (
            key not in RATIO_EXPENSE_COLUMNS or key in seen
            or type(value) not in (int, float) or not 0 <= value <= 1
        ):
            raise ValueError("Invalid funding proposal")
        seen.add(key)


def restore_pending(factory: type[GameAction], payload: dict) -> GameAction:
    """Restore the shape lost by JSON before rechecking the controller grant."""
    if "changes" not in payload:
        return factory(**payload)
    changes = payload["changes"]
    if isinstance(changes, list):
        # Preserve malformed elements for the normal field and type validator.
        changes = tuple(tuple(item) if isinstance(item, list) else item for item in changes)
    return BudgetAction(**{**payload, "changes": changes})


def advance_controllers(state: GameState) -> None:
    # GameState.globals participates in engine rollback and save serialization.
    # Pending commands are consumed once, even if a tick spans several intervals.
    registry = state.globals.get("sp2_controllers", {})
    for player in sorted(registry):
        entry = registry[player]
        config = Controller(**entry["config"])
        if not isinstance(
            state.globals.get("sp2_controller_countries"), dict
        ) or not authorized(state, player, config.country_id):
            continue
        due, updated = config.consume(state.time.total_minutes)
        if due:
            factory = OBJECTIVES[config.objective].command
            # Restored payloads must not borrow another registered principal's grant.
            if config.player_id != player:
                raise PermissionError("Controller registry mismatch")
            commands = [
                restore_pending(factory, payload)
                for payload in entry["pending"]
            ]
            for command in commands:
                _validate_intent(state, config, command)
            state.current_actions.extend(commands)
            entry.update(config=asdict(updated), pending=[])
