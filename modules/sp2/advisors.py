"""Player Advisor settings, confirmation plans, and automated delegation (SDK GAdvisor).

Verified against SDK 1.5.7:
- Server/Source/sp2_advisor.cpp (EAdvisorStatus: Manual / Automatic / Confirmation across
  politics, military, economy; pending plan queue accept/cancel).
- Server/Source/sp2_advisor_event_handler.cpp (GUpdateAdvisorSettings, GSendPlan,
  EAdvisorObjectives::TooManyMilitaryUnits -> ParkUnits).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import authorized
from sp2.domestic import DomesticAction, execute_domestic
from sp2.domestic_ai import plan_civil_liberties, plan_martial_law
from sp2.systems.sp2_diplomacy import active_war_pairs
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import STATUS_FORTIFIED, STATUS_READY
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GameState

ADVISOR_DOMAINS: tuple[str, ...] = ("politics", "military", "economy")
ADVISOR_MODES: tuple[str, ...] = ("manual", "automatic", "confirmation")
SETTINGS_KEY = "sp2_advisor_settings"
PLANS_KEY = "sp2_advisor_plans"
HISTORY_KEY = "sp2_advisor_history"
NEXT_PLAN_ID_KEY = "sp2_advisor_next_plan_id"
REVIEW_CLOCK_KEY = "sp2_next_advisor_review"
ADVISOR_REVIEW_MINUTES = 14 * 1440


@dataclass
class AdvisorSettingsAction(GameAction):
    actor_country_id: int
    politics: str = "manual"
    military: str = "manual"
    economy: str = "manual"


@dataclass
class AdvisorPlanDecisionAction(GameAction):
    actor_country_id: int
    plan_id: int
    accept: bool


@dataclass(frozen=True)
class AdvisorResult:
    accepted: bool
    reason: str


def current_advisor_settings(state_globals: Mapping[str, object]) -> dict[str, str]:
    """Return normalized per-domain advisor settings defaulting to manual."""
    raw = state_globals.get(SETTINGS_KEY)
    if not isinstance(raw, Mapping):
        return dict.fromkeys(ADVISOR_DOMAINS, "manual")
    return {
        domain: str(raw[domain])
        if isinstance(raw.get(domain), str) and str(raw[domain]) in ADVISOR_MODES
        else "manual"
        for domain in ADVISOR_DOMAINS
    }


def pending_advisor_plans(
    state_globals: Mapping[str, object],
) -> list[dict[str, object]]:
    """Return pending confirmation plans awaiting player accept/reject."""
    raw = state_globals.get(PLANS_KEY)
    if not isinstance(raw, list):
        return []
    return [dict(item) for item in raw if isinstance(item, dict)]


@atomic
def execute_advisor_settings(
    state: GameState, action: AdvisorSettingsAction
) -> AdvisorResult:
    """SDK GUpdateAdvisorSettings: validate and persist player advisor delegation modes."""
    if not authorized(state, action.player_id, action.actor_country_id):
        return AdvisorResult(False, "Unauthorized actor")
    values = {
        "politics": action.politics,
        "military": action.military,
        "economy": action.economy,
    }
    for domain, mode in values.items():
        if type(mode) is not str or mode not in ADVISOR_MODES:
            return AdvisorResult(False, f"Invalid {domain} advisor mode")
    state.globals[SETTINGS_KEY] = values
    # Clear pending confirmation plans for domains switched back to manual.
    plans = [
        p
        for p in pending_advisor_plans(state.globals)
        if values.get(str(p.get("domain", ""))) == "confirmation"
    ]
    state.globals[PLANS_KEY] = plans
    return AdvisorResult(True, "Advisor settings updated")


def _execute_plan_payload(
    state: GameState, player_id: str, actor: int, plan: Mapping[str, object]
) -> tuple[bool, str]:
    kind = str(plan.get("kind", ""))
    if kind == "domestic":
        field = str(plan.get("field", ""))
        raw_val = plan.get("value")
        if not isinstance(raw_val, (bool, int, float)):
            return False, "Invalid domestic plan payload"
        val: bool | float = raw_val if isinstance(raw_val, bool) else float(raw_val)
        res = execute_domestic(state, DomesticAction(player_id, actor, field, val))
        return res.accepted, res.reason
    if kind == "park_idle_units":
        group_ids = [
            int(g)
            for g in cast(list[int], plan.get("group_ids") or [])
            if type(g) is int and g > 0
        ]
        parked = 0
        for gid in group_ids:
            mres = execute_military_action(
                state,
                SP2MilitaryAction(player_id, "park_group", actor, group_id=gid),
            )
            if mres.accepted:
                parked += 1
        return parked > 0, f"Parked {parked} group(s)"
    return False, "Unsupported advisor plan"


@atomic
def execute_advisor_plan_decision(
    state: GameState, action: AdvisorPlanDecisionAction
) -> AdvisorResult:
    """SDK GAdvisorEventHandler::HandleAdvisorAnswer: accept or reject a pending plan."""
    if not authorized(state, action.player_id, action.actor_country_id):
        return AdvisorResult(False, "Unauthorized actor")
    if type(action.plan_id) is not int or action.plan_id <= 0:
        return AdvisorResult(False, "Invalid advisor plan ID")
    if type(action.accept) is not bool:
        return AdvisorResult(False, "Invalid advisor decision")

    plans = pending_advisor_plans(state.globals)
    match = next((p for p in plans if p.get("plan_id") == action.plan_id), None)
    if match is None or match.get("country_id") != action.actor_country_id:
        return AdvisorResult(False, "Advisor plan not found")

    remaining = [p for p in plans if p.get("plan_id") != action.plan_id]
    state.globals[PLANS_KEY] = remaining
    if not action.accept:
        return AdvisorResult(True, "Advisor plan rejected")
    ok, reason = _execute_plan_payload(
        state, action.player_id, action.actor_country_id, match
    )
    if not ok:
        return AdvisorResult(False, reason)
    history = list(cast(list[dict[str, object]], state.globals.get(HISTORY_KEY, [])))
    history.append(
        {
            "minute": state.time.total_minutes,
            "domain": match["domain"],
            "summary": match["summary"],
            "mode": "confirmation",
        }
    )
    state.globals[HISTORY_KEY] = history[-50:]
    return AdvisorResult(True, f"Advisor plan executed: {reason}")


def _recommend_politics(
    player_id: str, actor: int, row: Mapping[str, object]
) -> dict[str, object] | None:
    order = plan_martial_law(player_id, actor, row) or plan_civil_liberties(
        player_id, actor, row
    )
    if order is None:
        return None
    verb = "Enable" if order.value else "Disable"
    label = order.field.replace("_", " ")
    return {
        "domain": "politics",
        "objective": f"politics:{order.field}",
        "kind": "domestic",
        "field": order.field,
        "value": order.value,
        "summary": f"{verb} {label}",
    }


def _recommend_economy(row: Mapping[str, object]) -> dict[str, object] | None:
    rev = row.get("budget_revenues")
    exp = row.get("budget_expenses")
    tax = row.get("personal_income_tax")
    if (
        not isinstance(rev, (int, float))
        or isinstance(rev, bool)
        or not isinstance(exp, (int, float))
        or isinstance(exp, bool)
        or not isinstance(tax, (int, float))
        or isinstance(tax, bool)
    ):
        return None
    rev_f, exp_f, tax_f = float(rev), float(exp), float(tax)
    if not (isfinite(rev_f) and isfinite(exp_f) and isfinite(tax_f)):
        return None
    if rev_f > 0.0 and exp_f > rev_f * 1.15 and tax_f < 0.65:
        target = min(0.70, round(tax_f + 0.05, 4))
        return {
            "domain": "economy",
            "objective": "economy:raise_income_tax",
            "kind": "domestic",
            "field": "personal_income_tax",
            "value": target,
            "summary": f"Raise personal income tax to {target:.0%}",
        }
    if rev_f > 0.0 and rev_f > exp_f * 1.25 and tax_f > 0.15:
        target = max(0.10, round(tax_f - 0.03, 4))
        return {
            "domain": "economy",
            "objective": "economy:lower_income_tax",
            "kind": "domestic",
            "field": "personal_income_tax",
            "value": target,
            "summary": f"Lower personal income tax to {target:.0%}",
        }
    return None


def _recommend_military(
    state: GameState, actor: int, row: Mapping[str, object]
) -> dict[str, object] | None:
    """SDK EAdvisorObjectives::TooManyMilitaryUnits -> ParkUnits during peacetime."""
    if any(me == actor for me, _ in active_war_pairs(state.tables.get("sp2_wars"))):
        return None
    rev = row.get("budget_revenues")
    upk = row.get("budget_expense_unit_upkeep")
    if (
        not isinstance(rev, (int, float))
        or isinstance(rev, bool)
        or not isinstance(upk, (int, float))
        or isinstance(upk, bool)
    ):
        return None
    if float(rev) <= 0.0 or float(upk) <= float(rev) * 0.50:
        return None
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or not {"group_id", "owner_id", "status"} <= set(groups.columns):
        return None
    idle = groups.filter(
        (pl.col("owner_id") == actor)
        & pl.col("status").is_in([STATUS_READY, STATUS_FORTIFIED])
    ).sort("group_id")
    if idle.is_empty():
        return None
    gids = [int(g) for g in cast(list[int], idle["group_id"].to_list())[:5]]
    return {
        "domain": "military",
        "objective": "military:too_many_units_park",
        "kind": "park_idle_units",
        "group_ids": gids,
        "summary": f"Park {len(gids)} peacetime unit group(s) to cut upkeep",
    }


def _apply_or_queue_recommendation(
    state: GameState,
    player_id: str,
    actor: int,
    mode: str,
    rec: dict[str, object],
    plans: list[dict[str, object]],
) -> bool:
    if mode == "automatic":
        ok, _reason = _execute_plan_payload(state, player_id, actor, rec)
        if not ok:
            return False
        history = list(
            cast(list[dict[str, object]], state.globals.get(HISTORY_KEY, []))
        )
        history.append(
            {
                "minute": state.time.total_minutes,
                "domain": rec["domain"],
                "summary": rec["summary"],
                "mode": "automatic",
            }
        )
        state.globals[HISTORY_KEY] = history[-50:]
        return True
    if mode == "confirmation":
        if any(p.get("objective") == rec["objective"] for p in plans):
            return False
        next_id = int(cast(int, state.globals.get(NEXT_PLAN_ID_KEY, 1)))
        state.globals[NEXT_PLAN_ID_KEY] = next_id + 1
        plans.append({**rec, "plan_id": next_id, "country_id": actor})
        return True
    return False


def review_player_advisors(state: GameState) -> int:
    """Evaluate active player advisor domains (automatic execution or confirmation queue)."""
    settings = current_advisor_settings(state.globals)
    if all(mode == "manual" for mode in settings.values()):
        return 0
    player_id = state.globals.get("sp2_player_id")
    actor = state.globals.get("sp2_player_country_id")
    if (
        not isinstance(player_id, str)
        or type(actor) is not int
        or not authorized(state, player_id, actor)
    ):
        return 0
    now = state.time.total_minutes
    due = state.globals.get(REVIEW_CLOCK_KEY)
    if type(due) is int and now < due:
        return 0
    state.globals[REVIEW_CLOCK_KEY] = now + ADVISOR_REVIEW_MINUTES

    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return 0
    selected = countries.filter(pl.col("id") == actor)
    if selected.height != 1:
        return 0
    row = selected.row(0, named=True)
    plans = pending_advisor_plans(state.globals)
    handled = 0

    candidates: tuple[tuple[str, dict[str, object] | None], ...] = (
        (
            "politics",
            _recommend_politics(player_id, actor, row)
            if settings["politics"] != "manual"
            else None,
        ),
        (
            "economy",
            _recommend_economy(row) if settings["economy"] != "manual" else None,
        ),
        (
            "military",
            _recommend_military(state, actor, row)
            if settings["military"] != "manual"
            else None,
        ),
    )
    for domain, rec in candidates:
        if rec is not None and _apply_or_queue_recommendation(
            state, player_id, actor, settings[domain], rec, plans
        ):
            handled += 1

    state.globals[PLANS_KEY] = plans[-12:]
    return handled
