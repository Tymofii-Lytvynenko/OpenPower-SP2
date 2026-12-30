"""Aid initiatives from authorized foreign administrations."""

from collections import Counter
from collections.abc import Mapping

import polars as pl
from sp2.authority import foreign_principal
from sp2.country_labels import country_label
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_AID,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.transactions import atomic
from sp2.treaty_conditions import (
    DEFAULT_TREATY_CONDITIONS,
    RELATION_CONDITION_NOT_AT_WAR,
)
from sp2.treaty_finance import (
    aid_request_quote,
    aid_spending_bases,
    bilateral_aid_amount,
    bilateral_fees,
    donor_accepts,
    proposal_budgets,
)
from sp2.treaty_responses import observed_relations
from src.shared.state import GameState

# SDK sp2_economic_aid.cpp:13–42 and sp2_ai.cpp:2333–2365.
_FRIEND = 60.0
_GOOD = 20.0
_AID_LIMIT = 4
_AID_TERMS = (*DEFAULT_TREATY_CONDITIONS[:-1], RELATION_CONDITION_NOT_AT_WAR)


def _aid_participants(treaties: pl.DataFrame) -> tuple[set[int], set[int], set[tuple[int, int]]]:
    reserved = set()
    outstanding = set()
    recipients: Counter[int] = Counter()
    approached = set()
    for row in treaties.filter(pl.col("treaty_type") == TREATY_ECONOMIC_AID).iter_rows(named=True):
        for status in ("active", "pending", "suspended"):
            reserved.update(row.get("side_a_" + status) or ())
        waiting = row.get("side_a_pending") or row.get("side_b_pending")
        receivers = {
            country for status in ("active", "pending", "suspended")
            for country in (row.get("side_b_" + status) or ())
        }
        recipients.update(receivers)
        if waiting:
            outstanding.update(receivers)
        for recipient in row.get("side_b_originals") or ():
            approached.update((recipient, donor) for donor in row.get("side_a_originals") or ())
    outstanding.update(cid for cid, count in recipients.items() if count >= _AID_LIMIT)
    return reserved, outstanding, approached


@atomic
def _invite(
    state: GameState, sponsor: int, invitees: tuple[int, ...], side: str, grants: Mapping[int, str],
) -> SP2DiplomaticActionResult:
    offer = side == "A"
    initiative = "offer" if offer else "request"
    action = SP2DiplomaticAction(
        grants[sponsor], "create_treaty", sponsor, treaty_type=TREATY_ECONOMIC_AID,
        side=side, conditions=_AID_TERMS, is_private=True,
        name=f"Economic aid {initiative} — {country_label(state, sponsor)}",
        target_country_id=invitees[0] if offer else 0,
        side_a_invitees=() if offer else invitees,
    )
    result = execute_diplomatic_action(state, action)
    if not result.accepted:
        return result
    player = state.globals["sp2_player_country_id"]
    for invitee in invitees:
        if invitee == player:
            continue
        responder = foreign_principal(state, invitee)
        if responder is None or responder != grants.get(invitee):
            return SP2DiplomaticActionResult(False, "Missing aid participant grant")
        reply = execute_diplomatic_action(state, SP2DiplomaticAction(
            responder, "join_treaty", invitee, treaty_id=result.treaty_id, side="B" if offer else "A",
        ))
        if not reply.accepted:
            return reply
    return result


def _compatible_donors(
    candidates: list[int], enemies: set[tuple[int, int]],
) -> tuple[int, ...]:
    selected: list[int] = []
    for donor in candidates:
        if all((min(donor, partner), max(donor, partner)) not in enemies for partner in selected):
            selected.append(donor)
    return tuple(sorted(selected))


def _funded_request(
    recipient: int, donors: tuple[int, ...], player: int, relations: Mapping[int, float],
    strength: Mapping[int, float], spending: Mapping[int, float], budgets: Mapping[int, tuple[float, float]],
) -> bool:
    if not all(
        donor_accepts(budgets[cid], [budgets[recipient][1]], len(donors), [relations[cid]], 0.0)
        for cid in donors
    ):
        return False
    # Other members can pay as soon as they agree. If the human waits,
    # dues still include the pending seat and fewer donors share the request.
    pending_cases = (None, player) if player in donors and len(donors) > 1 else (None,)
    for pending in pending_cases:
        fees, paid = aid_request_quote(recipient, donors, pending, strength, spending)
        if not fees or sum(paid.values()) <= fees[recipient]:
            return False
        if any(budgets[cid][1] + fees[cid] + amount > budgets[cid][0] for cid, amount in paid.items()):
            return False
    return True


def review_aid(state: GameState, relations: pl.DataFrame, departed: set[int]) -> None:
    # The membership review owns the persisted clock and runs this only under opt-in grants.
    countries = state.tables["sp2_countries"]
    treaties = state.tables["sp2_treaties"]
    fields = ("id", "economic_rank", "economic_strength", "gvt_type")
    if not {*fields, "activated"} <= set(countries.columns):
        return
    player = state.globals["sp2_player_country_id"]
    reserved, outstanding, approached = _aid_participants(treaties)
    budgets = proposal_budgets(countries, treaties)
    spending = aid_spending_bases(countries)
    roster = {
        cid: (rank, strength)
        for cid, rank, strength, govt in countries.filter(pl.col("activated")).select(fields).iter_rows()
        if type(rank) is int and rank > 0 and type(govt) is int and govt > 1
        and cid in budgets and cid in spending and cid not in departed
    }
    grants = {
        cid: principal for cid in sorted(roster)
        if (principal := foreign_principal(state, cid)) is not None
    }
    available = grants.keys() | {player}
    deficits = {
        cid: budgets[cid][1] - budgets[cid][0]
        for cid in (available & roster.keys()) - outstanding if budgets[cid][1] >= budgets[cid][0]
    }
    donors = {
        cid for cid in available & (roster.keys() - reserved)
        if budgets[cid][0] > budgets[cid][1]
    }
    if not deficits or not donors:
        return
    ties = observed_relations(relations, donors)
    enemies = active_war_pairs(state.tables.get("sp2_wars"))
    strength = {cid: values[1] for cid, values in roster.items()}

    def viable(recipient: int, donor: int) -> bool:
        if (
            (recipient, donor) in approached
            or (min(recipient, donor), max(recipient, donor)) in enemies
        ):
            return False
        fees = bilateral_fees({cid: strength[cid] for cid in (recipient, donor)})
        aid = bilateral_aid_amount(spending[donor], spending[recipient])
        revenue, expenses = budgets[donor]
        return bool(fees and aid > fees[recipient] and expenses + fees[donor] + aid <= revenue)

    # A successful agreement occupies both participants in this review. Use
    # the more restrictive request policy before choosing donor offers.
    recipients = set(deficits)
    for recipient in sorted(recipients & grants.keys(), key=lambda cid: (-deficits[cid], cid)):
        relations_by_donor = ties.get(recipient, {})
        candidates = sorted(
            (donor for donor, relation in relations_by_donor.items()
            if donor in donors and _FRIEND < relation <= 100
            and roster[donor][0] <= roster[recipient][0]
            and (recipient, donor) not in approached
            and (min(recipient, donor), max(recipient, donor)) not in enemies),
            key=lambda donor: (-relations_by_donor[donor], donor),
        )
        compatible = _compatible_donors(candidates, enemies)
        groups = [compatible] if len(compatible) > 1 else []
        groups.extend((donor,) for donor in candidates)
        for group in groups:
            if any((recipient, donor) in approached for donor in group) or not _funded_request(
                recipient, group, player, relations_by_donor, strength, spending, budgets,
            ):
                continue
            approached.update((recipient, donor) for donor in group)
            if _invite(state, recipient, group, "B", grants).accepted:
                donors.difference_update(group)
                recipients.remove(recipient)
                break

    for donor in sorted(donors & grants.keys()):
        candidates = sorted(
            (recipient for recipient, relation in ties.get(donor, {}).items()
             if recipient in recipients and _GOOD < relation <= 100),
            key=lambda cid: (-roster[cid][0], cid),
        )
        for recipient in candidates:
            if viable(recipient, donor) and _invite(state, donor, (recipient,), "A", grants).accepted:
                recipients.remove(recipient)
                break
