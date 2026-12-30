"""Per-action rollback for direct callers and mixed action batches."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Concatenate, ParamSpec, Protocol, TypeVar, runtime_checkable

from src.shared.state import GameState


class Result(Protocol):
    @property
    def accepted(self) -> bool: ...


@runtime_checkable
class _RngState(Protocol):
    def export_state(self) -> object: ...
    def import_state(self, state: object) -> None: ...


P = ParamSpec("P")
R = TypeVar("R", bound=Result)


# Large controller/cache globals owned outside @atomic handlers; keeping these
# shallowly bound avoids deep-walking 194-controller traces per action while all
# other gameplay globals are deep-copied for full nested-mutation rollback safety.
_SHALLOW_GLOBAL_KEYS: frozenset[str] = frozenset(
    {"sp2_controllers", "sp2_controller_countries", "sp2_relation_inputs"}
)


def _shallow_fingerprint(value: object) -> tuple[int, int, tuple[object, ...] | None]:
    """Capture a cheap structural fingerprint to detect accidental in-place mutation."""
    if isinstance(value, dict):
        return (id(value), len(value), tuple((k, id(v)) for k, v in value.items()))
    if isinstance(value, list):
        return (id(value), len(value), tuple(id(v) for v in value))
    if isinstance(value, set):
        return (id(value), len(value), tuple(sorted(id(v) for v in value)))
    return (id(value), 0, None)


def _capture_shallow_guards(
    globals_map: dict[str, object],
) -> dict[str, tuple[int, int, tuple[object, ...] | None]]:
    return {
        key: _shallow_fingerprint(globals_map[key])
        for key in _SHALLOW_GLOBAL_KEYS
        if key in globals_map
    }


def _verify_shallow_guards(
    checkpoint_globals: dict[str, object],
    guards: dict[str, tuple[int, int, tuple[object, ...] | None]],
) -> None:
    """Fail loudly if an @atomic handler mutated a shallow-bound global in place."""
    for key, expected in guards.items():
        current = checkpoint_globals.get(key)
        if _shallow_fingerprint(current) != expected:
            raise RuntimeError(
                f"@atomic handler mutated shallow-bound global '{key}' in place; "
                "shallow globals must be replaced wholesale or kept read-only inside actions."
            )


def atomic(
    handler: Callable[Concatenate[GameState, P], R],
) -> Callable[Concatenate[GameState, P], R]:
    @wraps(handler)
    def apply(state: GameState, *args: P.args, **kwargs: P.kwargs) -> R:
        checkpoint = state.create_checkpoint(shallow_global_keys=_SHALLOW_GLOBAL_KEYS)
        guards = _capture_shallow_guards(checkpoint.globals)
        raw_rng = kwargs.get("rng")
        rng: _RngState | None = raw_rng if isinstance(raw_rng, _RngState) else None
        saved = rng.export_state() if rng is not None else None
        committed = False
        try:
            result = handler(state, *args, **kwargs)
            committed = result.accepted
            return result
        finally:
            if not committed:
                _verify_shallow_guards(checkpoint.globals, guards)
                state.restore_checkpoint(checkpoint)
                if rng is not None and saved is not None:
                    rng.import_state(saved)

    return apply
