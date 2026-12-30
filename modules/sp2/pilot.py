"""Independent pilot policy. Only the host adapter sees GameState."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass
from math import isfinite
from types import MappingProxyType
from typing import Any, TypedDict, cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.budget_review import (
    BASIC_SERVICES,
    REVIEW_MONTHS,
    ProgramPlan,
    Recovery,
    plan_programs,
)
from sp2.controllers import Controller, authorized, queue_command, register_controller
from sp2.domestic import (
    PROGRAM_REVIEW,
    RATIO_EXPENSE_COLUMNS,
    BudgetAction,
    DomesticAction,
)
from sp2.fiscal_recovery import INCOME_TAX_CEILING, beyond_tax_capacity
from sp2.fiscal_recovery import settlement_signals as _settlement_signals
from sp2.funding import WEIGHTS, capacity, program_cost
from sp2.regional_economy import exposed_tourism
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.systems.sp2_diplomacy import active_war_pairs
from sp2.treasury import DEBT_INTEREST_RATE
from src.shared.state import GameState

R = "budget_expense_ratio_"
DAY = 1440
INCOME_TAX = "personal_income_tax"
TAX_COOLDOWN_DAYS = 180
Row = Mapping[str, float]
Scores = Mapping[str, float]


@dataclass(frozen=True)
class Profile:
    thrift: float = 1.0
    social: float = 1.0
    growth: float = 1.0
    inertia: float = 0.5
    step: float = 0.02
    cooldown_days: int = 90
    max_changes: int = 12
    debt_limit: float = 25.0
    surplus_buffer: float = 0.05

    def __post_init__(self):
        if type(self.cooldown_days) is not int or type(self.max_changes) is not int:
            raise ValueError("Counters must be integers")
        if not all(
            type(x) in (int, float) and isfinite(x) and x >= 0
            for x in asdict(self).values()
        ):
            raise ValueError("Invalid policy setting")
        if (
            self.inertia > 1
            or not 0 < self.step <= 0.05
            or self.cooldown_days < 1
            or self.debt_limit <= 0
        ):
            raise ValueError("Invalid pilot limit")

    @classmethod
    def from_defaults(cls, defaults: Mapping[str, float], **weights: float) -> Profile:
        # Review periods have no verified conversion to simulation minutes.
        return cls(inertia=float(defaults.get("inertia", 0.5)), **weights)


def fiscal_profile(country: int, defaults: Mapping[str, float]) -> Profile:
    return Profile.from_defaults(
        defaults,
        thrift=0.75 + 0.25 * (country % 3),
        social=1.0 + 0.2 * (country % 2),
        growth=0.9 + 0.1 * (country % 4),
    )


@dataclass(frozen=True)
class Candidate:
    goal: str
    field: str
    value: float | bool
    utility: float


def ledger(row: Row) -> dict[str, float]:
    cash = row["available_money"]
    revenues = sum(row.get(k, 0.0) for k in REVENUE_COLUMNS)
    fixed = sum(row.get(k, 0.0) for k in EXPENSE_COLUMNS)
    if "corruption_level" in row:
        # The last settled charge can predate a revenue change.
        fixed += revenues * row["corruption_level"] * 0.1 - row.get(
            "budget_expense_corruption", 0.0
        )
    parts = {
        "revenues": revenues,
        "fixed": fixed,
        "allocations": sum(program_cost(row, k) for k in RATIO_EXPENSE_COLUMNS),
        "interest": max(0.0, -cash) * DEBT_INTEREST_RATE,
    }
    parts["balance"] = (
        parts["revenues"] - parts["fixed"] - parts["allocations"] - parts["interest"]
    )
    return parts


def _tax_target(
    row: Row, book: Row, *, sustained_deficit: bool = False, repayment: bool = False
) -> float | None:
    # Sparse tax-funded budgets also increase expenses when taxes rise.
    # Only price the demand-funded path with a known political cost.
    rate = row.get(INCOME_TAX, -1.0)
    if not (
        row["available_money"] < 0
        and 0 <= rate < INCOME_TAX_CEILING
        and row.get("resource_demand_total", -1.0) >= 0
        and 0 < row.get("human_development", 0.0) <= 1
        and 0 < row.get("gvt_stability", 0.0) <= 1
        and 0 < row.get("gvt_approval", 0.0) <= 1
        and 0 <= row.get("corruption_level", -1.0) <= 1
    ):
        return None
    base = row.get("gdp_value", 0.0) * row["human_development"] / 4.0
    gap = -book["balance"] - book["interest"]
    if repayment:
        gap = book["interest"] - book["balance"]
    elif sustained_deficit:
        gap += book["interest"]
    if not isfinite(base) or base <= 0 or gap <= 0:
        return None
    current = row["budget_revenue_tax"]
    target = (current + gap / (1.0 - 0.1 * row["corruption_level"])) / base
    if target <= rate:
        return None
    return min(INCOME_TAX_CEILING, target)


def evaluate(row: Row, p: Profile) -> Scores:
    tax = max(1.0, row["budget_revenue_tax"])
    gap = max(0.0, -ledger(row)["balance"] / tax)
    return {
        "fiscal": p.thrift
        * min(
            2.0,
            max(gap, 0.5 * (1 - row.get("human_development", 1.0)))
            + max(0.0, -row["available_money"]) / tax * 0.05,
        ),
        "welfare": p.social * (1 - row.get("human_development", 1.0)),
        "approval": p.social * (1 - row.get("gvt_approval", 1.0)),
        "stability": p.social * (1 - row.get("gvt_stability", 1.0)),
        "growth": p.growth * (1 - row.get("economic_health", 1.0)),
    }


def _program_review(
    row: Row,
    trace: dict[str, Any],
    blocked: set[str],
    policy: Policy,
    *,
    annual: bool,
    at_war: bool,
    surplus_buffer: float,
    minimum_surplus: float | None,
    headroom: float,
    sustained_deficit: bool,
) -> ProgramPlan | None:
    book = cast(dict[str, float], trace["ledger"])
    # Paying off the last debt must not disqualify an otherwise eligible
    # reopening. Solvent annual reviews still use the regular funding rules.
    limited_recovery = (
        (not annual or row["available_money"] < 0)
        and not trace["emergency"]
        and headroom > 0
        and book["balance"] > 0
        and minimum_surplus is not None
    )
    if not annual:
        if at_war or trace["choice"] is not None:
            return None
        if (
            sustained_deficit
            and row["available_money"] < 0
            and book["interest"] <= book["revenues"]
            and beyond_tax_capacity(row, book)
        ):
            # An extra full cut would close essential services. Use one idle
            # review for the first eligible non-basic step at its original rank.
            extra = dict(row, fiscal_interim_cut=1.0)
            plan = policy.programs(
                MappingProxyType(extra),
                MappingProxyType(book),
                blocked.union(BASIC_SERVICES),
                False,
                surplus_buffer,
                None,
            )
            return plan if plan.changes else None
        if not limited_recovery:
            return None
        closed = {key for key in BASIC_SERVICES if row[key] == 0 and key not in blocked}
        if not closed:
            return None
        blocked = set(RATIO_EXPENSE_COLUMNS) - closed

    recovery = None
    if limited_recovery and minimum_surplus is not None:
        entire_budget = sum(capacity(row, key) for key in RATIO_EXPENSE_COLUMNS)
        recovery = Recovery(minimum_surplus, headroom * entire_budget)
    program_row = dict(row)
    if sustained_deficit and row["available_money"] < 0 and book["balance"] < 0:
        program_row["fiscal_sustained_distress"] = 1.0
    plan = policy.programs(
        MappingProxyType(program_row),
        MappingProxyType(book),
        blocked,
        at_war,
        surplus_buffer,
        recovery,
    )
    if annual:
        return plan
    if not plan.changes:
        return None
    return ProgramPlan("reopen", plan.changes, plan.annual_change)


def _propose_move(
    row: Row, p: Profile, scores: Scores, goal: str, key: str, target: float
) -> Candidate | None:
    old = row.get(key)
    if old is None or abs(old - target) < 0.01:
        return None
    delta = max(-p.step, min(p.step, target - old))
    priority = scores[goal]
    if key == INCOME_TAX and target > old:
        priority -= max(scores["approval"], scores["stability"])
    elif (
        key == R + "propaganda"
        and row["budget_revenue_tax"] > 0
        and (-row["available_money"] <= row["budget_revenue_tax"] * p.debt_limit)
    ):
        # This cut also lowers the expense score in expected approval.
        # Compare competing needs before spending political support.
        priority -= max(scores["approval"], scores["stability"])
    return Candidate(goal, key, round(old + delta, 8), priority * abs(target - old))


def provide(row: Row, p: Profile, scores: Scores) -> list[Candidate]:
    proposals: list[Candidate] = []
    targets: list[tuple[str, str, float]] = [
        ("fiscal", R + key, 0.2)
        for key in ("propaganda", "tourism", "government")
        if row.get(R + key, 0.0) > 0.2
    ]
    targets.extend(
        ("welfare", R + key, 0.6)
        for key in ("healthcare", "education")
        if row.get(R + key, 1.0) < 0.6
    )
    if "fiscal_tax_target" in row and p.step >= 0.01:
        targets.append(("fiscal", INCOME_TAX, row["fiscal_tax_target"]))
    elif row.get(INCOME_TAX, 0.0) > 0.35:
        targets.append(("approval", INCOME_TAX, 0.35))
    if row.get("cereals_taxes", 0.0) > 0.1:
        targets.append(("growth", "cereals_taxes", 0.1))
    for goal, key, target in targets:
        if (cand := _propose_move(row, p, scores, goal, key, target)) is not None:
            proposals.append(cand)
    # A direct flag write cannot apply the side effects of the full law record.
    if "internal_laws" not in row and row.get("freedom_of_speech") is False:
        proposals.append(
            Candidate("stability", "freedom_of_speech", True, scores["stability"] * 0.4)
        )
    return proposals


def choose(options: Sequence[Candidate]) -> Candidate | None:
    return min(options, key=lambda c: (-c.utility, c.field), default=None)


@dataclass(frozen=True)
class Policy:
    evaluator: Callable[[Row, Profile], Scores] = evaluate
    provider: Callable[[Row, Profile, Scores], Sequence[Candidate]] = provide
    selector: Callable[[Sequence[Candidate]], Candidate | None] = choose
    programs: Callable[
        [Row, Row, set[str], bool, float, Recovery | None], ProgramPlan
    ] = plan_programs


# Frozen, function-only defaults are safe to share across calls.
DEFAULT_POLICY = Policy()

# Structured no-action diagnostics mirror sp2.diplomatic_pilot so fiscal inactivity
# is measurable with the same attribution vocabulary as diplomatic controllers.
_FISCAL_DIAGNOSTIC_TOTAL_KEYS = (
    "reviews",
    "skipped_inactive_country",
    "skipped_budget_exhausted",
    "skipped_missing_fiscal_inputs",
    "budget_refreshed",
    "no_choice",
    "choice_queued",
    "accepted",
    "rejected",
)
_FISCAL_BLOCKED_REASON_KEYS = {
    "unavailable or cooling down": "blocked_cooldown",
    "inertia": "blocked_inertia",
    "protected policy": "blocked_protected_policy",
    "step limit": "blocked_step_limit",
    "debt guard": "blocked_debt_guard",
    "reserve guard": "blocked_reserve_guard",
    "tourism receipts": "blocked_tourism_receipts",
    "tax relief deferred": "blocked_tax_relief_deferred",
    "tax increase deferred": "blocked_tax_increase_deferred",
}


def _fiscal_diagnostics(state: GameState) -> dict[str, int]:
    diag = state.globals.get("sp2_fiscal_review_diagnostics")
    if not isinstance(diag, dict):
        diag = {
            **dict.fromkeys(_FISCAL_DIAGNOSTIC_TOTAL_KEYS, 0),
            **dict.fromkeys(_FISCAL_BLOCKED_REASON_KEYS.values(), 0),
        }
        state.globals["sp2_fiscal_review_diagnostics"] = diag
    return diag


def _candidate_numeric_block_reason(
    c: Candidate,
    old: float,
    view: Row,
    book: dict[str, float],
    p: Profile,
    *,
    tax: float,
    emergency: bool,
    target: float | None,
    headroom: float,
) -> str:
    if (
        type(c.value) not in (int, float)
        or not 0 <= c.value <= 1
        or not 0 < abs(c.value - old) <= p.step + 1e-8
    ):
        return "step limit"
    val = float(c.value)
    if c.field == INCOME_TAX and val > old:
        return (
            "tax increase deferred"
            if (
                target is None
                or val > target + 1e-8
                or val > INCOME_TAX_CEILING
                or val - old < 0.01 - 1e-8
                or view["gdp_value"] * view["human_development"] * val / 4.0
                <= view["budget_revenue_tax"]
            )
            else ""
        )
    if emergency and not (c.field in RATIO_EXPENSE_COLUMNS and val < old):
        return "debt guard"
    if (
        c.field == R + "tourism"
        and val < old
        and view.get("tourism_funding_basis", 0.0)
        * (1 - 0.1 * view.get("corruption_level", 0.0))
        * (old - val)
        > program_cost(view, c.field, old) - program_cost(view, c.field, val)
    ):
        # A cut also reduces receipts in regions above the production threshold.
        return "tourism receipts"
    if c.field in RATIO_EXPENSE_COLUMNS and val > old:
        weight = WEIGHTS[c.field] if "resource_demand_total" in view else 1.0
        delta_cost = program_cost(view, c.field, val) - program_cost(view, c.field, old)
        if (
            (val - old) * weight > headroom + 1e-9
            or view["available_money"] < 0
            or book["balance"] < tax * p.surplus_buffer + delta_cost
        ):
            return "reserve guard"
    if c.field == INCOME_TAX and (book["balance"] < 0 or view["available_money"] < 0):
        return "tax relief deferred"
    return ""


def _candidate_block_reason(
    c: Candidate,
    view: Row,
    book: dict[str, float],
    blocked: set[str],
    p: Profile,
    *,
    tax: float,
    emergency: bool,
    target: float | None,
    headroom: float,
) -> str:
    old = view.get(c.field)
    if old is None or c.field in blocked:
        return "unavailable or cooling down"
    if not isfinite(c.utility) or c.utility <= p.inertia * 0.1:
        return "inertia"
    if isinstance(old, bool):
        return "protected policy" if (c.value is not True or old or emergency) else ""
    return _candidate_numeric_block_reason(
        c,
        old,
        view,
        book,
        p,
        tax=tax,
        emergency=emergency,
        target=target,
        headroom=headroom,
    )


def decide(
    row: Row,
    p: Profile,
    blocked: set[str],
    policy: Policy = DEFAULT_POLICY,
    *,
    headroom: float = 0.0,
    recurring_primary_deficit: bool = False,
    sustained_deficit: bool = False,
    repayment: bool = False,
    ranked_budget: bool = False,
) -> dict:
    inputs = dict(row)
    inputs.pop("fiscal_tax_target", None)
    book = ledger(inputs)
    target = (
        _tax_target(
            inputs, book, sustained_deficit=sustained_deficit, repayment=repayment
        )
        if recurring_primary_deficit or repayment
        else None
    )
    if target is not None:
        inputs["fiscal_tax_target"] = target
    view = MappingProxyType(inputs)
    scores = dict(policy.evaluator(view, p))
    tax = view["budget_revenue_tax"]
    emergency = tax <= 0 or -view["available_money"] > tax * p.debt_limit
    eligible = []
    trace = []
    for c in policy.provider(view, p, MappingProxyType(scores)):
        if ranked_budget and c.field in RATIO_EXPENSE_COLUMNS:
            continue
        reason = _candidate_block_reason(
            c,
            view,
            book,
            blocked,
            p,
            tax=tax,
            emergency=emergency,
            target=target,
            headroom=headroom,
        )
        if not reason:
            eligible.append(c)
        trace.append({**asdict(c), "blocked": reason})
    selected = policy.selector(tuple(eligible))
    if selected is not None and selected not in eligible:
        raise ValueError("Selection outside guarded candidates")
    return {
        "scores": scores,
        "ledger": book,
        "candidates": trace,
        "choice": asdict(selected) if selected else None,
        "emergency": emergency,
    }


def enable(
    state: GameState, player: str, country: int, p: Profile, interval_days: int = 30
) -> None:
    if not isinstance(p, Profile):
        raise TypeError("Expected a validated pilot profile")
    if type(interval_days) is not int or interval_days < 1:
        raise ValueError("Expected positive day interval")
    registry = state.globals.get("sp2_controllers", {})
    if any(
        e["config"]["country_id"] == country and "pilot" in e for e in registry.values()
    ):
        raise ValueError("Country already managed")
    register_controller(
        state,
        Controller(
            player,
            country,
            "pilot",
            interval_days * DAY,
            state.time.total_minutes + interval_days * DAY,
        ),
    )
    state.globals["sp2_controllers"][player]["pilot"] = {
        "profile": asdict(p),
        "until": {},
        "changes": 0,
        "reviews": 0,
        "last_changed_minute": None,
    }


class _ControllerDict(TypedDict):
    player_id: str
    country_id: int
    objective: str
    interval_minutes: int
    next_minute: int
    decisions: int


class _ProfileDict(TypedDict):
    thrift: float
    social: float
    growth: float
    inertia: float
    step: float
    cooldown_days: int
    max_changes: int
    debt_limit: float
    surplus_buffer: float


def _collect_due_pilots(
    state: GameState, now: int
) -> list[tuple[str, dict[str, object], Controller]]:
    registry = cast(
        dict[str, dict[str, object]], state.globals.get("sp2_controllers", {})
    )
    grants = cast(dict[str, int], state.globals.get("sp2_controller_countries", {}))
    due_entries: list[tuple[str, dict[str, object], Controller]] = []
    for player, entry in sorted(registry.items()):
        if "pilot" not in entry:
            continue
        config = Controller(**cast(_ControllerDict, entry["config"]))
        if (
            now < config.next_minute
            or bool(entry["pending"])
            or grants.get(player) != config.country_id
        ):
            continue
        due_entries.append((player, entry, config))
    return due_entries


def _pilot_skip_reason(
    row: Mapping[str, object],
    data: dict[str, object],
    p: Profile,
    now: int,
    diag: dict[str, int],
) -> str | None:
    if not {"available_money", "budget_revenue_tax"}.issubset(row):
        data["suspended"] = "missing fiscal inputs"
        diag["skipped_missing_fiscal_inputs"] += 1
        return "missing_fiscal_inputs"
    if not row.get("activated", True):
        diag["skipped_inactive_country"] += 1
        return "inactive_country"
    if cast(int, data["changes"]) >= p.max_changes:
        last_changed = cast(int | None, data.get("last_changed_minute"))
        if last_changed is not None and now - last_changed < DAY * p.cooldown_days:
            diag["skipped_budget_exhausted"] += 1
            return "budget_exhausted"
        data["changes"] = 0
        diag["budget_refreshed"] += 1
    return None


def _record_pilot_outcome(
    state: GameState,
    player: str,
    config: Controller,
    data: dict[str, object],
    trace: dict[str, object],
    diag: dict[str, int],
    now: int,
) -> None:
    data["reviews"] = cast(int, data["reviews"]) + 1
    diag["reviews"] += 1
    for cand in cast(list[dict[str, object]], trace["candidates"]):
        if blocked_reason := cand.get("blocked"):
            key = _FISCAL_BLOCKED_REASON_KEYS.get(str(blocked_reason))
            if key is not None:
                diag[key] = diag.get(key, 0) + 1
    choice = cast(dict[str, object] | None, trace["choice"])
    data["last_skip"] = {"minute": now, "reason": "" if choice else "no_candidate"}
    diag["choice_queued" if choice else "no_choice"] += 1
    data["last"] = {
        **trace,
        "minute": now,
        "country": config.country_id,
        "result": None,
    }
    if choice is not None:
        field = cast(str, choice["field"])
        if field == PROGRAM_REVIEW:
            updates = cast(dict[str, float], choice["value"])
            queue_command(
                state, BudgetAction(player, config.country_id, tuple(updates.items()))
            )
        else:
            val = cast(float | bool, choice["value"])
            queue_command(state, DomesticAction(player, config.country_id, field, val))


def _review_one_pilot(
    state: GameState,
    player: str,
    entry: dict[str, object],
    config: Controller,
    *,
    now: int,
    managed: bool,
    policy: Policy,
    row_base: Mapping[str, object] | None,
    cereals_by_id: Mapping[int, float],
    tourism: Mapping[int, float],
    deficits: set[int],
    surpluses: Mapping[int, float],
    sustained_deficits: set[int],
    repayment_countries: set[int],
    months: Mapping[int, int],
    wartime: set[int],
    diag: dict[str, int],
) -> None:
    data = cast(dict[str, object], entry["pilot"])
    p = Profile(**cast(_ProfileDict, data["profile"]))
    if not authorized(state, config.player_id, config.country_id):
        raise PermissionError("Unauthorized controller")
    if managed and foreign_principal(state, config.country_id) != player:
        raise PermissionError("Unauthorized foreign administration")
    row: dict[str, float] = (
        {k: cast(float, v) for k, v in row_base.items()} if row_base is not None else {}
    )
    if (skip := _pilot_skip_reason(row, data, p, now, diag)) is not None:
        data["last_skip"] = {"minute": now, "reason": skip}
        return
    if config.country_id in cereals_by_id:
        row["cereals_taxes"] = cereals_by_id[config.country_id]
    if config.country_id in tourism:
        row["tourism_funding_basis"] = tourism[config.country_id]
    allocated = sum(
        row.get(k, 0.0) * (WEIGHTS[k] if "resource_demand_total" in row else 1.0)
        for k in RATIO_EXPENSE_COLUMNS
    )
    ceiling = cast(float, data.setdefault("allocation_ceiling", allocated))
    until = cast(dict[str, int], data["until"])
    blocked = {k for k, v in until.items() if v > now}
    ranked = (
        managed
        and "resource_demand_total" in row
        and all(key in row for key in RATIO_EXPENSE_COLUMNS)
    )
    trace = cast(
        dict[str, object],
        decide(
            row,
            p,
            blocked,
            policy,
            headroom=max(0.0, ceiling - allocated),
            recurring_primary_deficit=config.country_id in deficits,
            sustained_deficit=managed and config.country_id in sustained_deficits,
            repayment=managed and config.country_id in repayment_countries,
            ranked_budget=ranked,
        ),
    )
    annual = ranked and config.decisions % REVIEW_MONTHS == months[config.country_id]
    if ranked:
        plan = _program_review(
            row,
            trace,
            blocked,
            policy,
            annual=annual,
            at_war=config.country_id in wartime,
            surplus_buffer=p.surplus_buffer,
            minimum_surplus=surpluses.get(config.country_id),
            headroom=ceiling - allocated,
            sustained_deficit=config.country_id in sustained_deficits,
        )
        if plan is not None:
            if annual:
                diag["program_reviews"] = diag.get("program_reviews", 0) + 1
            trace["program_review"] = plan.reason
            if plan.changes:
                trace["choice"] = {
                    "goal": plan.reason,
                    "field": PROGRAM_REVIEW,
                    "value": dict(plan.changes),
                    "annual_change": plan.annual_change,
                }
    _record_pilot_outcome(state, player, config, data, trace, diag, now)


def review(state: GameState, policy: Policy = DEFAULT_POLICY) -> None:
    now = state.time.total_minutes
    due_entries = _collect_due_pilots(state, now)
    if not due_entries:
        return
    registry = cast(
        dict[str, dict[str, object]], state.globals.get("sp2_controllers", {})
    )
    diag = _fiscal_diagnostics(state)
    due_ids = [config.country_id for _, _, config in due_entries]
    countries_df = state.tables.get("sp2_countries")
    resources_df = state.tables.get("sp2_country_resources")
    country_rows_by_id: dict[int, dict[str, Any]] = (
        {
            int(row["id"]): row
            for row in countries_df.filter(pl.col("id").is_in(due_ids)).iter_rows(
                named=True
            )
        }
        if countries_df is not None and not countries_df.is_empty()
        else {}
    )
    cereals_by_id = (
        dict(resources_df.select("id", "cereals_taxes").iter_rows())
        if resources_df is not None
        and {"id", "cereals_taxes"} <= set(resources_df.columns)
        else {}
    )
    tourism = exposed_tourism(state.tables.get("sp2_territories"))
    deficits, surpluses, sustained_deficits, repayment_countries = _settlement_signals(
        state.tables.get("sp2_fiscal_history")
    )
    managed = state.globals.get("sp2_foreign_management") is True
    roster = (
        sorted(
            cast(_ControllerDict, e["config"])["country_id"] for e in registry.values()
        )
        if managed
        else []
    )
    months = {cid: i * REVIEW_MONTHS // len(roster) for i, cid in enumerate(roster)}
    wartime = (
        {a for a, _ in active_war_pairs(state.tables.get("sp2_wars"))}
        if managed
        else set()
    )
    for player, entry, config in due_entries:
        _review_one_pilot(
            state,
            player,
            entry,
            config,
            now=now,
            managed=managed,
            policy=policy,
            row_base=country_rows_by_id.get(config.country_id),
            cereals_by_id=cereals_by_id,
            tourism=tourism,
            deficits=deficits,
            surpluses=surpluses,
            sustained_deficits=sustained_deficits,
            repayment_countries=repayment_countries,
            months=months,
            wartime=wartime,
            diag=diag,
        )


def fiscal_wait_minutes(field: str, cooldown_days: int, *, accepted: bool) -> int:
    """Keep the receipt and checkpoint upper bound on the same retry schedule."""
    if field == INCOME_TAX:
        cooldown_days = max(cooldown_days, TAX_COOLDOWN_DAYS)
    return DAY * cooldown_days * (1 if accepted else 4)


def feedback(state: GameState) -> None:
    for result in state.globals.get("sp2_domestic_action_results", ()):
        entry = state.globals.get("sp2_controllers", {}).get(result["player_id"], {})
        data = entry.get("pilot")
        if not data or not (last := data.get("last")) or not last["choice"]:
            continue
        if (
            last["minute"] != state.time.total_minutes
            or last["choice"]["field"] != result["field"]
            or result["actor_country_id"] != last["country"]
        ):
            continue
        last["result"] = dict(result)
        accepted = result["accepted"]
        data["changes"] += int(accepted)
        if accepted:
            data["last_changed_minute"] = last["minute"]
        diag = _fiscal_diagnostics(state)
        diag["accepted" if accepted else "rejected"] += 1
        expires = last["minute"] + fiscal_wait_minutes(
            result["field"], data["profile"]["cooldown_days"], accepted=accepted
        )
        if result["field"] == PROGRAM_REVIEW:
            choice = last["choice"]
            for field in choice["value"]:
                data["until"][field] = expires
            if accepted:
                key = "program_" + choice["goal"]
                diag[key] = diag.get(key, 0) + 1
                diag["program_fields"] = diag.get("program_fields", 0) + len(
                    cast(dict[str, float], choice["value"])
                )
        else:
            data["until"][result["field"]] = expires
