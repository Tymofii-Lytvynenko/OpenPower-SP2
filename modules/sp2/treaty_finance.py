"""Treaty costs and economic aid at the global budget boundary.

SDK 1.5.7 Server/Source/sp2_data_control_layer.cpp:6894-6948 and
sp2_world_behavior.cpp:3387-3522. All values here are annual flows.
"""

from collections import Counter, defaultdict
from collections.abc import Mapping
from math import isfinite
from struct import Struct
from typing import Any, cast

import numpy as np
import polars as pl
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.funding import annual_cost, annual_receipts, current_corruption_charge
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_AID,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_RESEARCH_PARTNERSHIP,
    side_b_can_leave,
)
from sp2.treasury import annual_interest, balance_field

_REAL32 = Struct("<f")


def _single(value: float) -> float:
    return _REAL32.unpack(_REAL32.pack(value))[0]


# These SDK constants are single-precision literals widened for the ledger.
_GIVING_LIMIT = _single(0.01)
_RECEIVING_SHARE = _single(0.10)
_FIXED_COST = 100_000_000.0
_MEMBER_COST = 10_000_000.0
_NON_TREATY_EXPENSES = (
    "budget_expense_security",
    "budget_expense_unit_upkeep",
    "budget_expense_imports",
    "budget_expense_corruption",
)
_ALLOCATIONS = tuple(
    k for k in RATIO_EXPENSE_COLUMNS if k != "budget_expense_ratio_imf"
)
_Agreement = tuple[tuple[int, ...], tuple[int, ...]]


def treaty_dues(
    row: Mapping[str, object], strength: Mapping[int, float]
) -> dict[int, float]:
    a = set(cast(list[int], row["side_a_active"] or ()))
    b = set(cast(list[int], row["side_b_active"] or ()))
    pressure = set(cast(list[int], row.get("pressure_members") or ()))
    if row["country_costs"] is not None:
        cost_ids = cast(list[int], row["cost_country_ids"])
        cost_vals = cast(list[float], row["country_costs"])
        entries = list(zip(cost_ids, cost_vals, strict=True))
        costs = dict(entries)
        if len(costs) != len(entries) or any(
            v < 0 or not isfinite(v) for v in costs.values()
        ):
            raise ValueError("Invalid saved treaty fees")
        return {cid: costs[cid] for cid in (a | b | pressure) & costs.keys()}

    payers = a | pressure
    if side_b_can_leave(cast(int, row["treaty_type"])):
        payers |= b
    enrolled = (
        len(a)
        + len(b)
        + sum(
            len(cast(list[int], row.get(f"side_{side}_{status}") or ()))
            for side in ("a", "b")
            for status in ("suspended", "pending")
        )
    )
    return _weighted_fees(payers, enrolled, strength)


def pending_partnership(row: Mapping[str, Any]) -> tuple[int, int] | None:
    """Return the sponsor and invitee of an unsettled bilateral offer."""
    sponsors = row.get("side_a_active") or ()
    invited = row.get("side_a_pending") or ()
    if (
        row["treaty_type"] not in (TREATY_ECONOMIC_PARTNERSHIP, TREATY_HUMAN_DEV_COLLAB)
        or row["is_active"] is not False
        or "country_costs" not in row
        or len(sponsors) != 1
        or len(invited) != 1
        or sponsors[0] == invited[0]
        or row.get("side_a_suspended")
        or row.get("side_b_suspended")
        or row.get("side_b_active")
        or row.get("side_b_pending")
        or row.get("pressure_members")
    ):
        return None
    return sponsors[0], invited[0]


def bilateral_fees(strength: Mapping[int, float]) -> dict[int, float]:
    """Quote a new two-member collaboration using the same division as settlement."""
    return partnership_fees(strength) if len(strength) == 2 else {}


def partnership_fees(strength: Mapping[int, float]) -> dict[int, float]:
    """Quote an active partnership with no suspended, pending or pressure members."""
    if len(strength) < 2 or any(
        type(v) not in (int, float) or not isfinite(v) or v < 0
        for v in strength.values()
    ):
        return {}
    return _weighted_fees(set(strength), len(strength), strength)


def public_entry_dues(
    row: Mapping[str, object], player: int, strength: Mapping[int, float]
) -> float | None:
    """Quote fresh dues after entry, when the imported shares will be invalidated."""
    members = cast(list[int], row.get("side_a_active") or [])
    if (
        row.get("treaty_type") not in (
            TREATY_COMMON_MARKET, TREATY_ECONOMIC_PARTNERSHIP, TREATY_RESEARCH_PARTNERSHIP,
        )
        or row.get("is_active") is not True or row.get("is_private") is not False
        or not members or player in members or len(set(members)) != len(members)
        or any(row.get(key) for key in (
            "side_b_active", "side_a_pending", "side_b_pending",
            "side_a_suspended", "side_b_suspended", "pressure_members",
        ))
    ):
        return None
    roster = (*members, player)
    if any(cid not in strength for cid in roster):
        return None
    return partnership_fees({cid: strength[cid] for cid in roster}).get(player)


def _weighted_fees(
    payers: set[int], enrolled: int, strength: Mapping[int, float]
) -> dict[int, float]:
    weights = {cid: _single(strength[cid]) for cid in sorted(payers & strength.keys())}
    total = 0.0
    for weight in weights.values():
        total = _single(total + weight)
    if not total:
        return {}
    charge = _FIXED_COST + enrolled * _MEMBER_COST
    return {cid: charge * _single(weight / total) for cid, weight in weights.items()}


def _aid(
    agreements: list[_Agreement], spending: Mapping[int, float]
) -> tuple[defaultdict[int, float], defaultdict[int, float]]:
    giving = Counter(cid for donors, _ in agreements for cid in donors)
    receiving = Counter(cid for _, recipients in agreements for cid in recipients)
    paid: defaultdict[int, float] = defaultdict(float)
    received: defaultdict[int, float] = defaultdict(float)
    for donors, recipients in agreements:
        requests = {
            cid: spending[cid]
            * (
                _RECEIVING_SHARE
                if receiving[cid] <= 9
                else 90.0 / receiving[cid] / 100.0
            )
            for cid in recipients
        }
        needed = sum(requests.values())
        if needed <= 0.0:
            continue
        funded = 0.0
        for cid in donors:
            contribution = min(
                spending[cid] * _GIVING_LIMIT / giving[cid], needed / len(donors)
            )
            paid[cid] += contribution
            funded += contribution
        coverage = funded / needed
        for cid, request in requests.items():
            received[cid] += request * coverage
    return paid, received


def current_budgets(countries: pl.DataFrame) -> dict[int, tuple[float, float]]:
    """Observed annual revenue and expense projections for foreign decisions."""
    columns = countries.columns
    field = balance_field(columns)
    required = {*EXPENSE_COLUMNS, *REVENUE_COLUMNS, *RATIO_EXPENSE_COLUMNS}
    if not field or not required.issubset(columns):
        return {}
    inputs = [*sorted(required), field]
    if "resource_demand_total" in columns:
        inputs.append("resource_demand_total")
    if "inflation_level" in columns:
        inputs.append("inflation_level")
    expenses = pl.sum_horizontal(*EXPENSE_COLUMNS) + annual_interest(field)
    for key in RATIO_EXPENSE_COLUMNS:
        expenses += annual_cost(key, columns)
    # Foreign decisions repeatedly need this projection, not a materialized
    # copy of the entire country table. Keep the same levy/filter/order in one plan.
    projected = countries.lazy()
    charge = current_corruption_charge(columns)
    if charge is not None:
        projected = projected.with_columns(charge)
    totals = (
        projected.filter(
            pl.col("activated") & pl.all_horizontal(pl.col(inputs).is_finite())
        )
        .select(
            "id",
            annual_receipts(columns).alias("revenue"),
            expenses.alias("expenses"),
        )
        .collect()
    )
    return {
        cid: (rev, cost)
        for cid, rev, cost in totals.iter_rows()
        if 0 <= rev < float("inf") and 0 <= cost < float("inf")
    }


def minimum_relations(
    pressure: float, discount: float, baseline: float = 40.0
) -> float:
    """SDK REAL32 threshold for a fresh invitation."""
    return _single(baseline - _single(discount * _single(pressure)))


def relation_score(relations: list[float], divisor: int) -> float:
    # Long rosters dominate membership reviews. Accumulate in partner order
    # with a REAL32 rounding after every addition, including cancellation.
    if len(relations) >= 16:
        total = np.add.accumulate(relations, dtype=np.float32)[-1]
        return _single(float(total) / divisor)
    total = 0.0
    for relation in relations:
        total = _single(total + _single(relation))
    return _single(total / divisor)


def market_refusal(
    budget: tuple[float, float], relations: list[float], pressure: float
) -> str | None:
    """SDK sp2_ai.cpp:3236–3309. Pending invitations have no active dues."""
    revenue, expenses = budget
    mean = relation_score(relations, len(relations))
    if expenses / (revenue + 1.0) > 1.25:
        return "upkeep"
    return "relations" if mean < minimum_relations(pressure, 10.0, 20.0) else None


def research_refusal(
    budget: tuple[float, float],
    relations: list[float],
    pressure: float,
    better: int,
    level: int,
    at_war: bool,
) -> str | None:
    """SDK sp2_ai.cpp:3312–3380, after the ordinary research entry condition."""
    revenue, expenses = budget
    if not at_war and expenses / (revenue + 1.0) > _single(1.1):
        return "upkeep"
    if not better:
        return "rank"
    # The SDK divides the sum over all partners by only the higher-ranked
    # count. This differs from the common market's arithmetic mean.
    threshold = _single((0.5, 0.3, 0.2, 0.0)[level])
    if relation_score(relations, better) >= minimum_relations(pressure, 20.0, 20.0):
        threshold = max(0.0, _single(threshold - _single(0.1)))
    return "rank" if _single(better / len(relations)) < threshold else None


def donor_accepts(
    donor: tuple[float, float],
    recipients: list[float],
    donor_count: int,
    relations: list[float],
    pressure: float,
    *,
    incumbent_dues: float | None = None,
) -> bool:
    """SDK 1.5.7 sp2_ai.cpp:3171–3233, for invited and incumbent donors."""
    revenue, expenses = donor
    mean = relation_score(relations, len(relations))
    threshold = minimum_relations(pressure, 20.0) if incumbent_dues is None else -20.0
    if mean < threshold:
        return False
    # The SDK adds the quote to recorded expenses, including a member's own
    # dues. A pending seat has no dues in UpdateCostByCountryInsideTreaty.
    request = sum(amount * _GIVING_LIMIT / donor_count for amount in recipients)
    cost = min(request, expenses * _GIVING_LIMIT) + (incumbent_dues or 0.0)
    ceiling = (
        _single(1.05)
        if mean > 20
        else _single(_single(1.025) - _single(_single(0.00125) * mean))
    )
    return (expenses + cost) / (revenue + 1.0) <= ceiling


def bilateral_aid_amount(donor: float, recipient: float) -> float:
    """Quote an uncommitted donor's contribution to a recipient below the aid cap."""
    return min(donor * _GIVING_LIMIT, recipient * _RECEIVING_SHARE)


def aid_request_quote(
    recipient: int,
    donors: tuple[int, ...],
    pending: int | None,
    strength: Mapping[int, float],
    spending: Mapping[int, float],
) -> tuple[dict[int, float], Mapping[int, float]]:
    """Price an enrolled roster, with the optional human donor still pending."""
    active = tuple(cid for cid in donors if cid != pending)
    payers = {*active, recipient}
    if any(
        type(v) not in (int, float) or not isfinite(v) or v < 0
        for v in (strength[cid] for cid in payers)
    ):
        return {}, {}
    fees = _weighted_fees(payers, len(donors) + 1, strength)
    paid, _ = _aid([(active, (recipient,))], spending) if active else ({}, {})
    return fees, paid


def _aid_spending(columns: list[str], field: str) -> pl.Expr:
    # Diplomacy and IMF are excluded so neither flow funds itself.
    base = pl.sum_horizontal(*_NON_TREATY_EXPENSES) + annual_interest(field)
    for key in _ALLOCATIONS:
        base += annual_cost(key, columns)
    return base


def aid_spending_bases(countries: pl.DataFrame) -> dict[int, float]:
    """Project the same non-treaty expenses used to settle active aid."""
    field = balance_field(countries.columns)
    if not field or not {
        "id",
        "activated",
        *_NON_TREATY_EXPENSES,
        *_ALLOCATIONS,
    } <= set(countries.columns):
        return {}
    return dict(
        countries.filter(pl.col("activated"))
        .select("id", _aid_spending(countries.columns, field).alias("spending"))
        .filter(pl.col("spending").is_finite() & (pl.col("spending") >= 0))
        .iter_rows()
    )


def _annual_flows(
    countries: pl.DataFrame,
    treaties: pl.DataFrame,
) -> tuple[pl.Series, pl.Series, pl.Series]:
    field = balance_field(countries.columns)
    required = {
        "id",
        "activated",
        "economic_strength",
        "budget_expense_diplomacy",
        *_NON_TREATY_EXPENSES,
        *_ALLOCATIONS,
    }
    if not field or not required.issubset(countries.columns):
        raise ValueError("Incomplete country inputs for treaty finance")

    # Imported budget_expenses is a historical total. Use the live expense
    # components excluding diplomacy and IMF so neither flow funds itself.
    active = countries.filter(pl.col("activated")).select(
        "id",
        "economic_strength",
        _aid_spending(countries.columns, field).alias("spending"),
    )
    strength = dict(active.select("id", "economic_strength").iter_rows())
    spending = dict(active.select("id", "spending").iter_rows())
    if len(spending) != active.height or any(
        v is None or not isfinite(v) or v < 0
        for values in (strength, spending)
        for v in values.values()
    ):
        raise ValueError("Invalid treaty finance input")

    fees: defaultdict[int, float] = defaultdict(float)
    agreements: list[_Agreement] = []
    for row in (
        treaties.filter(pl.col("is_active")).sort("treaty_id").iter_rows(named=True)
    ):
        for cid, charge in treaty_dues(row, strength).items():
            fees[cid] += charge
        if row["treaty_type"] == TREATY_ECONOMIC_AID:
            donors = tuple(sorted(set(row["side_a_active"] or ()) & spending.keys()))
            recipients = tuple(
                sorted(set(row["side_b_active"] or ()) & spending.keys())
            )
            if donors and recipients:
                agreements.append((donors, recipients))
    paid, received = _aid(agreements, spending)
    ids = countries["id"].to_list()
    aid = pl.Series("budget_revenue_foreign_aid", [float(received[cid]) for cid in ids])
    charges = pl.Series([float(fees[cid] + paid[cid]) for cid in ids])
    sent = pl.Series("budget_expense_foreign_aid", [float(paid[cid]) for cid in ids])
    return charges, sent, aid


def proposal_budgets(
    countries: pl.DataFrame,
    treaties: pl.DataFrame,
) -> dict[int, tuple[float, float]]:
    """Price foreign initiatives without booking charges or assuming new revenue."""
    if "economic_strength" not in countries or "country_costs" not in treaties:
        return {}
    observed = current_budgets(countries)
    if not observed or treaties.is_empty():
        return observed

    # A reply or public entry may have changed active dues since settlement.
    # Never spend an anticipated saving before the budget confirms it.
    charges, _, _ = _annual_flows(countries, treaties)
    strengths = dict(
        countries.filter(pl.col("activated"))
        .select("id", "economic_strength")
        .iter_rows()
    )
    pending: defaultdict[int, float] = defaultdict(float)
    for row in (
        treaties.filter(~pl.col("is_active")).sort("treaty_id").iter_rows(named=True)
    ):
        pair = pending_partnership(row)
        if pair is None:
            continue
        sponsor = pair[0]
        fees = bilateral_fees({cid: strengths[cid] for cid in pair if cid in strengths})
        if not fees:
            observed.pop(sponsor, None)
            continue
        # The invitee is free to decline. Only the sponsor has committed to the offer.
        pending[sponsor] += fees[sponsor]

    settled_rows = cast(
        list[tuple[int, float]],
        countries.select("id", "budget_expense_diplomacy").iter_rows(),
    )
    for (cid, settled), projected in zip(settled_rows, charges, strict=True):
        if cid in observed:
            revenue, cost = observed[cid]
            observed[cid] = (
                revenue,
                cost
                + max(0.0, cast(float, projected) - settled)
                + pending.get(cid, 0.0),
            )
    return observed


def annual_transfers(
    countries: pl.DataFrame, treaties: pl.DataFrame | None, imf: list[float]
) -> pl.DataFrame:
    """Replace annual projections once, before corruption and treasury settlement."""
    pool = pl.Series("budget_revenue_imf", imf, dtype=pl.Float64)
    # Older checkpoints cannot separate the saved aid and treaty fees.
    if treaties is None or "country_costs" not in treaties:
        return countries.with_columns(pool)
    charges, sent, aid = _annual_flows(countries, treaties)
    return countries.with_columns(
        pool.alias("budget_revenue_imf_pool"),
        aid,
        (pool + aid).alias("budget_revenue_imf"),
        sent,
        pl.when(pl.col("activated"))
        .then(charges)
        .otherwise(pl.col("budget_expense_diplomacy"))
        .alias("budget_expense_diplomacy"),
    )
