"""Verify Q-03 pricing decoupling and Q-04 public rollback, shallow guards, and typed events."""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl
import pytest
from sp2.design_pricing import DESIGN_FIELDS as RUNTIME_DESIGN_FIELDS
from sp2.design_pricing import design_price as runtime_design_price
from sp2.domain_events import SP2BudgetSettledEvent, emit_domain_event
from sp2.transactions import atomic
from src.shared.state import GameState

from sp2_importer.design_prices import DESIGN_FIELDS as IMPORTER_DESIGN_FIELDS
from sp2_importer.design_prices import design_price as importer_design_price


@dataclass
class _Outcome:
    accepted: bool


def test_atomic_rollback_restores_tables_revisions_and_globals_via_public_api() -> None:
    state = GameState()
    state.update_table("sp2_countries", pl.DataFrame({"id": [1], "money": [100.0]}))
    state.globals["sp2_controllers"] = {"ai_1": {"budget": 1}}
    state.globals["nested"] = {"counter": 10}
    initial_rev = state.table_revisions["sp2_countries"]

    @atomic
    def failing_action(st: GameState) -> _Outcome:
        st.update_table("sp2_countries", pl.DataFrame({"id": [1], "money": [999.0]}))
        st.globals["nested"]["counter"] = 99
        return _Outcome(accepted=False)

    outcome = failing_action(state)
    assert outcome.accepted is False
    assert state.tables["sp2_countries"]["money"].to_list() == [100.0]
    assert state.table_revisions["sp2_countries"] == initial_rev
    assert state.globals["nested"]["counter"] == 10


def test_atomic_guard_detects_in_place_mutation_of_shallow_global() -> None:
    state = GameState()
    state.globals["sp2_controllers"] = {"ai_1": {"budget": 1}}

    @atomic
    def illegal_shallow_mutation(st: GameState) -> _Outcome:
        st.globals["sp2_controllers"]["ai_2"] = {"budget": 2}
        return _Outcome(accepted=False)

    with pytest.raises(RuntimeError, match="mutated shallow-bound global 'sp2_controllers'"):
        illegal_shallow_mutation(state)


def test_runtime_design_pricing_matches_importer_contract() -> None:
    assert RUNTIME_DESIGN_FIELDS == IMPORTER_DESIGN_FIELDS
    levels = (3, 4, 2, 5, 1, 2, 3, 2, 4, 1, 2, 3)
    for kind in range(1, 21):
        assert runtime_design_price(kind, levels, 5000.0) == importer_design_price(
            kind, levels, 5000.0
        )


def test_emit_domain_event_appends_typed_event() -> None:
    state = GameState()
    evt = SP2BudgetSettledEvent(country_count=194, elapsed_days=1.0, commit_minute=1440)
    emit_domain_event(state, evt)
    assert state.events == [evt]
