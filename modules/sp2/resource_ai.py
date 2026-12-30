"""Autonomous foreign resource tax and production investment AI for Free Play.

Verified against SDK 1.5.7 Server/Source:
- sp2_increase_production.cpp:13-115 (GIncreaseProduction: deficit scan, highest
  market-share fallback, 25%/10%/5%/2% affordable tier selection, HAVE_NO_DEBT)
- sp2_raise_resource_taxes.cpp:13-82 (GRaiseResourceTaxes: first legal surplus
  resource with tax <= 0.50 raised by 1.5x)
- sp2_lower_resource_taxes.cpp:13-82 (GLowerResourceTaxes: first legal deficit
  resource with tax >= 0.02 lowered by 0.5x)
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import authorized, foreign_principal
from sp2.budget_review import BASIC_SERVICES
from sp2.economy_orders import ResourcePolicyAction, execute_economy
from sp2.field_defense import scheduled_defenders
from sp2.fiscal_recovery import settlement_signals
from sp2.investment import TIERS, InvestmentMarket
from sp2.investment import number as _float_field
from sp2.production_increase import ProductionIncreaseAction
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.treasury import balance_field
from sp2.treaty_finance import current_budgets
from src.shared.resource_production_policy import estimate_production_increase_cost
from src.shared.state import GameState

# SDK sp2_increase_production.cpp / sp2_raise_resource_taxes.cpp / sp2_lower_resource_taxes.cpp
# scan all 26 non-drug resources in order and check Drugs last.
_SDK_RESOURCE_SCAN_ORDER: tuple[str, ...] = (
    *(prefix for prefix in SP2_RESOURCE_PREFIXES if prefix != "drugs"),
    "drugs",
)
_MAX_RAISE_TAX = 0.50
_MAX_EFFECTIVE_TAX = 0.75
_MIN_LOWER_TAX = 0.02
_SURPLUS_LOWER_RATIO = 1.05
_SURPLUS_INVEST_RATIO = 1.10
_INVEST_CASH_CAP_SHARE = 0.25


def _is_legal(row: Mapping[str, object], prefix: str) -> bool:
    legal_col = f"{prefix}_legal"
    if legal_col not in row:
        return True
    val = row[legal_col]
    return True if val is None else bool(val)


def _is_private_sector(row: Mapping[str, object], prefix: str) -> bool:
    """Resource taxes only apply to privately managed sectors (gvt_ctrl == False)."""
    ctrl_col = f"{prefix}_gvt_ctrl"
    if ctrl_col not in row:
        return True
    return row[ctrl_col] is False


def plan_resource_tax_adjustment(
    principal: str,
    actor: int,
    res_row: Mapping[str, object],
    *,
    raise_tax: bool,
) -> ResourcePolicyAction | None:
    """SDK GRaiseResourceTaxes / GLowerResourceTaxes deterministic resource selector."""
    for prefix in _SDK_RESOURCE_SCAN_ORDER:
        if not _is_legal(res_row, prefix) or not _is_private_sector(res_row, prefix):
            continue
        prod = _float_field(res_row, f"{prefix}_export_desired")
        demand = _float_field(res_row, f"{prefix}_import_desired")
        tax = _float_field(res_row, f"{prefix}_taxes")
        if prod is None or demand is None or tax is None:
            continue
        if raise_tax:
            if prod > demand and 0.0 < tax <= _MAX_RAISE_TAX:
                new_tax = min(_MAX_EFFECTIVE_TAX, round(tax * 1.5, 6))
                if new_tax > tax:
                    return ResourcePolicyAction(
                        principal, actor, ((f"{prefix}_taxes", new_tax),)
                    )
        elif prod < demand and tax >= _MIN_LOWER_TAX:
            new_tax = round(tax * 0.5, 6)
            if new_tax < tax:
                return ResourcePolicyAction(
                    principal, actor, ((f"{prefix}_taxes", new_tax),)
                )
    return None


def _select_investment_resource(
    res_row: Mapping[str, object],
) -> tuple[str, float] | None:
    """SDK GIncreaseProduction: first legal deficit resource >= 1.0, else top market share."""
    for prefix in _SDK_RESOURCE_SCAN_ORDER:
        if not _is_legal(res_row, prefix):
            continue
        prod = _float_field(res_row, f"{prefix}_export_desired")
        demand = _float_field(res_row, f"{prefix}_import_desired")
        if prod is not None and demand is not None and 1.0 <= prod < demand:
            return prefix, prod

    best_prefix: str | None = None
    best_share = 0.0
    best_prod = 0.0
    for prefix in SP2_RESOURCE_PREFIXES:
        if not _is_legal(res_row, prefix):
            continue
        prod = _float_field(res_row, f"{prefix}_export_desired")
        share = _float_field(res_row, f"{prefix}_market_share")
        if prod is None or prod < 1.0 or share is None:
            continue
        if share > best_share:
            best_share = share
            best_prefix = prefix
            best_prod = prod
    if best_prefix is None:
        return None
    return best_prefix, best_prod


def _export_tax_order(
    principal: str,
    cid: int,
    row: Mapping[str, object],
    modifier: float | None,
) -> ResourcePolicyAction | None:
    """Price a single tax step on proven private exports, never on unfilled offers."""
    if modifier is None:
        return None
    best = 0.0
    order = None
    for key in _SDK_RESOURCE_SCAN_ORDER:
        if (
            row.get(key + "_legal") is not True
            or row.get(key + "_gvt_ctrl") is not False
        ):
            continue
        sold = _float_field(row, key + "_export")
        supply = _float_field(row, key + "_export_desired")
        demand = _float_field(row, key + "_import_desired")
        rate = _float_field(row, key + "_taxes")
        if (
            sold is None
            or sold <= 0
            or supply is None
            or demand is None
            or not 0 <= demand < supply
            or rate is None
            or not 0 < rate <= _MAX_RAISE_TAX
            or rate + modifier < 0
        ):
            continue
        target = min(
            _MAX_EFFECTIVE_TAX, _MAX_EFFECTIVE_TAX - modifier, round(rate * 1.5, 6)
        )
        opportunity = min(sold, supply - demand) * (target - rate)
        if opportunity > best:
            best = opportunity
            order = ResourcePolicyAction(principal, cid, ((key + "_taxes", target),))
    return order


def _traded_production(
    row: Mapping[str, object], cap: float
) -> tuple[str, float] | None:
    """Prefer observed import substitution, then exports that found a buyer."""
    best = (False, 0.0)
    choice = None
    for key in _SDK_RESOURCE_SCAN_ORDER:
        if row.get(key + "_legal") is not True:
            continue
        supply = _float_field(row, key + "_export_desired")
        demand = _float_field(row, key + "_import_desired")
        if supply is None or demand is None or supply < 1 or demand < 0:
            continue
        minimum = estimate_production_increase_cost(supply, TIERS[-1])
        if minimum is None or minimum > cap:
            continue
        shortage = demand > supply
        filled = _float_field(row, key + ("_import_gross" if shortage else "_export"))
        if filled is None or filled <= 0:
            continue
        # Compare the share of current output that actually traded. A large
        # industry should not win simply because its nominal volume is high.
        score = (shortage, min(filled, abs(demand - supply)) / supply)
        if score > best:
            best = score
            choice = key, supply
    return choice


def _investment_cap(
    cash: float, revenue: float, expenses: float, surplus_floor: float | None
) -> float:
    if not all(isfinite(v) and v >= 0 for v in (cash, revenue, expenses)):
        return 0.0
    if cash <= 0.0 or revenue <= expenses * _SURPLUS_INVEST_RATIO:
        return 0.0
    spending_cap = cash * _INVEST_CASH_CAP_SHARE
    if surplus_floor is not None:
        if not isfinite(surplus_floor) or surplus_floor <= 0:
            return 0.0
        spending_cap = min(
            spending_cap,
            min(surplus_floor, revenue - expenses) * _INVEST_CASH_CAP_SHARE,
        )
    return spending_cap


def plan_production_increase(
    principal: str,
    actor: int,
    res_row: Mapping[str, object],
    *,
    cash: float,
    revenue: float,
    expenses: float,
    surplus_floor: float | None = None,
    market: InvestmentMarket | None = None,
) -> ProductionIncreaseAction | None:
    """SDK GIncreaseProduction: pick affordable 25%/10%/5%/2% tier without incurring debt."""
    spending_cap = _investment_cap(cash, revenue, expenses, surplus_floor)
    if spending_cap <= 0.0:
        return None
    if market is not None:
        project = market.choose(res_row, spending_cap, _SDK_RESOURCE_SCAN_ORDER)
        if project is None:
            return None
        return ProductionIncreaseAction(
            principal, actor, project.resource, project.percent, project.output
        )
    # Legacy snapshots without market books retain the SDK scan. A populated
    # book with no profitable opportunity must never fall through to that scan.
    target = (
        _select_investment_resource(res_row)
        if surplus_floor is None
        else _traded_production(res_row, spending_cap)
    )
    if target is None:
        return None
    prefix, current_output = target
    for pct in TIERS:
        cost = estimate_production_increase_cost(current_output, pct)
        if cost is not None and 0.0 < cost <= spending_cap:
            return ProductionIncreaseAction(
                principal, actor, prefix, pct, current_output
            )
    return None


def _plan_country_resource_order(
    state: GameState,
    cid: int,
    c_row: Mapping[str, object],
    res_row: Mapping[str, object],
    *,
    money_col: str,
    revenue: float,
    expenses: float,
    has_territories: bool,
    sustained: bool,
    surplus_floor: float | None,
) -> ResourcePolicyAction | ProductionIncreaseAction | None:
    """Choose at most one resource tax or production investment action for one foreign country."""
    if c_row.get("activated") is False or cast(int, c_row.get("gvt_type") or 2) <= 1:
        return None
    principal = foreign_principal(state, cid)
    cash = _float_field(c_row, money_col)
    if principal is None or cash is None:
        return None
    if expenses > revenue or cash < 0.0:
        if cash < 0 and revenue >= expenses and surplus_floor is not None:
            return None
        if sustained:
            return _export_tax_order(
                principal, cid, res_row, _float_field(c_row, "global_tax_mod")
            )
        return plan_resource_tax_adjustment(principal, cid, res_row, raise_tax=True)
    if surplus_floor is not None and any(c_row.get(key) == 0 for key in BASIC_SERVICES):
        # Preserve room for reopening services before investment or relief.
        return None
    if has_territories:
        investment = plan_production_increase(
            principal,
            cid,
            res_row,
            cash=cash,
            revenue=revenue,
            expenses=expenses,
            surplus_floor=surplus_floor,
            market=InvestmentMarket(state, cid, c_row)
            if any(
                k.endswith(("_import_order", "_export_order", "_import_gross"))
                for k in res_row
            )
            else None,
        )
        if investment is not None:
            return investment
    if revenue > expenses * _SURPLUS_LOWER_RATIO:
        return plan_resource_tax_adjustment(principal, cid, res_row, raise_tax=False)
    return None


def _resource_ai_tables(
    state: GameState,
) -> tuple[int, set[int], pl.DataFrame, pl.DataFrame, str] | None:
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return None
    player_id = state.globals.get("sp2_player_id")
    player_cid = state.globals.get("sp2_player_country_id")
    if (
        not isinstance(player_id, str)
        or type(player_cid) is not int
        or not authorized(state, player_id, player_cid)
    ):
        return None
    due = scheduled_defenders(state)
    countries = state.tables.get("sp2_countries")
    resources = state.tables.get("sp2_country_resources")
    if (
        not due
        or countries is None
        or resources is None
        or countries.is_empty()
        or resources.is_empty()
        or "id" not in countries.columns
        or "id" not in resources.columns
    ):
        return None
    money_col = balance_field(countries.columns)
    if money_col is None:
        return None
    return player_cid, due, countries, resources, money_col


def plan_resource_economy(
    state: GameState,
) -> list[ResourcePolicyAction | ProductionIncreaseAction]:
    """Plan at most one resource tax or production investment order per due foreign country."""
    inputs = _resource_ai_tables(state)
    if inputs is None:
        return []
    player_cid, due, countries, resources, money_col = inputs
    budgets = current_budgets(countries)
    if not budgets:
        return []
    _, funded, sustained, _ = settlement_signals(state.tables.get("sp2_fiscal_history"))
    due_ids = sorted(due)
    c_by_id = {
        cast(int, row["id"]): row
        for row in countries.filter(pl.col("id").is_in(due_ids)).iter_rows(named=True)
    }
    r_by_id = {
        cast(int, row["id"]): row
        for row in resources.filter(pl.col("id").is_in(due_ids)).iter_rows(named=True)
    }
    territories = state.tables.get("sp2_territories")
    has_territories = (
        territories is not None and "resource_production" in territories.columns
    )

    orders: list[ResourcePolicyAction | ProductionIncreaseAction] = []
    for cid in due_ids:
        if (
            cid == player_cid
            or cid not in c_by_id
            or cid not in r_by_id
            or cid not in budgets
        ):
            continue
        revenue, expenses = budgets[cid]
        order = _plan_country_resource_order(
            state,
            cid,
            c_by_id[cid],
            r_by_id[cid],
            money_col=money_col,
            revenue=revenue,
            expenses=expenses,
            has_territories=has_territories,
            sustained=cid in sustained,
            surplus_floor=funded.get(cid),
        )
        if order is not None:
            orders.append(order)
    return orders


def review_resource_economy(state: GameState) -> int:
    """Execute planned foreign resource tax and production investment orders."""
    executed = 0
    for order in plan_resource_economy(state):
        if execute_economy(state, order).accepted:
            executed += 1
    return executed
