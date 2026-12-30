"""Interaction contracts for authored economy windows without a display."""

from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.budget_panel import BudgetPanel, compact_amount
from sp2.domestic import BudgetAction
from sp2.economy_details import EconomicHealth, ResourcesPanel, TradePanel
from src.shared.ui_sdk import Frame


def scene(click=""):
    state = SimpleNamespace(
        globals={"sp2_player_country_id": 1},
        journal=SimpleNamespace(command_results=[]),
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "personal_income_tax": [0.3, 0.5, 0.2],
                    "gdp_value": [1234, 5678, 9876],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {"country_id": [1, 2, 3], "id": [10, 20, 30]}
            ),
        },
    )
    ui = Mock()
    ui.window.side_effect = lambda *a, **kw: nullcontext(True)
    ui.slots.return_value = ui
    ui.button.side_effect = lambda *a, **kw: (
        kw.get("enabled", True) and (a[2] if len(a) > 2 else kw["test_id"]) == click
    )
    ui.button_state.side_effect = lambda *a, **kw: (ui.button(*a, **kw), False)
    ui.button_at.return_value = False
    ui.popup_menu.return_value = None
    ui.input_float.side_effect = lambda slot, label, value, *a, **kw: (False, value)
    ui.input_text.side_effect = lambda label, value, **kw: (False, value)
    ui.combo_at.side_effect = lambda slot, label, value, *a, **kw: (False, value)
    ui.slider_float.side_effect = lambda label, value, *a, **kw: (False, value)
    ui.table.return_value = None
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    net = Mock(player_id="human")
    net.send_action.return_value = "cmd-1"
    return state, Frame(ui, net, Mock(), "1", True, has_panel=lambda _: True)


@pytest.mark.parametrize(
    ("key", "destination"),
    [
        ("income-tax", "ECONOMIC_HEALTH"),
        ("income-trade", "RESOURCES"),
        ("fixed-trade", "RESOURCES"),
        ("fixed-security", "COVERT_OPS"),
        ("fixed-diplomacy", "TREATIES"),
        ("fixed-military-upkeep", "UNIT_LIST"),
    ],
)
def test_budget_drilldowns(key, destination):
    _, frame = scene("budget.navigate." + key)
    BudgetPanel._navigation(frame)
    frame.open_panel.assert_called_once_with(destination)


@pytest.mark.parametrize(
    ("target", "own"), [("1", True), ("2", False), ("2", True)]
)
def test_health_uses_only_the_two_sdk_editors_and_title_apply(target, own):
    state, frame = scene("economic_health.tax.up")
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.04).alias("interest_level")
    )
    panel = EconomicHealth()
    assert panel.render(state, replace(frame, target_tag=target, is_own_country=own))
    ui = frame.ui
    assert ui.window.call_count == 1
    assert ui.window.call_args.kwargs["layout_template"] == "Economic_Health_Window"
    assert [call.args[0] for call in ui.input_float.call_args_list] == [
        "frmGdp/frmTax/edtText",
        "frmInflation/frmInterest/edtText",
    ]
    assert [call.args[0] for call in ui.button.call_args_list] == [
        "frmGdp/frmTax/btnDown",
        "frmGdp/frmTax/btnUp",
        "frmInflation/frmInterest/btnDown",
        "frmInflation/frmInterest/btnUp",
        "btnApply",
    ]
    editable = target == "1" and own
    assert all(call.kwargs["enabled"] == editable for call in ui.button.call_args_list)
    assert panel.policy.dirty == editable
    ui.button_at.assert_not_called()
    ui.popup_menu.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_budget_keeps_tax_in_health_and_checkpoints_on_the_system_bar():
    state, frame = scene()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.4).alias("budget_expense_ratio_infra")
    )
    panel = BudgetPanel()
    frame.ui.allocation_meter.return_value = (True, 0.6)
    assert panel.render(state, frame)
    assert panel.draft == {"budget_expense_ratio_infra": 0.6}
    frame.ui.slider_float.assert_not_called()
    assert frame.ui.window.call_args.kwargs["layout_template"] == "Budget_Window"
    assert [call.args[0] for call in frame.ui.button.call_args_list] == [
        "btnApply", "btnPersonalIncomeTax", "btnTrade", "btnSecurity",
        "btnDiplomacy", "btnTrade", "btnUnitUpkeep",
    ]
    panel.request_close()
    frame.ui.confirm_close.side_effect = [None, False]
    assert panel.render(state, frame)
    assert not panel.render(state, frame)
    assert not panel.draft
    frame.net_client.send_action.assert_not_called()


def test_policy_step_and_close_waits_for_authority():
    state, frame = scene("economic_health.tax.up")
    panel = EconomicHealth()
    assert panel.render(state, frame)
    assert panel.policy.value == pytest.approx(0.301)
    panel.request_close()
    frame.ui.confirm_close.return_value = True
    assert panel.render(state, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert action.actor_country_id == 1 and action.field == "personal_income_tax"
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append({"command_id": "cmd-1", "status": "executed"})
    assert not panel.render(state, frame)


def test_source_policy_apply_batches_both_rates():
    state, frame = scene()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.04).alias("interest_level")
    )
    panel = EconomicHealth()
    for click in ("economic_health.interest.down", "economic_health.tax.up"):
        _, frame = scene(click)
        assert panel.render(state, frame)
        frame.net_client.send_action.assert_not_called()
    _, frame = scene("economic_health.apply")
    assert panel.render(state, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert isinstance(action, BudgetAction)
    assert dict(action.changes) == pytest.approx(
        {"interest_level": 0.039, "personal_income_tax": 0.301}
    )


def test_packages_are_local_and_reset_on_foreign_target():
    state, frame = scene("trade.offer.add_region")
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.lit([1.0] * 27).alias("resource_production")
    )
    panel = TradePanel()
    panel.category = 1
    assert panel.render(state, frame)
    assert panel.left.region_ids == (10,)
    assert panel.left.cash_total == 0
    assert panel.left.holdings.prices == {10: 27000}
    assert not panel.right.assets
    assert panel.render(state, frame)
    assert len(panel.left.assets) == 1
    assert panel.render(state, replace(frame, target_tag="2", is_own_country=False))
    assert not panel.left.assets
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("side", ["offer", "request"])
def test_trade_preserves_whole_dollars_through_numeric_boundaries(side):
    state, frame = scene("trade." + side + ".add_cash")
    panel = TradePanel()
    amounts = (1, 123456789, 87654321, *(2**n + delta for n in range(1, 54) for delta in (-1, 0, 1)))
    for value in amounts:
        panel.reset()
        frame.ui.input_text.side_effect = lambda label, old, *, test_id, anchor, amount=value: (
            (True, str(amount)) if test_id == f"trade.{side}.cash" else (False, old)
        )
        assert panel.render(state, frame)
        package = panel.left if side == "offer" else panel.right
        assert package.assets == ([("Cash", value)] if value < 2**53 else [])
        assert not (panel.right if side == "offer" else panel.left).assets
        frame.ui.reset_mock()
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("text", ["", "0", "1.5", "1e4", "-2", "nan", "inf", "1" * 5000, "٣"])
def test_trade_invalid_input_cannot_add_a_previous_value(text):
    state, frame = scene("trade.offer.add_cash")
    panel = TradePanel()
    assert panel.render(state, frame)
    panel.left.entry = "3000000"
    frame.ui.input_text.side_effect = [(True, text), (False, "0")]
    assert panel.render(state, frame)
    assert not panel.left.assets
    frame.net_client.send_action.assert_not_called()


def test_trade_step_and_package_cap_apply_before_submission():
    state, frame = scene("trade.offer.cash.up")
    panel = TradePanel()
    assert panel.render(state, frame)
    assert panel.left.entry == "1000000"
    assert panel.right.entry == "0"
    panel.left.assets.append(("Cash", 2**53 - 2))
    _, add = scene("trade.offer.add_cash")
    assert panel.render(state, add)
    assert len(panel.left.assets) == 1
    panel.left.entry = "1"
    assert panel.render(state, add)
    assert sum(value for _, value in panel.left.assets) == 2**53 - 1
    _, send = scene("trade.send")
    assert panel.render(state, send)
    order = send.net_client.send_action.call_args.args[0]
    assert order.give_cash == 2**53 - 1 and order.request_cash == 0


@pytest.mark.parametrize(("side", "direction", "initial", "sign"), [
    ("offer", "up", 7, 1),
    ("request", "down", 30_000_007, -1),
])
def test_trade_cash_hold_accelerates_without_rounding_or_double_counting_release(
    monkeypatch, side, direction, initial, sign,
):
    state, frame = scene()
    panel = TradePanel()
    panel.render(state, frame)
    target, other = (panel.left, panel.right) if side == "offer" else (panel.right, panel.left)
    target.entry = str(initial)
    button = f"trade.{side}.cash.{direction}"
    held, clicked = True, False
    now = 10.0
    monkeypatch.setattr("sp2.economy_details.monotonic", lambda: now)
    frame.ui.button_state.side_effect = lambda slot, label, key, **kwargs: (
        (clicked, held) if key == button else (False, False)
    )
    panel.render(state, frame)
    first_step = str(initial + sign * 1_000_000)
    assert target.entry == first_step
    now += 0.49
    panel.render(state, frame)
    assert target.entry == first_step
    for _ in range(10):
        now += 0.3
        panel.render(state, frame)
    assert target.entry == str(initial + sign * 11_000_000)
    now += 0.3
    panel.render(state, frame)
    accelerated = str(initial + sign * 21_000_000)
    assert target.entry == accelerated
    held, clicked = False, True
    panel.render(state, frame)
    assert target.entry == accelerated
    assert other.entry == "0"
    frame.net_client.send_action.assert_not_called()


def test_ledger_distinguishes_gross_and_net_flows():
    row = ResourcesPanel._flow(
        "food",
        {
            "food_export_desired": 70,
            "food_import_desired": 110,
            "food_export": 10,
            "food_import": 40,
        },
    )
    assert row == ("Food", *(compact_amount(n) for n in (70, 110, -30, -10)))
    assert ResourcesPanel._flow("food", {}) == ("Food", "--", "--", "--", "--")


def test_external_close_does_not_leave_reference_window_over_budget():
    state, frame = scene()
    panel = EconomicHealth()
    assert panel.render(state, frame)
    panel.request_close()
    assert not panel.render(state, frame)
    assert not panel.policy.closing
    frame.net_client.send_action.assert_not_called()
