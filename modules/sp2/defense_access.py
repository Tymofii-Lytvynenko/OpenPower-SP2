"""Passage offers from a defending principal to a stronger co-defender."""

import polars as pl
from sp2.authority import authorized, foreign_principal
from sp2.country_labels import country_label
from sp2.diplomatic_pilot import build_diplomatic_context
from sp2.systems.sp2_diplomacy import (
    TREATY_MILITARY_ACCESS,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
)
from sp2.systems.treaty_access import active_allies, active_war_pairs
from sp2.transactions import atomic
from sp2.treaty_conditions import RELATION_CONDITION_NOT_AT_WAR, DecodedTreatyConditions
from sp2.treaty_responses import access_response, observed_relations
from sp2.war_positions import current_wars
from src.shared.state import GameState

_TERMS = DecodedTreatyConditions(relations_not_at_war=RELATION_CONDITION_NOT_AT_WAR).as_tuple()


@atomic
def _invite(
    state: GameState, host: int, guest: int, countries: dict[int, dict],
    relations: dict[int, dict[int, float]], hostile: set[tuple[int, int]],
) -> SP2DiplomaticActionResult:
    sponsor = foreign_principal(state, host)
    player = state.globals.get("sp2_player_country_id")
    responder = foreign_principal(state, guest)
    if not sponsor or (guest != player and not responder):
        return SP2DiplomaticActionResult(False, "No foreign grant")
    request = SP2DiplomaticAction(
        sponsor, "create_treaty", host, treaty_type=TREATY_MILITARY_ACCESS,
        name=f"Military access — {country_label(state, host)}", is_private=True,
        side_b_invitees=(guest,), conditions=_TERMS,
    )
    result = execute_diplomatic_action(state, request)
    if not result.accepted or guest == player:
        return result
    row = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == result.treaty_id).row(0, named=True)
    # Military access has a third-country veto. Use all active countries,
    # including those outside the war, just as for a player's invitation.
    context = build_diplomatic_context(guest, countries, relations, (row,), hostile, tuple(sorted(countries)), {}, {})
    response = access_response(context, row, relations, None)
    if response is None or not responder:
        return SP2DiplomaticActionResult(False, "Incomplete military access assessment")
    return execute_diplomatic_action(
        state, SP2DiplomaticAction(responder, response, guest, treaty_id=result.treaty_id)
    )


def _access_pairs(treaties: pl.DataFrame) -> set[tuple[int, int]]:
    pairs = set()
    for row in treaties.filter(pl.col("treaty_type") == TREATY_MILITARY_ACCESS).iter_rows(named=True):
        members = {
            cid for side in ("a", "b") for status in ("active", "pending", "suspended")
            for cid in row.get(f"side_{side}_{status}") or ()
        }
        if len(members) == 2:
            a, b = members
            pairs.update(((a, b), (b, a)))
    return pairs


def review_defense_access(state: GameState) -> None:
    """SDK 1.5.7 sp2_ai.cpp:657–677. An invitation never entails automatic transit."""
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return
    wars = current_wars(state)
    # Keep refusals scoped to the current conflict. A later war may merit
    # another offer, but a new turn alone must not reissue a declined invitation.
    active = {str(war["war_id"]) for war in wars}
    offers = state.globals.get("sp2_defense_access_offers", {})
    if offers.keys() - active:
        offers = {key: value for key, value in offers.items() if key in active}
        state.globals["sp2_defense_access_offers"] = offers
    if not wars:
        return
    tables = state.tables
    treaties = tables.get("sp2_treaties")
    relations = tables.get("sp2_relations")
    player = state.globals.get("sp2_player_country_id")
    if (
        not authorized(state, state.globals.get("sp2_player_id"), player)
        or "military_rank" not in tables["sp2_countries"]
        or treaties is None or not {"treaty_id", "treaty_type", "is_active", "side_a_active", "side_b_active"} <= set(treaties.columns)
        or relations is None or not {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        return
    turns = {cid: round(day * 1440) for cid, day in state.globals.get("sp2_scheduled_countries", ())}
    candidates = []
    for war in wars:
        host = war["master_defending"]
        if not war["declared_minute"] <= turns.get(host, -1) <= state.time.total_minutes:
            continue
        if len(war["defending_side"]) < 2 or not foreign_principal(state, host):
            continue
        key = str(war["war_id"])
        excluded = {host, *offers.get(key, ()), *active_allies(treaties, host)}
        for guest in sorted(set(war["defending_side"]) - excluded):
            candidates.append((key, host, guest))
    if not candidates:
        return
    countries = {row["id"]: row for row in tables["sp2_countries"].filter("activated").iter_rows(named=True)}
    hostile = active_war_pairs(tables["sp2_wars"])
    existing = _access_pairs(treaties)
    ties = observed_relations(relations, {cid for _, a, b in candidates for cid in (a, b)})
    for key, host, guest in candidates:
        if countries[host].get("gvt_type") == 1:
            continue
        rank, other = countries[host]["military_rank"], countries[guest]["military_rank"]
        if type(rank) is not int or type(other) is not int or not 0 < other < rank:
            continue
        if (host, guest) in hostile or (host, guest) in existing:
            continue
        if not 0 < ties.get(host, {}).get(guest, 0) <= 100:
            continue
        if _invite(state, host, guest, countries, ties, hostile).accepted:
            existing.update(((host, guest), (guest, host)))
            state.globals.setdefault("sp2_defense_access_offers", {}).setdefault(key, []).append(guest)
