"""Budget controls adapted from OpenPower src/client/ui/panels/budget_panel.py.

Budget_Window edits allocations. Its income tax button opens Economic Health
as in SDK sp2_budget_window.cpp. Draft costs use the settlement funding base.
"""

from collections.abc import Callable
from dataclasses import dataclass

import polars as pl
from sp2.domestic import RATIO_EXPENSE_COLUMNS, BudgetAction, DomesticAction
from sp2.funding import capacity, funding_multiplier, with_current_corruption
from sp2.treasury import annual_interest, balance_field
from src.shared.ui_sdk import Frame, Snapshot, Widgets

_INCOME = "Budget_Window/frmInner/frmIncome/"
_ROWS = (
    ("txtLabel", "TOTAL", "txtTotal", "budget_revenues"),
    ("txtLabel2", "PERSONAL INCOME TAX", "txtPersonnalIncomeTax", "budget_revenue_tax"),
    ("txtLabel3", "TRADE", "txtTrade", "budget_revenue_exports"),
    ("txtLabel4", "TOURISM", "txtTourism", "budget_revenue_tourism"),
    ("txtLabel5", "IMF AID", "txtImf", "budget_revenue_imf"),
)


_ROOT = "Budget_Window/frmInner/"
_SPENDING = _ROOT + "frmExpenses/"
_FIXED = _ROOT + "frmFixedExpenses/"
_TAX = "personal_income_tax"
# The authored component, semantic test ID and simulation field use different names.
_SECTORS = (
    ("Infrastructure", "infra", "infra"),
    ("Propaganda", "propaganda", "propaganda"),
    ("Environment", "env", "environ"),
    ("HealthCare", "health", "healthcare"),
    ("Education", "edu", "education"),
    ("Telecom", "telecom", "telecom"),
    ("Government", "gov", "government"),
    ("Imf", "imf", "imf"),
    ("Research", "research", "research"),
    ("Tourism", "tourism_promo", "tourism"),
)
_CHARGES = (
    ("1", "Security", "security"),
    ("2", "Diplomacy", "diplomacy"),
    ("3", "Trade", "imports"),
    ("5", "UnitsUpkeep", "unit_upkeep"),
    ("4", "Debt", "debt_interest"),
    ("6", "Corruption", "corruption"),
)


def compact_amount(value: float) -> str:
    for scale, suffix in ((1e12, "T"), (1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= scale:
            return f"${value / scale:.1f}{suffix}"
    return f"${value:.0f}"


@dataclass(frozen=True)
class Budget:
    country: int
    rates: dict[str, float]
    amounts: tuple[float, ...]
    capacities: dict[str, float]
    charges: dict[str, float]
    treasury: float | None
    has_income: bool
    has_demand: bool = False

    @classmethod
    def read(cls, state: Snapshot, country: int | None = None) -> "Budget":
        if country is None:
            country = state.globals["sp2_player_country_id"]
        if type(country) is not int:
            raise ValueError("Missing player country")
        frame = state.tables["sp2_countries"].filter(pl.col("id") == country)
        if all(key in frame for _, _, _, key in _ROWS[1:]):
            frame = with_current_corruption(frame)
        balance = balance_field(frame.columns)
        fields = {
            _TAX,
            *RATIO_EXPENSE_COLUMNS,
            "resource_demand_total",
            "inflation_level",
            *(row[3] for row in _ROWS),
            *("budget_expense_" + c[2] for c in _CHARGES),
        }
        if balance:
            fields.add(balance)
            fields.add("budget_expense_debt_interest")
            frame = frame.with_columns(
                annual_interest(balance).alias("budget_expense_debt_interest")
            )
        row = frame.select("id", *sorted(fields.intersection(frame.columns))).row(
            0, named=True
        )
        rates = {
            field: float(row[field])
            for field in (_TAX, *RATIO_EXPENSE_COLUMNS)
            if row.get(field) is not None
        }
        # Imported totals are historical comparators. The individual receipts
        # change during play, so the visible total must follow their sum.
        receipts = tuple(float(row.get(key) or 0) for _, _, _, key in _ROWS[1:])
        amounts = (sum(receipts), *receipts)
        costs = {
            field: capacity(row, field)
            for field in RATIO_EXPENSE_COLUMNS
            if field in rates
        }
        charges = {
            key: float(row["budget_expense_" + key])
            for _, _, key in _CHARGES
            if row.get("budget_expense_" + key) is not None
        }
        return cls(
            country,
            rates,
            amounts,
            costs,
            charges,
            row.get(balance) if balance else None,
            all(row.get(key) is not None for _, _, _, key in _ROWS[1:]),
            "resource_demand_total" in row,
        )


class BudgetPanel:
    def __init__(self, reset_unit_list: Callable[[], None] | None = None) -> None:
        self.reset_unit_list = reset_unit_list
        self.draft: dict[str, float] = {}
        self.pending: str | None = None
        self.message = ""
        self.closing = False
        self.read_only = False
        self._state: Snapshot | None = None
        self._budget: Budget | None = None

    def request_close(self) -> None:
        self.closing = True

    def _apply(self, context: Frame, income: Budget) -> None:
        changes = tuple(self.draft.items())
        client = context.net_client
        if len(changes) == 1:
            action = DomesticAction(client.player_id, income.country, *changes[0])
        else:
            action = BudgetAction(client.player_id, income.country, changes)
        self.pending = client.send_action(action)

    def _edit(self, field: str, value: float, budget: Budget) -> None:
        if value == budget.rates[field]:
            self.draft.pop(field, None)
        else:
            self.draft[field] = value
        self.message = ""

    def _close(self, context: Frame, income: Budget) -> bool:
        if self.pending:
            return True
        if self.draft:
            decision = context.ui.confirm_close(
                "budget.close", "Apply your budget changes before closing?"
            )
            if decision is None:
                return True
            if decision:
                self._apply(context, income)
                return True
        self.closing = False
        self.draft.clear()
        return False

    def _sync(self, state: Snapshot, country: int | None = None) -> Budget:
        if (
            self._state is not state
            or self._budget is None
            or self._budget.country != country
        ):
            self._budget = Budget.read(state, country)
            self._state = state
        if self.pending:
            for result in reversed(state.journal.command_results):
                if result["command_id"] == self.pending:
                    self.pending = None
                    self.message = str(result["message"])
                    if result["status"] == "executed":
                        self.draft.clear()
                    else:
                        self.closing = False
                    break
        return self._budget

    def render(self, state: Snapshot, context: Frame) -> bool:
        player = state.globals["sp2_player_country_id"]
        target = (
            int(context.target_tag) if str(context.target_tag).isdecimal() else player
        )
        self.read_only = target != player
        if self.read_only and (self.draft or self.pending):
            # Never display a local draft against a different country.
            target = player
            self.read_only = False
            self.closing = True
        income = self._sync(state, target)
        ui = context.ui
        with ui.window(
            "BUDGET",
            # Leave the system strip and panel launcher accessible at 150% DPI.
            x=86,
            y=0,
            w=445,
            h=593,
            test_id="budget.panel",
            layout_template="Budget_Window",
        ) as opened:
            if not opened:
                self.request_close()
            if self.closing:
                return self._close(context, income)
            active = bool(self.draft) and not self.pending and not self.read_only
            if (
                ui.slots("Budget_Window/frmTitle").button(
                    "btnApply",
                    "\uf00c",
                    "budget.apply",
                    enabled=active,
                    tooltip="Waiting for server…"
                    if self.pending
                    else self.message or "Apply budget",
                )
                and active
            ):
                self._apply(context, income)
            self._draw_income(ui, income)
            self._draw_spending(ui, income)
            self._navigation(context, self.reset_unit_list)
            return True

    @staticmethod
    def _navigation(
        context: Frame, reset_unit_list: Callable[[], None] | None = None
    ) -> None:
        # Both trade rows lead to the resource ledger, not bilateral offers.
        for root, slot, key, panel in (
            (_INCOME, "btnPersonalIncomeTax", "income-tax", "ECONOMIC_HEALTH"),
            (_INCOME, "btnTrade", "income-trade", "RESOURCES"),
            (_FIXED, "btnSecurity", "fixed-security", "COVERT_OPS"),
            (_FIXED, "btnDiplomacy", "fixed-diplomacy", "TREATIES"),
            (_FIXED, "btnTrade", "fixed-trade", "RESOURCES"),
            (_FIXED, "btnUnitUpkeep", "fixed-military-upkeep", "UNIT_LIST"),
        ):
            if context.has_panel(panel) and context.ui.slots(root.rstrip("/")).button(
                slot,
                "more",
                "budget.navigate." + key,
                tooltip="Open " + panel.replace("_", " ").title(),
            ):
                if panel == "UNIT_LIST" and reset_unit_list:
                    reset_unit_list()
                context.open_panel(panel)

    def _draw_income(self, ui: Widgets, income: Budget) -> None:
        ui.layout_text(_INCOME + "lblTitle", "INCOME")
        for (label_id, title, value_id, _), amount in zip(
            _ROWS, income.amounts, strict=True
        ):
            ui.layout_text(_INCOME + label_id, title)
            ui.layout_text(_INCOME + value_id, ui.currency(amount), right=True)

    def _draw_spending(self, ui: Widgets, budget: Budget) -> None:
        ui.layout_text(_SPENDING + "lblTitle", "FUNDING")
        total = 0.0
        for name, semantic, key in _SECTORS:
            field = "budget_expense_ratio_" + key
            if field not in budget.rates:
                continue
            rate = self.draft.get(field, budget.rates[field])
            label = "HEALTH CARE" if name == "HealthCare" else name.upper()
            ui.layout_text(_SPENDING + "lbl" + name, label)
            changed, value = ui.allocation_meter(
                label,
                rate,
                anchor=_SPENDING + "frmMeter" + name,
                test_id=f"budget.allocation.budget_{semantic}_ratio",
                enabled=self.pending is None and not self.read_only,
            )
            if changed:
                self._edit(field, value, budget)
                rate = value
            cost = budget.capacities[field] * (
                funding_multiplier(rate) if budget.has_demand else rate
            )
            total += cost
            ui.layout_text(_SPENDING + "txt" + name, compact_amount(cost), right=True)
        if budget.capacities:
            ui.layout_text(_SPENDING + "lblTotal", "ANNUAL FUNDING")
            ui.layout_text(_SPENDING + "txtTotal", ui.currency(total), right=True)
        ui.layout_text(_FIXED + "lblTitle", "FIXED EXPENSES")
        for index, name, key in _CHARGES:
            if key in budget.charges:
                ui.layout_text(
                    _FIXED + "txtLabel" + index, key.replace("_", " ").upper()
                )
                ui.layout_text(
                    _FIXED + "txt" + name, ui.currency(budget.charges[key]), right=True
                )
        fixed = sum(budget.charges.values())
        ui.layout_text(_FIXED + "txtLabel", "TOTAL")
        ui.layout_text(_FIXED + "txtTotal", ui.currency(fixed), right=True)
        ui.layout_text(
            _ROOT + "frmBalance/lblTitle", "ANNUAL BALANCE AT CURRENT RECEIPTS"
        )
        ui.layout_text(
            _ROOT + "frmBalance/txtAmount",
            ui.currency(budget.amounts[0] - fixed - total),
            right=True,
        )
        ui.layout_text(_ROOT + "frmAvailable/lblTitle", "AVAILABLE MONEY")
        if budget.treasury is not None:
            ui.layout_text(
                _ROOT + "frmAvailable/txtAmount",
                ui.currency(budget.treasury),
                right=True,
            )
