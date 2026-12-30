"""Annual expenditure, allocation weights and real treaty identifiers."""

import polars as pl
import pytest
from sp2.research_orders import (
    ResearchAction,
    allocation_keys,
    execute_research,
    funded_allocations,
    research_spending,
)
from sp2.systems.sp2_research_and_design import (
    compute_research_progression,
    iterate_country_research,
)
from test_research_orders import research_world


def funded_world(ratio=0.5):
    state = research_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("resource_demand_total", [1e12, 2e12]),
        pl.Series("budget_expense_ratio_research", [ratio, 0.5]),
    )
    return state


@pytest.mark.parametrize(
    ("kind", "active", "partners", "extra"),
    [(15, True, [1, 2], 135e6), (11, True, [1, 2], 0.0),
     (15, False, [1, 2], 0.0), (15, True, [1], 0.0)],
)
def test_only_active_side_a_research_members_share_funding(kind, active, partners, extra):
    state = funded_world()
    state.tables["sp2_treaties"] = pl.DataFrame({
        "treaty_type": [kind], "is_active": [active], "side_a_active": [partners], "side_b_active": [[2]],
    })
    before = state.tables["sp2_country_research"]
    assert iterate_country_research(state, 1.0) == 2
    result = state.tables["sp2_country_research"]
    # One of the original hundred budget units was assigned to ground speed.
    expected = compute_research_progression((6.75e9 + extra) / 100, 2.5, 1.0)
    assert result["max_ground_speed"][0] == pytest.approx(expected, abs=1e-12)
    assert result.select(allocation_keys("")).equals(before.select(allocation_keys("")))
    assert result["expense_ground_speed"].equals(before["expense_ground_speed"])


def test_zero_budget_suspends_progress_and_preserves_saved_allocations():
    state = funded_world(0.0)
    state.tables["sp2_treaties"] = pl.DataFrame({
        "treaty_type": [15], "is_active": [True], "side_a_active": [[1, 2]],
    })
    before = state.tables["sp2_country_research"]
    assert not execute_research(state, ResearchAction("p", 1, (("budget_air", 0.5),))).accepted
    assert iterate_country_research(state, 5.0) == 1
    assert state.tables["sp2_country_research"].head(1).equals(before.head(1))
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.5).alias("budget_expense_ratio_research")
    )
    assert iterate_country_research(state, 1.0) == 2
    assert state.tables["sp2_country_research"]["max_ground_speed"][0] > 2.5


def test_blank_prior_allocation_can_restart_and_accept_a_draft():
    state = funded_world()
    blank = state.tables["sp2_country_research"].with_columns(
        pl.lit(0.0).alias(field) for field in allocation_keys("")
    )
    state.tables["sp2_country_research"] = blank
    spending = research_spending(state.tables["sp2_countries"].row(0, named=True))
    shown = funded_allocations(blank.row(0, named=True), spending)
    assert shown["budget_ground"] == pytest.approx(6.75e9 / 4)
    assert shown["expense_ground_speed"] == pytest.approx(6.75e9 / 40)
    assert execute_research(state, ResearchAction("p", 1, (("budget_ground", 0.5),))).accepted
    row = state.tables["sp2_country_research"].row(0, named=True)
    assert sum(row[k] for k in allocation_keys("")) == pytest.approx(6.75e9)
    assert row["max_ground_speed"] == 2.5
