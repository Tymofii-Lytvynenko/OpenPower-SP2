"""Separate imported treaty fees, IMF redistribution and two-sided aid."""

from ctypes import c_float
from dataclasses import replace

import polars as pl
import pytest
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.treaty_finance import annual_transfers, current_budgets
from src.shared.state import GameState


def countries():
    return pl.DataFrame(
        {
            "id": [1, 2, 3],
            "activated": [True, True, True],
            "economic_strength": [3.0, 1.0, 1.0],
            "available_money": [2e9, 1e9, 1e9],
            "budget_revenue_tax": [0.0] * 3,
            "budget_expense_diplomacy": [999.0] * 3,
            "budget_expense_security": [1e9, 2e8, 3e8],
            "budget_expense_imports": [0.0] * 3,
            "budget_expense_unit_upkeep": [0.0] * 3,
            "budget_expense_corruption": [0.0] * 3,
            **{k: [0.0] * 3 for k in RATIO_EXPENSE_COLUMNS},
        }
    )


def agreements(count=1):
    return pl.DataFrame(
        {
            "treaty_id": list(range(1, count + 1)),
            "treaty_type": [8] * count,
            "is_active": [True] * count,
            "side_a_active": [[1]] * count,
            "side_b_active": [[2]] * count,
            "cost_country_ids": [[1, 2]] * count,
            "country_costs": [[10.0, 15.0]] * count,
        }
    )


def test_annual_help_is_funded_and_replaced_instead_of_accumulated():
    frame = countries()
    imf = [0.0, 7.0, 0.0]
    result = annual_transfers(frame, agreements(), imf)
    paid = 1e9 * 0.009999999776482582
    assert result["budget_revenue_imf_pool"].to_list() == imf
    assert result["budget_expense_foreign_aid"].to_list() == [paid, 0, 0]
    assert result["budget_revenue_foreign_aid"].to_list() == pytest.approx([0, paid, 0])
    assert result["budget_revenue_imf"].to_list() == pytest.approx([0, paid + 7, 0])
    assert result["budget_expense_diplomacy"].to_list() == [paid + 10, 15, 0]
    assert annual_transfers(result, agreements(), imf).equals(result)
    removed = annual_transfers(result, agreements().clear(), imf)
    assert removed["budget_revenue_imf"].to_list() == imf
    assert removed["budget_expense_diplomacy"].sum() == 0.0


def test_no_pool_does_not_suppress_aid_or_repeat_it_at_budget_settlement():
    state = GameState(
        tables={"sp2_countries": countries(), "sp2_treaties": agreements()}
    )
    state.time.is_paused = False
    state.globals["sp2_global_cycles_elapsed_days"] = [15.0]
    imf = SP2IMFSystem()
    imf.update(state, 1.0)
    assert imf.imf_funds == 0.0
    frame = state.tables["sp2_countries"]
    assert frame["budget_revenue_foreign_aid"][1] > 0
    SP2BudgetSystem().update(state, 1.0)
    cash = state.tables["sp2_countries"]["available_money"]
    assert cash[0] == pytest.approx(
        2e9 - (1e9 + frame["budget_expense_diplomacy"][0]) * 15 / 365, abs=1e-6
    )
    assert cash[1] == pytest.approx(
        1e9 + (frame["budget_revenue_foreign_aid"][1] - 2e8 - 15) * 15 / 365, abs=1e-6
    )
    assert cash.sum() == pytest.approx(4e9 - (1.5e9 + 25) * 15 / 365, abs=1e-6)


def test_membership_refresh_and_termination_release_charges():
    state = GameState(
        tables={"sp2_countries": countries(), "sp2_treaties": agreements().clear()}
    )
    state.globals["sp2_controller_countries"] = {"p": 1, "q": 2}
    offer = SP2DiplomaticAction(
        "p", "create_treaty", 1, treaty_type=8, target_country_id=2
    )
    result = execute_diplomatic_action(state, offer)
    assert result.accepted

    def project():
        return annual_transfers(countries(), state.tables["sp2_treaties"], [0.0] * 3)

    assert project()["budget_expense_diplomacy"].sum() == 0
    accept = SP2DiplomaticAction("q", "join_treaty", 2, treaty_id=result.treaty_id)
    assert execute_diplomatic_action(state, accept).accepted
    live = project()
    fees = live["budget_expense_diplomacy"] - live["budget_expense_foreign_aid"]
    assert fees.to_list() == pytest.approx([90e6, 30e6, 0.0])
    assert execute_diplomatic_action(
        state,
        SP2DiplomaticAction("p", "terminate_treaty", 1, treaty_id=result.treaty_id),
    ).accepted
    assert project()["budget_expense_diplomacy"].sum() == 0
    assert execute_diplomatic_action(state, replace(offer, treaty_type=12)).accepted
    assert project()["budget_expense_diplomacy"].to_list() == [120e6, 0, 0]


def test_fresh_strength_reprices_dynamic_dues_only_on_a_scheduled_turn():
    initial = countries().with_columns(
        pl.Series("gdp_value", [4e9, 6e9, 3e9]),
        pl.Series("economic_health", [0.25, 0.5, 0.75]),
    )
    state = GameState(tables={"sp2_countries": initial})
    dynamic = agreements().with_columns(pl.lit(None, dtype=pl.List(pl.Float64)).alias("country_costs"))

    def fees(treaties):
        projected = annual_transfers(state.tables["sp2_countries"], treaties, [0.0] * 3)
        return (projected["budget_expense_diplomacy"] - projected["budget_expense_foreign_aid"]).to_list()

    ranks = SP2RankingsSystem()
    assert fees(dynamic) == [90e6, 30e6, 0.0]
    ranks.update(state, 0)
    assert state.tables["sp2_countries"] is initial
    state.globals["sp2_scheduled_countries"] = [(2, 1.0)]
    state.time.is_paused = True
    ranks.update(state, 1)
    assert state.tables["sp2_countries"] is initial
    state.time.is_paused = False
    ranks.update(state, 1)
    refreshed = state.tables["sp2_countries"]
    assert refreshed["economic_strength"].to_list() == [1e9, 3e9, c_float(2.25e9).value]
    assert refreshed["economic_rank"].to_list() == [3, 1, 2]
    assert refreshed["available_money"].equals(initial["available_money"])
    assert fees(dynamic) == [30e6, 90e6, 0.0]
    assert fees(agreements()) == [10.0, 15.0, 0.0]


def test_ten_agreements_share_the_recipient_cap_and_donor_limit():
    frame = countries().with_columns(
        pl.Series("budget_expense_security", [100e9, 2e8, 3e8])
    )
    result = annual_transfers(frame, agreements(10), [0.0] * 3)
    assert result["budget_revenue_foreign_aid"][1] == pytest.approx(2e8 * 0.90)
    assert result["budget_expense_foreign_aid"][0] == pytest.approx(2e8 * 0.90)
    capped = annual_transfers(countries(), agreements(10), [0.0] * 3)
    assert capped["budget_expense_foreign_aid"][0] == pytest.approx(
        1e9 * 0.009999999776482582
    )


def test_invalid_costs_and_legacy_snapshots():
    frame = countries()
    old = annual_transfers(
        frame, agreements().drop("country_costs", "cost_country_ids"), [0.0] * 3
    )
    assert old["budget_expense_diplomacy"].equals(frame["budget_expense_diplomacy"])
    with pytest.raises(ValueError):
        annual_transfers(
            frame,
            agreements().with_columns(pl.lit([1]).alias("cost_country_ids")),
            [0.0] * 3,
        )


def test_live_budget_projection_filters_invalid_and_inactive_rows_without_mutation():
    frame = countries().with_columns(
        pl.Series("activated", [True, False, True]),
        pl.Series("corruption_level", [0.2, 0.4, float("nan")]),
        pl.lit(100.0).alias("budget_revenue_tax"),
        pl.lit(0.0).alias("budget_revenue_exports"),
        pl.lit(0.0).alias("budget_revenue_imf"),
        pl.lit(0.0).alias("budget_revenue_tourism"),
        pl.lit(10.0).alias("budget_expense_security"),
        pl.lit(0.0).alias("budget_expense_diplomacy"),
        pl.lit(float("inf")).alias("budget_expense_corruption"),
    )
    before = frame.clone()
    assert current_budgets(frame) == {1: (100.0, 2.0 + 10.0)}
    assert frame.equals(before)
    legacy = frame.drop("corruption_level").with_columns(
        pl.lit(1.0).alias("budget_expense_corruption")
    )
    assert current_budgets(legacy) == {1: (100.0, 11.0), 3: (100.0, 11.0)}
