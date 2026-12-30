"""Per-fill credit, matched volume and taxation on the same market."""

from ctypes import c_float

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.systems.sp2_market_system import SP2MarketSystem
from src.shared.state import GameState


def _run(supply, *, sector, modifier, demand=100, cash=1000, public=False, legal=True):
    count = len(supply)
    ids = list(range(1, count + 2))
    # Buyer 1 appears last in the ledger. Modifiers follow country IDs.
    resources = pl.DataFrame({
        "id": ids[1:] + [1],
        "meat_import_desired": [0.0] * count + [float(demand)],
        "meat_export_desired": [*map(float, supply), 0.0],
        "meat_legal": [True] * count + [legal],
        "meat_taxes": [0.0] * count + [float(sector)],
        "meat_gvt_ctrl": [False] * count + [public],
    })
    countries = pl.DataFrame({
        "id": ids, "activated": [True] * len(ids), "economic_rank": ids,
        "gdp_value_base": [2.0 * cash] + [2000.0] * count,
        "global_tax_mod": [float(modifier)] + [0.0] * count,
        "economic_activity": [0.0] * len(ids), "resource_import_total": [0.0] * len(ids),
    })
    state = GameState(tables={"sp2_countries": countries, "sp2_country_resources": resources})
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    SP2MarketSystem().update(state, 0.0)
    return state.tables["sp2_country_resources"], state.tables["sp2_countries"].row(0, named=True)


def _single(number):
    return c_float(number).value


@given(
    supply=st.lists(st.integers(0, 130), min_size=1, max_size=7),
    sector=st.integers(0, 45), modifier=st.integers(0, 45),
    demand=st.integers(1, 200), cash=st.integers(0, 240),
)
@settings(max_examples=100, deadline=None, derandomize=True)
def test_supplier_sequence_matches_single_precision_credit(supply, sector, modifier, demand, cash):
    local, general = _single(sector / 100), _single(modifier / 100)
    rate = _single(local + general)
    factor = _single(_single(1 + local) + general)
    delivered = credited = 0.0
    sold = []
    for available in supply:
        previous = credited * factor
        amount = max(0.0, min(available, demand - previous, cash - delivered))
        if amount > 0:
            credited = previous + amount * (1 - rate)
            delivered += amount
        sold.append(amount)
    resources, buyer = _run(
        supply, sector=sector / 100, modifier=modifier / 100, demand=demand, cash=cash,
    )
    assert resources["meat_export"].to_list() == pytest.approx([*sold, 0], abs=1e-12, rel=1e-14)
    assert resources["meat_import_gross"][-1] == pytest.approx(delivered, rel=1e-14)
    assert resources["meat_import"][-1] == pytest.approx(credited, rel=1e-14)
    assert buyer["resource_import_total"] == resources["meat_import"][-1]
    assert buyer["budget_revenue_exports"] == pytest.approx(delivered * rate, rel=1e-14)
    assert buyer["economic_activity"] == pytest.approx(-delivered, rel=1e-14)


def test_requests_refresh_before_fills_only_for_active_automatic_sectors():
    countries = pl.DataFrame({"id": [1, 2, 3, 4], "activated": [True, True, True, False]})
    resources = pl.DataFrame({
        "id": [3, 2, 4, 1],
        "meat_export_desired": [0.0, 10.0, 9.0, 50.0],
        "meat_import_desired": [2.0, 90.0, 8.0, 20.0],
        "meat_legal": [True] * 4,
        "meat_gvt_ctrl": [True, True, False, False],
        "meat_meet_consumption": [False, True, False, False],
        "meat_export_order": [7.0, 5.0, 4.0, 0.0],
        "meat_import_order": [0.0, 0.0, 0.0, 9.0],
    })
    state = GameState(tables={"sp2_countries": countries, "sp2_country_resources": resources})
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    SP2MarketSystem().update(state, 0.0)
    cleared = state.tables["sp2_country_resources"]
    assert cleared["meat_import_order"].to_list() == [0, 80, 0, 0]
    assert cleared["meat_export_order"].to_list() == [7, 0, 4, 30]
    assert cleared["meat_import_gross"].to_list() == [0, 37, 0, 0]
    assert cleared["meat_export"].to_list() == [7, 0, 0, 30]
    assert cleared["meat_meet_consumption"].equals(resources["meat_meet_consumption"])


def test_later_fills_can_raise_credit_above_gross_without_creating_revenue():
    resources, buyer = _run([10, 10, 10, 10], sector=0.125, modifier=0.125)
    assert resources["meat_import_gross"][-1] == 40
    assert resources["meat_import"][-1] == 7.5 * (1 + 1.25 + 1.25**2 + 1.25**3)
    assert buyer["budget_revenue_exports"] == 10
    assert buyer["economic_activity"] == -40


@pytest.mark.parametrize("public,legal", [(True, True), (True, False), (False, False)])
def test_public_and_illegal_goods_do_not_spend_private_capacity(public, legal):
    resources, buyer = _run([30, 30], sector=0.25, modifier=0, public=public, legal=legal, cash=1)
    assert resources["meat_import_gross"][-1] == 60
    assert resources["meat_import"][-1] == 22.5 * 1.25 + 22.5
    assert buyer["budget_expense_imports"] == (15 if legal else 0)
    assert buyer["economic_activity"] == buyer["budget_revenue_exports"] == 0


@pytest.mark.parametrize("modifier", [0.0, 0.5, 1.0])
def test_exhausted_import_credit_never_repeats_the_entire_order(modifier):
    resources, buyer = _run([10, 100, 100], sector=1.0, modifier=modifier)
    assert resources["meat_import_gross"][-1] == 100
    assert resources["meat_export"].to_list() == [10, 90, 0, 0]
    assert resources["meat_import"][-1] == 0
    assert buyer["economic_activity"] == -100
    assert buyer["budget_revenue_exports"] == 100 * (1 + modifier)


def test_opening_demand_precedes_matching_even_between_country_turns():
    countries = pl.DataFrame({
        "id": [1, 2, 3, 4], "activated": [True, True, False, True],
        "pop_political_control": [100, 0, 200, 100],
        "human_development": [0.5, 1.0, 0.9, 0.5],
        "pop_in_poverty": [0.2, 0.1, 0.0, 0.2],
        "demand_factor": [0.8, 1.0, 0.8, 1.0],
        "resource_demand_total": [1.0, 2.0, 3.0, 4.0],
    })
    resources = pl.DataFrame({
        "id": [3, 4, 1, 2],
        "meat_export_desired": [0.0, 0.0, 100.0, 50_000.0],
        "meat_import_desired": [4.0, 7.0, 8.0, 9.0],
        "meat_legal": [True] * 4,
        "meat_gvt_ctrl": [False, True, False, True],
        "meat_meet_consumption": [False, False, False, True],
        "meat_import_order": [4.0, 17.0, 7.0, 1.0],
        "meat_export_order": [0.0] * 4,
    })
    state = GameState(tables={"sp2_countries": countries, "sp2_country_resources": resources})
    market = SP2MarketSystem()
    market.update(state, 0.0)
    assert state.tables["sp2_country_resources"].equals(resources)
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    demand = 100 * (498.2 * 0.8 * 0.5 + 30)
    for _ in range(2):
        market.update(state, 0.0)
        cleared = state.tables["sp2_country_resources"]
        assert cleared["id"].equals(resources["id"])
        assert cleared["meat_import_desired"].to_list() == pytest.approx([4, demand, demand * 0.8, 0])
        orders = [4, 17, demand * 0.8 - 100, 0]
        assert cleared["meat_import_order"].to_list() == pytest.approx(orders)
        assert cleared["meat_import_gross"].to_list() == pytest.approx([0, *orders[1:]])
        assert cleared["meat_export_order"].to_list() == [0, 0, 0, 50_000]
        # The aggregate is a country synchronization cache. A market alone
        # must not silently replace the basis of program costs.
        assert state.tables["sp2_countries"]["resource_demand_total"].equals(countries["resource_demand_total"])
