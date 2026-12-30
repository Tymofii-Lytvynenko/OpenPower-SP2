"""Foreign development partnerships for opt-in Free Play administrations."""

from dataclasses import replace
from math import isfinite

import polars as pl
from sp2.authority import authorized, foreign_principal
from sp2.country_labels import country_label
from sp2.country_management import DEVELOPMENT_INTERVAL
from sp2.diplomatic_pilot import (
    DiplomaticContext,
    Row,
    build_diplomatic_context,
    decide_diplomatic,
    diplomatic_profile,
)
from sp2.systems.sp2_diplomacy import (
    TREATY_HUMAN_DEV_COLLAB,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.systems.sp2_politics_system import human_development_factor
from sp2.transactions import atomic
from sp2.treaty_finance import bilateral_fees, proposal_budgets
from sp2.treaty_responses import cooperative_response
from src.shared.state import GameState

# SDK 1.5.7 sp2_join_friendly_treaty.cpp:219–235,307–332 and sp2_constants.h:782.
_GOOD_RELATIONS = 20.0
_REQUIRED = ("human_development", "gvt_stability", "available_money", "budget_revenue_tax")


def _eligible(row: Row) -> bool:
    return (
        row.get("activated") is True
        and type(row.get("gvt_type")) is int and row["gvt_type"] > 1
        and all(type(row.get(k)) in (int, float) and isfinite(row[k]) for k in _REQUIRED)
        and 0 <= row["human_development"] <= 1
        and 0 <= row["gvt_stability"] <= 1
    )


def _can_fund(
    sponsor: int, partner: int, countries: dict[int, Row],
    budgets: dict[int, tuple[float, float]], player: int,
) -> bool:
    # An AI must be able to meet its own annual dues from recurring income.
    # A human can choose to accept an obligation even in a deficit.
    fees = bilateral_fees({cid: countries[cid].get("economic_strength") for cid in (sponsor, partner)})
    return bool(fees) and all(
        cid == player or (cid in budgets and budgets[cid][0] >= budgets[cid][1] + charge)
        for cid, charge in fees.items()
    )


def _partnerships(treaties: pl.DataFrame) -> tuple[tuple[Row, ...], set[int]]:
    # The global development organizations already include most countries.
    # Limit bilateral sponsorship separately and retain even declined pairs.
    rows = []
    busy: set[int] = set()
    for row in treaties.filter(pl.col("treaty_type") == TREATY_HUMAN_DEV_COLLAB).iter_rows(named=True):
        original = row.get("side_a_originals") or ()
        if len(original) != 2 or row.get("side_b_originals"):
            continue
        rows.append(row)
        if row.get("side_a_pending"):
            busy.update(original)
        elif row["is_active"]:
            busy.add(original[0])
    return tuple(rows), busy


@atomic
def _invite(
    state: GameState, principal: str, sponsor: int, recipient: DiplomaticContext
) -> SP2DiplomaticActionResult:
    partner = recipient.country_id
    offer = SP2DiplomaticAction(
        principal, "create_treaty", sponsor, treaty_type=TREATY_HUMAN_DEV_COLLAB,
        name=f"Human development — {country_label(state, sponsor)}",
        side_a_invitees=(partner,),
    )
    result = execute_diplomatic_action(state, offer)
    if not result.accepted or partner == state.globals["sp2_player_country_id"]:
        return result
    # Neither an unowned invitation nor a failed second command may strand
    # an AI-only proposal. The player inbox is never processed here.
    responder = foreign_principal(state, partner)
    if responder is None:
        return SP2DiplomaticActionResult(False, "Missing partner grant")
    treaties = state.tables["sp2_treaties"]
    row = treaties.filter(pl.col("treaty_id") == result.treaty_id).row(0, named=True)
    context = replace(recipient, treaty_rows=(*recipient.treaty_rows, row))
    answer = cooperative_response(context, row)
    if answer is None:
        return SP2DiplomaticActionResult(False, "No autonomous response")
    return execute_diplomatic_action(
        state, SP2DiplomaticAction(responder, answer, partner, treaty_id=result.treaty_id)
    )


def _review(state: GameState, treaties: pl.DataFrame, relations: pl.DataFrame) -> None:
    player = state.globals.get("sp2_player_country_id")
    if not authorized(state, state.globals.get("sp2_player_id"), player):
        return
    countries = {r["id"]: r for r in state.tables["sp2_countries"].iter_rows(named=True) if _eligible(r)}
    budgets = proposal_budgets(state.tables["sp2_countries"], treaties)
    partners: dict[int, dict[int, float]] = {}
    for a, b, value in relations.select("country_a", "country_b", "relation").iter_rows():
        if a not in countries or b not in countries or a == b:
            continue
        if type(value) not in (int, float) or not _GOOD_RELATIONS < value <= 100:
            continue
        if not _can_fund(a, b, countries, budgets, player):
            continue
        partners.setdefault(a, {})[b] = value
        partners.setdefault(b, {})[a] = value
    rows, busy = _partnerships(treaties)
    hostile = frozenset(active_war_pairs(state.tables.get("sp2_wars")))

    def context(cid: int) -> DiplomaticContext:
        candidates = tuple(sorted(partners[cid].keys() - busy))
        return build_diplomatic_context(cid, countries, partners, rows, hostile, candidates, {}, {})

    choices = []
    for cid in sorted(partners.keys() - busy):
        row = countries[cid]
        if cid == player or human_development_factor(row["human_development"]) >= 0.5:
            continue
        principal = foreign_principal(state, cid)
        profile = replace(diplomatic_profile(cid, {}), allowed_treaty_types=(TREATY_HUMAN_DEV_COLLAB,))
        if principal is None or row["gvt_stability"] < profile.min_stability or row["budget_revenue_tax"] <= 0:
            continue
        choice = decide_diplomatic(context(cid), profile, set())["choice"]
        if choice and choice["action_type"] == "create_treaty":
            choices.append((-choice["utility"], cid, choice["target_country_id"], principal))

    # Resolve competing requests by the existing policy score before writing.
    for _, cid, partner, principal in sorted(choices):
        if cid in busy or partner in busy:
            continue
        if _invite(state, principal, cid, context(partner)).accepted:
            busy.update((cid, partner))


def review_development(state: GameState) -> None:
    data = state.globals
    due = data.get("sp2_next_development_review")
    now = state.time.total_minutes
    if state.time.is_paused or data.get("sp2_foreign_management") is not True or due is None or now < due:
        return
    treaties = state.tables.get("sp2_treaties")
    relations = state.tables.get("sp2_relations")
    if (
        treaties is not None
        and {"treaty_id", "treaty_type", "is_active", "side_a_active", "side_b_active", "country_costs"} <= set(treaties.columns)
        and relations is not None and {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        _review(state, treaties, relations)
    state.globals["sp2_next_development_review"] = now + DEVELOPMENT_INTERVAL
