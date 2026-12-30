"""Foreign partnership review prefers existing public agreements before new offers."""

from collections.abc import Iterator, Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.aid_cooperation import review_aid
from sp2.alliance_policy import review_alliances
from sp2.authority import authorized, foreign_principal
from sp2.country_management import PARTNERSHIP_INTERVAL
from sp2.economic_cooperation import propose_partnerships
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_RESEARCH_PARTNERSHIP,
    SP2DiplomaticAction,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.treaty_conditions import COND_RESEARCH_LEVEL, normalize_conditions
from sp2.treaty_departures import review_departures
from sp2.treaty_finance import (
    market_refusal,
    partnership_fees,
    proposal_budgets,
    relation_score,
    research_refusal,
)
from sp2.treaty_responses import declines_cooperation
from src.shared.state import GameState

# SDK 1.5.7 sp2_ai.cpp:2086-2122 (GAI::CreateOrJoinTreaty) evaluates public
# agreements via CountryShouldJoinTreaty (HandleCommonMarketOffer,
# HandleResearchPartnershipOffer, HandleEconomicPartnershipOffer).
_PUBLIC_TYPES = (
    TREATY_COMMON_MARKET,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_ECONOMIC_PARTNERSHIP,
)
_UNSETTLED = (
    "side_a_pending",
    "side_b_pending",
    "side_a_suspended",
    "side_b_suspended",
    "side_b_active",
    "pressure_members",
)


def _accepts_public_entry(
    kind: int,
    conditions: object,
    cid: int,
    members: list[int],
    values: list[float],
    ranks: Mapping[int, int],
    budget: tuple[float, float],
    fee: float,
    at_war: bool,
) -> bool:
    revenue, expenses = budget
    # Voluntary entry stays within current surplus capacity so pending and
    # active dues share one fiscal ceiling across periodic reviews.
    if revenue < expenses + fee:
        return False
    projected = (revenue, expenses + fee)
    if kind == TREATY_COMMON_MARKET:
        return market_refusal(projected, values, 0.0) is None
    if kind == TREATY_RESEARCH_PARTNERSHIP:
        better = sum(ranks[member] < ranks[cid] for member in members)
        raw_conditions = cast(list[int] | tuple[int, ...] | None, conditions)
        level = normalize_conditions(raw_conditions)[COND_RESEARCH_LEVEL]
        return research_refusal(projected, values, 0.0, better, level, at_war) is None
    return not declines_cooperation(values, 0.0)


def _extract_applicants(
    player_country: int,
    countries: pl.DataFrame,
    budgets: Mapping[int, tuple[float, float]],
    departed: set[int],
) -> tuple[dict[int, int], dict[int, float], set[int]]:
    fields = ("id", "economic_rank", "economic_strength", "available_money", "gvt_type")
    active = countries.filter(pl.col("activated")).select(fields)
    ids = cast(list[int], active["id"].to_list())
    rank_col = cast(list[int | None], active["economic_rank"].to_list())
    strength_col = cast(list[float | None], active["economic_strength"].to_list())
    money_col = cast(list[float | None], active["available_money"].to_list())
    govt_col = cast(list[int | None], active["gvt_type"].to_list())

    ranks: dict[int, int] = {}
    strengths: dict[int, float] = {}
    applicants: set[int] = set()
    for cid, rank, strength, money, govt in zip(
        ids, rank_col, strength_col, money_col, govt_col, strict=True
    ):
        if type(rank) is not int or rank <= 0 or strength is None:
            continue
        ranks[cid] = rank
        strengths[cid] = float(strength)
        if (
            cid in budgets
            and cid not in departed
            and cid != player_country
            and type(govt) is int
            and govt > 1
            and money is not None
            and isfinite(money)
            and money >= 0
            and budgets[cid][0] > budgets[cid][1]
        ):
            applicants.add(cid)
    return ranks, strengths, applicants


def _observed_ties(
    relations: pl.DataFrame, applicants: set[int]
) -> dict[tuple[int, int], float]:
    a, b = pl.col("country_a"), pl.col("country_b")
    # A pair with conflicting directions cannot establish consent or preference.
    observed = (
        relations.filter(a.is_in(applicants) | b.is_in(applicants))
        .select(
            pl.min_horizontal(a, b).alias("a"),
            pl.max_horizontal(a, b).alias("b"),
            "relation",
        )
        .filter(
            pl.struct("a", "b").is_unique(),
            pl.col("a") < pl.col("b"),
            pl.col("relation").is_between(-100, 100),
        )
    )
    a_col = cast(list[int], observed["a"].to_list())
    b_col = cast(list[int], observed["b"].to_list())
    rel_col = cast(list[float], observed["relation"].to_list())
    return {
        (left, right): float(value)
        for left, right, value in zip(a_col, b_col, rel_col, strict=True)
    }


def _review(
    state: GameState,
    player_country: int,
    treaties: pl.DataFrame,
    relations: pl.DataFrame,
    departed: set[int],
) -> None:
    countries = state.tables["sp2_countries"]
    fields = {"id", "economic_rank", "economic_strength", "available_money", "gvt_type"}
    if not fields.issubset(countries.columns):
        return
    budgets = proposal_budgets(countries, treaties)
    ranks, strengths, applicants = _extract_applicants(
        player_country, countries, budgets, departed
    )
    if not applicants:
        return
    treaties = treaties.filter(pl.col("treaty_type").is_in(list(_PUBLIC_TYPES)))
    ties = _observed_ties(relations, applicants)
    at_war = {a for a, _ in active_war_pairs(state.tables.get("sp2_wars"))}
    admitted: set[int] = set()
    changed: set[int] = set()
    # Recheck membership at command time. A new entrant consumes this review's fee quote.
    for _, treaty_id, cid in sorted(
        _choices(treaties, applicants, ranks, strengths, budgets, ties, at_war)
    ):
        if cid in admitted or treaty_id in changed:
            continue
        principal = foreign_principal(state, cid)
        if principal is None:
            continue
        action = SP2DiplomaticAction(principal, "join_treaty", cid, treaty_id=treaty_id)
        if execute_diplomatic_action(state, action).accepted:
            admitted.add(cid)
            changed.add(treaty_id)
    propose_partnerships(state, applicants - admitted, ranks, strengths, budgets, ties)


def _available_for_type(agreements: pl.DataFrame, applicants: set[int]) -> set[int]:
    # Do not undo a refusal, change an invitation or stack memberships.
    available = applicants.copy()
    for side in ("a", "b"):
        for status in ("active", "pending", "suspended"):
            enrolled = cast(
                list[int],
                agreements[f"side_{side}_{status}"].explode().drop_nulls().to_list(),
            )
            available.difference_update(enrolled)
    return available


def _row_choices(
    kind: int,
    row: Mapping[str, object],
    available: set[int],
    ranks: Mapping[int, int],
    strengths: Mapping[int, float],
    budgets: Mapping[int, tuple[float, float]],
    ties: Mapping[tuple[int, int], float],
    at_war: set[int],
) -> Iterator[tuple[float, int, int]]:
    if (
        not row["is_active"]
        or row["is_private"] is not False
        or any(row[k] for k in _UNSETTLED)
    ):
        return
    raw_members = cast(list[int] | None, row["side_a_active"]) or []
    members = sorted(raw_members)
    if (
        len(members) < 2
        or len(set(members)) != len(members)
        or not set(members) <= ranks.keys()
    ):
        return
    eligible = cast(list[int] | None, row.get("eligible_countries")) or []
    orig_a = cast(list[int] | None, row["side_a_originals"]) or []
    orig_b = cast(list[int] | None, row["side_b_originals"]) or []
    treaty_id = cast(int, row["treaty_id"])
    # A new bilateral offer can exist before the first eligibility refresh.
    candidates = available.intersection(eligible).difference(orig_a, orig_b)
    for cid in candidates:
        values = [ties.get((min(cid, k), max(cid, k)), float("nan")) for k in members]
        if any(not -100.0 <= value <= 100.0 for value in values):
            continue
        fees = partnership_fees({k: strengths[k] for k in (*members, cid)})
        if not fees or cid not in fees:
            continue
        if _accepts_public_entry(
            kind,
            row.get("conditions"),
            cid,
            members,
            values,
            ranks,
            budgets[cid],
            fees[cid],
            cid in at_war,
        ):
            yield -relation_score(values, len(members)), treaty_id, cid


def _choices(
    treaties: pl.DataFrame,
    applicants: set[int],
    ranks: Mapping[int, int],
    strengths: Mapping[int, float],
    budgets: Mapping[int, tuple[float, float]],
    ties: Mapping[tuple[int, int], float],
    at_war: set[int],
) -> Iterator[tuple[float, int, int]]:
    for kind in _PUBLIC_TYPES:
        agreements = treaties.filter(pl.col("treaty_type") == kind)
        available = _available_for_type(agreements, applicants)
        for row in agreements.iter_rows(named=True):
            yield from _row_choices(
                kind, row, available, ranks, strengths, budgets, ties, at_war
            )


def review_membership(state: GameState) -> None:
    data = state.globals
    due = data.get("sp2_next_membership_review")
    now = state.time.total_minutes
    if (
        state.time.is_paused
        or data.get("sp2_foreign_management") is not True
        or due is None
        or now < due
    ):
        return
    treaties = state.tables.get("sp2_treaties")
    relations = state.tables.get("sp2_relations")
    required = {
        "treaty_id",
        "treaty_type",
        "is_active",
        "is_private",
        "side_a_active",
        "side_a_originals",
        "side_b_originals",
        "country_costs",
        *_UNSETTLED,
    }
    pending = {"side_a_pending", "side_b_pending"}
    player_id = data.get("sp2_player_id")
    player_country = data.get("sp2_player_country_id")
    if (
        treaties is not None
        and required.difference(treaties.columns) in (set(), pending)
        and relations is not None
        and {"country_a", "country_b", "relation"} <= set(relations.columns)
        and isinstance(player_id, str)
        and type(player_country) is int
        and authorized(state, player_id, player_country)
    ):
        departed = review_departures(state)
        current = state.tables["sp2_treaties"]
        if pending.issubset(current.columns):
            _review(state, player_country, current, relations, departed)
            review_alliances(state, departed)
            review_aid(state, relations, departed)
    state.globals["sp2_next_membership_review"] = now + PARTNERSHIP_INTERVAL
