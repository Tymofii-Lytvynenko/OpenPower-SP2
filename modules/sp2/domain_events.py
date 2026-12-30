"""Typed domain events for SP2 simulation systems (Q-04 / TD-4)."""

from __future__ import annotations

from dataclasses import dataclass

from src.shared.events import DomainGameEvent
from src.shared.state import GameState


@dataclass
class SP2CheckpointMigratedEvent(DomainGameEvent):
    """Emitted when a loaded SP2 checkpoint is upgraded to the current schema version."""

    from_version: int
    to_version: int


@dataclass
class SP2BudgetSettledEvent(DomainGameEvent):
    """Typed notification emitted after a fiscal settlement pass."""

    country_count: int
    elapsed_days: float
    commit_minute: int


@dataclass
class SP2ElectionHeldEvent(DomainGameEvent):
    """Typed notification emitted when a country resolves a scheduled election."""

    country_id: int
    previous_leader: int
    resulting_leader: int
    simulation_day: float


@dataclass
class SP2WarDeclaredEvent(DomainGameEvent):
    """Typed notification emitted when a new war entry is created."""

    war_id: int
    master_attacking: int
    master_defending: int
    declared_minute: int


def emit_domain_event(state: GameState, event: DomainGameEvent) -> None:
    """Append a typed SP2 domain event to the engine's transient intra-tick bus."""
    state.events.append(event)
