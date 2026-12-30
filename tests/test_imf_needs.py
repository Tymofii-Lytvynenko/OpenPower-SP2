"""IMF eligibility is a current service shortfall, independent of prior totals."""

import polars as pl
import pytest
from sp2.budget_panel import Budget
from sp2.domestic import RATIO_EXPENSE_COLUMNS, BudgetAction, execute_budget
from sp2.pilot import ledger
from sp2.systems.sp2_budget_system import (
    EXPENSE_COLUMNS,
    REVENUE_COLUMNS,
    SP2BudgetSystem,
)
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.treaty_finance import current_budgets
from src.shared.state import GameState


def world():
    countries = pl.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "activated": [True, True, True, False],
            "available_money": [0.0] * 4,
            **{
                k: [0.0] * 4
                for k in (*EXPENSE_COLUMNS, *REVENUE_COLUMNS, *RATIO_EXPENSE_COLUMNS)
            },
            "personal_income_tax": [0.25] * 4,
            "gvt_approval": [0.8] * 4,
            "human_development": [1.0] * 4,
            "gdp_value": [32000.0, 800.0, 800.0, 800.0],
            "corruption_level": [0.2] * 4,
            "budget_revenue_tax": [4000.0, 50.0, 50.0, 0.0],
            "resource_demand_total": [40000.0, 2000.0, 2000.0, 1e6],
            "budget_expense_ratio_imf": [0.5, 0.0, 0.0, 0.5],
            "overall_diplomatic_relations": [0.0, 50.0, -50.0, 100.0],
            "budget_revenues": [0.0, 900.0, 900.0, 0.0],
            "budget_expenses": [900.0, 0.0, 0.0, 900.0],
        }
    )
    state = GameState(tables={"sp2_countries": countries})
    state.globals.update(
        sp2_player_country_id=2,
        sp2_controller_countries={"owner": 2},
        sp2_global_cycles_elapsed_days=[15.0],
    )
    state.time.is_paused = False
    return state


def grants(state):
    imf = SP2IMFSystem()
    imf.update(state, 0.1)
    assert imf.imf_funds == pytest.approx(120.0)
    result = state.tables["sp2_countries"].sort("id")["budget_revenue_imf"]
    assert result.sum() <= imf.imf_funds and result.min() >= 0.0
    return result.to_list()


def test_only_the_unfunded_services_qualify_and_relations_split_the_second_half():
    state = world()
    before = state.tables["sp2_countries"]
    assert grants(state) == pytest.approx([0, 75, 45, 0])
    assert (
        state.tables["sp2_countries"]
        .drop("budget_revenue_imf")
        .equals(before.drop("budget_revenue_imf"))
    )
    reordered = world()
    reordered.tables["sp2_countries"] = before.reverse().drop(
        "budget_expenses", "budget_revenues"
    )
    assert grants(reordered) == pytest.approx([0, 75, 45, 0])


@pytest.mark.parametrize("source", REVENUE_COLUMNS)
def test_uses_all_current_receipts_and_caps_grants_at_remaining_need(source):
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        (pl.col(source) + pl.Series([0.0, 100.0, 95.0, 0.0])).alias(source)
    )
    assert grants(state) == pytest.approx([0, 0, 5, 0])


def test_unrelated_fixed_expenses_and_actual_program_cuts_cannot_buy_more_aid():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("budget_expense_ratio_education", [1.0, 1.0, 0.0, 0.0]),
        pl.Series("budget_expense_imports", [0.0, 0.0, 1e7, 0.0]),
    )
    assert grants(state) == pytest.approx([0, 75, 45, 0])


def test_new_tax_rate_changes_eligibility_before_settlement_and_never_posts_cash_twice():
    state = world()
    assert execute_budget(
        state, BudgetAction("owner", 2, (("personal_income_tax", 0.75),))
    ).accepted
    assert grants(state) == pytest.approx([0, 0, 100, 0])
    assert state.tables["sp2_countries"]["available_money"].sum() == 0.0
    SP2BudgetSystem().update(state, 0.1)
    assert state.tables["sp2_countries"]["available_money"][1] == pytest.approx(
        147 * 15 / 365
    )


def test_live_corruption_estimate_matches_fiscal_policy_and_settlement_after_tax_change():
    state = world()
    assert execute_budget(
        state, BudgetAction("owner", 2, (("personal_income_tax", 0.5),))
    ).accepted
    frame = state.tables["sp2_countries"]
    before = frame.clone()
    view = Budget.read(state)
    assert view.charges["corruption"] == pytest.approx(2.0)
    assert view.amounts[0] - sum(view.charges.values()) == pytest.approx(98.0)
    assert current_budgets(frame)[2] == pytest.approx((100.0, 2.0))
    assert ledger(frame.row(1, named=True))["balance"] == pytest.approx(98.0)
    assert state.tables["sp2_countries"].equals(before)
    SP2BudgetSystem().update(state, 0.1)
    assert state.tables["sp2_countries"]["available_money"][1] == pytest.approx(
        98 * 15 / 365
    )


def test_installation_only_character_flags_preserve_active_and_inactive_countries():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("activated", ["Y", "Y", "Y", ""])
    )
    assert grants(state) == pytest.approx([0, 75, 45, 0])
