"""Automated simulation audits: SystemAccess, partition-independence, invariants, and migrations."""

from __future__ import annotations

import copy
import math
from pathlib import Path

import polars as pl
import pytest
from _sp2_synthetic_world import build_synthetic_sp2_world
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.domain_events import SP2CheckpointMigratedEvent
from sp2.migrations import SP2_SAVE_SCHEMA_VERSION_KEY, migrate_sp2_checkpoint
from sp2.registration import contribute
from sp2.schema import SP2_SAVE_SCHEMA_VERSION, build_sp2_schema_registry
from sp2.session_host import SP2HeadlessSession
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.engine.simulator import Engine
from src.server.session import headless_services
from src.shared.config import GameConfig
from src.shared.state import GameState
from src.shared.system_auditor import audit_systems_step

ROOT = Path(__file__).resolve().parents[1]
_BASE_WORLD = build_synthetic_sp2_world(player_id="player")


def _build_engine() -> Engine:
    runtime = Engine(dev_mode=True)
    runtime.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    runtime._ensure_execution_order()
    return runtime


def _assert_all_tables_finite(state: GameState, *, day: int) -> None:
    for table_name, frame in state.tables.items():
        for col, dtype in frame.schema.items():
            if dtype in (pl.Float32, pl.Float64):
                for val in frame[col].to_list():
                    if val is not None:
                        assert math.isfinite(val), (
                            f"Non-finite float {val!r} in {table_name}.{col} on day {day}"
                        )


def _assert_simulation_invariants(state: GameState, *, day: int) -> None:
    registry = build_sp2_schema_registry()
    schema_issues = registry.validate_state(state)
    assert schema_issues == [], f"Schema drift on day {day}: {schema_issues}"
    _assert_all_tables_finite(state, day=day)

    territories = state.tables["sp2_territories"]
    for pop_col in ("population_15", "population_15_65", "population_65"):
        assert (territories[pop_col] >= 0).all(), f"Negative {pop_col} on day {day}"

    countries = state.tables["sp2_countries"]
    for bounded_col in (
        "gvt_approval",
        "gvt_stability",
        "economic_health",
        "personal_income_tax",
    ):
        vals = countries[bounded_col].to_list()
        for v in vals:
            if v is not None:
                assert 0.0 <= v <= 1.0 + 1e-9, (
                    f"Out-of-bounds {bounded_col}={v} on day {day}"
                )

    units = state.tables["sp2_units"]
    if not units.is_empty():
        assert (units["qty"] >= 0).all(), f"Negative unit qty on day {day}"
    groups = state.tables["sp2_unit_groups"]
    if not groups.is_empty():
        assert (groups["unit_count"] >= 0).all(), f"Negative unit_count on day {day}"
    missiles = state.tables["sp2_missiles"]
    if not missiles.is_empty():
        assert (missiles["quantity"] >= 0).all(), f"Negative missile qty on day {day}"

    resources = state.tables["sp2_country_resources"]
    for prefix in SP2_RESOURCE_PREFIXES:
        imp_col = f"{prefix}_import"
        exp_col = f"{prefix}_export"
        if imp_col in resources.columns and exp_col in resources.columns:
            assert (resources[imp_col] >= -1e-6).all(), (
                f"Negative {imp_col} on day {day}"
            )
            assert (resources[exp_col] >= -1e-6).all(), (
                f"Negative {exp_col} on day {day}"
            )
            total_imp = float(resources[imp_col].sum())
            total_exp = float(resources[exp_col].sum())
            tol = 1e-3 * max(1.0, total_imp, total_exp)
            # SDK ExecuteMarket credits net-of-tax imports traded*(1-rate)
            # while recording gross exports; imports can never exceed exports.
            assert total_imp <= total_exp + tol, (
                f"Market conservation violation for {prefix} on day {day}: "
                f"imports={total_imp} > exports={total_exp}"
            )


def _assert_world_bit_identical(left: GameState, right: GameState) -> None:
    assert left.tables.keys() == right.tables.keys()
    for name, frame in left.tables.items():
        other = right.tables[name]
        assert frame.schema == other.schema, f"Schema mismatch in {name}"
        assert frame.equals(other), f"Data mismatch in {name}"
    assert left.time.total_minutes == right.time.total_minutes
    assert left.globals.get("sp2_game_time_days") == right.globals.get(
        "sp2_game_time_days"
    )
    assert left.globals.get("sp2_pending_minutes", 0) == right.globals.get(
        "sp2_pending_minutes", 0
    )


def test_all_13_sp2_systems_obey_declared_system_access_across_15_days() -> None:
    """Every SP2 system must only read/write tables declared in SystemAccess."""
    state = copy.deepcopy(_BASE_WORLD)
    state.time.is_paused = False
    runtime = _build_engine()
    assert len(runtime.execution_order) == 13
    start_minutes = state.time.total_minutes

    violations: list[tuple[int, str, list[str], list[str]]] = []
    for day in range(1, 16):
        reports = audit_systems_step(runtime.execution_order, state, 24.0)
        violations.extend(
            (
                day,
                report.system_id,
                sorted(report.undeclared_reads),
                sorted(report.undeclared_writes),
            )
            for report in reports
            if not report.is_compliant
        )
    assert state.time.total_minutes > start_minutes, "Clock must advance during audit"
    assert violations == [], f"SystemAccess violations detected: {violations}"


def test_simulation_invariants_hold_across_30_days() -> None:
    """Schema validity, finiteness, bounds, and market clearing hold every day."""
    state = copy.deepcopy(_BASE_WORLD)
    state.time.is_paused = False
    start_minutes = state.time.total_minutes
    runtime = _build_engine()
    for day in range(1, 31):
        result = runtime.step(state, [], 24.0)
        assert result.success, f"Engine step failed on day {day}: {result.failures}"
        _assert_simulation_invariants(state, day=day)
    assert state.time.total_minutes >= start_minutes + 30 * 1440


def _advance_by_minutes(
    state: GameState,
    chunks: list[int],
    *,
    checkpoint_after: int | None = None,
) -> GameState:
    config = GameConfig(
        ROOT.parent / "OpenPower-Core",
        module_dirs=[ROOT / "modules"],
        requested_mods=["sp2"],
    )
    services = headless_services(config)
    session = SP2HeadlessSession.create(
        copy.deepcopy(state),
        player_country_id=1,
        player_id="player",
        services=services,
    )
    for idx, minutes in enumerate(chunks):
        session.advance_minutes(minutes)
        if checkpoint_after is not None and idx == checkpoint_after:
            saved = session.state.create_checkpoint()
            reloaded = GameState()
            reloaded.restore_checkpoint(copy.deepcopy(saved))
            session = SP2HeadlessSession.create(
                reloaded,
                player_country_id=1,
                player_id="player",
                services=services,
            )
    return session.state


_CANONICAL_3_DAY_STATE = _advance_by_minutes(_BASE_WORLD, [1440, 1440, 1440])


@settings(max_examples=10, deadline=None)
@given(
    cuts=st.lists(
        st.integers(min_value=60, max_value=1440),
        min_size=2,
        max_size=6,
    ),
    checkpoint_slot=st.integers(min_value=0, max_value=5),
)
def test_hypothesis_partition_and_midday_checkpoint_independence(
    cuts: list[int], checkpoint_slot: int
) -> None:
    """Random step splits and mid-day checkpoint reloads yield identical state."""
    total_target = 3 * 1440
    chunks: list[int] = []
    remaining = total_target
    for step in cuts:
        if remaining <= 0:
            break
        take = min(step, remaining)
        chunks.append(take)
        remaining -= take
    if remaining > 0:
        chunks.append(remaining)

    split_index = checkpoint_slot % len(chunks)
    actual = _advance_by_minutes(_BASE_WORLD, chunks, checkpoint_after=split_index)
    _assert_world_bit_identical(_CANONICAL_3_DAY_STATE, actual)


@pytest.mark.parametrize(
    "bad_version",
    [-1, "1", SP2_SAVE_SCHEMA_VERSION + 1, 999],
)
def test_migration_matrix_rejects_invalid_and_future_versions(
    bad_version: object,
) -> None:
    state = copy.deepcopy(_BASE_WORLD)
    state.globals[SP2_SAVE_SCHEMA_VERSION_KEY] = bad_version
    with pytest.raises(
        ValueError, match=r"(Invalid|Unsupported) SP2 checkpoint schema version"
    ):
        migrate_sp2_checkpoint(state)


def test_migration_matrix_upgrades_legacy_v0_and_roundtrips_cleanly(
    tmp_path: Path,
) -> None:
    """Legacy v0 shapes upgrade to v1, stay idempotent, and round-trip via disk."""
    legacy = copy.deepcopy(_BASE_WORLD)
    legacy.globals.pop(SP2_SAVE_SCHEMA_VERSION_KEY, None)
    legacy.globals.pop("sp2_game_time_days", None)
    legacy.globals["sp2_scheduled_countries"] = [[1, 10.5], [2, 11.0]]
    # Simulate legacy JSON/Polars List(Null) columns in list-bearing tables.
    legacy.tables["sp2_treaties"] = pl.DataFrame(
        {
            "treaty_id": [10],
            "name": ["Legacy Pact"],
            "treaty_type": [1],
            "is_active": [True],
            "is_private": [False],
            "side_a_active": [[1, 2]],
            "side_b_active": [[]],
            "side_a_suspended": [[]],
            "side_b_suspended": [[]],
            "side_a_originals": [[1]],
            "side_b_originals": [[]],
            "pressure_members": [[]],
            "conditions": [[]],
            "eligible_countries": [[1, 2]],
            "cost_country_ids": [[]],
            "country_costs": [[]],
        }
    )
    assert legacy.tables["sp2_treaties"].schema["side_b_active"] == pl.List(pl.Null)

    upgraded_version = migrate_sp2_checkpoint(legacy)
    assert upgraded_version == SP2_SAVE_SCHEMA_VERSION
    assert legacy.globals["sp2_scheduled_countries"] == [(1, 10.5), (2, 11.0)]
    assert legacy.tables["sp2_treaties"].schema["side_b_active"] == pl.List(pl.Int64)
    assert build_sp2_schema_registry().validate_state(legacy) == []

    # Second migration call must be idempotent and emit no new migration event.
    legacy.events.clear()
    assert migrate_sp2_checkpoint(legacy) == SP2_SAVE_SCHEMA_VERSION
    assert not any(isinstance(evt, SP2CheckpointMigratedEvent) for evt in legacy.events)

    # Disk save -> load -> save -> load double round-trip parity.
    config = GameConfig(
        ROOT.parent / "OpenPower-Core",
        module_dirs=[ROOT / "modules"],
        requested_mods=["sp2"],
        user_data_dir=tmp_path,
    )
    services = headless_services(config)
    first = SP2HeadlessSession.create(
        copy.deepcopy(legacy),
        player_country_id=1,
        player_id="player",
        services=services,
    )
    first.save(tmp_path / "sp2", "rt_one")
    loaded_one = SP2HeadlessSession.load(tmp_path / "sp2", "rt_one", services=services)
    loaded_one.save(tmp_path / "sp2", "rt_two")
    loaded_two = SP2HeadlessSession.load(tmp_path / "sp2", "rt_two", services=services)
    _assert_world_bit_identical(loaded_one.state, loaded_two.state)
