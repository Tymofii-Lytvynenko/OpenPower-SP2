"""A government can offer its surplus once and spend the proceeds once."""

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.funding import EXPENSE_COLUMNS, RATIO_EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.public_trade import public_orders
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, SP2MarketSystem
from sp2.treasury import DEBT_INTEREST_RATE
from src.shared.state import GameState

_ACTOR = "ai_fiscal_2"


def _state(net, revenue=0, cost=0):
    columns = {
        field: [0.0, 0.0]
        for field in (*EXPENSE_COLUMNS, *REVENUE_COLUMNS, *RATIO_EXPENSE_COLUMNS)
    }
    countries = pl.DataFrame({
        **columns, "id": [1, 2], "activated": [True, True],
        "available_money": [0.0, 0.0], "resource_demand_total": [1000.0, 1000.0],
        "budget_revenue_tax": [0.0, float(revenue)],
        "budget_expense_unit_upkeep": [0.0, float(cost)],
        "budget_revenue_exports": [0.0, 900.0],
        "budget_expense_imports": [0.0, 10.0],
    })
    data = {"id": [2, 1]}
    for key, amount in zip(SP2_RESOURCE_PREFIXES[:len(net)], net, strict=True):
        data.update({
            key + "_gvt_ctrl": [True, False], key + "_legal": [True, True],
            key + "_meet_consumption": [True, True],
            key + "_export_desired": [float(max(amount, 0)), 100.0],
            key + "_import_desired": [float(max(-amount, 0)), 0.0],
            key + "_import_order": [0.0, 0.0], key + "_export_order": [70.0, 30.0],
            key + "_import": [200.0, 20.0], key + "_export": [200.0, 20.0],
            key + "_taxes": [0.5, 0.5],
        })
    state = GameState(tables={"sp2_countries": countries, "sp2_country_resources": pl.DataFrame(data)})
    state.globals.update({
        "sp2_global_cycles_elapsed_days": [16.0], "sp2_foreign_management": True,
        "sp2_player_country_id": 1, "sp2_controller_countries": {"p": 1, _ACTOR: 2},
        "sp2_controllers": {_ACTOR: {"config": {
            "player_id": _ACTOR, "country_id": 2, "objective": "pilot",
        }}},
    })
    return state


def _plan(state, count=5):
    return public_orders(state, state.tables["sp2_country_resources"], SP2_RESOURCE_PREFIXES[:count])


@given(
    st.lists(st.integers(-100, 100), min_size=5, max_size=5),
    st.integers(0, 100), st.integers(0, 100),
)
@settings(max_examples=60, deadline=None)
def test_orders_match_two_pass_reference(net, revenue, cost):
    state = _state(net, revenue, cost)
    proposed = _plan(state)
    assert proposed.slice(1).equals(state.tables["sp2_country_resources"].slice(1))
    remaining = max(0, revenue + sum(max(amount, 0) for amount in net) - cost)
    for key, amount in zip(SP2_RESOURCE_PREFIXES[:5], net, strict=True):
        buy = min(remaining, max(-amount, 0))
        assert proposed[key + "_import_order"][0] == buy
        assert proposed[key + "_export_order"][0] == max(amount, 0)
        assert proposed[key + "_meet_consumption"][0] is False
        remaining -= buy


def test_nontrade_budget_and_previous_private_fills():
    state = _state([-100, 200, 0, 0, 0], 40, 4)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        available_money=pl.lit(-100.0), budget_expense_ratio_telecom=pl.lit(0.5),
        budget_revenue_imf=pl.lit(3.0), budget_revenue_tourism=pl.lit(6.0),
        budget_expense_corruption=pl.lit(2.0), budget_expense_diplomacy=pl.lit(1.0),
    )
    state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].with_columns(
        veg_fruits_gvt_ctrl=False,
    )
    planned = _plan(state)
    assert planned["cereals_import_order"][0] == 40 - 4 - 3 + 3 + 6 - 2 - 1 - 100 * DEBT_INTEREST_RATE
    assert planned["veg_fruits_meet_consumption"][0]
    assert planned["veg_fruits_export_order"][0] == 70


@pytest.mark.parametrize("missing", [
    "flag", "human", "player", "principal", "objective", "grant", "active", "budget", "unique",
])
def test_no_implicit_management(missing):
    state = _state([-5] * 5, 18)
    data = state.globals
    countries = state.tables["sp2_countries"]
    if missing == "flag":
        data["sp2_foreign_management"] = False
    elif missing == "human":
        data["sp2_player_country_id"] = 2
    elif missing == "player":
        del data["sp2_player_country_id"]
    elif missing == "principal":
        data["sp2_controllers"].clear()
    elif missing == "objective":
        data["sp2_controllers"][_ACTOR]["config"]["objective"] = "legacy"
    elif missing == "grant":
        data["sp2_controller_countries"][_ACTOR] = 1
    elif missing == "active":
        state.tables["sp2_countries"] = countries.with_columns(activated=False)
    elif missing == "budget":
        state.tables["sp2_countries"] = countries.drop("budget_revenue_tax")
    else:
        state.tables["sp2_countries"] = pl.concat([countries, countries.tail(1)])
    assert _plan(state) is state.tables["sp2_country_resources"]


def test_only_market_wrap_replans_and_only_fills_are_charged():
    state = _state([-120, -70, 40, -80, 0] + [0] * 22, 100, 5)
    original = state.tables["sp2_country_resources"]
    system = SP2MarketSystem()
    state.time.is_paused = True
    system.update(state, 1)
    state.time.is_paused = False
    state.globals["sp2_global_cycles_elapsed_days"] = []
    system.update(state, 1)
    assert state.tables["sp2_country_resources"] is original
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    system.update(state, 1)
    result = state.tables["sp2_country_resources"]
    assert result["cereals_import_order"][0] == 120
    assert result["cereals_import_gross"][0] == 100
    assert result["cereals_import"][0] == 50
    assert result["veg_fruits_import_order"][0] == 15
    assert result["dairy_import_order"][0] == 0
    assert result["meat_export_order"][0] == 40
    assert result["meat_export"][0] == 0
    assert state.tables["sp2_countries"]["budget_expense_imports"][1] == 0.25 * 115
    assert state.tables["sp2_countries"]["budget_revenue_exports"][1] == 0


@pytest.mark.parametrize("bad", ["available_money", "cereals_import_desired"])
def test_invalid_basis_cannot_publish_half_a_plan(bad):
    state = _state([-100] * 27, 50)
    key = "sp2_countries" if bad == "available_money" else "sp2_country_resources"
    state.tables[key] = state.tables[key].with_columns(pl.lit(float("nan")).alias(bad))
    before = state.tables.copy()
    with pytest.raises(ValueError, match="Invalid public"):
        SP2MarketSystem().update(state, 1)
    assert all(state.tables[key] is frame for key, frame in before.items())
