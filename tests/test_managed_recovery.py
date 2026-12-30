"""Long-term recovery decisions remain bounded by ordinary order contracts."""

import polars as pl
import pytest
from sp2.budget_review import BASIC_SERVICES
from sp2.controllers import advance_controllers
from sp2.domestic import dispatch_domestic
from sp2.fiscal_recovery import beyond_tax_capacity
from sp2.pilot import DAY, feedback, review
from sp2.resource_ai import (
    _export_tax_order,
    plan_production_increase,
    plan_resource_economy,
    review_resource_economy,
)
from test_block7_ai_depth import _resource_row, _resource_world
from test_budget_review import FOREIGN, R, country, idle_month, plan


def losses(count=8, *, delta=-1.0):
    return pl.DataFrame(
        {
            "country_id": [2] * count,
            "before": [-10.0] * count,
            "after": [-10.0 + delta] * count,
            "elapsed_days": [1.0] * count,
        }
    )


def crisis():
    state, entry = idle_month()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(25.0).alias("budget_revenue_tax"),
        pl.lit(500.0).alias("gdp_value"),
        pl.lit(1.0).alias("human_development"),
        pl.lit(0.2).alias("personal_income_tax"),
        pl.lit(0.5).alias(R + "infra"),
        pl.lit(0.5).alias(R + "education"),
    )
    entry["pilot"]["until"] = {
        "personal_income_tax": state.time.total_minutes + DAY * 30
    }
    state.tables["sp2_fiscal_history"] = losses()
    return state, entry


def test_primary_gap_after_corruption_uses_net_receipts_and_excludes_interest():
    row = {
        "gdp_value": 1000.0,
        "human_development": 1.0,
        "personal_income_tax": 0.20,
        "budget_revenue_tax": 50.0,
        "corruption_level": 0.5,
    }
    assert not beyond_tax_capacity(row, {"balance": -57.5, "interest": 10.0})
    assert beyond_tax_capacity(row, {"balance": -57.51, "interest": 10.0})
    for value in [None, 0.0, float("nan")]:
        assert not beyond_tax_capacity(
            row | {"gdp_value": value}, {"balance": -100.0, "interest": 0.0}
        )


def test_extra_review_is_one_real_nonbasic_order_with_separate_cooldown():
    state, entry = crisis()
    before = state.tables["sp2_countries"]
    review(state)
    choice = entry["pilot"]["last"]["choice"]
    assert choice["goal"] == "cut"
    (key,) = choice["value"]
    assert key not in BASIC_SERVICES
    assert choice["annual_change"] > 0
    assert state.tables["sp2_countries"].equals(before)
    assert len(entry["pending"]) == 1
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    assert entry["pilot"]["last"]["result"]["accepted"]
    assert entry["pilot"]["until"][key] == state.time.total_minutes + 90 * DAY
    after = state.tables["sp2_countries"]
    assert after[key][1] < before[key][1]
    assert after.row(0) == before.row(0)
    assert after["available_money"].equals(before["available_money"])
    assert all(after[col].equals(before[col]) for col in BASIC_SERVICES)


@pytest.mark.parametrize(
    "case", ["short", "covered", "other", "wait", "current", "invalid"]
)
def test_no_extra_cut_for_ineligible_review(case):
    state, entry = crisis()
    if case == "short":
        state.tables["sp2_fiscal_history"] = losses(7)
    if case == "covered":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(1000.0).alias("gdp_value")
        )
    if case == "other":
        entry["pilot"]["until"].clear()
    if case == "wait":
        for field in state.tables["sp2_countries"].columns:
            if field.startswith(R) and field not in BASIC_SERVICES:
                entry["pilot"]["until"][field] = state.time.total_minutes + DAY
    if case == "current":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(100.0).alias("budget_revenue_tax")
        )
    if case == "invalid":
        state.tables["sp2_fiscal_history"] = losses().with_columns(
            pl.lit(0.0).alias("elapsed_days")
        )
    review(state)
    choice = entry["pilot"]["last"]["choice"]
    if case == "other":
        assert choice and choice["field"] == "personal_income_tax"
    else:
        assert choice is None


def test_annual_review_does_not_close_a_live_basic_service():
    row = country() | {
        "budget_revenue_tax": 1.0,
        **dict.fromkeys(BASIC_SERVICES, 0.025),
    }
    proposal = plan(row)
    assert proposal.changes
    assert not BASIC_SERVICES.intersection(dict(proposal.changes))


def test_sustained_trade_tax_uses_observed_sales_and_combined_ceiling():
    row = _resource_row(
        overrides={
            "meat_export_desired": 150.0,
            "meat_export": 20.0,
            "dairy_export_desired": 500.0,
            "dairy_export": 300.0,
            "drugs_export_desired": 5000.0,
            "drugs_export": 4000.0,
            "drugs_gvt_ctrl": True,
            "tobacco_export_desired": 5000.0,
            "tobacco_export": 4000.0,
            "tobacco_legal": False,
        }
    )
    order = _export_tax_order(FOREIGN, 2, row, 0.63)
    assert order.changes[0][0] == "dairy_taxes"
    assert order.changes[0][1] == pytest.approx(0.12)
    assert _export_tax_order(FOREIGN, 2, row, 0.65) is None
    assert (
        _export_tax_order(
            FOREIGN, 2, row | {"meat_export": 0.0, "dairy_export": float("nan")}, 0.0
        )
        is None
    )


def test_proven_trade_favors_affordable_import_replacement_then_filled_exports():
    row = _resource_row(
        overrides={
            "meat_export_desired": 1e6,
            "meat_import_desired": 2e6,
            "meat_import_gross": 1e6,
            "dairy_export_desired": 1000.0,
            "dairy_import_desired": 1100.0,
            "dairy_import_gross": 100.0,
            "wood_paper_export_desired": 1000.0,
            "wood_paper_export": 500.0,
        }
    )

    def invest(values, floor=240.0):
        return plan_production_increase(
            FOREIGN, 2, values, cash=1e6, revenue=1e6, expenses=1e5, surplus_floor=floor
        )

    choice = invest(row)
    assert (choice.resource, choice.percent) == ("dairy", 5)
    assert invest(row | {"dairy_import_gross": 0.0}).resource == "wood_paper"
    assert invest(row, 40.0) is None


def test_resource_recovery_routes_orders_through_foreign_authority():
    state = _resource_world(
        c2_rev=100e6,
        c2_exp=300e6,
        c2_cash=-1e6,
        res_overrides={"meat_export_desired": 500.0},
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.0).alias("global_tax_mod")
    )
    state.tables["sp2_fiscal_history"] = losses()

    def actions():
        return [o for o in plan_resource_economy(state) if o.actor_country_id == 2]

    assert not actions()
    state.tables["sp2_country_resources"] = state.tables[
        "sp2_country_resources"
    ].with_columns(pl.lit(50.0).alias("meat_export"))
    assert len(actions()) == 1
    review_resource_economy(state)
    assert state.tables["sp2_country_resources"]["meat_taxes"][1] == pytest.approx(0.15)
    state.globals["sp2_foreign_management"] = False
    assert not actions()


def test_resource_pilot_holds_while_repaying_and_prioritizes_closed_services():
    state = _resource_world(
        c2_cash=-1000.0, res_overrides={"meat_export_desired": 500.0}
    )
    state.tables["sp2_fiscal_history"] = losses(delta=100.0)
    state.tables["sp2_country_resources"] = state.tables[
        "sp2_country_resources"
    ].with_columns(pl.lit(50.0).alias("meat_export"))

    def actions():
        return [o for o in plan_resource_economy(state) if o.actor_country_id == 2]

    assert not actions()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(10000.0).alias("available_money"),
        pl.lit(1000.0).alias("resource_demand_total"),
        *[pl.lit(0.3).alias(field) for field in sorted(BASIC_SERVICES)],
    )
    (order,) = actions()
    assert order.resource == "meat"
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.0).alias(R + "education")
    )
    assert not actions()


def test_interim_review_defers_during_war_and_debt_emergency():
    from sp2.pilot import DEFAULT_POLICY, _program_review, ledger

    state, _ = crisis()
    row = state.tables["sp2_countries"].row(1, named=True)
    for at_war, cash in [(True, -10.0), (False, -1000.0)]:
        view = row | {"available_money": cash}
        trace = {"choice": None, "ledger": ledger(view), "emergency": True}
        assert (
            _program_review(
                view,
                trace,
                set(),
                DEFAULT_POLICY,
                annual=False,
                at_war=at_war,
                surplus_buffer=0.05,
                minimum_surplus=None,
                headroom=0.0,
                sustained_deficit=True,
            )
            is None
        )
