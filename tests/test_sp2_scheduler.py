"""Regression tests for authentic SP2 5-stage global cycle, IMF, and migration conservation."""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl
import pytest

SP2_REPO = Path(__file__).resolve().parents[1]
ENGINE_REPO = SP2_REPO.parent / "OpenPower-Core"
for p in (str(SP2_REPO), str(SP2_REPO / "modules"), str(ENGINE_REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_clock_system import SP2ClockSystem
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.systems.sp2_market_system import SP2MarketSystem
from sp2.systems.sp2_migration_system import SP2MigrationSystem
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.engine.simulator import Engine
from src.shared.state import GameState


def test_runtime_execution_order_runs_all_five_global_stages_before_country_iterate() -> None:
    engine = Engine(dev_mode=True)
    # Register in scrambled order; Engine dependency graph must enforce exact 5-stage SP2 order!
    engine.register_systems(
        [
            SP2CountryEconomySystem(),
            SP2DemographicsSystem(),
            SP2MigrationSystem(),
            SP2BudgetSystem(),
            SP2IMFSystem(),
            SP2MarketSystem(),
            SP2RankingsSystem(),
            SP2SchedulerSystem(),
            SP2ClockSystem(),
        ]
    )
    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame({"id": [1, 2, 3], "available_money": [0.0, 0.0, 0.0]}),
        }
    )
    assert engine.step(state, [], 2.0).success is True
    order = [s.id for s in engine.execution_order]
    assert order == [
        "sp2.clock",
        "sp2.scheduler",
        "sp2.rankings",
        "sp2.market",
        "sp2.imf",
        "sp2.budget",
        "sp2.migration",
        "sp2.demographics",
        "sp2.country_economy",
    ]


def test_imf_redistribution_and_migration_strict_conservation() -> None:
    # Country 1: wealthy contributor (tax=1000, imf_ratio=0.1 -> contributes 100, surplus)
    # Country 2: deficit country (rev=50, exp=150 -> need=100, good relations=+50)
    # Country 3: deficit country (rev=50, exp=150 -> need=100, poor relations=-50)
    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "available_money": [1000.0, 0.0, 0.0],
                    "budget_revenue_tax": [1000.0, 50.0, 50.0],
                    "budget_expense_ratio_imf": [0.10, 0.0, 0.0],
                    "budget_revenues": [1000.0, 50.0, 50.0],
                    "budget_expenses": [500.0, 150.0, 150.0],
                    "budget_revenue_imf": [0.0, 0.0, 0.0],
                    "overall_diplomatic_relations": [0.0, 50.0, -50.0],
                    "population": [10_000_000, 5_000_000, 5_000_000],
                    "emigration_level": [0.0, 0.005, 0.005],
                    "immigration_closed": [False, True, True],
                    "emigration_closed": [True, False, False],
                }
            ),
        }
    )
    imf = SP2IMFSystem()
    mig = SP2MigrationSystem()
    engine = Engine(dev_mode=True)
    engine.register_systems(
        [
            SP2ClockSystem(),
            SP2SchedulerSystem(),
            SP2RankingsSystem(),
            SP2MarketSystem(),
            imf,
            SP2BudgetSystem(),
            mig,
        ]
    )
    assert engine.step(state, [], 2.0).success is True

    c = state.tables["sp2_countries"]
    # IMF conservation: total distributed <= pool (100.0), Country 2 (loved) gets more than Country 3.
    assert imf.imf_funds == pytest.approx(100.0)
    imf_vals = c["budget_revenue_imf"].to_list()
    assert imf_vals[0] == pytest.approx(0.0)
    assert imf_vals[1] > imf_vals[2] > 0.0
    assert sum(imf_vals) == pytest.approx(100.0)

    # Migration SDK fidelity: sets immigration_level on best-ranked open host without
    # mutating population directly during global pass (L2097 of sp2_world_behavior.cpp).
    assert mig.last_cycle_migrants == 50_000
    assert int(c["population"].sum()) == 20_000_000
    assert float(c["immigration_level"][0]) == pytest.approx(50_000 / 10_000_000.0)
    assert float(c["immigration_level"][1]) == pytest.approx(0.0)
