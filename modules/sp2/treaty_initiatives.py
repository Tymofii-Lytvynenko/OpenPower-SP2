"""Autonomous foreign treaty initiatives and post-war annexations for Free Play.

Verified against SDK 1.5.7 Server/Source:
- sp2_ai.cpp:200-245 (GAI::AskForTradeEmbargo)
- sp2_ai.cpp:1224-1285 & sp2_annexation.cpp:13-75 (GAI::ShouldAnnexCountry / GAnnexation)
- sp2_ai.cpp:2230-2263 (ResearchPartnership creation & research condition tiering)
- sp2_ai.cpp:2309-2320 (CommonMarket creation)
- sp2_ai.cpp:2412-2457 (WeaponTrade & WeaponTradeEmbargo creation)
- sp2_economic_embargo.cpp:13-61 (GEconomicEmbargo target & 2-embargo cap)
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import authorized, foreign_principal
from sp2.country_borders import land_borders, region_adjacency_map
from sp2.country_labels import country_label
from sp2.diplomatic_pilot import DiplomaticContext, Row, build_diplomatic_context
from sp2.systems import annexation
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_WEAPON_TRADE,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    active_war_pairs,
    execute_diplomatic_action,
    treaty_join_blocker,
)
from sp2.transactions import atomic
from sp2.treaty_conditions import (
    DEFAULT_TREATY_CONDITIONS,
    RELATION_CONDITION_NOT_AT_WAR,
    RESEARCH_CONDITION_MIN_RATIO,
    DecodedTreatyConditions,
)
from sp2.treaty_finance import partnership_fees, proposal_budgets
from sp2.treaty_responses import observed_relations, partnership_response
from src.shared.state import GameState

# SDK sp2_constants.h & sp2_ai.cpp relation thresholds.
_GOOD_RELATION = 20.0
_FRIEND_RELATION = 60.0
_LOVE_RELATION = 80.0
_LIKE_RELATION = 40.0
_DISLIKE_RELATION = -40.0
_HATE_RELATION = -80.0
_MAX_EMBARGOES_PER_COUNTRY = 2
_MAX_INVITEES_PER_TREATY = 4
_RANK_PROXIMITY = 5
_NOT_AT_WAR_TERMS = DecodedTreatyConditions(
    relations_not_at_war=RELATION_CONDITION_NOT_AT_WAR
).as_tuple()


def _research_condition_tier(ratio: float) -> int:
    """Map country research budget ratio to SDK EConditionStatusResearch tier."""
    for tier, threshold in sorted(RESEARCH_CONDITION_MIN_RATIO.items(), reverse=True):
        if ratio >= threshold:
            return tier
    return 0


def _existing_type_state(
    treaties: pl.DataFrame, treaty_type: int
) -> tuple[set[int], set[frozenset[int]]]:
    """Return countries already enrolled in `treaty_type` and previously approached rosters."""
    enrolled: set[int] = set()
    rosters: set[frozenset[int]] = set()
    subset = treaties.filter(pl.col("treaty_type") == treaty_type)
    for row in subset.iter_rows(named=True):
        orig_a = cast(list[int], row.get("side_a_originals") or [])
        orig_b = cast(list[int], row.get("side_b_originals") or [])
        if orig_a or orig_b:
            rosters.add(frozenset((*orig_a, *orig_b)))
        for side in ("a", "b"):
            for status in ("active", "pending", "suspended"):
                enrolled.update(cast(list[int], row.get(f"side_{side}_{status}") or []))
    return enrolled, rosters


def _embargo_ledger(
    treaties: pl.DataFrame, treaty_type: int
) -> tuple[Counter[int], set[tuple[int, int]]]:
    """Count active/pending embargoes per imposer and collect existing (imposer, target) pairs."""
    counts: Counter[int] = Counter()
    pairs: set[tuple[int, int]] = set()
    subset = treaties.filter(pl.col("treaty_type") == treaty_type)
    for row in subset.iter_rows(named=True):
        if row.get("is_active") is not True and not row.get("side_a_pending"):
            continue
        imposers = set(cast(list[int], row.get("side_a_active") or [])) | set(
            cast(list[int], row.get("side_a_pending") or [])
        )
        targets = set(cast(list[int], row.get("side_b_active") or [])) | set(
            cast(list[int], row.get("side_b_pending") or [])
        )
        for imp in imposers:
            counts[imp] += 1
            for tgt in targets:
                pairs.add((imp, tgt))
    return counts, pairs


@atomic
def _propose_side_a_treaty(
    state: GameState,
    *,
    principal: str,
    sponsor: int,
    partners: tuple[int, ...],
    treaty_type: int,
    name: str,
    is_private: bool,
    conditions: tuple[int, ...],
    members: Mapping[int, Row],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    budgets: dict[int, tuple[float, float]],
) -> SP2DiplomaticActionResult:
    """Create a multilateral Side A treaty and resolve AI invitee responses atomically."""
    player = cast(int, state.globals["sp2_player_country_id"])
    offer = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            principal,
            "create_treaty",
            sponsor,
            treaty_type=treaty_type,
            name=name,
            is_private=is_private,
            side_a_invitees=partners,
            conditions=conditions,
        ),
    )
    if not offer.accepted:
        return offer

    accepted_ai = 0
    player_invited = player in partners
    active_ids = tuple(sorted(members))
    for cid in partners:
        if cid == player:
            continue
        responder = foreign_principal(state, cid)
        if responder is None:
            return SP2DiplomaticActionResult(False, "Missing partner grant")
        treaties_now = state.tables["sp2_treaties"]
        row = treaties_now.filter(pl.col("treaty_id") == offer.treaty_id).row(
            0, named=True
        )
        all_rows = tuple(treaties_now.iter_rows(named=True))
        ctx: DiplomaticContext = build_diplomatic_context(
            cid,
            members,
            {k: dict(v) for k, v in relations.items()},
            all_rows,
            hostile,
            active_ids,
            {},
            {},
        )
        answer = partnership_response(ctx, row, budgets, None)
        if answer is None:
            return SP2DiplomaticActionResult(False, "No autonomous treaty response")
        reply = execute_diplomatic_action(
            state,
            SP2DiplomaticAction(responder, answer[0], cid, treaty_id=offer.treaty_id),
        )
        if not reply.accepted:
            return reply
        if answer[0] == "join_treaty":
            accepted_ai += 1
    # Roll back an AI-only treaty if every AI invitee declined so we don't litter
    # inactive single-member shells in sp2_treaties.
    if not player_invited and accepted_ai == 0:
        return SP2DiplomaticActionResult(False, "All AI invitees declined")
    return offer


def _extract_diplomatic_roster(
    countries: pl.DataFrame,
) -> tuple[dict[int, Row], dict[int, int], dict[int, int], dict[int, float]]:
    """Extract active non-anarchy country rows and rank/strength indices."""
    needed = {
        "id",
        "activated",
        "gvt_type",
        "economic_rank",
        "economic_strength",
        "available_money",
    }
    if not needed <= set(countries.columns):
        return {}, {}, {}, {}
    active = countries.filter(pl.col("activated"), pl.col("id").is_unique())
    members: dict[int, Row] = {}
    econ_ranks: dict[int, int] = {}
    mil_ranks: dict[int, int] = {}
    strengths: dict[int, float] = {}
    for row in active.iter_rows(named=True):
        cid = cast(int, row["id"])
        members[cid] = row
        erank: object = row.get("economic_rank")
        estrength: object = row.get("economic_strength")
        if (
            isinstance(erank, int)
            and not isinstance(erank, bool)
            and erank > 0
            and isinstance(estrength, (int, float))
            and not isinstance(estrength, bool)
            and isfinite(float(estrength))
            and float(estrength) > 0.0
        ):
            econ_ranks[cid] = erank
            strengths[cid] = float(estrength)
        mrank: object = row.get("military_rank")
        if isinstance(mrank, int) and not isinstance(mrank, bool) and mrank > 0:
            mil_ranks[cid] = mrank
    return members, econ_ranks, mil_ranks, strengths


def _is_surplus_sponsor(
    cid: int,
    player: int,
    members: Mapping[int, Row],
    budgets: Mapping[int, tuple[float, float]],
) -> bool:
    if cid == player or cid not in budgets:
        return False
    row = members[cid]
    govt: object = row.get("gvt_type")
    money: object = row.get("available_money")
    return (
        isinstance(govt, int)
        and not isinstance(govt, bool)
        and govt > 1
        and isinstance(money, (int, float))
        and not isinstance(money, bool)
        and isfinite(float(money))
        and float(money) >= 0.0
        and budgets[cid][0] > budgets[cid][1]
    )


def _score_partner_candidates(
    sponsor: int,
    candidates: Sequence[int],
    *,
    borders: set[tuple[int, int]],
    min_relation: float,
    rank_map: Mapping[int, int],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    strengths: Mapping[int, float],
    extra_filter: set[int] | None,
) -> list[tuple[float, int]]:
    sponsor_rank = rank_map[sponsor]
    ties = relations.get(sponsor, {})
    scored: list[tuple[float, int]] = []
    for other in candidates:
        if other == sponsor or other not in rank_map or other not in strengths:
            continue
        if extra_filter is not None and other not in extra_filter:
            continue
        if (sponsor, other) not in borders and abs(
            rank_map[other] - sponsor_rank
        ) > _RANK_PROXIMITY:
            continue
        rel = ties.get(other)
        if rel is None or rel < min_relation or (sponsor, other) in hostile:
            continue
        scored.append((-rel, other))
    scored.sort()
    return scored


def _select_compatible_partners(
    sponsor: int,
    candidates: Sequence[int],
    *,
    borders: set[tuple[int, int]],
    min_relation: float,
    rank_map: Mapping[int, int],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    strengths: Mapping[int, float],
    budgets: Mapping[int, tuple[float, float]],
    player: int,
    extra_filter: set[int] | None = None,
) -> tuple[int, ...]:
    """Pick up to `_MAX_INVITEES_PER_TREATY` mutually non-hostile, fee-affordable partners."""
    if sponsor not in rank_map or sponsor not in strengths:
        return ()
    scored = _score_partner_candidates(
        sponsor,
        candidates,
        borders=borders,
        min_relation=min_relation,
        rank_map=rank_map,
        relations=relations,
        hostile=hostile,
        strengths=strengths,
        extra_filter=extra_filter,
    )
    chosen: list[int] = []
    for _, other in scored:
        if any((other, prev) in hostile for prev in chosen):
            continue
        trial = (sponsor, *chosen, other)
        fees = partnership_fees({cid: strengths[cid] for cid in trial})
        if not fees:
            continue
        if any(
            cid != player
            and (cid not in budgets or budgets[cid][0] < budgets[cid][1] + fee)
            for cid, fee in fees.items()
        ):
            continue
        chosen.append(other)
        if len(chosen) >= _MAX_INVITEES_PER_TREATY:
            break
    return tuple(sorted(chosen))


def _review_cooperative_creation(
    state: GameState,
    *,
    borders: set[tuple[int, int]],
    treaty_type: int,
    label: str,
    min_relation: float,
    is_private: bool,
    members: Mapping[int, Row],
    rank_map: Mapping[int, int],
    strengths: Mapping[int, float],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    budgets: dict[int, tuple[float, float]],
    player: int,
) -> int:
    """Create new Common Market, Research Partnership, or Weapon Trade agreements."""
    treaties = state.tables["sp2_treaties"]
    enrolled, rosters = _existing_type_state(treaties, treaty_type)
    created = 0
    for sponsor in sorted(members):
        if sponsor in enrolled or not _is_surplus_sponsor(
            sponsor, player, members, budgets
        ):
            continue
        principal = foreign_principal(state, sponsor)
        if principal is None:
            continue
        conds = _NOT_AT_WAR_TERMS
        extra_ok: set[int] | None = None
        if treaty_type == TREATY_RESEARCH_PARTNERSHIP:
            ratio = float(
                members[sponsor].get("budget_expense_ratio_research", 0.0) or 0.0
            )
            tier = _research_condition_tier(ratio)
            conds = DecodedTreatyConditions(
                research_level=tier,
                relations_not_at_war=RELATION_CONDITION_NOT_AT_WAR,
            ).as_tuple()
            min_ratio = RESEARCH_CONDITION_MIN_RATIO.get(tier, 0.0)
            extra_ok = {
                cid
                for cid, row in members.items()
                if float(row.get("budget_expense_ratio_research", 0.0) or 0.0)
                >= min_ratio
            }

        available = [cid for cid in members if cid not in enrolled and cid != sponsor]
        partners = _select_compatible_partners(
            sponsor,
            available,
            borders=borders if treaty_type == TREATY_COMMON_MARKET else set(),
            min_relation=min_relation,
            rank_map=rank_map,
            relations=relations,
            hostile=hostile,
            strengths=strengths,
            budgets=budgets,
            player=player,
            extra_filter=extra_ok,
        )
        if not partners or frozenset((sponsor, *partners)) in rosters:
            continue
        result = _propose_side_a_treaty(
            state,
            principal=principal,
            sponsor=sponsor,
            partners=partners,
            treaty_type=treaty_type,
            name=f"{label} — {country_label(state, sponsor)}",
            is_private=is_private,
            conditions=conds,
            members=members,
            relations=relations,
            hostile=hostile,
            budgets=budgets,
        )
        if result.accepted:
            enrolled.update((sponsor, *partners))
            rosters.add(frozenset((sponsor, *partners)))
            created += 1
    return created


def _try_join_existing_embargo(
    state: GameState, principal: str, actor: int, target: int
) -> bool:
    """SDK sp2_ai.cpp:226-245: weaker economy joins an existing public embargo on target."""
    treaties = state.tables["sp2_treaties"]
    for row in treaties.filter(
        pl.col("treaty_type") == TREATY_ECONOMIC_EMBARGO
    ).iter_rows(named=True):
        if row.get("is_private") is True or row.get("is_active") is not True:
            continue
        if target not in cast(list[int], row.get("side_b_active") or []):
            continue
        if actor in cast(list[int], row.get("side_a_active") or []) or actor in cast(
            list[int], row.get("side_b_active") or []
        ):
            continue
        if treaty_join_blocker(state, row, actor) is not None:
            continue
        res = execute_diplomatic_action(
            state,
            SP2DiplomaticAction(
                principal,
                "join_treaty",
                actor,
                treaty_id=cast(int, row["treaty_id"]),
                side="A",
            ),
        )
        if res.accepted:
            return True
    return False


def _apply_actor_economic_embargo(
    state: GameState,
    principal: str,
    actor: int,
    ties: Mapping[int, float],
    econ_ranks: Mapping[int, int],
    econ_counts: Counter[int],
    econ_pairs: set[tuple[int, int]],
    hostile: frozenset[tuple[int, int]],
) -> int:
    if econ_counts[actor] >= _MAX_EMBARGOES_PER_COUNTRY or actor not in econ_ranks:
        return 0
    econ_targets = sorted(
        (rel, other)
        for other, rel in ties.items()
        if other in econ_ranks
        and other != actor
        and rel < _DISLIKE_RELATION
        and (actor, other) not in econ_pairs
        and (actor, other) not in hostile
    )
    if not econ_targets:
        return 0
    _, target = econ_targets[0]
    if econ_ranks[actor] < econ_ranks[target]:
        res = execute_diplomatic_action(
            state,
            SP2DiplomaticAction(
                principal,
                "create_treaty",
                actor,
                treaty_type=TREATY_ECONOMIC_EMBARGO,
                name=f"Economic embargo — {country_label(state, actor)}",
                target_country_id=target,
                is_private=False,
                conditions=DEFAULT_TREATY_CONDITIONS,
            ),
        )
        ok = res.accepted
    else:
        ok = _try_join_existing_embargo(state, principal, actor, target)
    if ok:
        econ_counts[actor] += 1
        econ_pairs.add((actor, target))
        return 1
    return 0


def _apply_actor_weapon_embargo(
    state: GameState,
    principal: str,
    actor: int,
    ties: Mapping[int, float],
    members: Mapping[int, Row],
    wep_counts: Counter[int],
    wep_pairs: set[tuple[int, int]],
    hostile: frozenset[tuple[int, int]],
) -> int:
    if wep_counts[actor] >= _MAX_EMBARGOES_PER_COUNTRY:
        return 0
    wep_targets = sorted(
        (rel, other)
        for other, rel in ties.items()
        if other in members
        and other != actor
        and rel <= _HATE_RELATION
        and (actor, other) not in wep_pairs
        and (actor, other) not in hostile
    )
    if not wep_targets:
        return 0
    _, target = wep_targets[0]
    res = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            principal,
            "create_treaty",
            actor,
            treaty_type=TREATY_WEAPON_TRADE_EMBARGO,
            name=f"Weapon embargo — {country_label(state, actor)}",
            target_country_id=target,
            is_private=False,
            conditions=DEFAULT_TREATY_CONDITIONS,
        ),
    )
    if res.accepted:
        wep_counts[actor] += 1
        wep_pairs.add((actor, target))
        return 1
    return 0


def _strategic_rivals(
    actor: int,
    ties: Mapping[int, float],
    ranks: Mapping[int, int],
    borders: set[tuple[int, int]],
) -> dict[int, float]:
    return {
        other: score
        for other, score in ties.items()
        if (actor, other) in borders
        or (
            actor in ranks
            and other in ranks
            and abs(ranks[actor] - ranks[other]) <= _RANK_PROXIMITY
        )
    }


def _review_embargoes(
    state: GameState,
    *,
    borders: set[tuple[int, int]],
    members: Mapping[int, Row],
    mil_ranks: Mapping[int, int],
    econ_ranks: Mapping[int, int],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    player: int,
) -> int:
    """SDK GEconomicEmbargo & WeaponTradeEmbargo initiatives for disliked/hated rivals."""
    treaties = state.tables["sp2_treaties"]
    applied = 0
    # A recovered relationship may release an imposing government's slot.
    # Keep invitations, suspended parties and the player's orders untouched.
    for row in treaties.filter(
        pl.col("is_active"),
        pl.col("treaty_type").is_in(
            [TREATY_ECONOMIC_EMBARGO, TREATY_WEAPON_TRADE_EMBARGO]
        ),
    ).iter_rows(named=True):
        targets = row["side_b_active"] or []
        if not targets or row["side_a_pending"] or row["side_b_pending"]:
            continue
        for issuer in sorted(cast(list[int], row["side_a_active"] or [])):
            if (
                issuer == player
                or issuer not in members
                or cast(int, members[issuer].get("gvt_type") or 0) <= 1
            ):
                continue
            grant = foreign_principal(state, issuer)
            if grant and all(
                (issuer, target) not in hostile
                and relations.get(issuer, {}).get(target, -100) >= 0
                for target in targets
            ):
                result = execute_diplomatic_action(
                    state,
                    SP2DiplomaticAction(
                        grant,
                        "leave_treaty",
                        issuer,
                        treaty_id=cast(int, row["treaty_id"]),
                    ),
                )
                applied += int(result.accepted)
    treaties = state.tables["sp2_treaties"]
    econ_counts, econ_pairs = _embargo_ledger(treaties, TREATY_ECONOMIC_EMBARGO)
    wep_counts, wep_pairs = _embargo_ledger(treaties, TREATY_WEAPON_TRADE_EMBARGO)
    for actor in sorted(members):
        if actor == player or cast(int, members[actor].get("gvt_type") or 0) <= 1:
            continue
        principal = foreign_principal(state, actor)
        if principal is None:
            continue
        # A distant observer's disapproval alone does not establish a strategic stake.
        ties = relations.get(actor, {})

        applied += _apply_actor_economic_embargo(
            state,
            principal,
            actor,
            _strategic_rivals(actor, ties, econ_ranks, borders),
            econ_ranks,
            econ_counts,
            econ_pairs,
            hostile,
        )
        applied += _apply_actor_weapon_embargo(
            state,
            principal,
            actor,
            _strategic_rivals(actor, ties, mil_ranks, borders),
            members,
            wep_counts,
            wep_pairs,
            hostile,
        )
    return applied


def _should_annex_regions(
    holder: int,
    region_ids: Sequence[int],
    holder_owned: set[int],
    adjacency: Mapping[int, set[int]] | None,
    relations: Mapping[int, Mapping[int, float]],
) -> bool:
    """SDK GAI::ShouldAnnexCountry (sp2_ai.cpp:1224-1285) decision score."""
    if not region_ids:
        return False
    score = 0.0
    holder_ties = relations.get(holder, {})
    opinion_delta = 0.0
    for other, rel in holder_ties.items():
        if other == holder:
            continue
        if rel >= _LOVE_RELATION:
            opinion_delta += 0.5
        if rel <= _LIKE_RELATION:
            opinion_delta -= 0.1
    for rid in region_ids:
        if (
            adjacency is None
            or not holder_owned
            or adjacency.get(rid, set()) & holder_owned
        ):
            score += 1.0
        else:
            # Disconnected exclave without direct border carries SDK -2.0 penalty
            # unless world relations outweigh it.
            score -= 2.0
        score += opinion_delta
    return score > 0.0


def _collect_occupation_pairs(
    territories: pl.DataFrame, members: Mapping[int, Row], player: int
) -> tuple[set[tuple[int, int]], dict[int, set[int]]]:
    occupied_rows = territories.filter(
        pl.col("country_id") != pl.col("military_owner_id")
    ).select("id", "country_id", "military_owner_id")
    if occupied_rows.is_empty():
        return set(), {}
    pairs_seen = {
        (holder, owner)
        for _rid, owner, holder in cast(
            list[tuple[int, int, int]], occupied_rows.iter_rows()
        )
        if holder != player and holder in members and owner in members
    }
    if not pairs_seen:
        return set(), {}
    owned_by_country: dict[int, set[int]] = {}
    for rid, owner in cast(
        list[tuple[int, int]], territories.select("id", "country_id").iter_rows()
    ):
        owned_by_country.setdefault(owner, set()).add(rid)
    return pairs_seen, owned_by_country


def _review_annexations(
    state: GameState,
    *,
    members: Mapping[int, Row],
    relations: Mapping[int, Mapping[int, float]],
    hostile: frozenset[tuple[int, int]],
    player: int,
) -> int:
    """SDK GAnnexation: declare annexation on non-hostile occupied foreign regions."""
    territories = state.tables.get("sp2_territories")
    if (
        territories is None
        or territories.is_empty()
        or not {"id", "country_id", "military_owner_id"} <= set(territories.columns)
    ):
        return 0
    pairs_seen, owned_by_country = _collect_occupation_pairs(
        territories, members, player
    )
    if not pairs_seen:
        return 0
    adjacency = region_adjacency_map(state.tables)
    declared = 0
    for holder, owner in sorted(pairs_seen):
        if (holder, owner) in hostile or cast(
            int, members[holder].get("gvt_type") or 0
        ) <= 1:
            continue
        principal = foreign_principal(state, holder)
        region_ids, err = annexation.candidates(state.tables, holder, owner)
        if principal is None or err or not region_ids:
            continue
        if not _should_annex_regions(
            holder,
            region_ids,
            owned_by_country.get(holder, set()),
            adjacency,
            relations,
        ):
            continue
        res = execute_diplomatic_action(
            state,
            SP2DiplomaticAction(
                principal,
                "annex_regions",
                holder,
                treaty_type=annexation.TREATY_ANNEXATION,
                target_country_id=owner,
                region_ids=tuple(region_ids),
            ),
        )
        if res.accepted:
            declared += 1
    return declared


def review_treaty_initiatives(state: GameState) -> int:
    """Execute autonomous treaty creations (Common Market, Research, Weapon Trade, Embargoes, Annexation)."""
    data = state.globals
    if state.time.is_paused or data.get("sp2_foreign_management") is not True:
        return 0
    player_id = data.get("sp2_player_id")
    player = data.get("sp2_player_country_id")
    treaties = state.tables.get("sp2_treaties")
    relations_df = state.tables.get("sp2_relations")
    countries = state.tables.get("sp2_countries")
    if (
        not isinstance(player_id, str)
        or type(player) is not int
        or not authorized(state, player_id, player)
        or countries is None
        or treaties is None
        or relations_df is None
        or not {"country_a", "country_b", "relation"} <= set(relations_df.columns)
    ):
        return 0
    required_treaty_cols = {
        "treaty_id",
        "treaty_type",
        "is_active",
        "is_private",
        "side_a_active",
        "side_b_active",
        "side_a_pending",
        "side_b_pending",
        "side_a_originals",
        "side_b_originals",
        "conditions",
    }
    if not required_treaty_cols <= set(treaties.columns):
        return 0

    members, econ_ranks, mil_ranks, strengths = _extract_diplomatic_roster(countries)
    if len(members) < 2:
        return 0
    budgets = (
        proposal_budgets(countries, treaties)
        if "country_costs" in treaties.columns
        and "budget_expense_diplomacy" in countries.columns
        else {}
    )
    relations = observed_relations(relations_df, set(members))
    hostile = frozenset(active_war_pairs(state.tables.get("sp2_wars")))

    borders = land_borders(state.tables)
    total = 0
    if budgets:
        total += _review_cooperative_creation(
            state,
            borders=borders,
            treaty_type=TREATY_COMMON_MARKET,
            label="Common Market",
            min_relation=_GOOD_RELATION,
            is_private=False,
            members=members,
            rank_map=econ_ranks,
            strengths=strengths,
            relations=relations,
            hostile=hostile,
            budgets=budgets,
            player=player,
        )
        total += _review_cooperative_creation(
            state,
            borders=borders,
            treaty_type=TREATY_RESEARCH_PARTNERSHIP,
            label="Research Partnership",
            min_relation=_GOOD_RELATION,
            is_private=False,
            members=members,
            rank_map=econ_ranks,
            strengths=strengths,
            relations=relations,
            hostile=hostile,
            budgets=budgets,
            player=player,
        )
        total += _review_cooperative_creation(
            state,
            borders=borders,
            treaty_type=TREATY_WEAPON_TRADE,
            label="Weapon Trade",
            min_relation=_FRIEND_RELATION,
            is_private=True,
            members=members,
            rank_map=mil_ranks,
            strengths=strengths,
            relations=relations,
            hostile=hostile,
            budgets=budgets,
            player=player,
        )
    total += _review_embargoes(
        state,
        borders=borders,
        mil_ranks=mil_ranks,
        members=members,
        econ_ranks=econ_ranks,
        relations=relations,
        hostile=hostile,
        player=player,
    )
    total += _review_annexations(
        state,
        members=members,
        relations=relations,
        hostile=hostile,
        player=player,
    )
    return total
