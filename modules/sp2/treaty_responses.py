"""Restricted responses to player-authored invitations in managed Free Play."""

from collections.abc import Mapping
from math import isfinite
from typing import Any

import polars as pl
from sp2.authority import foreign_principal, known_country
from sp2.diplomatic_pilot import (
    DiplomaticContext,
    build_diplomatic_context,
    decide_diplomatic,
    diplomatic_profile,
)
from sp2.resource_supply import resource_factors
from sp2.response_history import append_response
from sp2.systems.military_withdrawal import (
    WITHDRAWAL_UNAVAILABLE,
    agrees_to_withdraw,
    presence,
)
from sp2.systems.region_control import LIBERATION_UNAVAILABLE
from sp2.systems.sp2_diplomacy import (
    EMBARGO_TYPES,
    ONE_TIME_OFFERS,
    REQUESTABLE_TREATIES,
    TREATY_ALLIANCE,
    TREATY_COMMON_MARKET,
    TREATY_CULTURAL_EXCHANGES,
    TREATY_ECONOMIC_AID,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_FOREIGN_DEBT,
    TREATY_FREE_REGION,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_MILITARY_ACCESS,
    TREATY_NOBLE_CAUSE,
    TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_WEAPON_TRADE,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    active_war_pairs,
    execute_diplomatic_action,
    pending_treaty_invitations,
    treaty_join_blocker,
)
from sp2.systems.sp2_military import observed_unit_values
from sp2.systems.treaty_access import active_allies, allied_value
from sp2.transactions import atomic
from sp2.treaty_conditions import (
    COND_RESEARCH_LEVEL,
    build_country_geo_index,
    country_meets_treaty_conditions,
    normalize_conditions,
)
from sp2.treaty_finance import (
    current_budgets,
    donor_accepts,
    market_refusal,
    minimum_relations,
    relation_score,
    research_refusal,
)
from src.shared.state import GameState

_RELATION_INVITATIONS = {TREATY_ECONOMIC_PARTNERSHIP, TREATY_HUMAN_DEV_COLLAB}
_BUDGETED_INVITATIONS = {
    TREATY_COMMON_MARKET, TREATY_CULTURAL_EXCHANGES, TREATY_NOBLE_CAUSE,
    TREATY_RESEARCH_PARTNERSHIP, TREATY_WEAPON_TRADE,
}
_SPECIAL_INVITATIONS = REQUESTABLE_TREATIES | ONE_TIME_OFFERS | EMBARGO_TYPES | {TREATY_ALLIANCE}
_REVIEWABLE = _SPECIAL_INVITATIONS.union(_RELATION_INVITATIONS, _BUDGETED_INVITATIONS)


def _pending(state: GameState) -> dict[int, list[int]]:
    ids = state.globals.get("sp2_player_proposals")
    player = state.globals.get("sp2_player_country_id")
    treaties = state.tables.get("sp2_treaties")
    if not isinstance(ids, list) or not ids or treaties is None:
        return {}
    required = {
        "treaty_id",
        "treaty_type",
        "side_a_active",
        "side_b_active",
        "side_a_originals",
        "side_a_pending",
        "side_b_pending",
        "conditions",
    }
    if not required.issubset(treaties.columns) or not known_country(state, player):
        return {}
    valid_ids = {x for x in ids if type(x) is int and x >= 0}
    pending = {}
    for row in treaties.filter(pl.col("treaty_id").is_in(sorted(valid_ids))).iter_rows(
        named=True
    ):
        requestable = row["treaty_type"] in REQUESTABLE_TREATIES
        side = "side_b" if requestable and player in (row["side_b_active"] or []) else "side_a"
        originals = row.get(side + "_originals") or []
        if (
            row["treaty_type"] not in _REVIEWABLE
            or not originals
            or originals[0] != player
            or player not in (row[side + "_active"] or [])
            or row["conditions"] is None
            or treaties["treaty_id"].eq(row["treaty_id"]).sum() != 1
        ):
            continue
        try:
            normalize_conditions(row["conditions"])
            invited = pending_treaty_invitations(row)
        except (TypeError, ValueError):
            continue
        if invited:
            pending[row["treaty_id"]] = sorted(set(invited))
    return pending


def pressure_ratio(
    cid: int, row: Mapping[str, Any], values: dict[int, float] | None
) -> float | None:
    sponsors = row.get("pressure_members") or ()
    if not sponsors:
        return 0.0
    if values is None:
        return None
    strength = sum(values.get(s, 0.0) for s in sorted(sponsors))
    return min(1.0, strength / (values.get(cid, 0.0) + 1.0))


def _liberation_response(
    context: DiplomaticContext, row: Mapping[str, Any], treaties: pl.DataFrame,
    values: dict[int, float] | None,
) -> str | None:
    """SDK sp2_ai.cpp:2701–2775. Only the holder weighs military strength."""
    cid = context.country_id
    if row["side_b_pending"] == [cid]:
        return "join_treaty"
    if row["side_a_pending"] != [cid] or len(row["side_b_active"]) != 1:
        return None
    owner = row["side_b_active"][0]
    relation = context.relations_by_partner.get(owner)
    pressure = pressure_ratio(cid, row, values)
    if relation is None or pressure is None:
        return None
    if relation < -40.0 - 10.0 * pressure:
        return "leave_treaty"
    if relation > 80.0 - 40.0 * pressure:
        return "join_treaty"
    if values is None:
        return None
    stronger = allied_value(treaties, values, cid) > allied_value(treaties, values, owner)
    return "leave_treaty" if stronger else "join_treaty"


def alliance_response(
    context: DiplomaticContext, row: Mapping[str, Any], values: dict[int, float] | None, *, public: bool = False,
) -> str | None:
    """SDK HandleAllianceOffer evaluates even the other outstanding invitations."""
    cid = context.country_id
    if public:
        if row.get("is_private") is not False or not row["is_active"] or row["side_a_pending"]:
            return None
    elif cid not in (row["side_a_pending"] or ()):
        return None
    if row["side_b_active"] or row["side_b_pending"]:
        return None
    partners = set(row["side_a_active"] or ()) | set(row["side_a_pending"] or ())
    partners.difference_update(row.get("side_a_suspended") or ())
    partners.discard(cid)
    if not partners or len(row["conditions"] or ()) != 6 or row["conditions"][-1] != 1:
        return None
    if any((cid, partner) in context.hostile_pairs for partner in partners):
        return "leave_treaty"
    pressure = pressure_ratio(cid, row, values)
    if pressure is None or not partners.issubset(context.relations_by_partner):
        return None
    if any(not -100 <= context.relations_by_partner[partner] <= 100 for partner in partners):
        return None
    minimum = minimum_relations(pressure, 40.0, baseline=60.0)
    if any(context.relations_by_partner[partner] < minimum for partner in partners):
        return "leave_treaty"
    return "join_treaty"


def access_response(
    context: DiplomaticContext, row: Mapping[str, Any],
    relations: dict[int, dict[int, float]], values: dict[int, float] | None,
) -> str | None:
    """SDK HandleMilitaryAccessOffer for a fresh invitation on either side."""
    cid = context.country_id
    a = [*(row["side_a_active"] or ()), *(row["side_a_pending"] or ())]
    b = [*(row["side_b_active"] or ()), *(row["side_b_pending"] or ())]
    if len(a) != 1 or len(b) != 1 or a == b or cid not in (a[0], b[0]):
        return None
    other = b[0] if cid == a[0] else a[0]
    if (cid, other) in context.hostile_pairs:
        return "leave_treaty"
    relation = context.relations_by_partner.get(other)
    pressure = pressure_ratio(cid, row, values)
    if relation is None or pressure is None:
        return None
    if relation < minimum_relations(pressure, 30.0):
        return "leave_treaty"
    # Missing observations cannot clear the third-country veto.
    for third in context.active_country_ids:
        if third in (cid, other):
            continue
        affinity = context.relations_by_partner.get(third)
        if affinity is None:
            return None
        if affinity > 40.0:
            attitude = relations.get(third, {}).get(other)
            if attitude is None:
                return None
            if attitude < -80.0:
                return "leave_treaty"
    return "join_treaty"


def _debt_response(
    context: DiplomaticContext, row: Mapping[str, Any],
    budgets: dict[int, tuple[float, float]], values: dict[int, float] | None,
) -> str | None:
    """SDK sp2_ai.cpp:3009–3081 uses the original participants, including invitees."""
    cid = context.country_id
    payers = set(row.get("side_a_originals") or ())
    recipients = set(row.get("side_b_originals") or ())
    if not payers or not recipients or payers & recipients:
        return None
    partners = payers if cid in recipients else recipients
    if not partners.issubset(context.relations_by_partner):
        return None
    relations = [context.relations_by_partner[p] for p in sorted(partners)]
    if cid in recipients:
        return "leave_treaty" if min(relations) < -80.0 else "join_treaty"
    if cid not in payers or cid not in budgets or not recipients.issubset(context.partner_rows):
        return None
    rank = context.country_row.get("economic_rank")
    ranks = [context.partner_rows[r].get("economic_rank") for r in recipients]
    pressure = pressure_ratio(cid, row, values)
    if pressure is None or any(type(v) is not int or v < 1 for v in (rank, *ranks)):
        return None
    revenue, expenses = budgets[cid]
    # The SDK compares a nonnegative willingness with a signed (nonpositive)
    # debt share. After the relation gates this never rejects a valid budget.
    if (
        expenses > revenue or min(ranks) < rank
        or sum(relations) / len(relations) < minimum_relations(pressure, 20.0, 80.0)
        or min(relations) < minimum_relations(pressure, 20.0, -40.0)
    ):
        return "leave_treaty"
    return "join_treaty"


def _aid_response(
    context: DiplomaticContext, row: Mapping[str, Any],
    budgets: dict[int, tuple[float, float]], values: dict[int, float] | None,
) -> str | None:
    cid = context.country_id
    donors = set(row["side_a_active"] or ()) | set(row["side_a_pending"] or ())
    recipients = set(row["side_b_active"] or ()) | set(row["side_b_pending"] or ())
    if not donors or not recipients or donors & recipients:
        return None
    partners = (donors | recipients) - {cid}
    if any((min(cid, p), max(cid, p)) in context.hostile_pairs for p in partners):
        return "leave_treaty"
    if cid in recipients:
        return "join_treaty"
    if cid not in donors or cid not in budgets or not recipients.issubset(budgets):
        return None
    if not recipients.issubset(context.relations_by_partner):
        return None
    rank = context.country_row.get("economic_rank")
    ranks = [context.partner_rows[r].get("economic_rank") for r in recipients]
    if any(type(v) is not int or v < 1 for v in (rank, *ranks)):
        return None
    if any(r < rank for r in ranks):
        return "leave_treaty"
    pressure = pressure_ratio(cid, row, values)
    if pressure is None:
        return None
    accept = donor_accepts(
        budgets[cid], [budgets[r][1] for r in sorted(recipients)], len(donors),
        [context.relations_by_partner[r] for r in sorted(recipients)], pressure,
    )
    return "join_treaty" if accept else "leave_treaty"


def _coalition_value(
    treaties: pl.DataFrame, side: set[int], values: Mapping[int, float],
) -> float:
    members = side.copy()
    for country in sorted(side):
        members.update(active_allies(treaties, country))
    return sum(values.get(member, 0.0) for member in sorted(members))


def _embargo_response(
    state: GameState, context: DiplomaticContext, row: Mapping[str, Any],
    values: dict[int, float] | None, supply: Mapping[int, float] | None,
    budgets: Mapping[int, tuple[float, float]] | None,
) -> tuple[str, str | None] | None:
    """Review only invitations to impose restrictions (SDK sp2_ai.cpp lines 3418–3518)."""
    cid = context.country_id
    imposing = set(row["side_a_active"] or ()) | set(row["side_a_pending"] or ())
    targets = set(row["side_b_active"] or ())
    if (
        cid not in (row["side_a_pending"] or ()) or not targets or targets & imposing
        or row["side_b_pending"] or not row["is_active"]
        or not (imposing | targets).issubset(context.active_country_ids)
    ):
        return None
    if any((cid, member) in context.hostile_pairs for member in imposing | targets):
        return "leave_treaty", "hostile"
    if treaty_join_blocker(state, row, cid):
        return "leave_treaty", "conditions"
    relations = context.relations_by_partner
    partners = imposing - {cid}
    pressure = pressure_ratio(cid, row, values)
    if row["treaty_type"] == TREATY_WEAPON_TRADE_EMBARGO:
        if budgets is None or cid not in budgets:
            return None
        revenue, expenses = budgets[cid]
        if expenses / (revenue + 1.0) > 1.0:
            return "leave_treaty", "upkeep"
        if pressure is None or not partners.issubset(relations):
            return None
        # HandleWeaponTradeEmbargoOffer explicitly queries side A, unlike the economic test.
        if any(relations[other] > -40.0 + 20.0 * pressure for other in partners):
            return "leave_treaty", "partner_relations"
        return "join_treaty", None

    if not targets.issubset(relations):
        return None
    if any(relations[other] > -40.0 for other in targets):
        return "leave_treaty", "target_relations"
    if supply is None or cid not in supply:
        return None
    if supply[cid] < 0.8:
        return "leave_treaty", "supply"
    if pressure is None or not partners.issubset(relations):
        return None
    if any(relations[other] <= -40.0 + 20.0 * pressure for other in partners):
        return "leave_treaty", "relations"
    if values is None:
        return None

    treaties = state.tables["sp2_treaties"]
    if _coalition_value(treaties, targets, values) > _coalition_value(treaties, imposing, values):
        return "leave_treaty", "military_balance"
    return "join_treaty", None


def _weapon_response(
    country: Mapping[str, Any], row: Mapping[str, Any],
    budget: tuple[float, float], worst: float, pressure: float,
) -> tuple[str, str | None] | None:
    # SDK HandleWeaponTradeOffer checks each partner, including other invitees.
    if type(row.get("is_private")) is not bool:
        return None
    if not row["is_private"]:
        rank = country.get("economic_rank")
        if type(rank) is not int or rank <= 0:
            return None
        if rank < 40:
            return "leave_treaty", "public"
    revenue, expenses = budget
    if expenses / (revenue + 1.0) > 1.0:
        return "leave_treaty", "upkeep"
    minimum = minimum_relations(pressure, 20.0, baseline=60.0)
    if worst < minimum:
        return "leave_treaty", "relations"
    return "join_treaty", None


def _noble_cause_response(
    context: DiplomaticContext, partners: set[int], budget: tuple[float, float], pressure: float,
) -> tuple[str, str | None] | None:
    # SDK HandleNobleCauseOffer tests affordability before considering pressure.
    revenue, expenses = budget
    if expenses > revenue:
        return "leave_treaty", "upkeep"
    if pressure <= 0.5:
        outside = set(context.active_country_ids) - partners - {context.country_id}
        if not outside.issubset(context.relations_by_partner):
            return None
        if any(context.relations_by_partner[cid] > 40.0 for cid in outside):
            return "leave_treaty", "friends"
    return "join_treaty", None


def declines_cooperation(relations: list[float], pressure: float) -> bool:
    """SDK sp2_ai.cpp:2923–3007 applies the same thresholds to incumbents and invitees."""
    minimum = minimum_relations(pressure, 20.0, baseline=-40.0)
    return min(relations) < -80.0 or relation_score(relations, len(relations)) <= minimum


def partnership_response(
    context: DiplomaticContext, row: Mapping[str, Any],
    budgets: dict[int, tuple[float, float]] | None, values: dict[int, float] | None,
) -> tuple[str, str | None] | None:
    """Return an order with its refusal code, or defer when an input is missing."""
    cid = context.country_id
    kind = row["treaty_type"]
    # Older clients used target_country_id (side B) for bilateral cooperation.
    # Both SDK handlers evaluate only the other members of side A.
    if kind not in _RELATION_INVITATIONS and (
        cid not in (row.get("side_a_pending") or ()) or row.get("side_b_active") or row.get("side_b_pending")
    ):
        return None
    partners = set(row["side_a_active"] or ()) | set(row["side_a_pending"] or ())
    partners.update(row.get("side_a_suspended") or ())
    partners.discard(cid)
    if not partners or not partners.issubset(context.relations_by_partner):
        return None
    pressure = pressure_ratio(cid, row, values)
    if pressure is None:
        return None
    # The generic pilot's activity ceiling also counts inherited multilateral
    # agreements. It must not veto player offers before the SDK check runs.
    conditions = normalize_conditions(row["conditions"])
    if any((cid, other) in context.hostile_pairs for other in partners):
        return "leave_treaty", "hostile"
    if not country_meets_treaty_conditions(
        context.country_row, conditions, member_countries=partners | {cid},
        hostile_pairs=context.hostile_pairs, country_continents=context.country_continents,
        country_geogroups=context.country_geogroups, check_for_relations=True,
    ):
        return "leave_treaty", "conditions"
    relations = [context.relations_by_partner[other] for other in sorted(partners)]
    if kind in _RELATION_INVITATIONS:
        if declines_cooperation(relations, pressure):
            return "leave_treaty", "relations"
        return "join_treaty", None
    if budgets is None or cid not in budgets:
        return None
    budget = budgets[cid]
    if kind == TREATY_NOBLE_CAUSE:
        return _noble_cause_response(context, partners, budget, pressure)
    if kind == TREATY_CULTURAL_EXCHANGES:
        # SDK sp2_ai.cpp:2900–2919 requires a strict surplus or majority pressure.
        refusal = None if budget[0] > budget[1] or pressure > 0.5 else "surplus"
    elif kind == TREATY_WEAPON_TRADE:
        return _weapon_response(context.country_row, row, budget, min(relations), pressure)
    elif kind == TREATY_COMMON_MARKET:
        covered = set()
        for treaty in context.treaty_rows:
            if treaty["treaty_type"] == TREATY_COMMON_MARKET and treaty["is_active"]:
                members = treaty["side_a_active"] or ()
                if cid in members:
                    covered.update(members)
        refusal = market_refusal(budget, relations, pressure)
        if refusal is None and not partners - covered:
            refusal = "covered"
    else:
        ranks = {other: context.partner_rows.get(other, {}).get("economic_rank") for other in partners | {cid}}
        if any(type(rank) is not int or rank <= 0 for rank in ranks.values()):
            return None
        better = sum(ranks[other] < ranks[cid] for other in partners)
        level = conditions[COND_RESEARCH_LEVEL]
        at_war = any(a == cid for a, _ in context.hostile_pairs)
        refusal = research_refusal(budget, relations, pressure, better, level, at_war)
    return ("leave_treaty", refusal) if refusal else ("join_treaty", None)


def cooperative_response(context: DiplomaticContext, row: Mapping[str, Any]) -> str | None:
    treaty_id = row["treaty_id"]
    partners = set(row["side_a_active"] or []) | set(row["side_b_active"] or [])
    # A missing bilateral observation is not evidence of a neutral relationship.
    if not partners or not partners.issubset(context.relations_by_partner):
        return None
    profile = diplomatic_profile(context.country_id, {})
    trace = decide_diplomatic(context, profile, set())
    for candidate in trace["candidates"]:
        if (
            candidate["treaty_id"] == treaty_id
            and candidate["reason"] in ("accept_invitation", "decline_invitation")
            and not candidate["blocked"]
        ):
            return candidate["action_type"]
    return None


@atomic
def _execute_foreign_treaty_response(
    state: GameState, order: SP2DiplomaticAction, name: str | None, refusal: str | None = None,
) -> SP2DiplomaticActionResult:
    result = execute_diplomatic_action(state, order)
    if result.accepted:
        append_response(state, player=state.globals["sp2_player_country_id"],
                        responder=order.actor_country_id, kind="treaty",
                        proposal=order.treaty_id, proposal_name=name, refusal=refusal,
                        outcome="accept" if order.action_type == "join_treaty" else "reject")
    return result


def observed_relations(relations: pl.DataFrame, participants: set[int]) -> dict[int, dict[int, float]]:
    """Include the participants' third-country ties for access decisions."""
    involved = sorted(participants)
    relation_map: dict[int, dict[int, float]] = {}
    # A reversed duplicate must not let the final row determine the answer.
    a_id, b_id = pl.col("country_a"), pl.col("country_b")
    observations = relations.filter(a_id.is_in(involved) | b_id.is_in(involved)).select(
        pl.min_horizontal(a_id, b_id).alias("a"),
        pl.max_horizontal(a_id, b_id).alias("b"),
        "relation",
    ).filter(pl.struct("a", "b").is_unique() & (pl.col("a") < pl.col("b")))
    for a, b, value in observations.iter_rows():
        if type(value) in (int, float) and isfinite(value):
            relation_map.setdefault(a, {})[b] = value
            relation_map.setdefault(b, {})[a] = value
    return relation_map


def review_treaty_invitations(state: GameState) -> None:
    if state.globals.get("sp2_foreign_management") is not True:
        return
    pending = _pending(state)
    if not pending:
        if state.globals.get("sp2_player_proposals"):
            state.globals["sp2_player_proposals"] = []
        return
    relations = state.tables.get("sp2_relations")
    if relations is None or not {"country_a", "country_b", "relation"} <= set(
        relations.columns
    ):
        return
    countries = {
        r["id"]: r for r in state.tables["sp2_countries"].iter_rows(named=True)
    }
    active = tuple(
        sorted(cid for cid, row in countries.items() if row.get("activated"))
    )
    involved = {state.globals["sp2_player_country_id"]}.union(*pending.values())
    relation_map = observed_relations(relations, involved)
    hostile = frozenset(active_war_pairs(state.tables.get("sp2_wars")))
    continents, geogroups = build_country_geo_index(state.tables.get("sp2_territories"))
    rows = tuple(state.tables["sp2_treaties"].iter_rows(named=True))
    budgets = None
    values = None
    supply = None
    processed = 0
    for ident, invitees in pending.items():
        for cid in invitees:
            if processed >= 32:
                state.globals["sp2_player_proposals"] = list(_pending(state))
                return
            principal = foreign_principal(state, cid)
            if principal is None:
                continue
            context = build_diplomatic_context(
                cid,
                countries,
                relation_map,
                rows,
                hostile,
                active,
                continents,
                geogroups,
            )
            row = next(item for item in rows if item["treaty_id"] == ident)
            removal = row["treaty_type"] == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL
            liberation = row["treaty_type"] == TREATY_FREE_REGION
            economic_embargo = row["treaty_type"] == TREATY_ECONOMIC_EMBARGO
            if values is None and (removal or liberation or economic_embargo or row.get("pressure_members")):
                values = observed_unit_values(
                    state.tables.get("sp2_units"), state.tables.get("sp2_unit_designs")
                )
            refusal = None
            if row["treaty_type"] in EMBARGO_TYPES:
                if budgets is None and not economic_embargo:
                    budgets = current_budgets(state.tables["sp2_countries"])
                if supply is None and economic_embargo:
                    candidates = {
                        country for offer in rows if offer["treaty_type"] == TREATY_ECONOMIC_EMBARGO
                        for country in pending.get(offer["treaty_id"], ())
                    }
                    supply = resource_factors(state.tables.get("sp2_country_resources"), candidates)
                reply = _embargo_response(state, context, row, values, supply, budgets)
                if reply is None:
                    continue
                action, refusal = reply
            elif liberation:
                action = _liberation_response(context, row, state.tables["sp2_treaties"], values)
            elif removal:
                host = state.globals["sp2_player_country_id"]
                relation = context.relations_by_partner.get(host)
                if relation is None or row["side_a_active"] != [host] or row["side_b_pending"] != [cid]:
                    continue
                accept = agrees_to_withdraw(host, cid, relation, state.tables["sp2_treaties"], values)
                if accept is None:
                    continue
                action = "join_treaty" if accept and presence(state.tables, host, cid) else "leave_treaty"
            elif row["treaty_type"] == TREATY_ALLIANCE:
                action = alliance_response(context, row, values)
            elif row["treaty_type"] == TREATY_MILITARY_ACCESS:
                action = access_response(context, row, relation_map, values)
            elif row["treaty_type"] in (TREATY_ECONOMIC_AID, TREATY_FOREIGN_DEBT):
                if budgets is None:
                    budgets = current_budgets(state.tables["sp2_countries"])
                decide = _debt_response if row["treaty_type"] == TREATY_FOREIGN_DEBT else _aid_response
                action = decide(context, row, budgets, values)
            else:
                if budgets is None and row["treaty_type"] in _BUDGETED_INVITATIONS:
                    budgets = current_budgets(state.tables["sp2_countries"])
                reply = partnership_response(context, row, budgets, values)
                if reply is None:
                    continue
                action, refusal = reply
            if action is None:
                continue
            processed += 1
            order = SP2DiplomaticAction(
                player_id=principal, actor_country_id=cid, action_type=action, treaty_id=ident,
            )
            result = _execute_foreign_treaty_response(state, order, row.get("name"), refusal)
            if not result.accepted and result.reason in (WITHDRAWAL_UNAVAILABLE, LIBERATION_UNAVAILABLE):
                # A stale offer must not leave a managed country promising an impossible transfer.
                action = "leave_treaty"
                result = _execute_foreign_treaty_response(
                    state, SP2DiplomaticAction(principal, action, cid, treaty_id=ident), row.get("name")
                )
            if result.accepted:
                rows = tuple(state.tables["sp2_treaties"].iter_rows(named=True))
                if row["treaty_type"] in ONE_TIME_OFFERS and not any(
                    item["treaty_id"] == ident for item in rows
                ):
                    # A refusal cancels the remaining invitations. A settlement
                    # changes relations and budgets, so rebuild before other offers.
                    if action == "join_treaty":
                        state.globals["sp2_player_proposals"] = list(_pending(state))
                        return
                    break
    state.globals["sp2_player_proposals"] = list(_pending(state))
