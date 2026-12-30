"""Managed expansion uses fiscal returns and observed, accessible demand."""

import polars as pl
import pytest
from sp2.investment import InvestmentMarket
from sp2.production_increase import ProductionIncreaseAction
from sp2.resource_ai import (
    plan_production_increase,
    plan_resource_economy,
    review_resource_economy,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.treaty_access import TREATY_ECONOMIC_EMBARGO
from test_block7_ai_depth import _resource_world


def world():
    state = _resource_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.40).alias("personal_income_tax"),
        pl.lit(0.50).alias("corruption_level"),
        pl.lit(0.0).alias("global_tax_mod"),
        pl.lit(1000.0).alias("gdp_value_base"),
        pl.lit(0.0).alias("resource_export_total"),
    )
    table = state.tables["sp2_country_resources"].with_columns(
        pl.lit(0.0).alias(key + suffix)
        for key in SP2_RESOURCE_PREFIXES
        for suffix in ("_import_order", "_import_gross", "_export", "_export_order")
    )
    state.tables["sp2_country_resources"] = table.with_columns(
        pl.Series("meat_import_desired", [100.0, 200.0, 100.0]),
        pl.Series("meat_import_gross", [0.0, 70.0, 0.0]),
        pl.Series("meat_import_order", [0.0, 100.0, 0.0]),
        pl.Series("dairy_import_desired", [100.0, 50.0, 350.0]),
        pl.Series("dairy_export", [0.0, 50.0, 0.0]),
        pl.Series("dairy_export_order", [0.0, 50.0, 0.0]),
        pl.Series("dairy_import_order", [0.0, 0.0, 250.0]),
        pl.Series("dairy_import_gross", [0.0, 0.0, 50.0]),
    )
    return state


def snapshot(state):
    country = state.tables["sp2_countries"].row(1, named=True)
    row = state.tables["sp2_country_resources"].row(1, named=True)
    return InvestmentMarket(state, 2, country), row


def test_private_import_tax_loss_and_public_saving_are_distinct():
    market, row = snapshot(world())
    own = market.choose(row, 25, ("meat",))
    assert own.percent == 25
    assert own.annual_gain == pytest.approx(25 * (0.08 * 1.5 - 0.10) * 0.95)
    assert own.payback == pytest.approx(25 / own.annual_gain)
    assert market.choose(row | {"meat_taxes": 0.15}, 25, ("meat",)) is None
    public = market.choose(row | {"meat_gvt_ctrl": True}, 25, ("meat",))
    assert public.annual_gain == pytest.approx(25 * (0.25 + 0.08 * 0.95))


def test_ranking_uses_net_returns_and_stable_ties():
    market, row = snapshot(world())
    best = market.choose(row, 25, ("meat", "dairy"))
    assert best.resource == "dairy"
    assert best.annual_gain == pytest.approx(25 * (0.1 + 1.45 * 0.08) * 0.95)
    assert (
        market.choose(row | {"meat_gvt_ctrl": True}, 25, ("dairy", "meat")).resource
        == "meat"
    )
    public = market.choose(row | {"dairy_gvt_ctrl": True}, 25, ("dairy",))
    assert public.annual_gain == pytest.approx(25 * (0.25 + 0.08) * 0.95)
    duplicate = {
        k.replace("meat_", "fish_"): v for k, v in row.items() if k.startswith("meat_")
    }
    assert market.choose(row | duplicate, 25, ("fish", "meat")).resource == "fish"


@pytest.mark.parametrize(
    ("room", "tier"), [(26, 25), (23, 10), (9, 5), (4, 2), (1, None)]
)
def test_size_cannot_exceed_actual_imports_or_live_orders(room, tier):
    market, row = snapshot(world())
    for key in ("meat_import_gross", "meat_import_order"):
        project = market.choose(row | {key: room, "meat_import": 999}, 25, ("meat",))
        assert (project.percent if project else None) == tier


@pytest.mark.parametrize(
    "case",
    [
        "war",
        "embargo",
        "saturated",
        "inactive",
        "no_cash",
        "sold_outside",
        "oversupply",
    ],
)
def test_export_requires_reachable_unfilled_demand(case):
    state = world()
    if case == "war":
        state.tables["sp2_wars"] = pl.DataFrame(
            {"attacking_side": [[3]], "defending_side": [[2]]}
        )
    if case == "embargo":
        state.tables["sp2_treaties"] = pl.DataFrame(
            {
                "treaty_type": [TREATY_ECONOMIC_EMBARGO],
                "is_active": [True],
                "side_a_active": [[2]],
                "side_b_active": [[3]],
            }
        )
    if case == "saturated":
        state.tables["sp2_country_resources"] = state.tables[
            "sp2_country_resources"
        ].with_columns(pl.Series("dairy_import_gross", [0.0, 0.0, 250.0]))
    if case == "oversupply":
        state.tables["sp2_country_resources"] = state.tables[
            "sp2_country_resources"
        ].with_columns(pl.Series("dairy_export_desired", [500.0, 100.0, 100.0]))
    if case == "inactive":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.Series("activated", [True, True, False])
        )
    if case == "no_cash":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.Series("gdp_value_base", [500.0, 500.0, 100.0])
        )
    market, row = snapshot(state)
    if case == "sold_outside":
        row["dairy_export"] = 0.0
    assert market.choose(row, 25, ("dairy",)) is None


def test_unsold_supply_and_private_purchasing_power_limit_new_sales():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("gdp_value_base", [500.0, 500.0, 128.0])
    )
    market, row = snapshot(state)
    assert market.export_room("dairy") == 14.0
    assert market.choose(row, 25, ("dairy",)).percent == 10
    assert market.choose(row | {"dairy_export": 42.0}, 25, ("dairy",)).percent == 5
    assert market.choose(row | {"dairy_export": 30.0}, 25, ("dairy",)) is None


def test_bad_evidence_and_surplus_limit_cannot_fall_back_to_legacy_selection():
    market, row = snapshot(world())
    for key in (
        "meat_import_gross",
        "meat_import_order",
        "meat_taxes",
        "meat_gvt_ctrl",
    ):
        assert market.choose(row | {key: None}, 25, ("meat",)) is None
    market.country = dict(market.country, global_tax_mod=float("nan"))
    assert market.choose(row, 25, ("meat", "dairy")) is None
    market, row = snapshot(world())

    def plan(floor):
        return plan_production_increase(
            "ai_fiscal_2",
            2,
            row,
            cash=1000,
            revenue=1000,
            expenses=800,
            market=market,
            surplus_floor=floor,
        )

    assert plan(20).percent == 5
    assert plan(7) is None


def test_live_managed_order_pays_once_and_leaves_manual_treasury_untouched():
    state = world()
    before = state.tables["sp2_countries"]["available_money"].to_list()
    orders = plan_resource_economy(state)
    assert all(order.actor_country_id != 1 for order in orders)
    (order,) = [item for item in orders if item.actor_country_id == 2]
    assert isinstance(order, ProductionIncreaseAction)
    assert (order.resource, order.percent) == ("dairy", 25)
    assert state.tables["sp2_countries"]["available_money"].to_list() == before
    assert review_resource_economy(state) >= 1
    after = state.tables["sp2_countries"]["available_money"].to_list()
    assert after[0] == before[0] and after[1] == before[1] - 25.0
    state.globals["sp2_foreign_management"] = False
    assert not plan_resource_economy(state)


@pytest.mark.parametrize("public", [False, True])
@pytest.mark.parametrize("sector", ["meat", "dairy"])
def test_estimate_matches_full_utilization_in_the_settlement_model(public, sector):
    from sp2.country_indicators import synchronize_output
    from sp2.funding import with_current_corruption
    from sp2.systems.sp2_market_system import _accumulate_book_flows, _orders
    from sp2.treasury import refresh_income_tax

    state = world()
    market, row = snapshot(state)
    project = market.choose(row | {sector + "_gvt_ctrl": public}, 25, (sector,))

    def net(added):
        # Hold prices and other sectors fixed. The only available counterparty
        # fills the exact extra export or the reduced gross import order.
        resources = state.tables["sp2_country_resources"].with_columns(
            pl.lit(public).alias(sector + "_gvt_ctrl"),
            pl.Series(sector + "_export_desired", [100.0, 100.0 + added, 100.0]),
        )
        countries = state.tables["sp2_countries"]
        book = next(b for b in _orders(resources, countries) if b.prefix == sector)
        if sector == "meat":
            book.supply = [70.0, 0.0, 0.0]
            book.demand = [0.0, 70.0 - added, 0.0]
        else:
            book.supply = [0.0, 50.0 + added, 0.0]
            book.demand = [0.0, 0.0, 250.0]
        book.clear([0, 1, 2], [1000.0] * 3, [{0}, {1}, {2}])
        _, receipts, outlays, activity, _, _ = _accumulate_book_flows([book], 3)
        countries = countries.with_columns(
            pl.Series("economic_activity", activity),
            pl.Series("budget_revenue_exports", receipts),
            pl.Series("budget_expense_imports", outlays),
            pl.lit(0.0).alias("gdp_value"),
        )
        updated = synchronize_output(countries, resources, [2])
        updated = refresh_income_tax(updated, pl.col("id") == 2)
        result = with_current_corruption(updated).row(1, named=True)
        return (
            result["budget_revenue_exports"]
            + result["budget_revenue_tax"]
            - result["budget_expense_imports"]
            - result["budget_expense_corruption"]
        )

    assert project.annual_gain == pytest.approx(net(25.0) - net(0.0))
