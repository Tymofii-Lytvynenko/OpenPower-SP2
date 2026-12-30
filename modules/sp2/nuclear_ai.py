"""Autonomous nuclear deterrence, retaliation, and escalation AI for Free Play.

Verified against SDK 1.5.7:
- Server/Source/sp2_ai_general_event_handler.cpp L20-185 (HandleNukeLaunchNotify):
  * Direct target retaliation scaled by `1 + max(2.0 - force_ratio, 0.1)`.
  * Allied-to-target retaliation when relation >= c_fRelationsLove (50.0), or
    alliance exit when relation <= c_fRelationsHate (-50.0).
  * Allied-to-attacker strike join when relation >= 50.0, or alliance exit <= -50.0.
  * Target selection: military/frontier when force_ratio <= 0.5 else civilian hub.
- Server/Source/sp2_launch_nuke.cpp L15-86 (GLaunchNuke):
  * Tactical 10% arsenal salvo against worst enemy (relation < -50.0) under
    severe existential threat (home territory heavily occupied).
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    SP2DiplomaticAction,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.treasury import balance_field
from src.shared.state import GameState

RELATIONS_LOVE = 50.0  # SDK sp2_constants.h c_fRelationsLove
RELATIONS_HATE = -50.0  # SDK sp2_constants.h c_fRelationsHate / c_fRelationsEnnemy
NUCLEAR_COOLDOWN_DAYS = 30.0
ESCALATION_OCCUPATION_RATIO = 0.40
RESEARCH_CASH_THRESHOLD = 40_000_000_000.0
PROCESSED_KEY = "sp2_nuclear_ai_processed"
COOLDOWN_KEY = "sp2_nuclear_ai_cooldown"


def _relation_lookup(relations: pl.DataFrame | None) -> dict[tuple[int, int], float]:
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


def _alliance_map(
    treaties: pl.DataFrame | None,
) -> tuple[dict[int, set[int]], dict[tuple[int, int], list[int]]]:
    allies: dict[int, set[int]] = {}
    treaty_ids: dict[tuple[int, int], list[int]] = {}
    if treaties is None or treaties.is_empty():
        return allies, treaty_ids
    if not {"treaty_id", "treaty_type", "is_active", "side_a_active"} <= set(
        treaties.columns
    ):
        return allies, treaty_ids
    active = treaties.filter(
        pl.col("is_active") & (pl.col("treaty_type") == TREATY_ALLIANCE)
    )
    for tid, members in cast(
        list[tuple[int, list[int] | None]],
        active.select("treaty_id", "side_a_active").iter_rows(),
    ):
        m_list = list(members or ())
        for a in m_list:
            for b in m_list:
                if a != b:
                    allies.setdefault(a, set()).add(b)
                    treaty_ids.setdefault((a, b), []).append(tid)
    return allies, treaty_ids


def _country_nuclear_stats(
    countries: pl.DataFrame,
) -> dict[int, tuple[float, float, float, float, int]]:
    """Return {cid: (nuclear_ready, amds_level, military_strength, cash, military_rank)}."""
    bal = balance_field(countries.columns)
    cols = [
        "id",
        *(
            name
            for name in (
                "nuclear_ready",
                "amds_level",
                "military_strength",
                "military_rank",
                "activated",
            )
            if name in countries.columns
        ),
    ]
    if bal and bal not in cols:
        cols.append(bal)
    stats: dict[int, tuple[float, float, float, float, int]] = {}
    for row in countries.select(cols).iter_rows(named=True):
        if row.get("activated") is False:
            continue
        cid = int(cast(int, row["id"]))
        n_ready = float(cast(float | int, row.get("nuclear_ready") or 0.0))
        amds = float(cast(float | int, row.get("amds_level") or 0.0))
        m_str = float(cast(float | int, row.get("military_strength") or 0.0))
        cash = float(cast(float | int, row.get(bal) or 0.0)) if bal else 0.0
        m_rank = int(cast(int, row.get("military_rank") or 999))
        stats[cid] = (n_ready, amds, m_str, cash, m_rank)
    return stats


def _missile_inventory(state: GameState) -> dict[int, list[tuple[int, int]]]:
    """Return {country_id: [(missile_id, qty), ...]} sorted deterministically."""
    missiles = state.tables.get("sp2_missiles")
    if missiles is None or missiles.is_empty():
        return {}
    if not {"missile_id", "country_id", "quantity"} <= set(missiles.columns):
        return {}
    inv: dict[int, list[tuple[int, int]]] = {}
    for mid, cid, qty in cast(
        list[tuple[int, int, int]],
        missiles.filter(pl.col("quantity") > 0)
        .sort("missile_id")
        .select("missile_id", "country_id", "quantity")
        .iter_rows(),
    ):
        inv.setdefault(cid, []).append((mid, qty))
    return inv


def _select_target_region(
    state: GameState, target_cid: int, *, prefer_military: bool
) -> int:
    """Choose the best enemy target region (military cluster if ratio <= 0.5 else civilian hub)."""
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"id", "country_id"} <= set(territories.columns):
        return 0
    owned = territories.filter(pl.col("country_id") == target_cid)
    if owned.is_empty():
        return 0
    if prefer_military:
        groups = state.tables.get("sp2_unit_groups")
        if groups is not None and {"owner_id", "region_id"} <= set(groups.columns):
            rids = set(cast(list[int], owned["id"].to_list()))
            counts: dict[int, int] = {}
            for rid in cast(
                list[int],
                groups.filter(
                    (pl.col("owner_id") == target_cid) & (pl.col("region_id") > 0)
                )["region_id"].to_list(),
            ):
                if rid in rids:
                    counts[rid] = counts.get(rid, 0) + 1
            if counts:
                return max(counts, key=lambda r: (counts[r], -r))
    if {"population_15", "population_15_65", "population_65"} <= set(owned.columns):
        ranked = owned.with_columns(
            (
                pl.col("population_15").fill_null(0)
                + pl.col("population_15_65").fill_null(0)
                + pl.col("population_65").fill_null(0)
            ).alias("_pop")
        ).sort(["_pop", "id"], descending=[True, False])
        return int(cast(int, ranked["id"][0]))
    return int(cast(int, owned.sort("id")["id"][0]))


def _launch_salvo(
    state: GameState,
    principal: str,
    actor: int,
    target_cid: int,
    desired_launches: int,
    *,
    prefer_military: bool,
    inventory: dict[int, list[tuple[int, int]]],
) -> int:
    """Dispatch up to `desired_launches` nuclear strikes via authoritative execute_military_action."""
    stock = inventory.get(actor)
    if not stock or desired_launches <= 0:
        return 0
    target_region = _select_target_region(
        state, target_cid, prefer_military=prefer_military
    )
    if target_region <= 0:
        return 0
    launched = 0
    for mid, qty in list(stock):
        if launched >= desired_launches:
            break
        shots = min(qty, desired_launches - launched)
        for _ in range(shots):
            res = execute_military_action(
                state,
                SP2MilitaryAction(
                    principal,
                    "launch_nuke",
                    actor,
                    target_country_id=target_cid,
                    target_region_id=target_region,
                    missile_id=mid,
                ),
            )
            if not res.accepted:
                break
            launched += 1
    return launched


def _leave_alliances_with(
    state: GameState,
    principal: str,
    actor: int,
    partner: int,
    treaty_ids: Mapping[tuple[int, int], list[int]],
) -> None:
    for tid in treaty_ids.get((actor, partner), ()):
        execute_diplomatic_action(
            state,
            SP2DiplomaticAction(principal, "leave_treaty", actor, treaty_id=tid),
        )


def _choose_retaliation_target(
    state: GameState,
    principal: str,
    ai_cid: int,
    source_cid: int,
    target_cid: int,
    stats: Mapping[int, tuple[float, float, float, float, int]],
    rels: Mapping[tuple[int, int], float],
    allies: Mapping[int, set[int]],
    alliance_tids: Mapping[tuple[int, int], list[int]],
) -> tuple[int, float]:
    ai_allies = allies.get(ai_cid, set())
    if target_cid == ai_cid:
        return source_cid, stats.get(source_cid, (0.0, 0.0, 0.0, 0.0, 999))[2]
    if target_cid in ai_allies:
        rel_tgt = rels.get((target_cid, ai_cid), 0.0)
        if rel_tgt >= RELATIONS_LOVE:
            return source_cid, stats.get(source_cid, (0.0, 0.0, 0.0, 0.0, 999))[2]
        if rel_tgt <= RELATIONS_HATE:
            _leave_alliances_with(state, principal, ai_cid, target_cid, alliance_tids)
        return 0, 0.0
    if source_cid in ai_allies:
        rel_src = rels.get((source_cid, ai_cid), 0.0)
        if rel_src >= RELATIONS_LOVE:
            return target_cid, stats.get(target_cid, (0.0, 0.0, 0.0, 0.0, 999))[2]
        if rel_src <= RELATIONS_HATE:
            _leave_alliances_with(state, principal, ai_cid, source_cid, alliance_tids)
    return 0, 0.0


def _evaluate_retaliation_for_ai(
    state: GameState,
    ai_cid: int,
    source_cid: int,
    target_cid: int,
    incoming_qty: int,
    stats: Mapping[int, tuple[float, float, float, float, int]],
    rels: Mapping[tuple[int, int], float],
    allies: Mapping[int, set[int]],
    alliance_tids: Mapping[tuple[int, int], list[int]],
    inventory: dict[int, list[tuple[int, int]]],
) -> int:
    """Apply SDK HandleNukeLaunchNotify response rules for a single AI nation."""
    if ai_cid == source_cid or source_cid == target_cid:
        return 0
    principal = foreign_principal(state, ai_cid)
    ai_stat = stats.get(ai_cid)
    if principal is None or ai_stat is None:
        return 0
    strike_target, opp_mil = _choose_retaliation_target(
        state,
        principal,
        ai_cid,
        source_cid,
        target_cid,
        stats,
        rels,
        allies,
        alliance_tids,
    )
    ai_n_ready, _amds, ai_mil, _cash, _rank = ai_stat
    if strike_target <= 0 or ai_n_ready < 1.0 or not inventory.get(ai_cid):
        return 0
    ratio = (ai_mil / opp_mil) if opp_mil > 0.0 else 2.0
    scale = 1.0 + max(2.0 - ratio, 0.1)
    desired = max(1, min(5, round(max(1, incoming_qty) * scale)))
    return _launch_salvo(
        state,
        principal,
        ai_cid,
        strike_target,
        desired,
        prefer_military=ratio <= 0.5,
        inventory=inventory,
    )


def review_nuclear_retaliation(state: GameState) -> int:
    """React to newly launched nuclear missiles (SDK HandleNukeLaunchNotify)."""
    if state.globals.get("sp2_foreign_management") is not True:
        return 0
    launched = state.tables.get("sp2_launched_nukes")
    countries = state.tables.get("sp2_countries")
    if launched is None or launched.is_empty() or countries is None:
        return 0
    if not {"missile_id", "attacker_country_id", "target_country_id"} <= set(
        launched.columns
    ):
        return 0

    raw_seen = cast(list[int], state.globals.get(PROCESSED_KEY, []))
    seen = set(raw_seen)
    fresh = [
        (int(mid), int(atk), int(tgt), int(qty or 1))
        for mid, atk, tgt, qty in cast(
            list[tuple[int, int, int, int | None]],
            launched.select(
                "missile_id", "attacker_country_id", "target_country_id", "qty"
            ).iter_rows(),
        )
        if int(mid) not in seen and int(tgt) > 0
    ]
    if not fresh:
        return 0

    stats = _country_nuclear_stats(countries)
    rels = _relation_lookup(state.tables.get("sp2_relations"))
    allies, alliance_tids = _alliance_map(state.tables.get("sp2_treaties"))
    inventory = _missile_inventory(state)
    total_retaliations = 0

    for mid, atk, tgt, qty in fresh:
        seen.add(mid)
        for ai_cid in sorted(stats):
            sent = _evaluate_retaliation_for_ai(
                state,
                ai_cid,
                atk,
                tgt,
                qty,
                stats,
                rels,
                allies,
                alliance_tids,
                inventory,
            )
            total_retaliations += sent
            if sent > 0:
                inventory = _missile_inventory(state)

    # Mark all newly spawned retaliation missiles as processed so two nuclear powers
    # do not recurse infinitely inside a single tick.
    after_launched = state.tables.get("sp2_launched_nukes")
    if after_launched is not None and "missile_id" in after_launched.columns:
        seen.update(
            int(m) for m in cast(list[int], after_launched["missile_id"].to_list())
        )
    state.globals[PROCESSED_KEY] = sorted(seen)[-500:]
    return total_retaliations


def _occupation_share(
    territories: pl.DataFrame | None, victim_cid: int, occupier_cid: int
) -> float:
    if territories is None or not {"country_id", "military_owner_id"} <= set(
        territories.columns
    ):
        return 0.0
    owned = territories.filter(pl.col("country_id") == victim_cid)
    if owned.is_empty():
        return 0.0
    occupied = owned.filter(pl.col("military_owner_id") == occupier_cid).height
    return occupied / owned.height


def _consider_nuclear_research(
    state: GameState,
    principal: str,
    ai_cid: int,
    stat: tuple[float, float, float, float, int],
    enemies: set[int],
    nuclear_powers: set[int],
) -> bool:
    n_ready, amds, _mil, cash, m_rank = stat
    if cash < RESEARCH_CASH_THRESHOLD or m_rank > 20:
        return False
    threatened = bool(enemies & nuclear_powers)
    if amds <= 0.0 and threatened:
        res = execute_military_action(
            state, SP2MilitaryAction(principal, "start_amds", ai_cid)
        )
        if res.accepted:
            return True
    if n_ready < 0.0 and enemies:
        res = execute_military_action(
            state, SP2MilitaryAction(principal, "start_nuclear_research", ai_cid)
        )
        return res.accepted
    return False


def _try_existential_strike(
    state: GameState,
    principal: str,
    ai_cid: int,
    enemies: set[int],
    aggr: float,
    nuclear_ready: float,
    rels: Mapping[tuple[int, int], float],
    territories: pl.DataFrame | None,
    inventory: dict[int, list[tuple[int, int]]],
) -> int:
    """Last-resort SDK GLaunchNuke: 10% arsenal tactical salvo when losing home territory."""
    if aggr < 0.5 or nuclear_ready < 1.0 or not inventory.get(ai_cid):
        return 0
    worst = [
        enemy
        for enemy in sorted(enemies)
        if rels.get((ai_cid, enemy), 0.0) < RELATIONS_HATE
        and _occupation_share(territories, ai_cid, enemy) >= ESCALATION_OCCUPATION_RATIO
    ]
    if not worst:
        return 0
    target = min(worst, key=lambda e: (rels.get((ai_cid, e), 0.0), e))
    total_qty = sum(qty for _, qty in inventory[ai_cid])
    return _launch_salvo(
        state,
        principal,
        ai_cid,
        target,
        max(1, int(total_qty * 0.1)),
        prefer_military=True,
        inventory=inventory,
    )


def review_nuclear_ai(state: GameState) -> int:
    """Periodic nuclear R&D and existential last-resort escalation (SDK GLaunchNuke)."""
    retaliations = review_nuclear_retaliation(state)
    if state.globals.get("sp2_foreign_management") is not True:
        return retaliations
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return retaliations

    day = float(cast(float | int, state.globals.get("sp2_game_time_days", 0.0)))
    aggr = float(cast(float | int, state.globals.get("sp2_ai_aggressiveness", 0.5)))
    cooldowns = dict(cast(dict[str, float], state.globals.get(COOLDOWN_KEY, {})))
    stats = _country_nuclear_stats(countries)
    nuclear_powers = {cid for cid, s in stats.items() if s[0] >= 1.0}
    war_pairs = active_war_pairs(state.tables.get("sp2_wars"))
    rels = _relation_lookup(state.tables.get("sp2_relations"))
    inventory = _missile_inventory(state)
    territories = state.tables.get("sp2_territories")
    actions = retaliations

    for ai_cid in sorted(stats):
        principal = foreign_principal(state, ai_cid)
        enemies = {other for me, other in war_pairs if me == ai_cid}
        if principal is None or not enemies or day < cooldowns.get(str(ai_cid), 0.0):
            continue
        if _consider_nuclear_research(
            state, principal, ai_cid, stats[ai_cid], enemies, nuclear_powers
        ):
            cooldowns[str(ai_cid)] = day + NUCLEAR_COOLDOWN_DAYS
            actions += 1
            continue
        sent = _try_existential_strike(
            state,
            principal,
            ai_cid,
            enemies,
            aggr,
            stats[ai_cid][0],
            rels,
            territories,
            inventory,
        )
        if sent > 0:
            cooldowns[str(ai_cid)] = day + NUCLEAR_COOLDOWN_DAYS
            actions += sent
            inventory = _missile_inventory(state)

    if cooldowns:
        state.globals[COOLDOWN_KEY] = cooldowns
    return actions
