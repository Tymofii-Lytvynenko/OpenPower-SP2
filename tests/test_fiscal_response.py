"""Recurring primary deficits and constrained fiscal decisions."""

import polars as pl
import pytest
from sp2.pilot import (
    DAY,
    INCOME_TAX,
    Candidate,
    Policy,
    Profile,
    _settlement_signals,
    decide,
    enable,
    ledger,
    review,
)
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.treasury import DEBT_INTEREST_RATE
from test_controller_host import engine, resume, scenario


def budget():
    return {
        "available_money": -3000.0,
        "budget_revenue_tax": 100.0,
        "budget_expense_security": 200.0,
        "budget_expense_corruption": 999.0,
        "corruption_level": 0.5,
        "resource_demand_total": 40.0,
        "gdp_value": 5000.0,
        "human_development": 0.8,
        "gvt_approval": 0.8,
        "gvt_stability": 0.7,
        INCOME_TAX: 0.1,
    }


def government(losses):
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(v).alias(k) for k, v in budget().items()
    )
    state.globals["sp2_controller_countries"] = {"ai": 1}
    enable(state, "ai", 1, Profile(), 1)
    state.time.total_minutes = 30 * DAY
    if losses:
        before = -2800.0
        rows = []
        for loss in losses:
            after = before - (-before * DEBT_INTEREST_RATE + loss) * (10 / 365.0)
            rows.extend([(1, before, after), (2, before, before - 100.0)])
            before = after
        state.tables["sp2_fiscal_history"] = pl.DataFrame(
            rows, schema=["country_id", "before", "after"], orient="row"
        ).with_columns(
            pl.lit(10.0).alias("elapsed_days"),
            pl.lit(29 * DAY, dtype=pl.Int64).alias("commit_minute"),
        )
    return state


@pytest.mark.parametrize(
    "losses", [[], [100], [0, 0], [-5, 100], [100, 100, 0], [100, -1, 100]]
)
def test_no_income_tax_hike_for_interest_or_isolated_losses(losses):
    state = government(losses)
    review(state)
    assert not state.globals["sp2_controllers"]["ai"]["pending"]


def test_queued_response_restores_approval_revenue_and_cooldown(tmp_path):
    state = government([10, 20])
    review(state)
    assert len(state.globals["sp2_controllers"]["ai"]["pending"]) == 1
    original = engine()
    # This checkpoint already includes the first 30 days of settlements.
    original.systems_map["sp2.scheduler"].next_iteration_days = 30.0
    restored = resume(original, state, tmp_path)
    for runtime, game in ((original, state), restored):
        assert runtime.step(game, [], 0.0).success
        pilot = game.globals["sp2_controllers"]["ai"]["pilot"]
        assert pilot["last"]["emergency"]
        assert pilot["last"]["result"]["accepted"]
        assert pilot["until"][INCOME_TAX] == 210 * DAY
        countries = game.tables["sp2_countries"]
        assert countries[INCOME_TAX].to_list() == [0.12, 0.1]
        assert countries["budget_revenue_tax"].to_list() == [120.0, 100.0]
        assert countries["gvt_approval"].to_list() == pytest.approx([0.772, 0.8])
        assert countries["available_money"].to_list() == [-3000.0, -3000.0]
        assert ledger(countries.row(0, named=True))["fixed"] == pytest.approx(206)
        game.time.total_minutes = 209 * DAY
        review(game)
        assert (
            pilot["last"]["candidates"][0]["blocked"] == "unavailable or cooling down"
        )
        game.time.total_minutes = 210 * DAY
        review(game)
        assert pilot["last"]["choice"]["value"] == 0.14
    assert state.globals["sp2_controllers"] == restored[1].globals["sp2_controllers"]


def test_project_only_enough_tax_to_close_current_primary_gap():
    row = budget() | {"budget_expense_security": 109.25}
    result = decide(row, Profile(inertia=0), set(), recurring_primary_deficit=True)
    assert result["choice"]["value"] == pytest.approx(0.115)
    assert result["ledger"]["fixed"] == pytest.approx(114.25)
    capped = row | {
        INCOME_TAX: 0.385,
        "budget_revenue_tax": 385.0,
        "budget_expense_security": 500.0,
    }
    assert (
        decide(capped, Profile(inertia=0), set(), recurring_primary_deficit=True)[
            "choice"
        ]["value"]
        == 0.4
    )


def test_repricing_requires_actual_step_to_improve_receipts():
    row = budget() | {"gdp_value": 4900.0}
    result = decide(row, Profile(inertia=0), set(), recurring_primary_deficit=True)
    assert result["choice"]["value"] == 0.12
    blocked = row | {"gdp_value": 4000.0}
    policy = Policy(provider=lambda *_: [Candidate("fiscal", INCOME_TAX, 0.12, 1.0)])
    result = decide(
        blocked, Profile(inertia=0), set(), policy, recurring_primary_deficit=True
    )
    assert result["choice"] is None
    assert result["candidates"][0]["blocked"] == "tax increase deferred"
    result = decide(
        row, Profile(inertia=0), {INCOME_TAX}, recurring_primary_deficit=True
    )
    assert result["choice"] is None


def test_sustained_deficit_includes_interest_in_target():
    row = budget() | {"budget_expense_security": 109.25}
    ordinary = decide(row, Profile(inertia=0), set(), recurring_primary_deficit=True)
    sustained = decide(
        row,
        Profile(inertia=0),
        set(),
        recurring_primary_deficit=True,
        sustained_deficit=True,
    )
    assert ordinary["choice"]["value"] == pytest.approx(0.115)
    assert sustained["choice"]["value"] == pytest.approx(0.12)
    assert (
        decide(row, Profile(inertia=0), set(), sustained_deficit=True)["choice"] is None
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"available_money": 0.0},
        {"budget_expense_security": 80.0},
        {"gdp_value": 3000.0},
        {"gvt_approval": 0.0},
        {"gvt_stability": 0.0},
        {"human_development": 0.0},
        {"budget_expense_security": 101.0},
    ],
)
def test_custom_proposal_cannot_bypass_income_guards(changes):
    row = budget() | changes
    policy = Policy(provider=lambda *_: [Candidate("fiscal", INCOME_TAX, 0.12, 1.0)])
    result = decide(row, Profile(), set(), policy, recurring_primary_deficit=True)
    assert result["choice"] is None
    assert result["candidates"][0]["blocked"] == "tax increase deferred"


def test_sparse_budget_and_low_political_support():
    row = budget()
    del row["resource_demand_total"]
    assert not decide(row, Profile(), set(), recurring_primary_deficit=True)["choice"]
    vulnerable = budget() | {
        "available_money": -1.0,
        "gvt_approval": 0.05,
        "budget_expense_security": 140.0,
    }
    assert not decide(vulnerable, Profile(), set(), recurring_primary_deficit=True)[
        "choice"
    ]


@pytest.mark.parametrize("net_rate", [-10.0, 10.0])
def test_sustained_slow_repayment_requires_observed_debt_history(net_rate):
    history = pl.DataFrame(
        {
            "country_id": [1] * 8,
            "before": [-1000.0] * 8,
            "after": [-1000.0 + net_rate / 12] * 8,
            "elapsed_days": [365.0 / 12] * 8,
        }
    )
    assert 1 in _settlement_signals(history)[3]
    assert not _settlement_signals(history.head(7))[3]
    assert not _settlement_signals(
        history.with_columns(
            pl.when(pl.int_range(pl.len()) == 7)
            .then(0.0)
            .otherwise(pl.col("elapsed_days"))
            .alias("elapsed_days")
        )
    )[3]
    assert not _settlement_signals(
        history.with_columns((pl.col("before") + 200.0 / 12).alias("after"))
    )[3]


def test_repayment_goal_uses_current_debt_and_existing_tax_guards():
    row = budget() | {"available_money": -100.0, "budget_expense_security": 90.0}
    ordinary = decide(row, Profile(inertia=0), set())
    assert ordinary["choice"] is None
    result = decide(row, Profile(inertia=0), set(), repayment=True)
    # A move smaller than the existing one-percent minimum is deferred.
    assert result["choice"] is None
    row = row | {"available_money": -1000.0}
    result = decide(row, Profile(inertia=0), set(), repayment=True)
    assert result["choice"]["value"] == 0.12
    assert (
        decide(row, Profile(inertia=0), {INCOME_TAX}, repayment=True)["choice"] is None
    )
    assert (
        decide(
            row | {"available_money": 0.0}, Profile(inertia=0), set(), repayment=True
        )["choice"]
        is None
    )


def test_repayment_policy_improves_principal_only_at_budget_settlement():
    row = budget() | {"available_money": -100.0, "budget_expense_security": 90.0}
    choice = decide(row, Profile(thrift=20, inertia=0), set(), repayment=True)["choice"]
    assert choice["value"] == pytest.approx(0.11578947)
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        *(
            pl.lit(value).alias(key)
            for key, value in (
                row
                | {
                    INCOME_TAX: choice["value"],
                    "budget_revenue_tax": choice["value"] * 1000,
                }
            ).items()
        )
    )
    state.time.is_paused = False
    state.globals["sp2_global_cycles_elapsed_days"] = [365.0]
    before = state.tables["sp2_countries"]["available_money"][0]
    SP2BudgetSystem().update(state, 0.0)
    after = state.tables["sp2_countries"]["available_money"][0]
    assert before == -100.0
    assert after == pytest.approx(-90.0, abs=1e-4)


@pytest.mark.parametrize(
    "cycles,managed,expected", [(7, True, False), (8, False, False), (8, True, True)]
)
def test_only_a_managed_persistent_interest_gap_queues_a_repayment_order(
    cycles, managed, expected
):
    state = government([-5.0] * cycles)
    state.globals.update(
        sp2_controllers={},
        sp2_controller_countries={"player": 2, "ai_fiscal_1": 1},
        sp2_player_id="player",
        sp2_player_country_id=2,
        sp2_foreign_management=managed,
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(True).alias("activated"),
        pl.lit(90.0).alias("budget_expense_security"),
    )
    enable(state, "ai_fiscal_1", 1, Profile(thrift=20, inertia=0), 1)
    state.time.total_minutes += DAY
    review(state)
    queued = state.globals["sp2_controllers"]["ai_fiscal_1"]["pending"]
    assert bool(queued) is expected
    if expected:
        runtime = engine()
        runtime.systems_map["sp2.scheduler"].next_iteration_days = 31.0
        assert runtime.step(state, [], 0.0).success
        countries = state.tables["sp2_countries"]
        assert countries[INCOME_TAX].to_list() == [0.12, 0.1]
        assert countries["available_money"].to_list() == [-3000.0, -3000.0]
