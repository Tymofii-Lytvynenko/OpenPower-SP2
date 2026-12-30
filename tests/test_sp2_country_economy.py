"""Focused SDK-verified formula regression tests for SP2CountryEconomySystem."""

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

from sp2.systems.sp2_country_economy_system import (
    SP2_RESOURCE_YEARLY_GAIN,
    SP2CountryEconomySystem,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.state import GameState


def test_all_27_resource_yearly_gains_and_cereals_cross_demand() -> None:
    assert len(SP2_RESOURCE_YEARLY_GAIN) == len(SP2_RESOURCE_PREFIXES) == 27
    # Agriculture (0.01) < Energy (0.02) < Manufacturing (0.10/0.13) < Services (0.16)
    assert SP2_RESOURCE_YEARLY_GAIN[0] == pytest.approx(0.01)
    assert SP2_RESOURCE_YEARLY_GAIN[6] == pytest.approx(0.02)
    assert SP2_RESOURCE_YEARLY_GAIN[12] == pytest.approx(0.10)
    assert SP2_RESOURCE_YEARLY_GAIN[16] == pytest.approx(0.13)
    assert SP2_RESOURCE_YEARLY_GAIN[26] == pytest.approx(0.16)

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "last_iteration": [0.0, 0.0],
                    "telecom_level_expected": [0.0, 0.0],
                    "infrastructure_expected": [0.0, 0.0],
                    "budget_expense_ratio_infra": [1.0, 1.0],
                    "budget_expense_ratio_telecom": [1.0, 1.0],
                    "budget_expense_ratio_tourism": [0.5, 0.5],
                    "budget_expense_ratio_environ": [0.5, 0.5],
                    "budget_expense_ratio_education": [0.5, 0.5],
                    "gvt_stability": [0.5, 0.5],
                    "economic_health": [0.5, 0.5],
                    "global_tax_mod": [0.0, 0.0],
                    "gdp_growth": [0.0, 0.0],
                    "inflation_level": [0.0, 0.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [1, 2],
                    "country_id": [1, 2],
                    "telecom_level": [0.0, 0.0],
                    "infrastructure": [0.0, 0.0],
                    "tourism_income": [100.0, 100.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    "cereals_export_desired": [1000.0, 1000.0],
                    "market_ad_export_desired": [1000.0, 1000.0],
                    "cereals_import_desired": [2000.0, 2000.0],
                    "market_ad_import_desired": [2000.0, 2000.0],
                    "meat_import_desired": [200.0, 200.0],
                    "dairy_import_desired": [100.0, 100.0],
                }
            ),
        }
    )
    # Schedule ONLY country 1 for exactly 365.0 days (1.0 year); country 2 must remain untouched!
    state.globals["sp2_scheduled_countries"] = [(1, 365.0)]
    SP2CountryEconomySystem().update(state, 1.0)

    t = state.tables["sp2_territories"]
    # Telecom & Infra converge 365/1460 = 0.25 of the gap (0.0 -> 0.25) for country 1; 0.0 for country 2.
    assert float(t["telecom_level"][0]) == pytest.approx(0.25)
    assert float(t["infrastructure"][0]) == pytest.approx(0.25)
    assert float(t["telecom_level"][1]) == pytest.approx(0.0)
    assert float(t["infrastructure"][1]) == pytest.approx(0.0)

    # Production: services (0.16) must grow 16x faster than cereals (0.01) under identical params!
    r = state.tables["sp2_country_resources"]
    cereals_gain = float(r["cereals_export_desired"][0]) - 1000.0
    services_gain = float(r["market_ad_export_desired"][0]) - 1000.0
    assert services_gain == pytest.approx(16.0 * cereals_gain)
    # Cereals demand: growth comes strictly from 0.05*200 + 0.01*100 = +11.0!
    assert float(r["cereals_import_desired"][0]) == pytest.approx(2011.0)
    # Unscheduled country 2 must be completely unchanged.
    assert float(r["cereals_import_desired"][1]) == pytest.approx(2000.0)
    assert float(state.tables["sp2_countries"]["last_iteration"][0]) == pytest.approx(365.0)
    assert float(state.tables["sp2_countries"]["last_iteration"][1]) == pytest.approx(0.0)


def test_demographics_closed_borders_and_return_integer64_truncation() -> None:
    """Verify SDK Iterate_Population honors emigration_closed/immigration_closed and floor truncation."""
    from sp2.systems.sp2_demographics_system import SP2DemographicsSystem

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "last_iteration": [0.0, 0.0],
                    "birth_rate": [0.0, 0.0],
                    "death_rate": [0.0, 0.0],
                    "emigration_level": [0.10, 0.10],
                    "immigration_level": [0.05, 0.05],
                    "emigration_closed": [True, False],
                    "immigration_closed": [False, True],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "population_15": [1500, 1500],
                    "population_15_65": [5000, 5000],
                    "population_65": [1000, 1000],
                }
            ),
        }
    )
    state.globals["sp2_scheduled_countries"] = [(1, 365.0), (2, 365.0)]
    SP2DemographicsSystem().update(state, 1.0)
    t = state.tables["sp2_territories"]

    # Country 1: emigration_closed=True, immigration_closed=False -> post-aging 1500-100=1400, +floor(1400*0.05)=1470.
    assert int(t["population_15"][0]) == 1470
    # Country 2: emigration_closed=False, immigration_closed=True -> post-aging 1400, -floor(1400*0.10)=1260.
    assert int(t["population_15"][1]) == 1260


def test_sdk_iterate_demand_and_production_modifiers() -> None:
    """Verify GCountryData::IterateDemand, l_fPopRatio<1.0 scaling, gvt_ctrl (0.6x), and child_labor (1.1x)."""
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "last_iteration": [0.0, 0.0],
                    "economic_health": [0.5, 0.5],
                    "global_tax_mod": [0.0, 0.0],
                    "budget_expense_ratio_environ": [0.5, 0.5],
                    "budget_expense_ratio_education": [0.5, 0.5],
                    "pop_in_poverty": [0.2, 0.2],
                    "human_development": [0.5, 0.5],
                    "pop_political_control": [2000, 1000],  # Country 1 shrunk 2000->1000 (pop_ratio=0.5)
                    "child_labor": [False, True],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 11, 20],
                    "country_id": [1, 1, 2],
                    "military_owner_id": [1, 99, 2],  # Territory 11 occupied by 99 -> excluded from pop_pol_ctrl
                    "population_15": [200, 500, 200],
                    "population_15_65": [700, 500, 700],
                    "population_65": [100, 500, 100],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    "meat_export_desired": [1000.0, 1000.0],
                    "meat_import_desired": [0.0, 0.0],
                    "meat_taxes": [0.0, 0.0],
                    "meat_gvt_ctrl": [True, False],
                }
            ),
        }
    )
    state.globals["sp2_scheduled_countries"] = [(1, 365.0), (2, 365.0)]
    SP2CountryEconomySystem().update(state, 1.0)
    r = state.tables["sp2_country_resources"]

    # Both countries have pop_pol_ctrl = 1000 (territory 11 excluded), pov=0.2, hdi=0.5 -> l_temp = 400.0.
    # SDK L245: Meat demand = 400.0 * 498.2 + 1000 * 30.0 = 229,280.0.
    assert float(r["meat_import_desired"][0]) == pytest.approx(229280.0)
    assert float(r["meat_import_desired"][1]) == pytest.approx(229280.0)

    # Country 1: pop_ratio = 0.5 -> 500.0; growth = 0.01 * 1.0 * 0.75 * 1.0 * 0.6 = 0.0045 -> 502.25.
    assert float(r["meat_export_desired"][0]) == pytest.approx(502.25)
    # Country 2: pop_ratio = 1.0 -> 1000.0; growth = 0.01 * 1.0 * 0.75 * 1.0 * 1.1 = 0.00825 -> 1008.25.
    assert float(r["meat_export_desired"][1]) == pytest.approx(1008.25)
