"""Conservation, two-stage common-market/global clearing, and performance tests for SP2MarketSystem."""

from __future__ import annotations

import sys
import time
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
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, SP2MarketSystem
from sp2.systems.sp2_migration_system import SP2MigrationSystem
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.engine.simulator import Engine
from src.shared.state import GameState


def test_two_stage_market_clearing_prioritizes_common_market_and_conserves_resources() -> None:
    # Country 1 (exporter, 100) and Country 2 (importer, 80) share a Common Market treaty.
    # Country 3 (importer, 100) is outside the treaty.
    # Stage 1 must give Country 2 all 80; Stage 2 gives Country 3 the remaining 20!
    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "code": ["EXP", "CMI", "GLI"],
                    "available_money": [0.0, 0.0, 0.0],
                    "budget_revenue_exports": [0.0, 0.0, 0.0],
                    "budget_expense_imports": [0.0, 0.0, 0.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "cereals_export_desired": [100.0, 0.0, 0.0],
                    "cereals_import_desired": [0.0, 80.0, 100.0],
                    "cereals_export": [0.0, 0.0, 0.0],
                    "cereals_import": [0.0, 0.0, 0.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {"treaty_id": [10], "type_treaty": [5], "activated": ["T"]}
            ),
            "sp2_treaty_members": pl.DataFrame(
                {"treaty_id": [10, 10], "country_id": [1, 2]}
            ),
        }
    )

    engine = Engine(dev_mode=True)
    engine.register_systems(
        [
            SP2ClockSystem(),
            SP2SchedulerSystem(),
            SP2RankingsSystem(),
            SP2MarketSystem(),
            SP2IMFSystem(),
            SP2BudgetSystem(),
            SP2MigrationSystem(),
            SP2DemographicsSystem(),
        ]
    )
    assert engine.step(state, [], 24.0).success is True

    res = state.tables["sp2_country_resources"]
    assert res["cereals_export"].to_list() == pytest.approx([100.0, 0.0, 0.0])
    assert res["cereals_import"].to_list() == pytest.approx([0.0, 80.0, 20.0])
    assert res["cereals_export"].sum() == pytest.approx(res["cereals_import"].sum())

    countries = state.tables["sp2_countries"]
    assert countries["budget_revenue_exports"].to_list() == pytest.approx([100.0, 0.0, 0.0])
    assert countries["budget_expense_imports"].to_list() == pytest.approx([0.0, 80.0, 20.0])


def test_27_resource_194_country_market_conservation_and_performance() -> None:
    n = 194
    cols: dict[str, list[float] | list[int]] = {"id": list(range(1, n + 1))}
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        cols[f"{prefix}_export_desired"] = [float((c + idx) % 17) * 10.0 for c in range(n)]
        cols[f"{prefix}_import_desired"] = [float((c * 3 + idx) % 19) * 10.0 for c in range(n)]
        cols[f"{prefix}_export"] = [0.0] * n
        cols[f"{prefix}_import"] = [0.0] * n

    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame(
                {
                    "id": list(range(1, n + 1)),
                    "available_money": [0.0] * n,
                    "budget_revenue_exports": [0.0] * n,
                    "budget_expense_imports": [0.0] * n,
                }
            ),
            "sp2_country_resources": pl.DataFrame(cols),
        }
    )

    engine = Engine(dev_mode=True)
    engine.register_systems(
        [SP2ClockSystem(), SP2SchedulerSystem(), SP2RankingsSystem(), SP2MarketSystem()]
    )
    t0 = time.perf_counter()
    assert engine.step(state, [], 24.0).success is True
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    res = state.tables["sp2_country_resources"]
    for prefix in SP2_RESOURCE_PREFIXES:
        assert res[f"{prefix}_export"].sum() == pytest.approx(
            res[f"{prefix}_import"].sum(), rel=1e-9
        )
    # 194 countries x 27 resources must clear well under 250ms per daily cycle.
    assert elapsed_ms < 250.0, f"Market tick too slow: {elapsed_ms:.1f}ms"
