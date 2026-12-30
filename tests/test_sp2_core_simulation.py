"""Behavioral verification & save/load continuation tests for SP2 core simulation."""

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
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from src.shared.state import GameState


def _make_synthetic_sp2_state() -> GameState:
    return GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1],
                    "code": ["USA"],
                    "birth_rate": [0.02],
                    "death_rate": [0.01],
                    "available_money": [1_000_000.0],
                    "budget_revenue_tax": [500_000.0],
                    "budget_revenue_exports": [100_000.0],
                    "budget_revenue_imf": [0.0],
                    "budget_revenue_tourism": [50_000.0],
                    "budget_expense_unit_upkeep": [200_000.0],
                    "budget_expense_security": [50_000.0],
                    "budget_expense_diplomacy": [10_000.0],
                    "budget_expense_imports": [40_000.0],
                    "budget_expense_corruption": [0.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [1],
                    "country_id": [1],
                    "population_15": [200_000],
                    "population_15_65": [700_000],
                    "population_65": [100_000],
                }
            ),
        }
    )


def test_sp2_demographics_and_budget_conservation_and_save_continuation(tmp_path: Path) -> None:
    # Run 10 uninterrupted daily ticks (speed 1, delta_time=24.0 -> 1440 min/tick = 1 day/tick).
    straight_state = _make_synthetic_sp2_state()
    straight_engine = Engine(dev_mode=True)
    straight_engine.register_systems(
        [
            SP2ClockSystem(),
            SP2SchedulerSystem(),
            SP2RankingsSystem(),
            SP2MarketSystem(),
            SP2IMFSystem(),
            SP2BudgetSystem(),
            SP2MigrationSystem(),
            SP2DemographicsSystem(),
            SP2CountryEconomySystem(),
        ]
    )
    for _ in range(10):
        assert straight_engine.step(straight_state, [], 24.0).success is True

    # Verify population & budget moved in exact SDK cohort-aging direction:
    # 700k working-age * (1/50) = +14k/yr entering 65+ exceeds 100k * 5 * 0.01 = -5k/yr deaths.
    assert straight_state.tables["sp2_territories"]["population_15"][0] > 200_000
    assert straight_state.tables["sp2_territories"]["population_65"][0] > 100_000
    assert straight_state.tables["sp2_countries"]["available_money"][0] > 1_000_000.0

    # Run 5 ticks -> save -> reload -> run 5 more ticks; must match 10 uninterrupted ticks!
    config = GameConfig(
        tmp_path,
        module_dirs=[SP2_REPO / "modules"],
        requested_mods=["sp2"],
        profile="sp2_sim_test",
        user_data_dir=tmp_path / "user_data",
        cache_dir=tmp_path / "cache",
    )
    split_state = _make_synthetic_sp2_state()
    split_engine = Engine(dev_mode=True)
    split_engine.register_systems(
        [
            SP2ClockSystem(),
            SP2SchedulerSystem(),
            SP2RankingsSystem(),
            SP2MarketSystem(),
            SP2IMFSystem(),
            SP2BudgetSystem(),
            SP2MigrationSystem(),
            SP2DemographicsSystem(),
            SP2CountryEconomySystem(),
        ]
    )
    for _ in range(5):
        assert split_engine.step(split_state, [], 24.0).success is True
    split_engine.snapshot_system_state(split_state)
    assert SaveWriter(config).save_game(split_state, "split_checkpoint") is True

    reloaded = DataLoader(config).load_save("split_checkpoint")
    resumed_engine = Engine(dev_mode=True)
    resumed_engine.register_systems(
        [
            SP2ClockSystem(),
            SP2SchedulerSystem(),
            SP2RankingsSystem(),
            SP2MarketSystem(),
            SP2IMFSystem(),
            SP2BudgetSystem(),
            SP2MigrationSystem(),
            SP2DemographicsSystem(),
            SP2CountryEconomySystem(),
        ]
    )
    resumed_engine.restore_system_state(reloaded)
    for _ in range(5):
        assert resumed_engine.step(reloaded, [], 24.0).success is True

    assert reloaded.time.total_minutes == straight_state.time.total_minutes
    assert reloaded.tables["sp2_territories"]["population_15"][0] == straight_state.tables["sp2_territories"]["population_15"][0]
    assert reloaded.tables["sp2_countries"]["available_money"][0] == pytest.approx(
        straight_state.tables["sp2_countries"]["available_money"][0], rel=1e-12
    )
