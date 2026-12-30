"""Voluntary alliance membership on the foreign diplomatic review clock."""

from collections import Counter

import polars as pl
from sp2.authority import foreign_principal
from sp2.country_labels import country_label
from sp2.diplomatic_pilot import DiplomaticContext, Row, build_diplomatic_context
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
)
from sp2.systems.treaty_access import active_allies, active_war_pairs
from sp2.transactions import atomic
from sp2.treaty_conditions import RELATION_CONDITION_NOT_AT_WAR, DecodedTreatyConditions
from sp2.treaty_responses import alliance_response, observed_relations
from src.shared.state import GameState

_TERMS = DecodedTreatyConditions(relations_not_at_war=RELATION_CONDITION_NOT_AT_WAR).as_tuple()


def _join_public(state: GameState, context: DiplomaticContext, principal: str, rows: tuple[Row, ...]) -> bool:
    cid = context.country_id
    for row in rows:
        if (
            cid in (row["side_a_active"] or ()) or cid in (row["side_a_originals"] or ())
            or cid in (row["side_a_suspended"] or ()) or row["pressure_members"]
            or not set(row["side_a_active"] or ()).issubset(context.active_country_ids)
        ):
            continue
        if alliance_response(context, row, None, public=True) != "join_treaty":
            continue
        command = SP2DiplomaticAction(principal, "join_treaty", cid, treaty_id=row["treaty_id"])
        if execute_diplomatic_action(state, command).accepted:
            return True
    return False


@atomic
def _invite(
    state: GameState, principal: str, sponsor: int, partners: tuple[int, ...], contexts: dict[int, DiplomaticContext],
) -> SP2DiplomaticActionResult:
    request = SP2DiplomaticAction(
        principal, "create_treaty", sponsor, treaty_type=TREATY_ALLIANCE,
        name=f"Alliance — {country_label(state, sponsor)}", is_private=True,
        side_a_invitees=partners, conditions=_TERMS,
    )
    offer = execute_diplomatic_action(state, request)
    if not offer.accepted:
        return offer
    for cid in partners:
        if cid == state.globals["sp2_player_country_id"]:
            continue
        responder = foreign_principal(state, cid)
        # Each refusal changes the roster that the next country evaluates.
        row = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == offer.treaty_id).row(0, named=True)
        answer = alliance_response(contexts[cid], row, None)
        if not responder or answer is None:
            return SP2DiplomaticActionResult(False, "Incomplete alliance review")
        result = execute_diplomatic_action(state, SP2DiplomaticAction(
            responder, answer, cid, treaty_id=offer.treaty_id,
        ))
        if not result.accepted:
            return result
    return offer


def _roster(state: GameState) -> tuple[Row, ...]:
    treaties = state.tables["sp2_treaties"]
    return tuple(treaties.filter(pl.col("treaty_type") == TREATY_ALLIANCE).sort("treaty_id").iter_rows(named=True))


def _candidates(relations: pl.DataFrame) -> set[int]:
    # An unpressured applicant needs at least one friendly tie. Keep the full
    # observations for these countries so a conflicting reverse row still vetoes it.
    pairs = relations.filter(pl.col("relation").is_between(60, 100))
    return set(pairs["country_a"]) | set(pairs["country_b"])


def review_alliances(state: GameState, departed: set[int]) -> None:
    """Called by review_membership after its clock, grant and schema checks."""
    countries = state.tables["sp2_countries"]
    fields = ("id", "activated", "military_rank", "gvt_type")
    if not set(fields).issubset(countries.columns) or "conditions" not in state.tables["sp2_treaties"]:
        return
    relations_table = state.tables["sp2_relations"]
    candidates = _candidates(relations_table)
    if not candidates:
        return
    roster = countries.select(fields).filter(pl.col("activated"), pl.col("id").is_unique())
    members = {row["id"]: row for row in roster.iter_rows(named=True)}
    candidates.intersection_update(members)
    relations = observed_relations(relations_table, candidates)
    rows = _roster(state)
    busy = departed.copy()
    ranks = {
        cid: r["military_rank"] for cid, r in members.items()
        if type(r["military_rank"]) is int and r["military_rank"] > 0
    }
    counts: Counter[int] = Counter()
    previous = set()
    for row in rows:
        parties = set(row["side_a_active"] or ()) | set(row["side_a_pending"] or ()) | set(row["side_a_suspended"] or ())
        if row["side_a_pending"]:
            busy.update(parties)
        if row["is_active"] or row["side_a_pending"]:
            counts.update(parties)
        previous.add(frozenset(row["side_a_originals"] or ()))

    hostile = frozenset(active_war_pairs(state.tables.get("sp2_wars")))
    active = tuple(sorted(members))
    contexts = {
        cid: build_diplomatic_context(cid, members, relations, rows, hostile, active, {}, {})
        for cid in sorted(candidates)
    }
    for cid, context in contexts.items():
        # SDK sp2_alliance.cpp and sp2_ai.cpp:40–50 count the actor's own agreements.
        if cid in busy or counts[cid] > 3 or members[cid]["gvt_type"] in (None, 1):
            continue
        principal = foreign_principal(state, cid)
        if not principal:
            continue
        if _join_public(state, context, principal, rows):
            busy.add(cid)
            rows = _roster(state)
            continue
        if cid not in ranks:
            continue
        # SDK sp2_ai.cpp:2086–2187 includes existing allies alongside a new partner.
        partners = tuple(sorted(
            other for other, score in relations.get(cid, {}).items()
            if 60 < score <= 100 and other in ranks and abs(ranks[other] - ranks[cid]) <= 5
        ))
        if (
            not partners or busy.intersection(partners) or frozenset((cid, *partners)) in previous
            or not set(partners).difference(active_allies(state.tables["sp2_treaties"], cid))
        ):
            continue
        if _invite(state, principal, cid, partners, contexts).accepted:
            busy.update((cid, *partners))
            rows = _roster(state)
