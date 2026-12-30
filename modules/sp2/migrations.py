"""Versioned deterministic checkpoint migrations for OpenPower-SP2 saves."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import polars as pl
from sp2.domain_events import SP2CheckpointMigratedEvent, emit_domain_event
from sp2.schema import SP2_SAVE_SCHEMA_VERSION
from src.shared.state import GameState

SP2_SAVE_SCHEMA_VERSION_KEY = "sp2_save_schema_version"

_TREATY_INT_LIST_COLUMNS: tuple[str, ...] = (
    "side_a_active",
    "side_b_active",
    "side_a_suspended",
    "side_b_suspended",
    "side_a_originals",
    "side_b_originals",
    "pressure_members",
    "conditions",
    "eligible_countries",
    "cost_country_ids",
)


def _normalize_scheduled_turns(state: GameState) -> None:
    """Restore JSON-serialized [country, day] pairs back to strict Python tuples."""
    if "sp2_scheduled_countries" not in state.globals:
        return
    turns = cast(object, state.globals["sp2_scheduled_countries"])
    if not isinstance(turns, list):
        raise ValueError("Invalid scheduled country turns")
    restored: list[tuple[int, int | float]] = []
    for pair in turns:
        if (
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
            or type(pair[0]) is not int
            or type(pair[1]) not in (int, float)
        ):
            raise ValueError("Invalid scheduled country turns")
        restored.append((pair[0], pair[1]))
    state.globals["sp2_scheduled_countries"] = restored


def _normalize_treaty_list_dtypes(state: GameState) -> None:
    """Upgrade empty List(Null) columns produced by legacy saves to List(Int64)."""
    treaties = state.tables.get("sp2_treaties")
    if treaties is None:
        return
    casts = [
        pl.col(col).cast(pl.List(pl.Int64)).alias(col)
        for col in _TREATY_INT_LIST_COLUMNS
        if col in treaties.columns and treaties.schema[col] == pl.List(pl.Null)
    ]
    if casts:
        state.update_table("sp2_treaties", treaties.with_columns(casts))


def _migrate_v0_to_v1(state: GameState) -> None:
    """Upgrade unversioned checkpoints to schema version 1 without replaying time."""
    state.globals.setdefault("sp2_game_time_days", state.time.total_minutes / 1440.0)
    _normalize_treaty_list_dtypes(state)


_MIGRATIONS: dict[int, Callable[[GameState], None]] = {
    0: _migrate_v0_to_v1,
}


def migrate_sp2_checkpoint(state: GameState) -> int:
    """Migrate a loaded SP2 checkpoint forward to SP2_SAVE_SCHEMA_VERSION.

    Raises ValueError on malformed or unsupported future checkpoint versions so
    incompatible saves fail closed rather than silently corrupting simulation state.
    """
    raw_version = cast(object, state.globals.get(SP2_SAVE_SCHEMA_VERSION_KEY))
    if raw_version is None:
        version = 0
    elif type(raw_version) is not int or raw_version < 0:
        raise ValueError(f"Invalid SP2 checkpoint schema version: {raw_version!r}")
    elif raw_version > SP2_SAVE_SCHEMA_VERSION:
        raise ValueError(
            f"Unsupported SP2 checkpoint schema version {raw_version}; "
            f"maximum supported version is {SP2_SAVE_SCHEMA_VERSION}."
        )
    else:
        version = raw_version

    # JSON serialization always converts scheduler tuples into lists regardless of version.
    _normalize_scheduled_turns(state)

    initial_version = version
    while version < SP2_SAVE_SCHEMA_VERSION:
        migrator = _MIGRATIONS.get(version)
        if migrator is None:
            raise ValueError(
                f"No SP2 checkpoint migration path registered from version {version}."
            )
        migrator(state)
        version += 1

    state.globals[SP2_SAVE_SCHEMA_VERSION_KEY] = version
    if version > initial_version:
        emit_domain_event(
            state,
            SP2CheckpointMigratedEvent(
                from_version=initial_version,
                to_version=version,
            ),
        )
    return version
