"""Validated writes to existing country and resource policy fields."""

from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import authorized
from sp2.border_policy import change_border
from sp2.budget_effects import (
    PROGRAM_ORDER,
    BudgetDataError,
    program_approval,
    program_relations,
    relative_approval,
)
from sp2.funding import RATIO_EXPENSE_COLUMNS
from sp2.party_policy import change_party_status
from sp2.political_news import publish_martial_law
from sp2.political_stability import PoliticalPolicyError
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.transactions import atomic
from sp2.treasury import refresh_income_tax
from src.shared.actions import GameAction
from src.shared.state import GameState

PROGRAM_REVIEW = "program_review"
MINIMUM_WAGE_LOWER_CAP = 0.1
MINIMUM_WAGE_UPPER_CAP = 20.0
MINIMUM_WAGE_APPROVAL_RATIO = 0.25

BORDER_FLAGS = ("emigration_closed", "immigration_closed")
FLAGS = (
    "martial_law",
    "freedom_of_speech",
    "freedom_of_demonstration",
    "child_labor",
    *BORDER_FLAGS,
)
RATES = (*RATIO_EXPENSE_COLUMNS, "personal_income_tax", "global_tax_mod")
RESOURCE_FLAGS = tuple(f"{name}_gvt_ctrl" for name in SP2_RESOURCE_PREFIXES)
RESOURCE_RATES = tuple(f"{name}_taxes" for name in SP2_RESOURCE_PREFIXES)
RESOURCE_FIELDS = RESOURCE_FLAGS + RESOURCE_RATES


@dataclass
class DomesticAction(GameAction):
    actor_country_id: int
    field: str
    value: float | bool
    party_id: int | None = None


@dataclass
class BudgetAction(GameAction):
    actor_country_id: int
    changes: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class DomesticResult:
    accepted: bool
    reason: str


def _change_personal_tax(
    state: GameState, countries: pl.DataFrame, selected: pl.DataFrame, rate: float
) -> DomesticResult:
    old = selected["personal_income_tax"][0]
    if old is None or not 0.0 <= old <= 1.0:
        return DomesticResult(False, "Invalid current tax rate")
    if old == rate:
        return DomesticResult(True, "Unchanged")
    if {"gdp_value", "human_development", "budget_revenue_tax"}.issubset(
        countries.columns
    ):
        gdp = selected["gdp_value"][0]
        hdi = selected["human_development"][0]
        if (
            not isinstance(gdp, (int, float))
            or not isfinite(gdp)
            or gdp < 0
            or not isinstance(hdi, (int, float))
            or not 0.0 <= hdi <= 1.0
        ):
            return DomesticResult(False, "Invalid income tax base")
    match = pl.col("id") == selected["id"][0]
    updates = [
        pl.when(match)
        .then(pl.lit(rate, dtype=countries.schema["personal_income_tax"]))
        .otherwise(pl.col("personal_income_tax"))
        .alias("personal_income_tax")
    ]
    if "gvt_approval" in countries:
        delta = pl.lit(old - rate, dtype=pl.Float32)
        weight = pl.lit(0.5 if old > rate else 1.75, dtype=pl.Float32)
        try:
            updates.append(relative_approval(selected, delta * weight))
        except BudgetDataError as exc:
            return DomesticResult(False, str(exc))
    updated = refresh_income_tax(countries.with_columns(updates), match)
    state.update_table("sp2_countries", updated)
    return DomesticResult(True, "Applied")


def _change_minimum_wage(
    state: GameState, countries: pl.DataFrame, selected: pl.DataFrame, wage: float
) -> DomesticResult:
    """SDK sp2_constants.h:810,1298-1299: minimum wage bounded [0.1, 20.0] with 0.25 approval sensitivity."""
    raw_old = cast(object, selected["minimum_wage"][0])
    if (
        not isinstance(raw_old, (int, float))
        or isinstance(raw_old, bool)
        or not MINIMUM_WAGE_LOWER_CAP <= float(raw_old) <= MINIMUM_WAGE_UPPER_CAP
    ):
        return DomesticResult(False, "Invalid current minimum wage")
    old = float(raw_old)
    if old == wage:
        return DomesticResult(True, "Unchanged")
    actor_id = int(cast(int, selected["id"][0]))
    match = pl.col("id") == actor_id
    dtype = countries.schema["minimum_wage"]
    updates = [
        pl.when(match)
        .then(pl.lit(wage, dtype=dtype))
        .otherwise(pl.col("minimum_wage"))
        .alias("minimum_wage")
    ]
    if "gvt_approval" in countries.columns:
        rel_change = ((wage - old) / old) * MINIMUM_WAGE_APPROVAL_RATIO
        delta = pl.lit(rel_change, dtype=pl.Float32)
        try:
            updates.append(relative_approval(selected, delta))
        except BudgetDataError as exc:
            return DomesticResult(False, str(exc))
    state.update_table("sp2_countries", countries.with_columns(updates))
    return DomesticResult(True, "Applied")


@atomic
def execute_domestic(state: GameState, action: DomesticAction) -> DomesticResult:
    return _apply_domestic(state, action)


def _validate_policy_value(
    field: str, value: float | bool
) -> tuple[bool, float | bool, str]:
    allowed = (
        *FLAGS,
        *RATES,
        *RESOURCE_FIELDS,
        "interest_level",
        "minimum_wage",
        "party_banned",
    )
    if field not in allowed:
        return False, value, "Unsupported policy"
    if field in (*FLAGS, *RESOURCE_FLAGS, "party_banned"):
        if type(value) is not bool:
            return False, value, "Boolean required"
        return True, value, ""
    if field == "minimum_wage":
        if (
            type(value) not in (int, float)
            or not isfinite(value)
            or not MINIMUM_WAGE_LOWER_CAP <= float(value) <= MINIMUM_WAGE_UPPER_CAP
        ):
            return False, value, "Minimum wage outside [0.1, 20.0]"
        return True, float(value), ""
    if type(value) not in (int, float) or not 0 <= value <= 1:
        return False, value, "Rate outside [0, 1]"
    return True, float(value), ""


def _apply_party_policy(
    state: GameState, actor: int, party_id: int | None, banned: bool
) -> DomesticResult:
    if type(party_id) is not int or not 0 < party_id < 2**31:
        return DomesticResult(False, "Invalid party")
    countries = state.tables["sp2_countries"]
    row = countries.filter(pl.col("id") == actor).row(0, named=True)
    try:
        if not change_party_status(state, row, party_id, banned):
            return DomesticResult(True, "Unchanged")
    except PoliticalPolicyError as exc:
        return DomesticResult(False, str(exc))
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(pl.col("id") == actor)
            .then(pl.lit(cast(float, row[key])))
            .otherwise(pl.col(key))
            .cast(countries.schema[key])
            .alias(key)
            for key in ("gvt_approval", "gvt_stability")
        ),
    )
    return DomesticResult(True, "Party status applied")


def _apply_ratio_side_effects(
    state: GameState,
    frame: pl.DataFrame,
    selected: pl.DataFrame,
    actor: int,
    field: str,
    value: float,
    dtype: pl.DataType,
    updates: list[pl.Expr],
) -> DomesticResult | None:
    raw_old = cast(object, selected[field][0])
    if (
        not isinstance(raw_old, (int, float))
        or isinstance(raw_old, bool)
        or not 0 <= float(raw_old) <= 1
    ):
        return DomesticResult(False, "Invalid current allocation")
    if "activated" in selected and selected["activated"][0] is not True:
        return DomesticResult(False, "Inactive country")
    # A repeated command must not accumulate effects in a narrower column.
    cast_val = float(cast(float, pl.Series([value], dtype=dtype)[0]))
    delta = cast_val - float(raw_old)
    if not delta:
        return DomesticResult(True, "Unchanged")
    try:
        approval = program_approval(selected, field, delta)
        pairs = program_relations(
            frame, state.tables.get("sp2_relations"), actor, field, delta
        )
    except BudgetDataError as exc:
        return DomesticResult(False, str(exc))
    if approval is not None:
        updates.append(approval)
    if pairs is not None:
        state.update_table("sp2_relations", pairs)
    return None


def _apply_martial_law_effects(
    state: GameState,
    frame: pl.DataFrame,
    selected: pl.DataFrame,
    actor: int,
    match: pl.Expr,
    value: bool,
    updates: list[pl.Expr],
) -> tuple[bool, str]:
    raw_old = cast(object, selected["martial_law"][0])
    stability = frame.schema.get("gvt_stability")
    raw_stab = (
        cast(object, selected["gvt_stability"][0]) if stability is not None else None
    )
    if (
        not isinstance(raw_old, bool)
        or stability is None
        or not stability.is_float()
        or not isinstance(raw_stab, (int, float))
        or isinstance(raw_stab, bool)
        or not 0 <= float(raw_stab) <= 1
    ):
        return False, "Incomplete martial law data"
    if raw_old == value:
        return True, "Applied"
    capital = selected["capital_id"].item() if "capital_id" in selected else None
    reason = publish_martial_law(state, actor, value, capital)
    updates.append(
        pl.when(match)
        .then((pl.col("gvt_stability") + (0.04 if value else -0.04)).clip(0, 1))
        .otherwise(pl.col("gvt_stability"))
        .cast(stability)
        .alias("gvt_stability")
    )
    return True, reason


def _apply_table_policy(
    state: GameState,
    table: str,
    frame: pl.DataFrame,
    selected: pl.DataFrame,
    actor: int,
    field: str,
    value: float | bool,
) -> DomesticResult:
    dtype = frame.schema[field]
    if field in BORDER_FLAGS and isinstance(value, bool):
        try:
            return DomesticResult(True, change_border(state, selected, field, value))
        except PoliticalPolicyError as exc:
            return DomesticResult(False, str(exc))
    if not (dtype == pl.Boolean if isinstance(value, bool) else dtype.is_float()):
        return DomesticResult(False, "Incompatible policy column")
    if field == "personal_income_tax" and isinstance(value, float):
        return _change_personal_tax(state, frame, selected, value)
    if field == "minimum_wage" and isinstance(value, float):
        return _change_minimum_wage(state, frame, selected, value)

    match = pl.col("id") == actor
    change = pl.when(match).then(pl.lit(value, dtype=dtype)).otherwise(pl.col(field))
    updates = [change.alias(field)]
    if field in RATIO_EXPENSE_COLUMNS and isinstance(value, float):
        early = _apply_ratio_side_effects(
            state, frame, selected, actor, field, value, dtype, updates
        )
        if early is not None:
            return early
    reason = "Applied"
    if field == "martial_law" and isinstance(value, bool):
        ok, reason = _apply_martial_law_effects(
            state, frame, selected, actor, match, value, updates
        )
        if not ok:
            return DomesticResult(False, reason)
    state.update_table(table, frame.with_columns(updates))
    return DomesticResult(True, reason)


def _apply_domestic(state: GameState, action: DomesticAction) -> DomesticResult:
    actor, field = action.actor_country_id, action.field
    if not authorized(state, action.player_id, actor):
        return DomesticResult(False, "Unauthorized actor")
    valid, value, err = _validate_policy_value(field, action.value)
    if not valid:
        return DomesticResult(False, err)
    if field == "party_banned" and isinstance(value, bool):
        return _apply_party_policy(state, actor, action.party_id, value)
    if action.party_id is not None:
        return DomesticResult(False, "Unexpected party")

    table = "sp2_country_resources" if field in RESOURCE_FIELDS else "sp2_countries"
    frame = state.tables.get(table)
    if frame is None or not {"id", field}.issubset(frame.columns):
        return DomesticResult(False, "Policy unavailable")
    selected = frame.filter(pl.col("id") == actor)
    if selected.height != 1:
        return DomesticResult(False, "Missing or ambiguous row")
    return _apply_table_policy(state, table, frame, selected, actor, field, value)


@atomic
def execute_budget(state: GameState, action: BudgetAction) -> DomesticResult:
    """A single Apply must never settle a partially accepted budget."""
    allowed = ("personal_income_tax", "interest_level", *PROGRAM_ORDER)
    changes = action.changes
    if not isinstance(changes, tuple) or not 1 <= len(changes) <= len(allowed):
        return DomesticResult(False, "Invalid budget changes")
    edits = {}
    for entry in changes:
        if not isinstance(entry, tuple) or len(entry) != 2:
            return DomesticResult(False, "Invalid budget entry")
        field, value = entry
        if not isinstance(field, str) or field not in allowed or field in edits:
            return DomesticResult(False, "Duplicate or unsupported budget field")
        edits[field] = value
    for field in allowed:
        if field not in edits:
            continue
        # The outer transaction owns the rollback for all programs.
        result = _apply_domestic(
            state,
            DomesticAction(
                action.player_id, action.actor_country_id, field, edits[field]
            ),
        )
        if not result.accepted:
            return result
    return DomesticResult(True, "Applied")


def dispatch_domestic(state: GameState) -> None:
    results = []
    for action in state.current_actions or ():
        if isinstance(action, DomesticAction):
            result = execute_domestic(state, action)
            field = action.field
        elif isinstance(action, BudgetAction):
            result = execute_budget(state, action)
            field = PROGRAM_REVIEW
        else:
            continue
        results.append(
            {
                "accepted": result.accepted,
                "reason": result.reason,
                "player_id": action.player_id,
                "actor_country_id": action.actor_country_id,
                "field": field,
            }
        )
    state.globals["sp2_domestic_action_results"] = results
