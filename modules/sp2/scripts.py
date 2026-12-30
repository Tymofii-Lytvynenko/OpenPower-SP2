"""Host-side adapter for explicit scripts. Callbacks receive detached inputs only."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType

import polars as pl
from sp2.controllers import OBJECTIVES, Controller, Objective, queue_command
from src.shared.state import GameState


@dataclass(frozen=True)
class Intent:
    operation: str
    parameters: Mapping[str, object]


View = Mapping[str, pl.DataFrame]
Evaluator = Callable[[Objective, View], float]
Policy = Callable[[float, Sequence[Intent]], Intent | None]
Provider = Callable[[Objective, View], Sequence[Intent]]


def run_script(
    state: GameState,
    principal: str,
    evaluate: Evaluator,
    select: Policy,
    provide: Provider,
) -> None:
    """The trusted host binds the principal. Scripts cannot supply an actor or player ID."""
    entry = state.globals.get("sp2_controllers", {}).get(principal)
    if entry is None:
        raise PermissionError("No registered controller")
    cfg = Controller(**entry["config"])
    if (
        cfg.player_id != principal
        or state.globals.get("sp2_controller_countries", {}).get(principal)
        != cfg.country_id
    ):
        raise PermissionError("Controller grant revoked")
    obj = OBJECTIVES[cfg.objective]
    view = cfg.snapshot(state)
    options = tuple(provide(obj, view))
    choice = select(evaluate(obj, view), options)
    if choice is None:
        return
    if choice not in options or choice.operation not in obj.fields:
        raise ValueError("Unregistered operation")
    args = dict(choice.parameters)
    if args.keys() & {"player_id", "actor_country_id", "action_type", "field"}:
        raise PermissionError("Identity and operation are host-owned")
    args[
        "field"
        if cfg.objective in ("fiscal", "resources", "laws", "parties")
        else "action_type"
    ] = choice.operation
    queue_command(
        state, obj.command(player_id=principal, actor_country_id=cfg.country_id, **args)
    )


def receipts(state: GameState, principal: str) -> tuple[Mapping[str, object], ...]:
    grants = state.globals.get("sp2_controller_countries", {})
    return tuple(
        MappingProxyType(dict(row))
        for family in ("domestic", "military", "diplomatic", "covert")
        for row in state.globals.get(f"sp2_{family}_action_results", ())
        if row.get("player_id") == principal
        and row.get("actor_country_id") == grants.get(principal)
    )
