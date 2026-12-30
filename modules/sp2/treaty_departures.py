"""Reconsider existing agreements before voluntary accession or sponsorship."""

from math import isfinite

import polars as pl
from sp2.authority import foreign_principal
from sp2.diplomatic_pilot import Row
from sp2.systems.sp2_diplomacy import (
    REVIEWED_MEMBERSHIPS,
    TREATY_ALLIANCE,
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_AID,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    SP2DiplomaticAction,
    execute_foreign_departures,
)
from sp2.systems.sp2_military import observed_unit_values
from sp2.treaty_finance import (
    current_budgets,
    donor_accepts,
    relation_score,
    treaty_dues,
)
from sp2.treaty_responses import (
    declines_cooperation,
    observed_relations,
    pressure_ratio,
)
from src.shared.state import GameState

_COOPERATION = (TREATY_ECONOMIC_PARTNERSHIP, TREATY_HUMAN_DEV_COLLAB)
_DONOR_FIELDS = ("side_a_active", "side_a_suspended")


def _should_leave(
    row: Row, actor: int, members: set[int], suspended: set[int],
    ties: dict[int, float], values: dict[int, float] | None,
) -> bool:
    # SDK sp2_ai.cpp:2533–2576 excludes suspended partners only for alliances.
    if row["treaty_type"] == TREATY_ALLIANCE:
        return any(other in ties and -100 <= ties[other] < -20 for other in members - {actor})
    others = (members | suspended) - {actor}
    if not others.issubset(ties):
        return False
    scores = [ties[other] for other in sorted(others)]
    if any(not -100 <= score <= 100 for score in scores):
        return False
    if row["treaty_type"] == TREATY_COMMON_MARKET:
        # SDK sp2_ai.cpp:3236–3309 exempts existing members from entry costs and overlap checks.
        return relation_score(scores, len(scores)) < -20.0
    pressure = pressure_ratio(actor, row, values)
    return pressure is not None and declines_cooperation(scores, pressure)


def _aid_orders(
    row: Row, grants: dict[int, str], departed: set[int],
    relations: dict[int, dict[int, float]], budgets: dict[int, tuple[float, float]],
    ranks: dict[int, int], strengths: dict[int, float],
) -> list[SP2DiplomaticAction]:
    donor_fields = {field: set(row.get(field) or ()) for field in (*_DONOR_FIELDS, "side_a_pending")}
    donors = set.union(*donor_fields.values())
    recipients = sorted({
        cid for field in ("side_b_active", "side_b_suspended", "side_b_pending")
        for cid in row.get(field) or ()
    })
    incumbents = donor_fields["side_a_active"] | donor_fields["side_a_suspended"]
    observed = ranks.keys() & budgets.keys()
    candidates = (incumbents & grants.keys() & observed) - departed
    if (
        not candidates or not row["side_a_active"] or not row["side_b_active"]
        or len(donors) != sum(map(len, donor_fields.values())) or donors.intersection(recipients)
        or not set(recipients).issubset(observed)
    ):
        return []
    payers = {*row["side_a_active"], *row["side_b_active"], *(row.get("pressure_members") or ())}
    if any(
        type(value) not in (int, float) or not isfinite(value) or value < 0
        for value in (strengths.get(cid) for cid in payers)
    ):
        return []

    projected = row.copy()
    dues = treaty_dues(projected, strengths)
    expenses = [budgets[cid][1] for cid in recipients]
    best_rank = min(ranks[cid] for cid in recipients)
    orders = []
    for cid in sorted(candidates):
        if not donor_fields["side_a_active"]:
            break
        ties = relations.get(cid, {})
        if any(other not in ties or not -100 <= ties[other] <= 100 for other in recipients):
            continue
        if best_rank >= ranks[cid] and donor_accepts(
            budgets[cid], expenses, len(donors), [ties[other] for other in recipients], 0.0,
            incumbent_dues=dues.get(cid, 0.0),
        ):
            continue
        orders.append(SP2DiplomaticAction(grants[cid], "leave_treaty", cid, treaty_id=row["treaty_id"]))
        donors.remove(cid)
        for field in _DONOR_FIELDS:
            donor_fields[field].discard(cid)
            projected[field] = sorted(donor_fields[field])
        projected["country_costs"] = None
        dues = treaty_dues(projected, strengths)
    return orders


def review_departures(state: GameState) -> set[int]:
    """SDK sp2_ai.cpp:375–404 allows one withdrawal per administration per review."""
    if state.time.is_paused or state.globals.get("sp2_foreign_management") is not True:
        return set()
    tables = state.tables
    active = tables["sp2_treaties"].filter(
        pl.col("is_active"), pl.col("treaty_type").is_in(REVIEWED_MEMBERSHIPS),
    ).sort("treaty_id")
    if active.is_empty():
        return set()
    countries = tables["sp2_countries"]
    eligible = set(countries.filter(pl.col("activated"), pl.col("id").is_unique())["id"])
    actors = set(active["side_a_active"].explode().drop_nulls()) | set(active["side_a_suspended"].explode().drop_nulls())
    # Every supported refusal requires at least one tie below -20. Retain
    # both directions and all partners when computing the actual scores.
    poor = tables["sp2_relations"].filter(pl.col("relation") < -20)
    actors.intersection_update(set(poor["country_a"]) | set(poor["country_b"]))
    aid = active.filter(pl.col("treaty_type") == TREATY_ECONOMIC_AID)
    aid_donors = set(aid["side_a_active"].explode().drop_nulls()) | set(aid["side_a_suspended"].explode().drop_nulls())
    aid_grants = {
        cid: grant for cid in sorted(aid_donors & eligible)
        if (grant := foreign_principal(state, cid)) is not None
    }
    ranks = {}
    strengths = {}
    budgets = {}
    if aid_grants and {"economic_rank", "economic_strength"} <= set(countries.columns):
        ranks = {
            cid: rank for cid, rank in countries.select("id", "economic_rank").iter_rows()
            if cid in eligible and type(rank) is int and rank > 0
        }
        strengths = dict(countries.select("id", "economic_strength").iter_rows())
        budgets = current_budgets(countries)
    if not actors and not budgets:
        return set()
    relations = observed_relations(tables["sp2_relations"], actors | aid_grants.keys())
    pressured = active.filter(pl.col("treaty_type").is_in(_COOPERATION))["pressure_members"]
    values = None
    if not pressured.explode().drop_nulls().is_empty():
        values = observed_unit_values(tables.get("sp2_units"), tables.get("sp2_unit_designs"))
    departed: set[int] = set()
    orders: list[SP2DiplomaticAction] = []
    for row in active.iter_rows(named=True):
        if row["treaty_type"] == TREATY_ECONOMIC_AID:
            if budgets:
                aid_orders = _aid_orders(row, aid_grants, departed, relations, budgets, ranks, strengths)
                orders.extend(aid_orders)
                departed.update(order.actor_country_id for order in aid_orders)
            continue
        # Imported active agreements predate the first OpenPower invitation.
        if row.get("side_a_pending") or row.get("side_b_pending") or row["side_b_active"] or row["side_b_suspended"]:
            continue
        members = set(row["side_a_active"] or ())
        suspended = set(row["side_a_suspended"] or ())
        if not (members | suspended).issubset(eligible) or members & suspended:
            continue
        for cid in sorted(((members | suspended) & actors) - departed):
            if len(members) < 2:
                break
            if not _should_leave(row, cid, members, suspended, relations.get(cid, {}), values):
                continue
            principal = foreign_principal(state, cid)
            if principal is None:
                continue
            orders.append(SP2DiplomaticAction(principal, "leave_treaty", cid, treaty_id=row["treaty_id"]))
            # Later decisions see the projected roster, including earlier exits.
            members.discard(cid)
            suspended.discard(cid)
            departed.add(cid)
    if orders and not execute_foreign_departures(state, orders).accepted:
        return set()
    return departed
