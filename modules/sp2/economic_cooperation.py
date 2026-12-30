"""Resource-driven bilateral partnerships for opt-in foreign administrations."""

import polars as pl
from sp2.authority import foreign_principal
from sp2.country_labels import country_label
from sp2.diplomatic_pilot import build_diplomatic_context
from sp2.resource_supply import resource_factors
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_PARTNERSHIP,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.transactions import atomic
from sp2.treaty_finance import partnership_fees
from sp2.treaty_responses import partnership_response
from src.shared.state import GameState

# SDK 1.5.7 sp2_join_friendly_treaty.h:8 and sp2_join_friendly_treaty.cpp:218–235,271–284.
_CRITICAL_SUPPLY = 0.9
_GOOD_RELATIONS = 20.0


def _existing(treaties: pl.DataFrame) -> tuple[set[int], set[tuple[int, int]]]:
    busy: set[int] = set()
    approached: set[tuple[int, int]] = set()
    for row in treaties.filter(pl.col("treaty_type") == TREATY_ECONOMIC_PARTNERSHIP).iter_rows(named=True):
        original = row["side_a_originals"] or ()
        if row["side_a_pending"] or row["side_b_pending"]:
            for side in ("a", "b"):
                for status in ("originals", "active", "pending", "suspended"):
                    busy.update(row[f"side_{side}_{status}"] or ())
        # Global organizations are separate from a bilateral sponsorship.
        if len(original) == 2 and not row["side_b_originals"]:
            approached.add((min(original), max(original)))
            if row["is_active"] or row["side_a_suspended"]:
                busy.update(original)
    return busy, approached


@atomic
def _invite(
    state: GameState, principal: str, sponsor: int, partner: int, relation: float, private: bool,
) -> SP2DiplomaticActionResult:
    offer = SP2DiplomaticAction(
        principal, "create_treaty", sponsor, treaty_type=TREATY_ECONOMIC_PARTNERSHIP,
        side_a_invitees=(partner,), is_private=private,
        name=f"Economic partnership — {country_label(state, sponsor)}",
    )
    result = execute_diplomatic_action(state, offer)
    if not result.accepted or partner == state.globals["sp2_player_country_id"]:
        return result
    # An AI-only proposal needs two independently authorized commands. A failed
    # second command rolls back the first, including its treaty ID and dues.
    responder = foreign_principal(state, partner)
    if responder is None:
        return SP2DiplomaticActionResult(False, "Missing partner grant")
    roster = state.tables["sp2_countries"].filter(pl.col("id").is_in([sponsor, partner]))
    row = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == result.treaty_id).row(0, named=True)
    context = build_diplomatic_context(
        partner, {r["id"]: r for r in roster.iter_rows(named=True)},
        {partner: {sponsor: relation}}, (row,), frozenset(active_war_pairs(state.tables.get("sp2_wars"))),
        (sponsor, partner), {}, {},
    )
    answer = partnership_response(context, row, None, None)
    if answer is None:
        return SP2DiplomaticActionResult(False, "No economic partnership response")
    return execute_diplomatic_action(
        state, SP2DiplomaticAction(responder, answer[0], partner, treaty_id=result.treaty_id)
    )


def propose_partnerships(
    state: GameState, applicants: set[int], ranks: dict[int, int], strengths: dict[int, float],
    budgets: dict[int, tuple[float, float]], ties: dict[tuple[int, int], float],
) -> None:
    player = state.globals["sp2_player_country_id"]
    busy, approached = _existing(state.tables["sp2_treaties"])
    supply = resource_factors(state.tables.get("sp2_country_resources"), applicants - busy)
    sponsors = {cid: score for cid, score in supply.items() if score < _CRITICAL_SUPPLY}
    if not sponsors:
        return
    hostile = active_war_pairs(state.tables.get("sp2_wars"))
    eligible = (applicants | {player}) - busy
    choices: list[tuple[float, float, int, int]] = []
    for (a, b), relation in ties.items():
        if (
            (a not in sponsors and b not in sponsors)
            or relation <= _GOOD_RELATIONS or (a, b) in approached or (a, b) in hostile
            or a not in eligible or b not in eligible
            or a not in strengths or b not in strengths
        ):
            continue
        fees = partnership_fees({a: strengths[a], b: strengths[b]})
        if not fees or any(
            cid != player and budgets[cid][0] < budgets[cid][1] + fee for cid, fee in fees.items()
        ):
            continue
        for sponsor, partner in ((a, b), (b, a)):
            if sponsor in sponsors:
                choices.append((sponsors[sponsor], -relation, sponsor, partner))

    for _, negative_relation, sponsor, partner in sorted(choices):
        if sponsor in busy or partner in busy:
            continue
        principal = foreign_principal(state, sponsor)
        if principal is None or (partner != player and foreign_principal(state, partner) is None):
            continue
        if _invite(state, principal, sponsor, partner, -negative_relation, ranks[sponsor] <= 100).accepted:
            busy.update((sponsor, partner))
