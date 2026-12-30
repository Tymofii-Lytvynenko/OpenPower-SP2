"""Autonomous domestic politics, border control, diplomatic pressure, and buyback AI.

Verified against SDK 1.5.7 Server/Source:
- sp2_declare_martial_law.cpp (GDeclareMartialLaw)
- sp2_emigration_immigration.cpp (border closure / reopening)
- sp2_apply_pressure.cpp L13-118 (GApplyPressure -> sponsor_treaty on inactive treaties)
- sp2_legal_freedom_demonstration.cpp / sp2_illegal_freedom_demonstration.cpp
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.domestic import DomesticAction, execute_domestic
from sp2.economy_orders import TradeAction, execute_economy
from sp2.systems.sp2_diplomacy import (
    TREATY_FREE_REGION,
    TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
    TREATY_WAR,
    SP2DiplomaticAction,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.treasury import balance_field
from src.shared.state import GameState

DOMESTIC_REVIEW_MINUTES = 30 * 1440
DOMESTIC_CLOCK_KEY = "sp2_next_domestic_ai_review"
RELATIONS_DISLIKE = -25.0
RELATIONS_LIKE = 25.0
RELATIONS_GOOD = 40.0
BUYBACK_CASH_RESERVE = 500_000_000.0
BUYBACK_BASE_PRICE = 150_000_000.0
_AUTOCRACY_TYPES = frozenset({5, 6, 7})
_DEMOCRACY_TYPES = frozenset({8, 9})


def _fval(row: Mapping[str, object], key: str, default: float) -> float:
    raw = row.get(key)
    if type(raw) not in (int, float):
        return default
    val = float(cast(int | float, raw))
    return val if isfinite(val) else default


def plan_martial_law(
    principal: str, actor: int, row: Mapping[str, object]
) -> DomesticAction | None:
    """SDK GDeclareMartialLaw + recovery lift when crisis passes."""
    if "martial_law" not in row or row["martial_law"] is None:
        return None
    active = bool(row["martial_law"])
    stab = _fval(row, "gvt_stability", 0.5)
    appr = _fval(row, "gvt_approval", 0.5)
    if not active and stab < 0.30 and appr < 0.35:
        return DomesticAction(principal, actor, "martial_law", True)
    if active and stab >= 0.65 and appr >= 0.55:
        return DomesticAction(principal, actor, "martial_law", False)
    return None


def plan_border_policy(
    principal: str, actor: int, row: Mapping[str, object]
) -> DomesticAction | None:
    """SDK sp2_emigration_immigration.cpp: curb mass outflow or job-market strain."""
    stab = _fval(row, "gvt_stability", 0.5)
    if "emigration_closed" in row and row["emigration_closed"] is not None:
        emig_closed = bool(row["emigration_closed"])
        emig = _fval(row, "emigration_level", 0.0)
        if not emig_closed and emig > 0.04 and stab < 0.50:
            return DomesticAction(principal, actor, "emigration_closed", True)
        if emig_closed and emig < 0.015 and stab >= 0.60:
            return DomesticAction(principal, actor, "emigration_closed", False)
    if "immigration_closed" in row and row["immigration_closed"] is not None:
        immig_closed = bool(row["immigration_closed"])
        immig = _fval(row, "immigration_level", 0.0)
        unemp = _fval(row, "pop_15_65_unemployed", 0.0)
        if not immig_closed and immig > 0.05 and unemp > 0.25:
            return DomesticAction(principal, actor, "immigration_closed", True)
        if immig_closed and unemp < 0.12:
            return DomesticAction(principal, actor, "immigration_closed", False)
    return None


def plan_civil_liberties(
    principal: str, actor: int, row: Mapping[str, object]
) -> DomesticAction | None:
    """Adjust speech/demonstration freedoms according to regime type and stability."""
    gvt = int(cast(int, row.get("gvt_type") or 0))
    stab = _fval(row, "gvt_stability", 0.5)
    appr = _fval(row, "gvt_approval", 0.5)
    if gvt in _DEMOCRACY_TYPES and stab >= 0.70 and appr < 0.45:
        for field in ("freedom_of_speech", "freedom_of_demonstration"):
            if row.get(field) is False:
                return DomesticAction(principal, actor, field, True)
    if gvt in _AUTOCRACY_TYPES and stab < 0.35:
        for field in ("freedom_of_demonstration", "freedom_of_speech"):
            if row.get(field) is True:
                return DomesticAction(principal, actor, field, False)
    return None


def _avg_relation(
    rels: Mapping[tuple[int, int], float], actor: int, members: list[int]
) -> float:
    if not members:
        return 0.0
    return sum(rels.get((actor, m), 0.0) for m in members) / float(len(members))


def plan_diplomatic_pressure(
    principal: str,
    actor: int,
    treaties: pl.DataFrame | None,
    rels: Mapping[tuple[int, int], float],
) -> SP2DiplomaticAction | None:
    """SDK GApplyPressure (sp2_apply_pressure.cpp:13-118): sponsor pending treaties."""
    if treaties is None or treaties.is_empty():
        return None
    required = {
        "treaty_id",
        "treaty_type",
        "is_active",
        "side_a_active",
        "side_b_active",
        "pressure_members",
    }
    if not required <= set(treaties.columns):
        return None
    pending = treaties.filter(~pl.col("is_active")).sort("treaty_id")
    for row in pending.iter_rows(named=True):
        if bool(cast(bool, row.get("is_private", False))):
            continue
        side_a = [int(x) for x in cast(list[int], row.get("side_a_active") or ())]
        side_b = [int(x) for x in cast(list[int], row.get("side_b_active") or ())]
        pressure = [int(x) for x in cast(list[int], row.get("pressure_members") or ())]
        if actor in side_a or actor in side_b or actor in pressure:
            continue
        kind = int(cast(int, row["treaty_type"]))
        tid = int(cast(int, row["treaty_id"]))
        rel_a = _avg_relation(rels, actor, side_a)
        rel_b = _avg_relation(rels, actor, side_b)
        if kind == TREATY_WAR and side_b and rel_b < RELATIONS_DISLIKE:
            return SP2DiplomaticAction(
                principal, "sponsor_treaty", actor, treaty_id=tid
            )
        if (
            kind == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL
            and rel_a > RELATIONS_LIKE
            and rel_b < RELATIONS_DISLIKE
        ):
            return SP2DiplomaticAction(
                principal, "sponsor_treaty", actor, treaty_id=tid
            )
        if (
            kind == TREATY_FREE_REGION
            and rel_a > RELATIONS_GOOD
            and rel_b > RELATIONS_GOOD
        ):
            return SP2DiplomaticAction(
                principal, "sponsor_treaty", actor, treaty_id=tid
            )
    return None


def plan_region_buyback(
    principal: str,
    actor: int,
    cash: float,
    territories: pl.DataFrame | None,
    rels: Mapping[tuple[int, int], float],
    war_pairs: set[tuple[int, int]],
) -> TradeAction | None:
    """Propose peaceful bilateral cash-for-region buyback of a lost core region."""
    if cash < BUYBACK_CASH_RESERVE or territories is None:
        return None
    if not {"id", "country_id", "military_owner_id", "original_owner_id"} <= set(
        territories.columns
    ):
        return None
    lost = territories.filter(
        (pl.col("original_owner_id") == actor)
        & (pl.col("country_id") != actor)
        & (pl.col("country_id") == pl.col("military_owner_id"))
        & (pl.col("country_id") > 0)
    ).sort("id")
    for row in lost.iter_rows(named=True):
        holder = int(cast(int, row["country_id"]))
        rid = int(cast(int, row["id"]))
        if (actor, holder) in war_pairs or rels.get((actor, holder), 0.0) < 10.0:
            continue
        offer = min(cash * 0.25, BUYBACK_BASE_PRICE)
        return TradeAction(
            principal,
            actor,
            "propose_trade",
            target_country_id=holder,
            give_cash=round(offer, 2),
            request_regions=(rid,),
        )
    return None


def _relations_map(state: GameState) -> dict[tuple[int, int], float]:
    relations = state.tables.get("sp2_relations")
    if relations is None or relations.is_empty():
        return {}
    if not {"country_a", "country_b", "relation"} <= set(relations.columns):
        return {}
    out: dict[tuple[int, int], float] = {}
    for a, b, val in cast(
        list[tuple[int, int, float | None]],
        relations.select("country_a", "country_b", "relation").iter_rows(),
    ):
        if val is not None and isfinite(val):
            out[(a, b)] = float(val)
            out[(b, a)] = float(val)
    return out


def _execute_country_domestic_ai(
    state: GameState,
    principal: str,
    cid: int,
    row: Mapping[str, object],
    bal: str | None,
    rels: Mapping[tuple[int, int], float],
    war_pairs: set[tuple[int, int]],
) -> int:
    applied = 0
    for planner in (plan_martial_law, plan_border_policy, plan_civil_liberties):
        order = planner(principal, cid, row)
        if order is not None and execute_domestic(state, order).accepted:
            applied += 1
            break
    pressure = plan_diplomatic_pressure(
        principal, cid, state.tables.get("sp2_treaties"), rels
    )
    if pressure is not None and execute_diplomatic_action(state, pressure).accepted:
        applied += 1
    if not any(me == cid for me, _ in war_pairs):
        cash = _fval(row, bal, 0.0) if bal else 0.0
        buyback = plan_region_buyback(
            principal, cid, cash, state.tables.get("sp2_territories"), rels, war_pairs
        )
        if buyback is not None and execute_economy(state, buyback).accepted:
            applied += 1
    return applied


def review_domestic_ai(state: GameState) -> int:
    """Run periodic opt-in foreign domestic politics, border, pressure, and buyback AI."""
    if state.globals.get("sp2_foreign_management") is not True:
        return 0
    now = state.time.total_minutes
    due = state.globals.get(DOMESTIC_CLOCK_KEY)
    if type(due) is int and now < due:
        return 0
    state.globals[DOMESTIC_CLOCK_KEY] = now + DOMESTIC_REVIEW_MINUTES

    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return 0
    bal = balance_field(countries.columns)
    rels = _relations_map(state)
    war_pairs = active_war_pairs(state.tables.get("sp2_wars"))
    total = 0

    for row in countries.sort("id").iter_rows(named=True):
        if row.get("activated") is False:
            continue
        cid = int(cast(int, row["id"]))
        principal = foreign_principal(state, cid)
        if principal is None:
            continue
        total += _execute_country_domestic_ai(
            state, principal, cid, row, bal, rels, war_pairs
        )
    return total
