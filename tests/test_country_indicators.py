"""Turn boundaries for regional supply, investment and borrowing."""

import polars as pl
import pytest
from sp2.country_indicators import apply_regional_totals, regional_totals
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_politics_system import SP2PoliticsSystem
from src.shared.state import GameState


def regions():
    return pl.DataFrame(
        {
            "id": [12, 14, 10],
            "country_id": [2, 1, 1],
            "military_owner_id": [2, 2, 1],
            "population_15": [2, 5, 15],
            "population_15_65": [6, 15, 45],
            "population_65": [2, 5, 15],
            "infrastructure": [0.7, 0.0, 1.0],
            "telecom_level": [0.6, 1.0, 0.0],
        }
    )


def test_civil_services_include_occupied_regions_and_skip_incomplete_sources():
    countries = pl.DataFrame(
        {
            "id": [1, 2],
            "population": [90, 12],
            "pop_political_control": [90, 10],
            "pop_15": [0, 0],
            "pop_15_65": [0, 0],
            "pop_65": [0, 0],
            "infrastructure": [0.1, 0.5],
            "telecom_level": [0.3, 0.4],
        }
    )
    totals = regional_totals(regions(), [1])
    result = apply_regional_totals(countries, totals)
    assert result.row(0) == (1, 100, 75, 20, 60, 20, 0.75, 0.25)
    assert result.row(1) == countries.row(1)
    missing = regions().with_columns(pl.Series("population_15", [2, None, 15]))
    assert apply_regional_totals(countries, regional_totals(missing, [1])).equals(
        countries
    )


@pytest.mark.parametrize("flags", [["T ", "F"], [True, False], [1, 0]])
def test_regional_receipts_respect_firebird_and_save_activation_flags(flags):
    countries = pl.DataFrame(
        {"id": [1, 2], "activated": flags, "budget_revenue_tourism": [1.0, 2.0]}
    )
    data = regions().with_columns(pl.Series("tourism_income", [10.0, 20.0, 30.0]))
    result = apply_regional_totals(countries, regional_totals(data, [1, 2]))
    assert result["budget_revenue_tourism"].to_list() == [30.0, 2.0]


def test_controlled_population_loss_affects_production_once():
    state = GameState(
        tables={
            "sp2_territories": regions(),
            "sp2_countries": pl.DataFrame(
                {"id": [1], "pop_political_control": [100], "economic_health": [0.0]}
            ),
            "sp2_country_resources": pl.DataFrame(
                {"id": [1], "meat_export_desired": [80.0]}
            ),
        }
    )
    system = SP2CountryEconomySystem()
    for day in (1.0, 2.0):
        state.globals["sp2_scheduled_countries"] = [(1, day)]
        system.update(state, 0)
        assert state.tables["sp2_countries"]["pop_political_control"].item() == 75
        assert state.tables["sp2_country_resources"]["meat_export_desired"].item() == 60


def test_inflation_uses_prior_target_then_country_refreshes_from_old_health():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3, 4],
                    "activated": [True, True, True, False],
                    "economic_health": [0.75, 0.25, 0.4, 0.2],
                    "infrastructure": [0.25] * 4,
                    "human_development": [0.75] * 4,
                    "interest_level": [0.02] * 4,
                    "inflation_level": [0.01] * 4,
                    "inflation_expected": [0.05] * 4,
                }
            )
        }
    )
    politics = SP2PoliticsSystem()
    state.globals["sp2_politics_epoch"] = 240.0
    state.globals["sp2_scheduled_countries"] = [(1, 300.0), (2, 300.0), (4, 300.0)]
    politics.update(state, 0.0)
    frame = state.tables["sp2_countries"]
    assert frame["inflation_level"].to_list() == pytest.approx([0.03, 0.03, 0.03, 0.01])
    assert frame["inflation_expected"].to_list() == pytest.approx([0.06, 0.01, 0.05, 0.05])
    assert frame["economic_health"].to_list() == pytest.approx([0.4, 0.4, 0.4, 0.2])
    assert "sp2_politics_epoch" not in state.globals
    state.globals.update(sp2_scheduled_countries=[], sp2_game_time_days=440.0)
    politics.update(state, 0.0)
    assert state.tables["sp2_countries"]["inflation_level"].to_list() == pytest.approx(
        [0.06, 0.01, 0.05, 0.01]
    )


def test_policy_rate_affects_next_economic_health_but_not_debt_service():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3, 4, 5],
                    "activated": [True, True, True, True, False],
                    "infrastructure": [0.5] * 5,
                    "interest_level": [0.0, 0.02, 0.11, 0.05, 0.1],
                    "human_development": [0.75] * 5,
                    "economic_health": [0.123456789] * 5,
                    "available_money": [-100.0] * 5,
                    "budget_revenue_tax": [0.0] * 5,
                }
            )
        }
    )
    state.globals["sp2_scheduled_countries"] = [(i, 1.0) for i in (1, 2, 3, 5)]
    SP2PoliticsSystem().update(state, 0)
    levels = state.tables["sp2_countries"]["economic_health"].to_list()
    assert levels[:3] == pytest.approx([0.625, 0.5, 0.4375], abs=1e-7)
    assert levels[3:] == [0.123456789, 0.123456789]
    state.globals["sp2_global_cycles_elapsed_days"] = [365.0, 365.0]
    SP2BudgetSystem().update(state, 0)
    assert state.tables["sp2_countries"]["available_money"].to_list() == pytest.approx(
        [-121.0, -121.0, -121.0, -121.0, -100.0], abs=1e-6
    )
