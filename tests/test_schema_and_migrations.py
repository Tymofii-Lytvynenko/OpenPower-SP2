"""Verify full 41-table SP2 schema registration and versioned checkpoint migrations."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.domain_events import SP2CheckpointMigratedEvent
from sp2.migrations import SP2_SAVE_SCHEMA_VERSION_KEY, migrate_sp2_checkpoint
from sp2.schema import (
    SP2_SAVE_SCHEMA_VERSION,
    SP2_SCHEMAS,
    SP2_TABLE_NAMES,
    build_sp2_schema_registry,
)
from src.shared.state import GameState

EXPECTED_CORE_TABLES: frozenset[str] = frozenset(
    {
        "sp2_annexations",
        "sp2_arena_unit_positions",
        "sp2_battle_layout",
        "sp2_battle_strategies",
        "sp2_bombardment_points",
        "sp2_cities",
        "sp2_combat_arenas",
        "sp2_combat_efficiency",
        "sp2_common_config",
        "sp2_countries",
        "sp2_country_research",
        "sp2_country_resources",
        "sp2_covert_cells",
        "sp2_election_history",
        "sp2_embargoes",
        "sp2_fiscal_history",
        "sp2_launched_nukes",
        "sp2_missiles",
        "sp2_parties",
        "sp2_production_queue",
        "sp2_production_table",
        "sp2_region_adjacency",
        "sp2_regions",
        "sp2_relation_history",
        "sp2_relations",
        "sp2_research_config",
        "sp2_response_history",
        "sp2_selling_units",
        "sp2_shore_links",
        "sp2_strings",
        "sp2_territories",
        "sp2_trade_offers",
        "sp2_training_queue",
        "sp2_treaties",
        "sp2_treaty_members",
        "sp2_unit_designs",
        "sp2_unit_groups",
        "sp2_unit_type_characteristics",
        "sp2_unit_type_defs",
        "sp2_unit_types",
        "sp2_units",
        "sp2_wars",
        "sp2_world_meta",
    }
)


def test_all_authoritative_sp2_tables_are_registered() -> None:
    assert EXPECTED_CORE_TABLES <= SP2_TABLE_NAMES
    assert len(SP2_SCHEMAS) == len(SP2_TABLE_NAMES)
    registry = build_sp2_schema_registry()
    state = GameState()
    registry.ensure_state(state)
    assert registry.validate_state(state) == []
    assert state.tables["sp2_countries"].schema["activated"] == pl.Boolean


def test_migrate_legacy_unversioned_checkpoint_to_current_version() -> None:
    state = GameState()
    state.time.total_minutes = 2880
    state.globals["sp2_scheduled_countries"] = [[184, 2.0], [74, 2.5]]
    state.tables["sp2_treaties"] = pl.DataFrame(
        {
            "treaty_id": [1],
            "name": ["Alliance"],
            "treaty_type": [2],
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
    assert state.tables["sp2_treaties"].schema["side_b_suspended"] == pl.List(pl.Null)

    version = migrate_sp2_checkpoint(state)

    assert version == SP2_SAVE_SCHEMA_VERSION
    assert state.globals[SP2_SAVE_SCHEMA_VERSION_KEY] == SP2_SAVE_SCHEMA_VERSION
    assert state.globals["sp2_game_time_days"] == 2.0
    assert state.globals["sp2_scheduled_countries"] == [(184, 2.0), (74, 2.5)]
    assert state.tables["sp2_treaties"].schema["side_b_suspended"] == pl.List(pl.Int64)
    assert any(
        isinstance(evt, SP2CheckpointMigratedEvent)
        and evt.from_version == 0
        and evt.to_version == SP2_SAVE_SCHEMA_VERSION
        for evt in state.events
    )


def test_migrate_rejects_future_or_invalid_checkpoint_versions() -> None:
    future = GameState()
    future.globals[SP2_SAVE_SCHEMA_VERSION_KEY] = SP2_SAVE_SCHEMA_VERSION + 1
    with pytest.raises(ValueError, match="Unsupported SP2 checkpoint schema version"):
        migrate_sp2_checkpoint(future)

    invalid = GameState()
    invalid.globals[SP2_SAVE_SCHEMA_VERSION_KEY] = "v1"
    with pytest.raises(ValueError, match="Invalid SP2 checkpoint schema version"):
        migrate_sp2_checkpoint(invalid)
