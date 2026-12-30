"""Ranked spending decisions for explicitly managed Free Play countries."""

from collections.abc import Mapping
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from math import isfinite

from sp2.budget_effects import APPROVAL_PREFERENCES, PREFERENCE_FIELDS, PROGRAM_ORDER
from sp2.funding import capacity, program_cost, ratio_for_spending
from sp2.systems.sp2_political_factors import calculate_probability_of_action

Row = Mapping[str, float]
_PREFIX = "budget_expense_ratio_"
# SDK 1.5.7 sp2_constants.h:606–621 gives the insertion order for tied
# priorities. It is distinct from the order in which changes take effect.
_PREFERENCES = {
    "telecom": APPROVAL_PREFERENCES["telecom"],
    "research": (0.5, 0.5, 0.75, 0.75),
    "propaganda": (0.5, 0.75, 0.75, 1.0),
    "infra": (0.5, 0.5, 0.5, 0.5),
    "imf": (0.5, 0.5, 0.0, 0.0),
    "healthcare": APPROVAL_PREFERENCES["healthcare"],
    "government": (0.75, 0.25, 0.5, 0.75),
    "environ": APPROVAL_PREFERENCES["environ"],
    "education": APPROVAL_PREFERENCES["education"],
    "tourism": (0.75, 0.25, 0.25, 0.0),
}
_WARTIME = {"research": 0.5, "tourism": -0.5, "imf": -0.5}
REVIEW_MONTHS = 12
BASIC_SERVICES = frozenset(
    _PREFIX + name for name in ("healthcare", "education", "infra", "telecom")
)


@dataclass(frozen=True)
class ProgramPlan:
    reason: str
    changes: tuple[tuple[str, float], ...] = ()
    annual_change: float = 0.0


@dataclass(frozen=True)
class Recovery:
    """Annual commitments allowed by recent settlements and released program capacity."""

    minimum_surplus: float
    released_capacity: float


def rank_programs(row: Row, *, increase: bool, at_war: bool) -> tuple[str, ...]:
    """Fund high priorities first and cut low priorities first."""
    ratings = tuple(row[key] for key in PREFERENCE_FIELDS)

    def score(key: str) -> float:
        priority = calculate_probability_of_action(*ratings, *_PREFERENCES[key])
        return priority + (_WARTIME.get(key, 0.0) if at_war else 0.0)

    return tuple(_PREFIX + k for k in sorted(_PREFERENCES, key=score, reverse=increase))


def _valid(row: Row) -> bool:
    for key in (*PREFERENCE_FIELDS, *PROGRAM_ORDER, "gvt_approval", "corruption_level"):
        value = row.get(key)
        if type(value) not in (int, float) or not 0 <= value <= 1:
            return False
    demand = row.get("resource_demand_total")
    return type(demand) in (int, float) and isfinite(demand) and demand > 0


def _step_program(
    row: Row,
    key: str,
    step: float,
    *,
    increase: bool,
    urgent: bool,
    remaining: float,
    reserve: float,
) -> tuple[float, float] | None:
    """Compute (target_ratio, annual_savings) for a single ranked program step."""
    old = row[key]
    if not capacity(row, key) > 0:
        return None
    old_cost = program_cost(row, key, old)
    if increase:
        # Do not commit projected new tourist receipts before they exist.
        target = min(
            1.0,
            old + step,
            ratio_for_spending(row, key, old_cost + (remaining - reserve)),
        )
        savings = old_cost - program_cost(row, key, target)
    else:
        target = old * 0.5 if urgent else max(0.0, old - step)
        savings = old_cost - program_cost(row, key, target)
        if key == _PREFIX + "tourism":
            tourism_loss = (
                row.get("tourism_funding_basis", 0.0)
                * (1 - 0.1 * row["corruption_level"])
                * (old - target)
            )
            if savings <= tourism_loss:
                return None
            savings -= tourism_loss
    if abs(target - old) < 1e-12:
        return None
    return target, savings


def _resolve_plan_mode(
    row: Row,
    book: Row,
    surplus_buffer: float,
    recovery: Recovery | None,
) -> tuple[str, float, float, bool, bool] | ProgramPlan:
    if not _valid(row) or not all(isfinite(v) for v in book.values()):
        return ProgramPlan("unavailable")
    receipts = book["revenues"]
    balance = book["balance"]
    if receipts <= balance:
        return ProgramPlan("no_expenses")
    increase = balance > 0
    reserve = max(0.05 * receipts, surplus_buffer * row["budget_revenue_tax"])
    indebted = row["available_money"] < 0
    if increase and indebted and recovery is None:
        return ProgramPlan("reserve")
    if increase and recovery is not None:
        balance = min(
            balance, recovery.minimum_surplus, reserve + recovery.released_capacity
        )
    if increase and balance <= reserve:
        return ProgramPlan("reserve")
    urgent = book["interest"] > receipts
    reason = (
        ("recover" if indebted else "fund")
        if increase
        else ("debt_service" if urgent else "cut")
    )
    return reason, balance, reserve, increase, urgent


def plan_programs(
    row: Row,
    book: Row,
    blocked: AbstractSet[str],
    at_war: bool,
    surplus_buffer: float,
    recovery: Recovery | None = None,
) -> ProgramPlan:
    """Project one ranked review without mutating the world or posting cash."""
    # SDK sp2_ai.cpp:940–1222. A solvent budget retains five percent of
    # revenue. The local policy also protects cash and the pilot tax buffer.
    mode = _resolve_plan_mode(row, book, surplus_buffer, recovery)
    if isinstance(mode, ProgramPlan):
        return mode
    reason, balance, reserve, increase, urgent = mode
    indebted = row["available_money"] < 0
    start = 0.05 if increase else 0.10
    annual_change = 0.0
    changes: list[tuple[str, float]] = []
    ranked = list(enumerate(rank_programs(row, increase=increase, at_war=at_war)))
    if increase and indebted and not at_war:
        # Local repayment safeguard. A small surplus can otherwise go entirely
        # to top-ups on every review. Preserve each program's original step.
        ranked.sort(
            key=lambda pair: not (pair[1] in BASIC_SERVICES and row[pair[1]] == 0)
        )
    if (
        not increase
        and not urgent
        and not at_war
        and row.get("fiscal_sustained_distress") == 1.0
    ):
        # Preserve essential services where other cuts can close a persistent gap.
        ranked.sort(key=lambda pair: pair[1] in BASIC_SERVICES)
    for rank, key in ranked:
        remaining = balance + annual_change
        if (increase and remaining <= reserve) or (
            not increase and not urgent and remaining >= 0
        ):
            break
        if key in blocked:
            continue
        outcome = _step_program(
            row,
            key,
            start - 0.005 * rank,
            increase=increase,
            urgent=urgent,
            remaining=remaining,
            reserve=reserve,
        )
        if outcome is None:
            continue
        target, savings = outcome
        # Keep a live service open even when the next ranked cut exceeds
        # its remaining allocation. Existing zero lines can still reopen.
        if key in BASIC_SERVICES and not increase and target <= 0:
            continue
        changes.append((key, target))
        annual_change += savings
        if not increase and row.get("fiscal_interim_cut") == 1.0:
            break
    return ProgramPlan(reason, tuple(changes), annual_change)
