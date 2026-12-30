"""Draft spending and server-side atomic authorization."""

from unittest.mock import Mock

import polars as pl
import pytest
from sp2.budget_panel import Budget, BudgetPanel
from sp2.domestic import RATIO_EXPENSE_COLUMNS, BudgetAction, execute_budget
from src.shared.state import GameState

INFRA = "budget_expense_ratio_infra"
TAX = "personal_income_tax"


def world():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    TAX: [0.25, 0.15],
                    "available_money": [300.0, 20.0],
                    "resource_demand_total": [150.0, 300.0],
                    **{key: [0.3, 0.1] for key in RATIO_EXPENSE_COLUMNS},
                }
            )
        }
    )
    state.globals.update(
        sp2_controller_countries={"owner": 1, "other": 2}, sp2_player_country_id=1
    )
    return state


@pytest.mark.parametrize(
    "bad", [(INFRA, 1.01), (INFRA, True), (TAX, 0.2), ("martial_law", True)]
)
def test_failed_budget_keeps_every_field_and_revision(bad):
    state = world()
    original = state.tables["sp2_countries"].clone()
    revisions = dict(state.table_revisions)
    result = execute_budget(state, BudgetAction("owner", 1, ((TAX, 0.6), bad)))
    assert not result.accepted
    assert state.tables["sp2_countries"].equals(original)
    assert dict(state.table_revisions) == revisions


@pytest.mark.parametrize(
    ("rate", "approval", "expected"),
    [(0.45, 0.8, 0.52), (0.05, 0.8, 0.88), (1.0, 0.8, 0.0), (0.0, 0.95, 1.0)],
)
def test_personal_tax_reprices_receipts_and_approval_atomically(rate, approval, expected):
    state = world()
    original = state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("gvt_approval", [approval, 0.5]),
        pl.Series("human_development", [0.8, 0.4]),
        pl.Series("gdp_value", [2000.0, 500.0]),
        pl.Series("budget_revenue_tax", [100.0, 40.0]),
    )
    before = dict(state.table_revisions)
    assert not execute_budget(
        state, BudgetAction("owner", 1, ((TAX, rate), (INFRA, 2.0)))
    ).accepted
    assert state.tables["sp2_countries"].equals(original)
    assert dict(state.table_revisions) == before
    update = BudgetAction("owner", 1, ((TAX, rate),))
    assert execute_budget(state, update).accepted
    changed = state.tables["sp2_countries"]
    assert changed.row(1) == original.row(1)
    assert changed["gvt_approval"][0] == pytest.approx(expected, abs=1e-7)
    assert changed["budget_revenue_tax"][0] == pytest.approx(400.0 * rate)
    assert changed["available_money"][0] == original["available_money"][0]
    revisions = dict(state.table_revisions)
    assert execute_budget(state, update).accepted
    assert state.tables["sp2_countries"].equals(changed)
    assert dict(state.table_revisions) == revisions


def test_interest_limits_tax_and_principal():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.04, dtype=pl.Float64).alias("interest_level")
    )
    original = state.tables["sp2_countries"].clone()
    for actor, rate in (("other", 0.01), ("owner", -0.01), ("owner", 1.01), ("owner", True)):
        order = BudgetAction(actor, 1, ((TAX, 0.4), ("interest_level", rate)))
        assert not execute_budget(state, order).accepted
        assert original.equals(state.tables["sp2_countries"])
    order = BudgetAction("owner", 1, ((TAX, 0.4), ("interest_level", 0.05)))
    assert execute_budget(state, order).accepted
    assert state.tables["sp2_countries"].select(TAX, "interest_level").rows() == [
        (0.4, 0.05), (0.15, 0.04)
    ]


def test_budget_draws_ten_meters_and_applies_one_authorized_order():
    state = world()
    budget = Budget.read(state)
    panel = BudgetPanel()
    ui = Mock()
    edits = {
        "budget.allocation.budget_infra_ratio": 0.8,
        "budget.allocation.budget_edu_ratio": 0.4,
    }
    ui.allocation_meter.side_effect = lambda label, rate, **kw: (
        kw["test_id"] in edits,
        edits.get(kw["test_id"], rate),
    )
    panel._draw_spending(ui, budget)
    assert ui.allocation_meter.call_count == 10
    assert Budget.read(state) == budget
    frame = Mock()
    frame.net_client.player_id = "owner"
    panel._apply(frame, budget)
    order = frame.net_client.send_action.call_args.args[0]
    assert isinstance(order, BudgetAction)
    assert not execute_budget(state, BudgetAction("other", 1, order.changes)).accepted
    assert Budget.read(state) == budget
    assert execute_budget(state, order).accepted
    assert state.tables["sp2_countries"][TAX].to_list() == [0.25, 0.15]
    assert state.tables["sp2_countries"]["budget_expense_ratio_education"].to_list() == [
        0.4, 0.1
    ]
    assert state.tables["sp2_countries"][INFRA].to_list() == [0.8, 0.1]
