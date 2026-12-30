"""Regional income, ownership and production callback boundaries."""

from ctypes import c_float

import polars as pl
import pytest
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_country_economy_system import (
    SP2_RESOURCE_YEARLY_GAIN,
    SP2CountryEconomySystem,
)
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_random_events import apply_economic_random_event
from src.shared.state import GameState


def scenario() -> GameState:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "last_iteration": [0.0, 0.0],
                    "budget_expense_ratio_infra": [1.0, 1.0],
                    "budget_expense_ratio_tourism": [1.0, 1.0],
                    "gvt_stability": [1.0, 1.0],
                    "budget_revenue_tourism": [9.0, 7.0],
                    "production_factor": [0.5, 1.0],
                    "pop_political_control": [300, 100],
                    "economic_health": [0.5, 0.5],
                    "gdp_value_base": [99.0, 88.0],
                    "economic_activity": [2.0, 1.0],
                    "gdp_value": [100.0, 88.5],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [44, 15, 2, 1],
                    "country_id": [1, 1, 2, 1],
                    "military_owner_id": [1, 2, 2, 1],
                    "population_15": [0] * 4,
                    "population_15_65": [100] * 4,
                    "population_65": [0] * 4,
                    "tourism_income": [1.0, 0.5, 7.0, 0.0],
                    "resource_production": [
                        [100.0] * 27,
                        [50.0] * 27,
                        [1.0] * 27,
                        [0.5] * 27,
                    ],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    **{
                        k + "_export_desired": [99.0, 2.0]
                        for k in SP2_RESOURCE_PREFIXES
                    },
                    **{
                        k + "_import_desired": [300.0, 4.0]
                        for k in SP2_RESOURCE_PREFIXES
                    },
                }
            ),
        }
    )
    state.globals["sp2_scheduled_countries"] = [(1, 365.0)]
    return state


def test_raw_volumes_grow_before_controlled_supply_and_gdp_are_rebuilt():
    state = scenario()
    SP2CountryEconomySystem().update(state, 0)
    regions = state.tables["sp2_territories"]
    assert regions["id"].to_list() == [44, 15, 2, 1]
    raw = regions["resource_production"].to_list()
    resources = state.tables["sp2_country_resources"]
    country = state.tables["sp2_countries"].row(0, named=True)
    expected = 0.0
    for i, key in enumerate(SP2_RESOURCE_PREFIXES):
        gain = SP2_RESOURCE_YEARLY_GAIN[i] * 0.75
        assert raw[0][i] == pytest.approx(100 * (1 + gain))
        assert raw[1][i] == pytest.approx(50 * (1 + gain))
        assert raw[2][i] == 1.0 and raw[3][i] == 0.5
        supply = (raw[0][i] + 0.5) * 0.5
        assert resources[key + "_export_desired"].to_list() == [supply, 2.0]
        expected += supply
    assert country["gdp_value_base"] == pytest.approx(expected)
    assert country["gdp_value"] == pytest.approx(expected + 1.0)
    assert country["pop_political_control"] == 200
    factor = c_float(0.4).value + c_float(0.8).value
    assert regions["tourism_income"].to_list() == pytest.approx(
        [factor, 0.5 * factor, 7.0, factor / 10], abs=1e-12, rel=0
    )
    assert country["budget_revenue_tourism"] == pytest.approx(factor * 1.1)


@pytest.mark.parametrize("active", [True, False])
def test_war_affects_the_annual_factor_and_threshold_uses_pre_growth_output(active):
    state = scenario()
    state.globals["sp2_scheduled_countries"] = [(1, 182.5)]
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "attacking_side": [[2]],
            "defending_side": [[1]],
            "is_active": [active],
        }
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("tourism_income", [1.0, 0.0, 7.0, 1.0]),
        pl.Series(
            "resource_production", [[100.0] * 27, [50.0] * 27, [1.0] * 27, [2.0] * 27]
        ),
    )
    SP2CountryEconomySystem().update(state, 0)
    income = state.tables["sp2_territories"]["tourism_income"]
    factor = (c_float(0.4).value + c_float(0.8).value) * (0.5 if active else 1.0)
    assert income[0] == pytest.approx(1 + (factor - 1) / 2)
    assert income[1] == pytest.approx(0 if active else factor / 20)
    assert income[3] == pytest.approx(54 * c_float(0.05).value, abs=1e-12, rel=0)
    assert state.tables["sp2_countries"]["budget_revenue_tourism"].to_list() == [
        income[0] + income[3],
        7.0,
    ]


def test_demographic_loss_is_local_and_never_charged_twice():
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        birth_rate=0.0,
        death_rate=0.25,
        economic_health=0.0,
    )
    SP2DemographicsSystem().update(state, 0)
    SP2CountryEconomySystem().update(state, 0)
    rows = state.tables["sp2_territories"]
    assert rows["resource_production"].list.first().to_list() == [
        75.0,
        37.5,
        1.0,
        0.375,
    ]
    assert (
        state.tables["sp2_country_resources"]["cereals_export_desired"][0] == 75.375 / 2
    )


def test_no_control_no_receipts_and_recovery_uses_preserved_local_production():
    state = scenario()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        military_owner_id=2
    )
    system = SP2CountryEconomySystem()
    system.update(state, 0)
    assert state.tables["sp2_countries"]["budget_revenue_tourism"][0] == 0
    assert state.tables["sp2_country_resources"]["cereals_export_desired"][0] == 0
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        military_owner_id=pl.col("country_id")
    )
    state.globals["sp2_scheduled_countries"] = [(1, 366.0)]
    system.update(state, 0)
    assert state.tables["sp2_countries"]["budget_revenue_tourism"][0] > 1.5
    assert state.tables["sp2_country_resources"]["cereals_export_desired"][0] > 75.25


def test_incomplete_holding_never_becomes_a_partial_national_total():
    state = scenario()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("id") != 44).then(pl.col(k)).alias(k)
        for k in ("resource_production", "tourism_income")
    )
    SP2CountryEconomySystem().update(state, 0)
    assert state.tables["sp2_countries"]["budget_revenue_tourism"][0] == 9.0
    assert state.tables["sp2_country_resources"]["cereals_export_desired"][
        0
    ] == pytest.approx(99 * 2 / 3 * 1.0075)


def test_economic_event_survives_sync_with_regions():
    state = scenario()
    apply_economic_random_event(state, "economic_boom", 1, [2])
    rows = state.tables["sp2_territories"]
    target = 1 + c_float(0.06).value
    partner = 1 + c_float(0.02).value
    assert rows["resource_production"].list.first().to_list() == [
        100 * target, 50 * target, partner, 0.5 * target
    ]
    SP2CountryEconomySystem().update(state, 0)
    assert state.tables["sp2_country_resources"]["cereals_export_desired"][
        0
    ] == pytest.approx((106 * 1.0075 + 0.53) / 2)


def test_gate_reads_prior_effective_supply_and_anarchy_updates_only_the_multiplier():
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        gvt_type=1,
        gvt_approval=0.2,
    )
    state.tables["sp2_country_resources"] = state.tables[
        "sp2_country_resources"
    ].with_columns(
        pl.Series("meat_import_desired", [80.0, 1.0]),
        pl.Series("dairy_import_desired", [80.0, 100.0]),
    )
    SP2CountryEconomySystem().update(state, 0)
    volumes = state.tables["sp2_territories"]["resource_production"].to_list()
    assert volumes[0][2] == 100
    assert volumes[0][3] > 100
    assert state.tables["sp2_country_resources"]["meat_export_desired"][
        0
    ] == pytest.approx(10.05)


def test_tourism_is_an_annual_receipt_settled_at_the_next_budget_wrap():
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        available_money=100.0, corruption_level=0.25
    )
    SP2CountryEconomySystem().update(state, 0)
    revenue = state.tables["sp2_countries"]["budget_revenue_tourism"][0]
    assert state.tables["sp2_countries"]["available_money"][0] == 100
    state.globals["sp2_global_cycles_elapsed_days"] = [15.0]
    SP2BudgetSystem().update(state, 0)
    assert state.tables["sp2_countries"]["available_money"][0] == pytest.approx(
        100 + revenue * 0.975 * 15 / 365
    )


@pytest.mark.parametrize("public,match", [(False, False), (True, True), (True, False)])
def test_scheduled_supply_refreshes_only_automatic_requests(public, match):
    state = scenario()
    resources = state.tables["sp2_country_resources"].with_columns(
        pl.lit(public).alias("meat_gvt_ctrl"),
        pl.lit(match).alias("meat_meet_consumption"),
        pl.lit(42.0).alias("meat_import_order"),
        pl.lit(2.0).alias("meat_export_order"),
        pl.lit(11.0).alias("meat_import"),
        pl.lit(13.0).alias("meat_import_gross"),
    )
    state.tables["sp2_country_resources"] = resources
    SP2CountryEconomySystem().update(state, 0)
    current = state.tables["sp2_country_resources"]
    net = current["meat_import_desired"][0] - current["meat_export_desired"][0]
    assert net > 0 and net != 42
    manual = public and not match
    assert current["meat_import_order"].to_list() == [42 if manual else net, 42]
    assert current["meat_export_order"].to_list() == [2 if manual else 0, 2]
    for key in ("meat_import", "meat_import_gross"):
        assert current[key].equals(resources[key])
