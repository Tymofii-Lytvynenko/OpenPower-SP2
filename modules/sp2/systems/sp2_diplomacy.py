"""Authentic SP2 diplomatic relations, treaty lifecycle, embargoes, and action contracts.

Verified against SDK 1.5.7:
- sp2_data_access_layer.cpp L2019-2057: UpdateHumanDevelopmentBonus (type 13, 0.001 * (hdi_A - hdi_B))
- sp2_data_access_layer.cpp L2358-2376: OverallRelations (mean bilateral relation across valid countries)
- sp2_data_access_layer.cpp L2475-2479: Relation history cadence (7.0 days, 20-slot ring buffer)
- sp2_data_access_layer.cpp L3135-3180: CalculateExpectedRelations (hostile=-100, law=В±5, econ_model=10)
- sp2_world_behavior.cpp L2837-2848: Relation convergence (3650.0-day iteration period)
- sp2_world_behavior.cpp L2879-2970: IterateTreatiesSuspension & IterateLossRelationsFromPressure (15.0/yr)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar, cast

import numpy as np
import numpy.typing as npt
import polars as pl
from sp2 import relation_series
from sp2.authority import authorized, foreign_principal, known_country, valid_parameters
from sp2.debt_assumption import payment, settle_debt
from sp2.response_history import append_response
from sp2.systems import annexation, treaty_access
from sp2.systems.military_withdrawal import WITHDRAWAL_UNAVAILABLE, presence, withdraw
from sp2.systems.region_control import (
    LIBERATION_UNAVAILABLE,
    change_control,
    contested,
    occupied,
)
from sp2.systems.treaty_access import (
    TREATY_ALLIANCE,
    TREATY_COMMON_MARKET,
    TREATY_MILITARY_ACCESS,
    TREATY_RESEARCH_PARTNERSHIP,
    active_war_pairs,
)
from sp2.transactions import atomic
from sp2.treaty_conditions import (
    DEFAULT_TREATY_CONDITIONS,
    RELATION_CONDITION_NOT_AT_WAR,
    EligibilityIndex,
    TreatySnapshot,
    build_country_geo_index,
    country_meets_treaty_conditions,
    normalize_conditions,
)
from src.shared.actions import GameAction
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CACHE,
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)

DAYS_PER_YEAR = 365.0
RELATION_ITERATION_PERIOD_DAYS = 3650.0  # 10 years (sp2_constants.h L980)
RELATION_HISTORY_PERIOD_DAYS = relation_series.PERIOD  # Weekly (sp2_constants.h L1331)
RELATION_HISTORY_SLOTS = relation_series.SLOTS
PRESSURE_LOSS_PERIOD_DAYS = 2.0  # sp2_constants.h L755 (c_fIterationPeriodNukeNews)
PRESSURE_ANNUAL_RELATION_LOSS = 15.0  # sp2_constants.h L756
PRESSURE_ANNUAL_RELATION_LOSS_MILITARY_REMOVAL = 50.0  # sp2_constants.h L757

RELATIONS_DIFF_IN_LAW = 5.0  # sp2_constants.h L802
RELATIONS_DIFF_ECON_IDEOLOGY = 10.0  # sp2_constants.h L803
RELATIONS_ILLEGAL_CULTURE_PENALTY = 10.0  # sp2_data_access_layer.cpp L3188, L3222
RELATIONS_EMIGRATION_BORDER_PENALTY = 5.0  # sp2_data_access_layer.cpp L3245
CULTURAL_EXCHANGE_RELATION_GAIN = 1.0  # sp2_constants.h L750
NOBLE_CAUSE_RELATION_GAIN = 1.0  # sp2_constants.h L751
NOBLE_CAUSE_RELATION_LOSS = -2.0  # sp2_constants.h L752
HD_COLLAB_TREATY_BONUS = 0.001  # sp2_constants.h L748

active_allies = treaty_access.active_allies
compute_embargo_pairs_from_treaties = treaty_access.compute_embargo_pairs_from_treaties
transit_partner = treaty_access.transit_partner

TREATY_WAR = 1
TREATY_ECONOMIC_PARTNERSHIP = 6
TREATY_ECONOMIC_AID = 8
TREATY_FOREIGN_DEBT = 9
TREATY_ECONOMIC_EMBARGO = treaty_access.TREATY_ECONOMIC_EMBARGO
TREATY_WEAPON_TRADE = 11
TREATY_WEAPON_TRADE_EMBARGO = 12
EMBARGO_TYPES = frozenset({TREATY_ECONOMIC_EMBARGO, TREATY_WEAPON_TRADE_EMBARGO})
TREATY_HUMAN_DEV_COLLAB = 13
TREATY_CULTURAL_EXCHANGES = 14
TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL = 16
TREATY_NOBLE_CAUSE = 17
TREATY_FREE_REGION = 19

# SDK GTreaty::Ponctual (sp2_treaty.h L226-227): punctual treaties are deleted once
# both sides agree and bypass CountryCanJoinTreaty conditions (L4821). The SDK
# omits the predicate body. These offers have a single effect and no ongoing dues.
ONE_TIME_OFFERS = frozenset(
    {TREATY_FOREIGN_DEBT, TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL, TREATY_FREE_REGION}
)
PUNCTUAL_TREATY_TYPES = ONE_TIME_OFFERS | {TREATY_WAR, annexation.TREATY_ANNEXATION}

# Unilateral/hostile treaties where Side B cannot leave voluntarily or be suspended
# by eligibility reevaluation (SDK GTreaty::SideBCanLeave, sp2_data_control_layer.cpp L4777).
SIDE_B_UNILATERAL_TREATY_TYPES = frozenset(
    {
        TREATY_WAR,
        annexation.TREATY_ANNEXATION,
        *EMBARGO_TYPES,
    }
)


REQUESTABLE_TREATIES = frozenset(
    {
        TREATY_ECONOMIC_AID,
        TREATY_MILITARY_ACCESS,
        TREATY_FOREIGN_DEBT,
        TREATY_FREE_REGION,
    }
)


def _has_parties(
    treaty_type: int, side_a: Sequence[int], side_b: Sequence[int]
) -> bool:
    if treaty_type in (TREATY_ALLIANCE, TREATY_WEAPON_TRADE):
        return len(set(side_a)) >= 2 and not side_b
    if treaty_type == TREATY_MILITARY_ACCESS:
        return len(side_a) == len(side_b) == 1 and side_a[0] != side_b[0]
    # Aid is a transfer from A to B. Two consenting donors cannot activate
    # it before a recipient accepts, or after the last recipient leaves.
    if treaty_type == TREATY_ECONOMIC_AID:
        return bool(side_a and side_b)
    return len(side_a) >= 2 or bool(side_a and side_b)


def side_b_can_leave(treaty_type: int) -> bool:
    """Return True when Side B members participate voluntarily and are subject to suspension."""
    return int(treaty_type) not in SIDE_B_UNILATERAL_TREATY_TYPES


# Verified bilateral government-type relation modifiers (EGovernmentType 1..9 symmetric pairs).
# Cross-checked against 18,721 bilateral pairs in usa_day0.gss -> usa_day15.gss.
GVT_TYPE_RELATIONS: dict[tuple[int, int], float] = {
    (4, 4): 15.0,  # Theocracy - Theocracy
    (4, 6): 5.0,  # Theocracy - Monarchy
    (4, 7): -10.0,  # Theocracy - Communist
    (4, 9): -10.0,  # Theocracy - MultiPartyDemocracy
    (5, 5): 10.0,  # MilitaryDictatorship - MilitaryDictatorship
    (5, 8): -10.0,  # MilitaryDictatorship - SinglePartyDemocracy
    (5, 9): -20.0,  # MilitaryDictatorship - MultiPartyDemocracy
    (6, 6): 15.0,  # Monarchy - Monarchy
    (6, 7): -10.0,  # Monarchy - Communist
    (6, 9): -10.0,  # Monarchy - MultiPartyDemocracy
    (7, 7): 15.0,  # Communist - Communist
    (7, 9): -15.0,  # Communist - MultiPartyDemocracy
    (8, 8): 10.0,  # SinglePartyDemocracy - SinglePartyDemocracy
    (9, 9): 10.0,  # MultiPartyDemocracy - MultiPartyDemocracy
}


def relation_between_government_types(gvt_a: int, gvt_b: int) -> float:
    """Return SDK RelationBetweenGovernmentType(gvt_a, gvt_b) symmetric modifier."""
    key = (min(int(gvt_a), int(gvt_b)), max(int(gvt_a), int(gvt_b)))
    return GVT_TYPE_RELATIONS.get(key, 0.0)


def clamp_relation(val: float) -> float:
    return max(-100.0, min(100.0, float(val)))


def compute_human_development_bonuses(
    treaties: Sequence[tuple[int, bool, Sequence[int]]],
    hdi_by_country: Mapping[int, float],
) -> dict[int, float]:
    """SDK UpdateHumanDevelopmentBonus (sp2_data_access_layer.cpp L2019-2057)."""
    positions = {cid: i for i, cid in enumerate(hdi_by_country)}
    levels = np.asarray(list(hdi_by_country.values()), dtype=np.float64)
    bonuses = np.zeros(len(positions), dtype=np.float64)
    for treaty_type, is_active, members in treaties:
        if not is_active or treaty_type != TREATY_HUMAN_DEV_COLLAB:
            continue
        ids = np.array([positions[c] for c in members if c in positions], dtype=np.intp)
        if len(ids) < 2:
            continue
        values = levels[ids]
        # Preserve the exact row-major addition order per member across overlapping
        # memberships (bit-identical to unbuffered np.add.at on broadcast ids).
        gaps = values[:, None] - values
        np.maximum(0.0, gaps, out=gaps)
        gaps *= HD_COLLAB_TREATY_BONUS
        ids_list = cast(list[int], ids.tolist())
        if len(ids) == len(set(ids_list)):
            stacked = np.empty((len(ids) + 1, len(ids)), dtype=np.float64)
            stacked[0] = bonuses[ids]
            stacked[1:] = gaps
            bonuses[ids] = np.add.accumulate(stacked, axis=0)[-1]
        else:
            np.add.at(bonuses, np.broadcast_to(ids, gaps.shape), gaps)
    return dict(zip(positions, bonuses.tolist(), strict=True))


def _apply_illegal_culture_penalty(
    rel: float,
    present_a: Sequence[int],
    present_b: Sequence[int],
    illegal_a: Sequence[int],
    illegal_b: Sequence[int],
) -> float:
    """Subtract 10.0 per illegal religion/language overlap in SDK order (L3175-3242)."""
    set_b = set(present_b)
    set_a = set(present_a)
    for item in illegal_a:
        if item in set_b:
            rel -= RELATIONS_ILLEGAL_CULTURE_PENALTY
    for item in illegal_b:
        if item in set_a:
            rel -= RELATIONS_ILLEGAL_CULTURE_PENALTY
    return rel


def compute_expected_relation_pair(
    *,
    is_hostile: bool,
    db_history_mod: float,
    gvt_type_mod: float,
    laws_a: Sequence[bool],
    laws_b: Sequence[bool],
    econ_model_a: float,
    econ_model_b: float,
    religions_a: Sequence[int] = (),
    religions_b: Sequence[int] = (),
    illegal_religions_a: Sequence[int] = (),
    illegal_religions_b: Sequence[int] = (),
    languages_a: Sequence[int] = (),
    languages_b: Sequence[int] = (),
    illegal_languages_a: Sequence[int] = (),
    illegal_languages_b: Sequence[int] = (),
    emigration_closed_a: bool = False,
    emigration_closed_b: bool = False,
    treaty_bonus: float = 0.0,
    embargo_penalty: float = 0.0,
) -> float:
    """SDK CalculateExpectedRelations bilateral pair (sp2_data_access_layer.cpp L3154-3252)."""
    if is_hostile:
        return -100.0
    rel = float(db_history_mod) + float(gvt_type_mod)
    for la, lb in zip(laws_a, laws_b, strict=False):
        rel += (
            RELATIONS_DIFF_IN_LAW if (bool(la) == bool(lb)) else -RELATIONS_DIFF_IN_LAW
        )
    rel -= abs(float(econ_model_a) - float(econ_model_b)) * RELATIONS_DIFF_ECON_IDEOLOGY

    rel = _apply_illegal_culture_penalty(
        rel, religions_a, religions_b, illegal_religions_a, illegal_religions_b
    )
    rel = _apply_illegal_culture_penalty(
        rel, languages_a, languages_b, illegal_languages_a, illegal_languages_b
    )
    if bool(emigration_closed_a) != bool(emigration_closed_b):
        rel -= RELATIONS_EMIGRATION_BORDER_PENALTY

    rel = clamp_relation(rel)
    rel += float(treaty_bonus) - float(embargo_penalty)
    return clamp_relation(rel)


def _add_cultural_exchange_mods(
    mods: dict[tuple[int, int], float], members: list[int]
) -> None:
    for idx_i, ca in enumerate(members):
        for cb in members[idx_i + 1 :]:
            key = (ca, cb)
            mods[key] = mods.get(key, 0.0) + CULTURAL_EXCHANGE_RELATION_GAIN


def _add_noble_cause_mods(
    mods: dict[tuple[int, int], float], members: list[int], all_cids: list[int]
) -> None:
    mset = set(members)
    for ca in members:
        for other in all_cids:
            if other == ca:
                continue
            key = (min(ca, other), max(ca, other))
            delta = (
                NOBLE_CAUSE_RELATION_GAIN
                if other in mset
                else NOBLE_CAUSE_RELATION_LOSS
            )
            mods[key] = mods.get(key, 0.0) + delta


def compute_treaty_relation_modifiers(
    treaties: Sequence[tuple[int, bool, Sequence[int]]],
    all_country_ids: Sequence[int],
) -> dict[tuple[int, int], float]:
    """SDK CalculateExpectedRelations treaty pass (sp2_data_access_layer.cpp L3255-3320).

    - CulturalExchanges (14): +1.0 between active Side A members; the SDK inner
      loop starts at the first country, so each unordered pair gains once.
    - NobleCause (17): the SDK scans every country once per Side A member and
      adds the gain/loss to the stored pair each time. Member-vs-member pairs
      therefore gain +1.0 per shared treaty twice (+2.0), while member-vs-
      non-member pairs lose -2.0 once (only the member side is iterated).
    """
    mods: dict[tuple[int, int], float] = {}
    all_cids = [int(c) for c in all_country_ids]
    for ttype, is_active, side_a in treaties:
        if not is_active:
            continue
        members = sorted({int(c) for c in side_a})
        if ttype == TREATY_CULTURAL_EXCHANGES:
            _add_cultural_exchange_mods(mods, members)
        elif ttype == TREATY_NOBLE_CAUSE:
            _add_noble_cause_mods(mods, members, all_cids)
    return mods


def government_change_relation_delta(
    gvt_other: int, gvt_old: int, gvt_new: int
) -> float:
    """SDK ChangeGovernmentType (sp2_data_control_layer.cpp L630-637): one-shot bilateral delta.

    RelationBetweenGovernmentType(other, new) - RelationBetweenGovernmentType(other, old).
    Uses the verified GVT_TYPE_RELATIONS table; no fitted coefficient.
    """
    return relation_between_government_types(
        gvt_other, gvt_new
    ) - relation_between_government_types(gvt_other, gvt_old)


_RowDict = dict[str, object]


def _row_int(row: Mapping[str, object], key: str, default: int = 0) -> int:
    val = row.get(key, default)
    return int(cast(int, default if val is None else val))


def _row_float(row: Mapping[str, object], key: str, default: float = 0.0) -> float:
    val = row.get(key, default)
    return float(cast(float, default if val is None else val))


def _row_ints(row: Mapping[str, object], key: str) -> list[int]:
    val = cast(Sequence[int] | None, row.get(key))
    return [int(x) for x in (val or ())]


def _apply_single_gvt_change_rows(
    rows: list[_RowDict],
    cid: int,
    gvt_old: int,
    gvt_new: int,
    effective_gvt: Mapping[int, int],
    activated: Mapping[int, bool] | None,
) -> int:
    adjusted = 0
    for row in rows:
        a, b = _row_int(row, "country_a"), _row_int(row, "country_b")
        other = b if a == cid else (a if b == cid else None)
        if other is None or other == cid:
            continue
        if activated is not None and not activated.get(other, True):
            continue
        delta = government_change_relation_delta(effective_gvt[other], gvt_old, gvt_new)
        if delta != 0.0:
            row["relation"] = clamp_relation(_row_float(row, "relation") + delta)
            adjusted += 1
    return adjusted


def apply_government_change_relation_effects(
    state: GameState,
    changes: Mapping[int, tuple[int, int]],
) -> int:
    """Apply one government-change relation delta per affected pair. Returns rows adjusted.

    Mirrors ChangeGovernmentType: for every other activated country the stored relation
    moves by RelationBetweenGovernmentType(other, new) - RelationBetweenGovernmentType(other, old).
    Relations stay clamped to [-100, 100]. Only pairs present in sp2_relations are touched.
    """
    relations = state.tables.get("sp2_relations")
    countries = state.tables.get("sp2_countries")
    if (
        relations is None
        or relations.is_empty()
        or not {"country_a", "country_b", "relation"}.issubset(relations.columns)
        or countries is None
        or "gvt_type" not in countries.columns
    ):
        return 0
    gvt_rows = cast(
        list[tuple[int, int]], countries.select("id", "gvt_type").iter_rows()
    )
    gvt = {int(cid): int(gt) for cid, gt in gvt_rows}
    activated: dict[int, bool] | None = None
    if "activated" in countries.columns:
        act_rows = cast(
            list[tuple[int, object]], countries.select("id", "activated").iter_rows()
        )
        activated = {int(cid): bool(v) for cid, v in act_rows}

    rows = cast(list[_RowDict], relations.to_dicts())
    # Apply sequentially in deterministic country_id order using working government types
    # so simultaneous transitions in the same tick match sequential SDK ChangeGovernmentType
    # calls without double-counting the new-new term.
    effective_gvt = dict(gvt)
    for cid, (gvt_old, _gvt_new) in changes.items():
        if cid in effective_gvt:
            effective_gvt[cid] = int(gvt_old)

    adjusted = 0
    for cid in sorted(changes):
        gvt_old, gvt_new = changes[cid]
        if cid not in gvt or gvt[cid] != gvt_new:
            continue
        if activated is not None and not activated.get(cid, True):
            continue
        adjusted += _apply_single_gvt_change_rows(
            rows, cid, gvt_old, gvt_new, effective_gvt, activated
        )
        effective_gvt[cid] = int(gvt_new)
    if adjusted:
        state.update_table("sp2_relations", pl.DataFrame(rows))
    return adjusted


def compute_pressure_relation_losses(
    treaties: Sequence[Mapping[str, Any]],
    *,
    periods: int = 1,
) -> dict[tuple[int, int], float]:
    """SDK IterateLossRelationsFromPressure (sp2_world_behavior.cpp L2891-2970).

    Per 2.0-day news iteration a treaty's pressure members penalize every original
    member that has not accepted yet by c_fRelationLossAnnualyFromPressure (15/yr), and a
    pending RequestMilitaryPresenceRemoval treaty without pressure members penalizes its
    two original sides by c_fRelationLossAnnualyFromMilitaryRemoval (50/yr). Losses scale
    with the number of elapsed news periods. Returns undirected pair totals.
    """
    if periods <= 0:
        return {}
    loss_unit_pressure = (
        PRESSURE_LOSS_PERIOD_DAYS / 365.0
    ) * PRESSURE_ANNUAL_RELATION_LOSS
    loss_unit_removal = (
        PRESSURE_LOSS_PERIOD_DAYS / 365.0
    ) * PRESSURE_ANNUAL_RELATION_LOSS_MILITARY_REMOVAL
    losses: dict[tuple[int, int], float] = {}
    for row in treaties:
        pressure = set(_row_ints(row, "pressure_members"))
        originals_a = set(
            _row_ints(row, "side_a_originals") or _row_ints(row, "side_a_active")
        )
        originals_b = set(
            _row_ints(row, "side_b_originals") or _row_ints(row, "side_b_active")
        )
        active = set(_row_ints(row, "side_a_active")) | set(
            _row_ints(row, "side_b_active")
        )
        if pressure:
            pending = (originals_a | originals_b) - active
            for pres in pressure:
                for member in pending:
                    if member == pres:
                        continue
                    key = (min(pres, member), max(pres, member))
                    losses[key] = losses.get(key, 0.0) + periods * loss_unit_pressure
        elif (
            int(row.get("treaty_type", -1)) == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL
            and originals_a
            and originals_b
        ):
            country_a = min(originals_a)
            country_b = min(originals_b)
            if country_a != country_b:
                key = (min(country_a, country_b), max(country_a, country_b))
                losses[key] = losses.get(key, 0.0) + periods * loss_unit_removal
    return losses


def _reconcile_side_suspension(
    active: list[int],
    suspended: list[int],
    eligible: set[int],
) -> tuple[list[int], list[int], int]:
    """Suspend ineligible active members and reactivate newly eligible suspended ones."""
    transitions = 0
    new_act: list[int] = []
    new_susp = list(suspended)
    for cid in active:
        if cid not in eligible:
            if cid not in new_susp:
                new_susp.append(cid)
            transitions += 1
        else:
            new_act.append(cid)

    still_susp: list[int] = []
    reactivated: list[int] = []
    for cid in new_susp:
        if cid in eligible and cid not in new_act:
            reactivated.append(cid)
            transitions += 1
        else:
            still_susp.append(cid)
    new_act.extend(sorted(reactivated))
    return new_act, sorted(still_susp), transitions


@dataclass(frozen=True)
class _TreatySuspensionPatch:
    side_a_active: list[int]
    side_a_suspended: list[int]
    side_b_active: list[int] | None
    side_b_suspended: list[int] | None
    is_active: bool
    invalidate_costs: bool
    eligible_countries: list[int] | None = None


def _resolve_row_eligibility(
    ttype: int,
    side_a_act: list[int],
    side_a_susp: list[int],
    side_b_act: list[int],
    side_b_susp: list[int],
    conds: tuple[int, int, int, int, int, int],
    orig_elig: Sequence[int] | None,
    elig_index: EligibilityIndex | None,
    hostile_pairs: set[tuple[int, int]],
    cond_cache: dict[tuple[int, int, int, int, int, int], list[int]],
) -> tuple[set[int] | None, list[int] | None]:
    """Resolve current eligible country set and optional updated eligible_countries list."""
    if elig_index is not None and any(conds):
        # The first five criteria are independent of the treaty roster.
        # Only hostile endpoints can fail the final membership check.
        if conds not in cond_cache:
            cond_cache[conds] = elig_index.matching_countries(conds)
        computed = cond_cache[conds]
        if hostile_pairs and conds[5] == RELATION_CONDITION_NOT_AT_WAR:
            members = set(side_a_act) | set(side_a_susp)
            if side_b_can_leave(ttype):
                members.update(side_b_act)
                members.update(side_b_susp)
            excluded = {
                enemy
                for pair in hostile_pairs
                for member, enemy in (pair, pair[::-1])
                if member in members and member != enemy
            }
            if excluded:
                computed = [cid for cid in computed if cid not in excluded]
        updated_elig = computed if list(orig_elig or ()) != computed else None
        return set(computed), updated_elig
    if orig_elig is not None:
        return {int(x) for x in orig_elig}, None
    return None, None


def _reconcile_side_fast(
    active: list[int], suspended: list[int], eligible: set[int]
) -> tuple[list[int], list[int], int]:
    if not suspended and eligible.issuperset(active):
        return active, suspended, 0
    return _reconcile_side_suspension(active, suspended, eligible)


def _evaluate_treaty_suspension_row(
    raw_row: tuple[object, ...],
    col_idx: Mapping[str, int],
    elig_index: EligibilityIndex | None,
    hostile_pairs: set[tuple[int, int]],
    cond_cache: dict[tuple[int, int, int, int, int, int], list[int]],
) -> tuple[_TreatySuspensionPatch | None, int]:
    """Evaluate a single treaty row for eligibility changes and member suspension."""
    ttype = (
        int(cast(int, raw_row[col_idx["treaty_type"]]))
        if "treaty_type" in col_idx
        else -1
    )
    if ttype in PUNCTUAL_TREATY_TYPES:
        return None, 0

    def _int_list(name: str) -> list[int]:
        if name not in col_idx:
            return []
        vals = cast(Sequence[int] | None, raw_row[col_idx[name]])
        return [int(x) for x in (vals or ())]

    side_a_act = _int_list("side_a_active")
    side_a_susp = _int_list("side_a_suspended")
    side_b_act = _int_list("side_b_active")
    side_b_susp = _int_list("side_b_suspended")

    raw_conds = (
        cast(Sequence[int] | None, raw_row[col_idx["conditions"]])
        if "conditions" in col_idx
        else None
    )
    conds = (
        normalize_conditions(raw_conds, strict=False)
        if raw_conds is not None
        else DEFAULT_TREATY_CONDITIONS
    )
    orig_elig = (
        cast(Sequence[int] | None, raw_row[col_idx["eligible_countries"]])
        if "eligible_countries" in col_idx
        else None
    )
    eligible, updated_elig = _resolve_row_eligibility(
        ttype,
        side_a_act,
        side_a_susp,
        side_b_act,
        side_b_susp,
        conds,
        orig_elig,
        elig_index,
        hostile_pairs,
        cond_cache,
    )
    if eligible is None:
        return None, 0

    new_a_act, new_a_susp, trans_a = _reconcile_side_fast(
        side_a_act, side_a_susp, eligible
    )
    b_can_leave = side_b_can_leave(ttype)
    if b_can_leave:
        new_b_act, new_b_susp, trans_b = _reconcile_side_fast(
            side_b_act, side_b_susp, eligible
        )
    else:
        new_b_act, new_b_susp, trans_b = side_b_act, side_b_susp, 0

    row_trans = trans_a + trans_b
    if row_trans == 0 and updated_elig is None:
        return None, 0
    return (
        _TreatySuspensionPatch(
            side_a_active=new_a_act,
            side_a_suspended=new_a_susp,
            side_b_active=new_b_act if b_can_leave else None,
            side_b_suspended=new_b_susp if b_can_leave else None,
            is_active=_has_parties(ttype, new_a_act, new_b_act),
            invalidate_costs=row_trans > 0,
            eligible_countries=updated_elig,
        ),
        row_trans,
    )


def _apply_suspension_patches(
    state: GameState,
    treaties: pl.DataFrame,
    row_patches: Mapping[int, _TreatySuspensionPatch],
) -> None:
    rows = treaties.to_dicts()
    for row_i, patch in row_patches.items():
        row = rows[row_i]
        row["side_a_active"] = patch.side_a_active
        row["side_a_suspended"] = patch.side_a_suspended
        if patch.side_b_active is not None:
            row["side_b_active"] = patch.side_b_active
        if patch.side_b_suspended is not None:
            row["side_b_suspended"] = patch.side_b_suspended
        if patch.eligible_countries is not None:
            row["eligible_countries"] = patch.eligible_countries
        row["is_active"] = patch.is_active
        if patch.invalidate_costs:
            _invalidate_member_costs(row)
    _write_treaty_rows(state, rows)


def iterate_treaty_suspensions(
    state: GameState,
    *,
    geo_index: tuple[dict[int, set[int]], dict[int, set[int]]] | None = None,
) -> int:
    """SDK GDataControlLayer::ExecuteSuspension (sp2_data_control_layer.cpp L4754-4813).

    Deterministically recomputes `eligible_countries` when treaty `conditions` are present,
    suspends active members absent from `eligible_countries`, and reactivates suspended
    members back in `eligible_countries` on Side A and (when SideBCanLeave) Side B.
    Returns count of membership transitions.
    """
    treaties = state.tables.get("sp2_treaties")
    if treaties is None or treaties.is_empty():
        return 0
    if (
        "conditions" not in treaties.columns
        and "eligible_countries" not in treaties.columns
    ):
        return 0

    countries = state.tables.get("sp2_countries")
    can_eval = (
        countries is not None and not countries.is_empty() and "id" in countries.columns
    )
    hostile_pairs = (
        active_war_pairs(state.tables.get("sp2_wars")) if can_eval else set()
    )
    elig_index: EligibilityIndex | None = None
    if can_eval and countries is not None:
        resolved_geo = (
            geo_index
            if geo_index is not None
            else build_country_geo_index(state.tables.get("sp2_territories"))
        )
        elig_index = EligibilityIndex(countries, resolved_geo)

    # Read only the 8 columns needed to check whether any suspension or
    # eligibility list actually changes; materialize full `to_dicts()` ONLY
    # when a mutation occurs (avoids 114 full-row dict copies on quiet ticks).
    scan_cols = [
        c
        for c in (
            "treaty_type",
            "side_a_active",
            "side_a_suspended",
            "side_b_active",
            "side_b_suspended",
            "conditions",
            "eligible_countries",
            "is_active",
        )
        if c in treaties.columns
    ]
    col_idx = {c: i for i, c in enumerate(scan_cols)}
    scan_rows = cast(list[tuple[object, ...]], treaties.select(scan_cols).rows())
    transitions = 0
    row_patches: dict[int, _TreatySuspensionPatch] = {}
    cond_cache: dict[tuple[int, int, int, int, int, int], list[int]] = {}
    for row_i, raw_row in enumerate(scan_rows):
        patch, row_trans = _evaluate_treaty_suspension_row(
            raw_row, col_idx, elig_index, hostile_pairs, cond_cache
        )
        transitions += row_trans
        if patch is not None:
            row_patches[row_i] = patch

    if row_patches:
        _apply_suspension_patches(state, treaties, row_patches)
    return transitions


def compute_overall_relations(
    relations_df: pl.DataFrame,
    valid_country_ids: Sequence[int],
) -> dict[int, float]:
    """SDK OverallRelations (sp2_data_access_layer.cpp L2358-2376)."""
    valid_sorted = sorted({int(c) for c in valid_country_ids})
    if not valid_sorted:
        return {}
    if relations_df.is_empty():
        return dict.fromkeys(valid_sorted, 100.0)

    # Interleaved row-order accumulation matches sequential (a, b) row iteration
    # bit-for-bit without sorting or expanding a 2x Polars frame every tick.
    slot_by_cid = {cid: idx for idx, cid in enumerate(valid_sorted)}
    a_ser = relations_df["country_a"].cast(pl.Int64)
    b_ser = relations_df["country_b"].cast(pl.Int64)
    a_arr = cast(npt.NDArray[np.int64], a_ser.to_numpy())
    b_arr = cast(npt.NDArray[np.int64], b_ser.to_numpy())
    r_arr = cast(
        npt.NDArray[np.float64], relations_df["relation"].cast(pl.Float64).to_numpy()
    )

    a_max = cast(int | None, a_ser.max()) or 0
    b_max = cast(int | None, b_ser.max()) or 0
    a_min = cast(int | None, a_ser.min()) or 0
    b_min = cast(int | None, b_ser.min()) or 0
    max_id = max(valid_sorted[-1], a_max, b_max)
    if max_id < 65536 and a_min >= 0 and b_min >= 0:
        lut = np.full(max_id + 1, -1, dtype=np.intp)
        for cid, idx in slot_by_cid.items():
            if cid >= 0:
                lut[cid] = idx
        idx_a = lut[a_arr]
        idx_b = lut[b_arr]
        mask = np.logical_and(
            np.not_equal(a_arr, b_arr),
            np.logical_and(np.greater_equal(idx_a, 0), np.greater_equal(idx_b, 0)),
        )
        idx_a = idx_a[mask]
        idx_b = idx_b[mask]
        vals = r_arr[mask]
    else:
        ia_list: list[int] = []
        ib_list: list[int] = []
        v_list: list[float] = []
        a_list = cast(list[int], a_arr.tolist())
        b_list = cast(list[int], b_arr.tolist())
        r_list = cast(list[float], r_arr.tolist())
        for a_val, b_val, r_val in zip(a_list, b_list, r_list, strict=True):
            if a_val != b_val and a_val in slot_by_cid and b_val in slot_by_cid:
                ia_list.append(slot_by_cid[a_val])
                ib_list.append(slot_by_cid[b_val])
                v_list.append(r_val)
        idx_a = np.asarray(ia_list, dtype=np.intp)
        idx_b = np.asarray(ib_list, dtype=np.intp)
        vals = np.asarray(v_list, dtype=np.float64)

    n_valid = len(valid_sorted)
    sums = np.zeros(n_valid, dtype=np.float64)
    counts = np.zeros(n_valid, dtype=np.int64)
    m = len(vals)
    if m:
        interleaved_idx = np.empty(2 * m, dtype=np.intp)
        interleaved_idx[0::2] = idx_a
        interleaved_idx[1::2] = idx_b
        interleaved_val = np.empty(2 * m, dtype=np.float64)
        interleaved_val[0::2] = vals
        interleaved_val[1::2] = vals
        np.add.at(sums, interleaved_idx, interleaved_val)
        np.add.at(counts, interleaved_idx, 1)

    sums_list: list[float] = sums.tolist()
    counts_list: list[int] = counts.tolist()
    return {
        cid: (sums_list[i] / counts_list[i]) if counts_list[i] > 0 else 100.0
        for i, cid in enumerate(valid_sorted)
    }


def treaty_administrator(side_a: Sequence[int], side_b: Sequence[int]) -> int | None:
    """Deterministic administrator: first active Side A member, else first Side B member.

    SDK GTreaty tracks an explicit Creator; this module derives the administrator
    from membership order so succession is stable when the incumbent leaves or is
    suspended (a treaty never loses its administrator while members remain).
    """
    if side_a:
        return int(side_a[0])
    if side_b:
        return int(side_b[0])
    return None


def pending_treaty_invitations(row: Mapping[str, Any]) -> list[int]:
    """Countries invited by create_treaty that have not accepted yet (SDK pending members)."""
    return [
        int(country)
        for side in ("side_a_pending", "side_b_pending")
        for country in (row.get(side) or ())
    ]


# Explicit schema for treaty writes: skips per-row dtype inference on every
# action-driven rewrite while keeping identical stored values/dtypes.
_TREATY_ROW_SCHEMA: dict[str, pl.DataType | pl.datatypes.DataTypeClass] = {
    "treaty_id": pl.Int64,
    "name": pl.Utf8,
    "treaty_type": pl.Int64,
    "is_active": pl.Boolean,
    "is_private": pl.Boolean,
    "side_a_active": pl.List(pl.Int64),
    "side_b_active": pl.List(pl.Int64),
    "side_a_pending": pl.List(pl.Int64),
    "eligible_countries": pl.List(pl.Int64),
    "side_b_pending": pl.List(pl.Int64),
    "side_a_originals": pl.List(pl.Int64),
    "side_b_originals": pl.List(pl.Int64),
    "pressure_members": pl.List(pl.Int64),
    "conditions": pl.List(pl.Int64),
    "side_a_suspended": pl.List(pl.Int64),
    "side_b_suspended": pl.List(pl.Int64),
    "cost_country_ids": pl.List(pl.Int64),
    "country_costs": pl.List(pl.Float64),
}


def _invalidate_member_costs(row: dict[str, Any]) -> None:
    # Imported shares reflect the economic weights at treaty synchronization.
    # Only a change to this treaty requires a new division of its fees.
    if "country_costs" in row:
        row["country_costs"] = row["cost_country_ids"] = None


def _write_treaty_rows(state: GameState, rows: list[dict[str, Any]]) -> None:
    """Persist treaty rows with consistent pending/originals/pressure/conditions columns."""
    existing = state.tables.get("sp2_treaties")
    costs_enabled = existing is not None and "country_costs" in existing
    for row in rows:
        if costs_enabled:
            row.setdefault("country_costs", None)
            row.setdefault("cost_country_ids", None)
        row.setdefault("side_a_pending", [])
        row.setdefault("side_b_pending", [])
        row.setdefault("side_a_originals", row.get("side_a_active", []))
        row.setdefault("side_b_originals", row.get("side_b_active", []))
        row.setdefault("pressure_members", [])
        row.setdefault("conditions", list(DEFAULT_TREATY_CONDITIONS))
    if rows and all(k in _TREATY_ROW_SCHEMA for row in rows for k in row):
        keys: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key not in seen:
                    seen.add(key)
                    keys.append(key)
        frame = pl.DataFrame(rows, schema={k: _TREATY_ROW_SCHEMA[k] for k in keys})
    else:
        # Unknown extra columns would be silently dropped by an explicit schema;
        # fall back to inference so no stored field can ever be lost.
        frame = pl.DataFrame(rows, infer_schema_length=None)
    state.update_table("sp2_treaties", frame)


@dataclass
class SP2DiplomaticAction(GameAction):
    """UI-independent OpenPower GameAction contract for SP2 diplomatic & treaty actions.

    Consent lifecycle (SDK sp2_data_control_layer.cpp CreateNewTreaty/JoinTreaty):
    Embargo targets are bound immediately. For voluntary participation,
    the invitation stays pending until the invited country accepts via join_treaty
    or declines via leave_treaty. While an invitation is outstanding, no other
    country may join, and consent cannot bypass mandatory treaty conditions.
    """

    player_id: str = "player"
    action_type: str = ""  # create_treaty | join_treaty | leave_treaty | suspend_member | terminate_treaty
    actor_country_id: int = 0
    treaty_id: int = 0
    treaty_type: int = TREATY_ECONOMIC_PARTNERSHIP
    name: str = ""
    side: str = "A"  # "A" or "B"
    target_country_id: int = 0
    is_private: bool = False
    conditions: tuple[int, ...] | None = None
    # target_country_id is still the first side B recipient for older clients.
    side_a_invitees: tuple[int, ...] = ()
    side_b_invitees: tuple[int, ...] = ()
    region_ids: tuple[int, ...] = ()


def _invitation_sides(
    state: GameState, action: SP2DiplomaticAction
) -> tuple[list[int], list[int]] | None:
    """Validate both lists before any writes, including JSON-decoded lists."""
    a, b = action.side_a_invitees, action.side_b_invitees
    if not isinstance(a, (tuple, list)) or not isinstance(b, (tuple, list)):
        return None
    countries = state.tables["sp2_countries"]
    if len(a) + len(b) >= countries.height:
        return None
    second = [action.target_country_id] if action.target_country_id else []
    second.extend(b)
    invited = [*a, *second]
    if any(type(cid) is not int or cid <= 0 for cid in invited):
        return None
    if len(set(invited)) != len(invited) or action.actor_country_id in invited:
        return None
    if "activated" in countries.columns:
        countries = countries.filter(pl.col("activated"))
    ids = countries["id"].to_list()
    if any(ids.count(cid) != 1 for cid in invited):
        return None
    return sorted(a), sorted(second)


@dataclass(frozen=True)
class SP2DiplomaticActionResult:
    accepted: bool
    reason: str
    treaty_id: int = 0


def _country_eligible_for_conditions(
    state: TreatySnapshot,
    hostile_pairs: set[tuple[int, int]],
    candidate: int,
    conds: tuple[int, int, int, int, int, int],
    members: set[int],
) -> bool:
    if not any(conds):
        return True
    countries_df = state.tables.get("sp2_countries")
    if (
        countries_df is None
        or countries_df.is_empty()
        or "id" not in countries_df.columns
    ):
        return False
    matched = countries_df.filter(pl.col("id").cast(pl.Int64) == int(candidate))
    if matched.is_empty():
        return False
    c_row = matched.to_dicts()[0]
    conts, geos = (
        build_country_geo_index(state.tables.get("sp2_territories"))
        if conds[0] != 0
        else ({}, {})
    )
    return country_meets_treaty_conditions(
        c_row,
        conds,
        member_countries=members,
        hostile_pairs=hostile_pairs,
        country_continents=conts.get(int(candidate), ()),
        country_geogroups=geos.get(int(candidate), ()),
        check_for_relations=True,
    )


def treaty_join_blocker(
    state: TreatySnapshot, row: Mapping[str, object], actor: int
) -> str | None:
    """Check current conditions for a public applicant or an invited country."""
    pending = pending_treaty_invitations(row)
    if pending and actor not in pending:
        return "Consent pending"
    if row.get("is_private") and actor not in pending:
        return "Private treaty or invalid side"
    if _row_int(row, "treaty_type") not in PUNCTUAL_TREATY_TYPES:
        members = (
            set(_row_ints(row, "side_a_active"))
            | set(_row_ints(row, "side_b_active"))
            | set(pending)
        )
        hostile_pairs = active_war_pairs(state.tables.get("sp2_wars"))
        if any((actor, member) in hostile_pairs for member in members):
            return "At war with member"
        raw = cast(Sequence[int] | None, row.get("conditions"))
        conds = (
            normalize_conditions(raw, strict=False)
            if raw is not None
            else DEFAULT_TREATY_CONDITIONS
        )
        if not _country_eligible_for_conditions(
            state, hostile_pairs, actor, conds, members
        ):
            return "Country not eligible"
    elif actor in pending:
        return None
    eligible = cast(Sequence[int] | None, row.get("eligible_countries"))
    if eligible is not None and actor not in eligible:
        return "Country not eligible"
    return None


def _remove_membership(
    row: dict[str, object],
    actor: int,
    pending: Sequence[int],
) -> SP2DiplomaticActionResult:
    # A suspended country must relinquish its place as well, or the next
    # eligibility refresh can reinstate it without a new agreement.
    fields = (
        ("side_a_pending", "side_b_pending")
        if actor in pending
        else (
            "side_a_active",
            "side_b_active",
            "side_a_suspended",
            "side_b_suspended",
        )
    )
    affected = [field for field in fields if actor in _row_ints(row, field)]
    tid = _row_int(row, "treaty_id")
    if not affected:
        return SP2DiplomaticActionResult(
            False, "Country is not an active member", treaty_id=tid
        )
    for field in affected:
        row[field] = [country for country in _row_ints(row, field) if country != actor]
    row["is_active"] = _has_parties(
        _row_int(row, "treaty_type"),
        _row_ints(row, "side_a_active"),
        _row_ints(row, "side_b_active"),
    )
    reason = "Invitation declined" if actor in pending else "leave_treaty applied"
    return SP2DiplomaticActionResult(True, reason, treaty_id=tid)


REVIEWED_MEMBERSHIPS = (
    TREATY_ALLIANCE,
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_ECONOMIC_AID,
)


def _can_review_withdrawal(row: Mapping[str, Any], actor: int) -> bool:
    if not row["is_active"] or row["treaty_type"] not in REVIEWED_MEMBERSHIPS:
        return False
    pending = pending_treaty_invitations(row)
    if row["treaty_type"] == TREATY_ECONOMIC_AID:
        donors = set(row["side_a_active"]) | set(row.get("side_a_suspended") or ())
        return bool(
            row["side_a_active"]
            and row["side_b_active"]
            and actor in donors
            and actor not in pending
        )
    return not (row["side_b_active"] or row.get("side_b_suspended") or pending)


@atomic
def execute_foreign_departures(
    state: GameState,
    orders: Sequence[SP2DiplomaticAction],
) -> SP2DiplomaticActionResult:
    """Commit one scheduled review with a single roster write and rollback boundary."""
    treaties = state.tables["sp2_treaties"]
    if (
        not orders
        or state.time.is_paused
        or treaties["treaty_id"].n_unique() != treaties.height
    ):
        return SP2DiplomaticActionResult(False, "Invalid membership review")
    rows = treaties.to_dicts()
    by_id = {r["treaty_id"]: r for r in rows}
    player = cast(int, state.globals["sp2_player_country_id"])
    seen: set[int] = set()
    for order in orders:
        actor = order.actor_country_id
        if (
            not valid_parameters(order)
            or actor in seen
            or order
            != SP2DiplomaticAction(
                order.player_id, "leave_treaty", actor, treaty_id=order.treaty_id
            )
            or foreign_principal(state, actor) != order.player_id
        ):
            return SP2DiplomaticActionResult(False, "Invalid foreign withdrawal")
        row = by_id.get(order.treaty_id)
        if row is None or not _can_review_withdrawal(row, actor):
            return SP2DiplomaticActionResult(False, "Not a reviewable membership")
        result = _remove_membership(row, actor, ())
        if not result.accepted:
            return result
        _invalidate_member_costs(row)
        seen.add(actor)
        player_present = player in row["side_a_active"]
        if row["treaty_type"] == TREATY_ECONOMIC_AID:
            player_present = player_present or any(
                player in (row.get(field) or ())
                for field in (
                    "side_a_pending",
                    "side_a_suspended",
                    "side_b_active",
                    "side_b_pending",
                    "side_b_suspended",
                )
            )
        if player_present:
            append_response(
                state,
                player=player,
                responder=actor,
                kind="treaty",
                proposal=order.treaty_id,
                proposal_name=row.get("name"),
                outcome="withdraw",
            )
    _write_treaty_rows(state, rows)
    return SP2DiplomaticActionResult(True, "Memberships updated")


_SUPPORTED_CREATE_TREATY_TYPES = frozenset(
    {
        TREATY_ALLIANCE,
        TREATY_WAR,
        TREATY_MILITARY_ACCESS,
        TREATY_ECONOMIC_PARTNERSHIP,
        TREATY_COMMON_MARKET,
        TREATY_ECONOMIC_AID,
        TREATY_FOREIGN_DEBT,
        TREATY_ECONOMIC_EMBARGO,
        TREATY_WEAPON_TRADE,
        TREATY_WEAPON_TRADE_EMBARGO,
        TREATY_HUMAN_DEV_COLLAB,
        TREATY_CULTURAL_EXCHANGES,
        TREATY_RESEARCH_PARTNERSHIP,
        TREATY_NOBLE_CAUSE,
        TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
        TREATY_FREE_REGION,
    }
)


def _empty_treaties_frame() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "treaty_id": pl.Int64,
            "name": pl.Utf8,
            "treaty_type": pl.Int64,
            "is_active": pl.Boolean,
            "is_private": pl.Boolean,
            "side_a_active": pl.List(pl.Int64),
            "side_b_active": pl.List(pl.Int64),
            "side_b_pending": pl.List(pl.Int64),
            "side_a_originals": pl.List(pl.Int64),
            "side_b_originals": pl.List(pl.Int64),
            "pressure_members": pl.List(pl.Int64),
            "conditions": pl.List(pl.Int64),
        }
    )


def _validate_diplomatic_envelope(
    state: GameState, treaties: pl.DataFrame, action: SP2DiplomaticAction
) -> SP2DiplomaticActionResult | None:
    if not {
        "treaty_id",
        "side_a_active",
        "side_b_active",
        "treaty_type",
        "is_active",
    }.issubset(treaties.columns):
        return SP2DiplomaticActionResult(False, "Unsupported treaty layout")
    if (
        type(action.treaty_id) is not int
        or type(action.treaty_type) is not int
        or type(action.is_private) is not bool
        or type(action.name) is not str
    ):
        return SP2DiplomaticActionResult(False, "Invalid treaty parameters")
    if not valid_parameters(action):
        return SP2DiplomaticActionResult(False, "Malformed action parameters")
    if not authorized(state, action.player_id, action.actor_country_id):
        return SP2DiplomaticActionResult(False, "Unauthorized actor")
    if type(action.target_country_id) is not int or (
        action.target_country_id and not known_country(state, action.target_country_id)
    ):
        return SP2DiplomaticActionResult(False, "Invalid target")
    if not isinstance(action.region_ids, (list, tuple)) or any(
        type(rid) is not int or rid <= 0 for rid in action.region_ids
    ):
        return SP2DiplomaticActionResult(False, "Invalid region IDs")
    return None


def _handle_annex_regions(
    state: GameState, action: SP2DiplomaticAction
) -> SP2DiplomaticActionResult:
    if (
        action.treaty_type != annexation.TREATY_ANNEXATION
        or action.side != "A"
        or action.treaty_id
        or not action.target_country_id
        or action.side_a_invitees
        or action.side_b_invitees
        or action.conditions is not None
    ):
        return SP2DiplomaticActionResult(False, "Invalid annexation declaration")
    error = annexation.declare(
        state, action.actor_country_id, action.target_country_id, action.region_ids
    )
    return SP2DiplomaticActionResult(
        not error, error or "Annexation started for 180 days"
    )


def _validate_liberation_create_rules(
    state: GameState,
    action: SP2DiplomaticAction,
    conds: tuple[int, int, int, int, int, int],
    holders: list[int],
    owners: list[int],
) -> SP2DiplomaticActionResult | None:
    if len(holders) != 1 or len(owners) != 1 or any(conds):
        return SP2DiplomaticActionResult(
            False, "Liberation requires one country on each side"
        )
    regions = occupied(state.tables, holders[0], owners[0])
    if (
        not regions
        or list(action.region_ids) != regions
        or contested(state.tables, regions)
    ):
        return SP2DiplomaticActionResult(False, LIBERATION_UNAVAILABLE)
    return None


def _validate_create_type_rules(
    state: GameState,
    action: SP2DiplomaticAction,
    countries: pl.DataFrame,
    conds: tuple[int, int, int, int, int, int],
    side_a: list[int],
    side_b: list[int],
    pending_a: list[int],
    pending_b: list[int],
) -> SP2DiplomaticActionResult | None:
    actor = action.actor_country_id
    if action.treaty_type == TREATY_FREE_REGION:
        return _validate_liberation_create_rules(
            state, action, conds, side_a + pending_a, side_b + pending_b
        )
    if action.treaty_type == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL:
        if pending_a or len(pending_b) != 1 or any(conds):
            return SP2DiplomaticActionResult(
                False, "Withdrawal requires one country on each side"
            )
        if not presence(state.tables, actor, pending_b[0]):
            return SP2DiplomaticActionResult(False, "No military presence to withdraw")
    if action.treaty_type == TREATY_FOREIGN_DEBT:
        if any(conds):
            return SP2DiplomaticActionResult(
                False, "Debt settlement has no ongoing conditions"
            )
        plan = payment(countries, side_a + pending_a, side_b + pending_b)
        if plan is None or not plan.debts:
            return SP2DiplomaticActionResult(False, "No verifiable foreign debt")
    if action.treaty_type == TREATY_MILITARY_ACCESS and not _has_parties(
        TREATY_MILITARY_ACCESS, side_a + pending_a, side_b + pending_b
    ):
        return SP2DiplomaticActionResult(
            False, "Military access requires one country on each side"
        )
    return None


def _validate_create_eligibility_and_dups(
    state: GameState,
    rows: list[_RowDict],
    action: SP2DiplomaticAction,
    conds: tuple[int, int, int, int, int, int],
    side_b: list[int],
    pending_a: list[int],
    pending_b: list[int],
    embargo: bool,
) -> SP2DiplomaticActionResult | None:
    actor = action.actor_country_id
    members = {actor, *pending_a, *pending_b}
    if int(action.treaty_type) not in PUNCTUAL_TREATY_TYPES:
        hostile_pairs = active_war_pairs(state.tables.get("sp2_wars"))
        if any(a in members and b in members for a, b in hostile_pairs):
            return SP2DiplomaticActionResult(False, "At war with target")
        if not _country_eligible_for_conditions(
            state, hostile_pairs, actor, conds, members
        ):
            return SP2DiplomaticActionResult(
                False, "Actor not eligible for treaty conditions"
            )
        invitees = pending_a if embargo else pending_a + pending_b
        if any(
            not _country_eligible_for_conditions(
                state, hostile_pairs, cid, conds, members
            )
            for cid in invitees
        ):
            return SP2DiplomaticActionResult(
                False, "Target not eligible for treaty conditions"
            )
    # Duplicate/conflicting command guard: an identical live treaty (same type and
    # same member set, invited or accepted) must not be created twice.
    check_targets = (
        embargo
        or action.treaty_type in ONE_TIME_OFFERS
        or action.treaty_type == TREATY_ECONOMIC_AID
    )
    for existing in rows:
        existing_members = (
            set(_row_ints(existing, "side_a_active"))
            | set(_row_ints(existing, "side_b_active"))
            | set(pending_treaty_invitations(existing))
        )
        if check_targets:
            targets = set(_row_ints(existing, "side_b_active")) | set(
                _row_ints(existing, "side_b_pending")
            )
            if targets != set(side_b + pending_b):
                continue
        if (
            _row_int(existing, "treaty_type") == int(action.treaty_type)
            and existing_members == members
        ):
            return SP2DiplomaticActionResult(
                False,
                "Duplicate treaty command",
                treaty_id=_row_int(existing, "treaty_id"),
            )
    return None


def _validate_create_sides(
    state: GameState,
    action: SP2DiplomaticAction,
    conds: tuple[int, int, int, int, int, int],
) -> tuple[list[int], list[int], list[int], list[int]] | SP2DiplomaticActionResult:
    actor = action.actor_country_id
    if action.treaty_type not in _SUPPORTED_CREATE_TREATY_TYPES:
        return SP2DiplomaticActionResult(False, "Unsupported treaty type")
    if actor == action.target_country_id:
        return SP2DiplomaticActionResult(False, "Invalid actor_country_id")
    invitations = _invitation_sides(state, action)
    if invitations is None:
        return SP2DiplomaticActionResult(False, "Invalid treaty invitations")
    pending_a, pending_b = invitations
    if action.treaty_type == TREATY_WEAPON_TRADE and (not pending_a or pending_b):
        return SP2DiplomaticActionResult(False, "Weapon trade requires side A partners")
    # SDK CreateNewTreaty requires RelationsNotAtWar for an alliance.
    if action.treaty_type == TREATY_ALLIANCE and (
        not pending_a or pending_b or conds[-1] != 1
    ):
        return SP2DiplomaticActionResult(
            False, "Alliances require side A partners and no war"
        )
    sponsor_b = action.side.upper() == "B"
    if action.side.upper() not in ("A", "B") or (
        sponsor_b and action.treaty_type not in REQUESTABLE_TREATIES
    ):
        return SP2DiplomaticActionResult(False, "Invalid sponsor side")
    if action.treaty_type == TREATY_ECONOMIC_AID and not (
        pending_a if sponsor_b else pending_b
    ):
        return SP2DiplomaticActionResult(False, "Aid requires donors and recipients")
    side_a = [] if sponsor_b else [actor]
    side_b = [actor] if sponsor_b else []
    return side_a, side_b, pending_a, pending_b


def _handle_create_treaty(
    state: GameState, rows: list[_RowDict], action: SP2DiplomaticAction
) -> SP2DiplomaticActionResult:
    actor = action.actor_country_id
    countries = state.tables["sp2_countries"]
    if (
        "gvt_type" in countries
        and countries.filter(pl.col("id") == actor)["gvt_type"].item() == 1
    ):
        return SP2DiplomaticActionResult(False, "Cannot create a treaty during anarchy")
    try:
        conds = normalize_conditions(action.conditions)
    except ValueError:
        return SP2DiplomaticActionResult(False, "Invalid treaty conditions")
    sides_or_err = _validate_create_sides(state, action, conds)
    if isinstance(sides_or_err, SP2DiplomaticActionResult):
        return sides_or_err
    side_a, side_b, pending_a, pending_b = sides_or_err

    type_err = _validate_create_type_rules(
        state, action, countries, conds, side_a, side_b, pending_a, pending_b
    )
    if type_err is not None:
        return type_err

    embargo = action.treaty_type in EMBARGO_TYPES
    if embargo and not pending_b:
        return SP2DiplomaticActionResult(False, "Embargo requires a target")
    elig_err = _validate_create_eligibility_and_dups(
        state, rows, action, conds, side_b, pending_a, pending_b, embargo
    )
    if elig_err is not None:
        return elig_err

    last_debt = cast(int, state.globals.get("sp2_last_debt_offer", -1))
    last_withdraw = cast(int, state.globals.get("sp2_last_withdrawal_offer", -1))
    last_region = cast(int, state.globals.get("sp2_last_region_offer", -1))
    next_id = (
        max(
            max((_row_int(r, "treaty_id") for r in rows), default=-1),
            last_debt,
            last_withdraw,
            last_region,
        )
        + 1
    )
    if action.treaty_type == TREATY_FREE_REGION:
        offers = cast(
            dict[str, list[int]], state.globals.setdefault("sp2_region_offers", {})
        )
        offers[str(next_id)] = list(action.region_ids)
    # SDK CreateNewTreaty L3708-3724 binds embargo targets immediately.
    # An additional imposing country still has to accept its invitation.
    # All invited members are GTreaty originals (AddMemberSideA/B(..., original=true)).
    # SDK adds a numerical suffix when a separate treaty shares this name.
    base_name = action.name or f"Treaty {next_id}"
    names = {r.get("name") for r in rows}
    name = base_name
    suffix = 1
    while name in names:
        name = f"{base_name} - {suffix}"
        suffix += 1
    rows.append(
        {
            "treaty_id": next_id,
            "name": name,
            "treaty_type": int(action.treaty_type),
            "is_active": embargo,
            "is_private": action.is_private or action.treaty_type in ONE_TIME_OFFERS,
            "side_a_active": side_a,
            "side_b_active": pending_b if embargo else side_b,
            "side_a_pending": pending_a,
            "side_b_pending": [] if embargo else pending_b,
            "side_a_originals": [*side_a, *pending_a],
            "side_b_originals": [*side_b, *pending_b],
            "side_a_suspended": [],
            "side_b_suspended": [],
            "pressure_members": [],
            "conditions": list(conds),
        }
    )
    _write_treaty_rows(state, rows)
    return SP2DiplomaticActionResult(True, "Treaty created", treaty_id=next_id)


def _handle_sponsorship(
    state: GameState,
    rows: list[_RowDict],
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
    pressure: list[int],
) -> SP2DiplomaticActionResult:
    actor = action.actor_country_id
    if action.action_type == "sponsor_treaty":
        originals = _row_ints(row, "side_a_originals") + _row_ints(
            row, "side_b_originals"
        )
        if (
            bool(row["is_active"])
            or actor in pressure
            or actor in side_a + side_b + pending + originals
        ):
            return SP2DiplomaticActionResult(False, "Not eligible to sponsor")
        if actor in _row_ints(row, "side_a_suspended") or actor in _row_ints(
            row, "side_b_suspended"
        ):
            return SP2DiplomaticActionResult(False, "Suspended member")
        pressure.append(actor)
    elif actor in pressure:
        pressure.remove(actor)
    else:
        return SP2DiplomaticActionResult(False, "Not a sponsor")
    row["pressure_members"] = sorted(pressure)
    _write_treaty_rows(state, rows)
    return SP2DiplomaticActionResult(
        True, "Sponsorship updated", treaty_id=action.treaty_id
    )


def _settle_liberation_offer(
    state: GameState, row: _RowDict, action: SP2DiplomaticAction
) -> SP2DiplomaticActionResult | None:
    holder = _row_ints(row, "side_a_active")[0]
    owner = _row_ints(row, "side_b_active")[0]
    regions = occupied(state.tables, holder, owner)
    region_offers = cast(
        dict[str, list[int]], state.globals.get("sp2_region_offers", {})
    )
    agreed = region_offers.get(str(action.treaty_id))
    if not regions or regions != agreed or contested(state.tables, regions):
        return SP2DiplomaticActionResult(False, LIBERATION_UNAVAILABLE)
    countries = state.tables["sp2_countries"]
    parties = countries.filter(pl.col("id").is_in([holder, owner]))
    if "activated" in parties and not parties["activated"].fill_null(False).all():
        return SP2DiplomaticActionResult(False, LIBERATION_UNAVAILABLE)
    if "sp2_world_meta" in state.tables and (
        not {"sp2_country_resources", "sp2_cities"} <= state.tables.keys()
        or not {"production_factor", "gvt_stability", "capital_id", "population"}
        <= set(countries.columns)
        or "resource_production" not in state.tables["sp2_territories"]
    ):
        return SP2DiplomaticActionResult(False, "Incomplete liberation data")
    relations = treaty_access.improved_relations(
        state.tables.get("sp2_relations"), holder, owner, 2.0 * len(regions)
    )
    if relations is None:
        return SP2DiplomaticActionResult(False, "Cannot verify liberation relations")
    try:
        change_control(state, [(rid, owner) for rid in regions])
    except (ValueError, pl.exceptions.PolarsError):
        return SP2DiplomaticActionResult(False, "Cannot synchronize liberated regions")
    state.update_table("sp2_relations", relations)
    countries = state.tables["sp2_countries"]
    if "gvt_stability" in countries:
        # MultiMOD adds five absolute units once, clamped to [0, 1]
        # (sp2_data_control_layer.cpp:3275–3289,4087–4092).
        stability = pl.col("gvt_stability")
        state.update_table(
            "sp2_countries",
            countries.with_columns(
                pl.when(pl.col("id") == owner)
                .then((stability + 5.0).clip(0.0, 1.0))
                .otherwise(stability)
                .cast(countries.schema["gvt_stability"])
                .alias("gvt_stability")
            ),
        )
    return None


def _validate_one_time_offer_join(
    state: GameState,
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
    liberation: bool,
    removal: bool,
) -> SP2DiplomaticActionResult | None:
    actor = action.actor_country_id
    if actor not in pending or action.side.upper() not in ("A", "B"):
        return SP2DiplomaticActionResult(False, "Settlement requires an invitation")
    if liberation and (
        len(pending) != 1
        or len(side_a + side_b) != 1
        or not known_country(state, (side_a + side_b)[0])
        or len(_row_ints(row, "side_a_originals")) != 1
        or len(_row_ints(row, "side_b_originals")) != 1
    ):
        return SP2DiplomaticActionResult(False, "Invalid liberation invitation")
    if removal and (
        len(side_a) != 1
        or not known_country(state, side_a[0])
        or side_b
        or pending != [actor]
        or _row_ints(row, "side_b_pending") != [actor]
    ):
        return SP2DiplomaticActionResult(False, "Invalid withdrawal invitation")
    participants = side_a + side_b + pending
    if len(set(participants)) != len(participants) or any(
        _row_ints(row, key) for key in ("side_a_suspended", "side_b_suspended")
    ):
        return SP2DiplomaticActionResult(False, "Invalid offer participants")
    return None


def _accept_one_time_offer(
    state: GameState,
    rows: list[_RowDict],
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
    liberation: bool,
    removal: bool,
) -> SP2DiplomaticActionResult | str:
    err = _validate_one_time_offer_join(
        state, row, action, side_a, side_b, pending, liberation, removal
    )
    if err is not None:
        return err
    actor = action.actor_country_id
    for side in ("side_a", "side_b"):
        waiting = cast(list[int], row.get(side + "_pending") or [])
        active = cast(list[int], row[side + "_active"])
        if sorted(active + waiting) != sorted(_row_ints(row, side + "_originals")):
            return SP2DiplomaticActionResult(False, "Offer participants changed")
        if actor in waiting:
            waiting.remove(actor)
            active.append(actor)
    if pending_treaty_invitations(row):
        _write_treaty_rows(state, rows)
        return SP2DiplomaticActionResult(
            True, "Awaiting other parties", action.treaty_id
        )
    if liberation:
        lib_err = _settle_liberation_offer(state, row, action)
        return lib_err if lib_err is not None else "Regions liberated"
    if removal:
        if not withdraw(state, side_a[0], actor):
            return SP2DiplomaticActionResult(False, WITHDRAWAL_UNAVAILABLE)
        return "Withdrawal ordered"
    if not settle_debt(
        state, _row_ints(row, "side_a_active"), _row_ints(row, "side_b_active")
    ):
        return SP2DiplomaticActionResult(False, "Cannot verify debt settlement")
    return "Debt agreement completed"


def _handle_one_time_offer(
    state: GameState,
    treaties: pl.DataFrame,
    rows: list[_RowDict],
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
) -> SP2DiplomaticActionResult:
    actor = action.actor_country_id
    ttype = _row_int(row, "treaty_type")
    liberation = ttype == TREATY_FREE_REGION
    removal = ttype == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL
    if bool(row["is_active"]) or not pending:
        return SP2DiplomaticActionResult(False, "No pending offer")
    if sum(_row_int(item, "treaty_id") == action.treaty_id for item in rows) != 1:
        return SP2DiplomaticActionResult(False, "Ambiguous offer")
    if action.action_type == "join_treaty":
        outcome = _accept_one_time_offer(
            state, rows, row, action, side_a, side_b, pending, liberation, removal
        )
        if isinstance(outcome, SP2DiplomaticActionResult):
            return outcome
        reason = outcome
    elif (
        action.action_type in ("terminate_treaty", "leave_treaty")
        and actor in side_a + side_b + pending
    ):
        # Removing just one payer would increase the liability of those who agreed.
        reason = (
            "Liberation cancelled"
            if liberation
            else ("Withdrawal cancelled" if removal else "Debt offer cancelled")
        )
    else:
        return SP2DiplomaticActionResult(False, "Invalid offer action")
    # A replay of the final acceptance must never resolve another invitation.
    marker = "sp2_last_withdrawal_offer" if removal else "sp2_last_debt_offer"
    if liberation:
        marker = "sp2_last_region_offer"
        region_offers = cast(
            dict[str, list[int]], state.globals.get("sp2_region_offers", {})
        )
        region_offers.pop(str(action.treaty_id), None)
    prev_marker = cast(int, state.globals.get(marker, -1))
    state.globals[marker] = max(action.treaty_id, prev_marker)
    state.update_table(
        "sp2_treaties", treaties.filter(pl.col("treaty_id") != action.treaty_id)
    )
    proposals = cast(list[int], state.globals.get("sp2_player_proposals", []))
    if action.treaty_id in proposals:
        proposals.remove(action.treaty_id)
    return SP2DiplomaticActionResult(True, reason, action.treaty_id)


def _validate_join_treaty_rules(
    state: GameState,
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
) -> tuple[bool, SP2DiplomaticActionResult | None]:
    actor = action.actor_country_id
    ttype = _row_int(row, "treaty_type")
    if action.side not in ("A", "B", "a", "b"):
        return False, SP2DiplomaticActionResult(False, "Invalid side")
    if actor in _row_ints(row, "side_a_suspended") or actor in _row_ints(
        row, "side_b_suspended"
    ):
        return False, SP2DiplomaticActionResult(False, "Suspended member")
    if actor in side_a or actor in side_b:
        return False, SP2DiplomaticActionResult(
            False, "Country already a member", treaty_id=action.treaty_id
        )
    if ttype == TREATY_MILITARY_ACCESS and actor not in pending:
        return False, SP2DiplomaticActionResult(
            False, "Military access requires a bilateral invitation"
        )
    joining_b = (
        actor in _row_ints(row, "side_b_pending")
        if actor in pending
        else action.side.upper() == "B"
    )
    if ttype == TREATY_ALLIANCE and joining_b:
        return True, SP2DiplomaticActionResult(
            False, "Alliance members must join side A"
        )
    if ttype == TREATY_WEAPON_TRADE and joining_b:
        return True, SP2DiplomaticActionResult(
            False, "Weapon trade members must join side A"
        )
    if (
        ttype == TREATY_ECONOMIC_AID
        and joining_b
        and actor not in _row_ints(row, "side_b_originals")
    ):
        return True, SP2DiplomaticActionResult(
            False, "Only original aid recipients may join side B"
        )
    blocker = treaty_join_blocker(state, row, actor)
    if blocker:
        return joining_b, SP2DiplomaticActionResult(
            False, blocker, treaty_id=action.treaty_id
        )
    return joining_b, None


def _handle_join_treaty(
    state: GameState,
    rows: list[_RowDict],
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
    pending: list[int],
    pressure: list[int],
    embargo: bool,
) -> SP2DiplomaticActionResult:
    actor = action.actor_country_id
    joining_b, err = _validate_join_treaty_rules(
        state, row, action, side_a, side_b, pending
    )
    if err is not None:
        return err
    if actor in pending:
        # A stored invitation fixes the side even if the command requests another.
        invited_a = actor in _row_ints(row, "side_a_pending")
        field = "side_a_pending" if invited_a else "side_b_pending"
        row[field] = [c for c in _row_ints(row, field) if c != actor]
        (side_a if invited_a else side_b).append(actor)
        reason = "Treaty accepted"
    else:
        if embargo and joining_b:
            return SP2DiplomaticActionResult(False, "Cannot join as an embargo target")
        (side_a if action.side.upper() == "A" else side_b).append(actor)
        row["pressure_members"] = [cid for cid in pressure if cid != actor]
        reason = "Joined treaty"
    row["side_a_active"] = side_a
    row["side_b_active"] = side_b
    row["is_active"] = _has_parties(_row_int(row, "treaty_type"), side_a, side_b)
    if bool(row["is_active"]):
        row["pressure_members"] = []
    _write_treaty_rows(state, rows)
    return SP2DiplomaticActionResult(True, reason, treaty_id=action.treaty_id)


def _handle_suspend_member(
    state: GameState,
    rows: list[_RowDict],
    row: _RowDict,
    action: SP2DiplomaticAction,
    side_a: list[int],
    side_b: list[int],
) -> SP2DiplomaticActionResult:
    member = (
        int(action.target_country_id)
        if action.target_country_id > 0
        else action.actor_country_id
    )
    if member not in side_a and member not in side_b:
        return SP2DiplomaticActionResult(
            False, "Country is not an active member", treaty_id=action.treaty_id
        )
    side_a = [x for x in side_a if x != member]
    side_b = [x for x in side_b if x != member]
    row["side_a_active"] = side_a
    row["side_b_active"] = side_b
    row["is_active"] = _has_parties(_row_int(row, "treaty_type"), side_a, side_b)
    _write_treaty_rows(state, rows)
    return SP2DiplomaticActionResult(
        True, "suspend_member applied", treaty_id=action.treaty_id
    )


def _handle_terminate_treaty(
    state: GameState,
    treaties: pl.DataFrame,
    rows: list[_RowDict],
    match_idx: int,
    action: SP2DiplomaticAction,
) -> SP2DiplomaticActionResult:
    rows.pop(match_idx)
    # The highest ID can be reused. Its next holder must not inherit consent review.
    proposals = cast(list[int], state.globals.get("sp2_player_proposals", []))
    if action.treaty_id in proposals:
        proposals.remove(action.treaty_id)
    if rows:
        _write_treaty_rows(state, rows)
    else:
        state.update_table("sp2_treaties", treaties.clear())
    return SP2DiplomaticActionResult(
        True, "Treaty terminated", treaty_id=action.treaty_id
    )


def _handle_existing_treaty_action(
    state: GameState,
    treaties: pl.DataFrame,
    rows: list[_RowDict],
    match_idx: int,
    action: SP2DiplomaticAction,
) -> SP2DiplomaticActionResult:
    actor = action.actor_country_id
    row = rows[match_idx]
    _invalidate_member_costs(row)
    ttype = _row_int(row, "treaty_type")
    side_a = _row_ints(row, "side_a_active")
    side_b = _row_ints(row, "side_b_active")
    pending = pending_treaty_invitations(row)
    embargo = ttype in EMBARGO_TYPES
    if (
        action.action_type in ("leave_treaty", "terminate_treaty")
        and not side_b_can_leave(ttype)
        and (actor in side_b or actor in _row_ints(row, "side_b_suspended"))
    ):
        reason = (
            "An embargo target cannot withdraw" if embargo else "Side B cannot withdraw"
        )
        return SP2DiplomaticActionResult(False, reason)

    # Administrator succession: derived from current membership, so the incumbent
    # passing over (leave/suspend) transfers authority to the next member.
    if (
        action.action_type in ("terminate_treaty", "suspend_member")
        and treaty_administrator(side_a, side_b) != actor
    ):
        return SP2DiplomaticActionResult(False, "Treaty administrator required")

    pressure = _row_ints(row, "pressure_members")
    if action.action_type in ("sponsor_treaty", "withdraw_sponsorship"):
        return _handle_sponsorship(
            state, rows, row, action, side_a, side_b, pending, pressure
        )
    if ttype in ONE_TIME_OFFERS:
        return _handle_one_time_offer(
            state, treaties, rows, row, action, side_a, side_b, pending
        )
    if action.action_type == "join_treaty":
        return _handle_join_treaty(
            state, rows, row, action, side_a, side_b, pending, pressure, embargo
        )
    if action.action_type == "leave_treaty":
        result = _remove_membership(row, actor, pending)
        if result.accepted:
            _write_treaty_rows(state, rows)
        return result
    if action.action_type == "suspend_member":
        return _handle_suspend_member(state, rows, row, action, side_a, side_b)
    if action.action_type == "terminate_treaty":
        return _handle_terminate_treaty(state, treaties, rows, match_idx, action)
    return SP2DiplomaticActionResult(
        False, f"Unsupported diplomatic action: {action.action_type!r}"
    )


@atomic
def execute_diplomatic_action(
    state: GameState,
    action: SP2DiplomaticAction,
) -> SP2DiplomaticActionResult:
    """Validate and apply an authoritative SP2 treaty/diplomatic command to GameState."""
    treaties = state.tables.get("sp2_treaties")
    if treaties is None:
        treaties = _empty_treaties_frame()
    envelope_err = _validate_diplomatic_envelope(state, treaties, action)
    if envelope_err is not None:
        return envelope_err
    if action.action_type == "annex_regions":
        return _handle_annex_regions(state, action)
    if action.region_ids and (
        action.action_type != "create_treaty"
        or action.treaty_type != TREATY_FREE_REGION
    ):
        return SP2DiplomaticActionResult(False, "Invalid liberation regions")
    if action.action_type != "create_treaty" and (
        action.side_a_invitees or action.side_b_invitees
    ):
        return SP2DiplomaticActionResult(False, "Invitations require a new treaty")
    rows = cast(list[_RowDict], treaties.to_dicts())
    if action.action_type == "create_treaty":
        return _handle_create_treaty(state, rows, action)
    match_idx = next(
        (
            i
            for i, r in enumerate(rows)
            if _row_int(r, "treaty_id") == int(action.treaty_id)
        ),
        None,
    )
    if match_idx is None:
        return SP2DiplomaticActionResult(False, f"Treaty {action.treaty_id} not found")
    return _handle_existing_treaty_action(state, treaties, rows, match_idx, action)


_GeoCacheKey = tuple[int, int, bytes]
_SuspCacheKey = tuple[int, int, int, int, _GeoCacheKey, tuple[bytes, ...]]
_HdCacheKey = tuple[int, int, bytes, bytes]


class SP2DiplomacySystem(ISystem, ICheckpointedSystem):
    """Authoritative SP2 diplomatic relations, relation history, and treaty bonus synchronization."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_countries",
                "sp2_territories",
                "sp2_treaties",
                "sp2_relations",
                "sp2_wars",
                "sp2_country_resources",
                "sp2_cities",
                "sp2_regions",
                "sp2_combat_arenas",
                "sp2_world_meta",
                annexation.TABLE,
                relation_series.TABLE,
                "sp2_unit_groups",
                "sp2_units",
                "sp2_unit_designs",
                "sp2_unit_type_defs",
                "sp2_region_adjacency",
                "sp2_shore_links",
            }
        ),
        writes=frozenset(
            {
                "sp2_countries",
                "sp2_treaties",
                "sp2_relations",
                "sp2_country_resources",
                "sp2_territories",
                "sp2_unit_groups",
                annexation.TABLE,
                relation_series.TABLE,
            }
        ),
        handles=frozenset({SP2DiplomaticAction}),
        phase=SystemPhase.POLITICS,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "last_relation_day": SYSTEM_STATE_CHECKPOINT,
        "next_relation_history_day": SYSTEM_STATE_CHECKPOINT,
        "relation_history_snapshots": SYSTEM_STATE_CHECKPOINT,
        "last_pressure_loss_day": SYSTEM_STATE_CHECKPOINT,
        "gvt_type_snapshot": SYSTEM_STATE_CHECKPOINT,
        "_geo_cache_key": SYSTEM_STATE_CACHE,
        "_geo_cache_value": SYSTEM_STATE_CACHE,
        "_susp_cache_key": SYSTEM_STATE_CACHE,
        "_hd_cache_key": SYSTEM_STATE_CACHE,
        "_hd_cache_value": SYSTEM_STATE_CACHE,
    }

    def __init__(self) -> None:
        self.last_relation_day: float = 0.0
        self.next_relation_history_day: float = RELATION_HISTORY_PERIOD_DAYS
        self.relation_history_snapshots: int = 0
        # Discrete-event dedup state (persisted): government-change relation deltas and
        # the 2.0-day pressure-loss news cadence each apply at most once per transition.
        self.last_pressure_loss_day: float = 0.0
        self.gvt_type_snapshot: dict[int, int] = {}
        self._geo_cache_key: _GeoCacheKey | None = None
        self._geo_cache_value: (
            tuple[dict[int, set[int]], dict[int, set[int]]] | None
        ) = None
        self._susp_cache_key: _SuspCacheKey | None = None
        self._hd_cache_key: _HdCacheKey | None = None
        self._hd_cache_value: dict[int, float] | None = None

    @property
    def id(self) -> str:
        return "sp2.diplomacy"

    @property
    def dependencies(self) -> list[str]:
        return [
            "sp2.clock",
            "sp2.scheduler",
            "sp2.rankings",
            "sp2.market",
            "sp2.imf",
            "sp2.budget",
            "sp2.migration",
            "sp2.demographics",
            "sp2.country_economy",
            "sp2.politics",
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        data = export_declared_checkpoint_state(self)
        # orjson rejects non-string dict keys; the snapshot persists string-keyed.
        data["gvt_type_snapshot"] = {
            str(cid): int(gvt) for cid, gvt in self.gvt_type_snapshot.items()
        }
        return data

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.last_relation_day = float(data.get("last_relation_day", 0.0) or 0.0)
        self.next_relation_history_day = float(
            data.get("next_relation_history_day", RELATION_HISTORY_PERIOD_DAYS)
            or RELATION_HISTORY_PERIOD_DAYS
        )
        self.relation_history_snapshots = int(
            data.get("relation_history_snapshots", 0) or 0
        )
        self.last_pressure_loss_day = float(
            data.get("last_pressure_loss_day", 0.0) or 0.0
        )
        snapshot = data.get("gvt_type_snapshot") or {}
        self.gvt_type_snapshot = (
            {int(cid): int(gvt) for cid, gvt in dict(snapshot).items()}
            if isinstance(snapshot, Mapping)
            else {}
        )

    def _dispatch_actions(self, state: GameState) -> None:
        state.globals["sp2_diplomatic_action_results"] = []
        if not state.current_actions:
            return
        results: list[dict[str, object]] = []
        for act in state.current_actions:
            if isinstance(act, SP2DiplomaticAction):
                res = execute_diplomatic_action(state, act)
                results.append(
                    {
                        "player_id": act.player_id,
                        "actor_country_id": act.actor_country_id,
                        "action": act.action_type,
                        "accepted": res.accepted,
                        "reason": res.reason,
                        "treaty_id": res.treaty_id,
                    }
                )
        if results:
            state.globals["sp2_diplomatic_action_results"] = results
            from sp2.diplomatic_pilot import feedback_diplomatic

            feedback_diplomatic(state)

    def _apply_pressure_losses(self, state: GameState, cur_day: float) -> None:
        # SDK IterateLossRelationsFromPressure runs inside the 2.0-day news iteration
        # (sp2_world_behavior.cpp L1925, L2891-2970) before IterateTreatiesSuspension.
        # Native news timers are not restored on import, so the cadence restarts from the
        # observed day; the period counter persists to prevent duplicate application.
        treaties_df = state.tables.get("sp2_treaties")
        if (
            cur_day <= 0.0
            or treaties_df is None
            or treaties_df.is_empty()
            or "treaty_type" not in treaties_df.columns
        ):
            return
        due_periods = int(
            (cur_day - self.last_pressure_loss_day) // PRESSURE_LOSS_PERIOD_DAYS
        )
        if due_periods <= 0:
            return
        self.last_pressure_loss_day += due_periods * PRESSURE_LOSS_PERIOD_DAYS
        losses = compute_pressure_relation_losses(
            treaties_df.to_dicts(), periods=due_periods
        )
        relations0 = state.tables.get("sp2_relations")
        if not losses or relations0 is None or relations0.is_empty():
            return
        rows0 = cast(list[_RowDict], relations0.to_dicts())
        loss_rows = 0
        for r0 in rows0:
            ca, cb = _row_int(r0, "country_a"), _row_int(r0, "country_b")
            loss = losses.get((min(ca, cb), max(ca, cb)))
            if loss:
                r0["relation"] = clamp_relation(_row_float(r0, "relation") - loss)
                loss_rows += 1
        if loss_rows:
            state.update_table("sp2_relations", pl.DataFrame(rows0))

    def _refresh_treaty_suspensions(self, state: GameState) -> None:
        # Skip re-evaluation when eligibility inputs, territory ownership, active wars,
        # and the treaties frame are all identical to the last settled tick.
        territories_df = state.tables.get("sp2_territories")
        geo_key = _geo_ownership_signature(territories_df)
        if self._geo_cache_key != geo_key or self._geo_cache_value is None:
            self._geo_cache_value = build_country_geo_index(territories_df)
            self._geo_cache_key = geo_key
        susp_key = _suspension_inputs_signature(state, geo_key)
        if self._susp_cache_key != susp_key:
            iterate_treaty_suspensions(state, geo_index=self._geo_cache_value)
            # Re-capture after potential treaty write so the next unchanged tick hits cache.
            self._susp_cache_key = _suspension_inputs_signature(state, geo_key)

    def _apply_government_transitions(self, state: GameState) -> None:
        # SDK ChangeGovernmentType one-shot relation deltas (sp2_data_control_layer.cpp
        # L630-637) for political transitions produced by SP2PoliticsSystem. Detection is
        # snapshot-based, so each transition applies exactly once and survives save/load.
        countries_df = state.tables.get("sp2_countries")
        if (
            countries_df is None
            or countries_df.is_empty()
            or not {"id", "gvt_type"}.issubset(countries_df.columns)
        ):
            return
        gvt_rows = cast(
            list[tuple[int, int]], countries_df.select("id", "gvt_type").iter_rows()
        )
        current_gvt = {int(cid): int(gt) for cid, gt in gvt_rows}
        if not self.gvt_type_snapshot:
            # First observation seeds the baseline; imported worlds never get invented deltas.
            self.gvt_type_snapshot = current_gvt
            return
        changes = {
            cid: (self.gvt_type_snapshot[cid], gvt)
            for cid, gvt in current_gvt.items()
            if cid in self.gvt_type_snapshot and self.gvt_type_snapshot[cid] != gvt
        }
        if changes:
            apply_government_change_relation_effects(state, changes)
            self.gvt_type_snapshot.update(
                {cid: new for cid, (_old, new) in changes.items()}
            )
        for cid, gvt in current_gvt.items():
            self.gvt_type_snapshot.setdefault(cid, gvt)

    def _converge_relations(
        self, state: GameState, cur_day: float
    ) -> pl.DataFrame | None:
        relations = state.tables.get("sp2_relations")
        if relations is not None and "history_modifier" in relations:
            # GSS stores current values only. Without a target every imported
            # pair previously skipped convergence for the entire campaign.
            relations = refresh_targets(state, relations)
            if self.last_relation_day == 0:
                self.last_relation_day = state.globals.pop("sp2_relation_epoch", 0.0)
                self.next_relation_history_day = state.globals.pop(
                    "sp2_history_due", self.next_relation_history_day
                )
        dt_days = max(0.0, cur_day - self.last_relation_day)
        if (
            relations is None
            or relations.is_empty()
            or dt_days <= 0.0
            or not {"relation", "expected_relation"}.issubset(set(relations.columns))
        ):
            return relations
        mod_rel = min(1.0, dt_days / RELATION_ITERATION_PERIOD_DAYS)
        rel_s = relations["relation"]
        exp_s = relations["expected_relation"]
        if (
            rel_s.dtype == pl.Float64
            and exp_s.dtype == pl.Float64
            and rel_s.null_count() == 0
            and exp_s.null_count() == 0
        ):
            # Direct NumPy convergence over ~19k pairs avoids Polars query planning every tick.
            r_np = cast(npt.NDArray[np.float64], rel_s.to_numpy())
            e_np = cast(npt.NDArray[np.float64], exp_s.to_numpy())
            updated_rel = np.clip(r_np + (e_np - r_np) * mod_rel, -100.0, 100.0)
            relations = relations.with_columns(
                pl.Series("relation", updated_rel, dtype=pl.Float64)
            )
        else:
            relations = relations.with_columns(
                (
                    pl.col("relation").cast(pl.Float64)
                    + (
                        pl.col("expected_relation").cast(pl.Float64)
                        - pl.col("relation").cast(pl.Float64)
                    )
                    * mod_rel
                )
                .clip(-100.0, 100.0)
                .alias("relation")
            )
        state.update_table("sp2_relations", relations)
        self.last_relation_day = cur_day
        return relations

    def _sync_country_summaries(
        self, state: GameState, relations: pl.DataFrame | None
    ) -> None:
        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty() or "id" not in countries.columns:
            return
        c_updates: list[pl.Series] = []
        cids = cast(list[int], countries["id"].cast(pl.Int64).to_list())
        treaties = state.tables.get("sp2_treaties")
        if (
            treaties is not None
            and not treaties.is_empty()
            and "human_development" in countries.columns
        ):
            hd_key: _HdCacheKey = (
                id(treaties),
                state.table_revisions.get("sp2_treaties", 0),
                countries["id"].cast(pl.Int64).to_numpy().tobytes(),
                countries["human_development"]
                .cast(pl.Float64)
                .fill_null(0.0)
                .to_numpy()
                .tobytes(),
            )
            if self._hd_cache_key != hd_key or self._hd_cache_value is None:
                raw_treaties = cast(
                    list[tuple[int, bool, Sequence[int]]],
                    treaties.select(
                        "treaty_type", "is_active", "side_a_active"
                    ).iter_rows(),
                )
                t_specs = [(int(t), bool(a), list(s)) for t, a, s in raw_treaties]
                raw_hdi = cast(
                    list[tuple[int, float | None]],
                    countries.select("id", "human_development").iter_rows(),
                )
                hdi_map = {int(cid): float(hdi or 0.0) for cid, hdi in raw_hdi}
                self._hd_cache_value = compute_human_development_bonuses(
                    t_specs, hdi_map
                )
                self._hd_cache_key = hd_key
            hd_bonuses = self._hd_cache_value
            c_updates.append(
                pl.Series(
                    "human_development_bonus",
                    [hd_bonuses.get(cid, 0.0) for cid in cids],
                    dtype=pl.Float64,
                )
            )
        if relations is not None and not relations.is_empty():
            overall = compute_overall_relations(relations, cids)
            c_updates.append(
                pl.Series(
                    "overall_diplomatic_relations",
                    [overall.get(cid, 0.0) for cid in cids],
                    dtype=pl.Float64,
                )
            )
        if c_updates:
            state.update_table("sp2_countries", countries.with_columns(c_updates))

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return

        annexation.settle(state)
        self._dispatch_actions(state)

        cur_day = float(state.globals.get("sp2_game_time_days", 0.0))
        scheduled: list[tuple[int, float]] = list(
            cast(
                Sequence[tuple[int, float]],
                state.globals.get("sp2_scheduled_countries", ()),
            )
        )
        if cur_day <= 0.0 and scheduled:
            cur_day = max(t for _, t in scheduled)
        if self.last_pressure_loss_day == 0.0 and "sp2_relation_epoch" in state.globals:
            self.last_pressure_loss_day = float(
                state.globals["sp2_relation_epoch"] or 0.0
            )

        self._apply_pressure_losses(state, cur_day)
        self._refresh_treaty_suspensions(state)
        self._apply_government_transitions(state)
        relations = self._converge_relations(state, cur_day)

        # Advance weekly 7-day relation history cadence (sp2_data_access_layer.cpp L2475-2479)
        if cur_day > 0.0 and self.next_relation_history_day <= cur_day:
            elapsed = 1 + int(
                (cur_day - self.next_relation_history_day)
                // RELATION_HISTORY_PERIOD_DAYS
            )
            self.relation_history_snapshots += elapsed
            self.next_relation_history_day += elapsed * RELATION_HISTORY_PERIOD_DAYS
            if relations is not None and {"country_a", "country_b", "relation"} <= set(
                relations.columns
            ):
                previous = state.tables.get(relation_series.TABLE)
                state.update_table(
                    relation_series.TABLE,
                    relation_series.sample(relations, previous, elapsed),
                )

        self._sync_country_summaries(state, relations)


def _rank_bucket(series: pl.Series) -> bytes:
    """Bucket 1-based rank into exact SDK treaty condition tiers (10/25/50/100)."""
    arr = series.fill_null(0).to_numpy()
    out = np.zeros(len(arr), dtype=np.uint8)
    valid = arr > 0
    out[valid & (arr <= 100)] = 1
    out[valid & (arr <= 50)] = 2
    out[valid & (arr <= 25)] = 3
    out[valid & (arr <= 10)] = 4
    return out.tobytes()


def _research_bucket(series: pl.Series) -> bytes:
    """Bucket research ratio into exact SDK treaty condition tiers (0.25/0.50/0.75)."""
    arr = series.fill_null(-1.0).to_numpy()
    out = np.zeros(len(arr), dtype=np.uint8)
    out[arr >= 0.25] = 1
    out[arr >= 0.50] = 2
    out[arr >= 0.75] = 3
    return out.tobytes()


def _suspension_inputs_signature(
    state: GameState, geo_key: _GeoCacheKey
) -> _SuspCacheKey:
    """Exact tier-bucketed content key for iterate_treaty_suspensions inputs."""
    treaties = state.tables.get("sp2_treaties")
    wars = state.tables.get("sp2_wars")
    countries = state.tables.get("sp2_countries")
    c_parts: list[bytes] = []
    if countries is not None and not countries.is_empty():
        cols = set(countries.columns)
        if "id" in cols:
            c_parts.append(countries["id"].to_numpy().tobytes())
        if "activated" in cols:
            c_parts.append(countries["activated"].fill_null(True).to_numpy().tobytes())
        if "military_rank" in cols:
            c_parts.append(_rank_bucket(countries["military_rank"]))
        if "economic_rank" in cols:
            c_parts.append(_rank_bucket(countries["economic_rank"]))
        if "gvt_type" in cols:
            c_parts.append(countries["gvt_type"].fill_null(-1).to_numpy().tobytes())
        if "budget_expense_ratio_research" in cols:
            c_parts.append(_research_bucket(countries["budget_expense_ratio_research"]))
    return (
        id(treaties) if treaties is not None else 0,
        state.table_revisions.get("sp2_treaties", 0),
        id(wars) if wars is not None else 0,
        state.table_revisions.get("sp2_wars", 0),
        geo_key,
        tuple(c_parts),
    )


def _geo_ownership_signature(
    territories: pl.DataFrame | None,
) -> tuple[int, int, bytes]:
    """Cheap content key for country->continent/geo_group index invalidation."""
    if territories is None or territories.is_empty():
        return (0, 0, b"")
    owner_col = (
        "country_id"
        if "country_id" in territories.columns
        else ("owner_id" if "owner_id" in territories.columns else None)
    )
    if owner_col is None:
        return (territories.height, 0, b"")
    owners = territories[owner_col].fill_null(-1).cast(pl.Int64).to_numpy()
    cont_col = (
        "continent_id"
        if "continent_id" in territories.columns
        else ("continent" if "continent" in territories.columns else "")
    )
    geo_col = (
        "geo_group_id"
        if "geo_group_id" in territories.columns
        else ("geo_group" if "geo_group" in territories.columns else "")
    )
    # Include height + schema flag + raw ownership bytes; regions rarely change hands.
    return (territories.height, hash((owner_col, cont_col, geo_col)), owners.tobytes())


def _policy_targets(
    policies: pl.DataFrame, pairs: pl.DataFrame, left: np.ndarray, right: np.ndarray
) -> np.ndarray:
    """Column-wise equivalent of compute_expected_relation_pair up to the first clamp."""
    targets = pairs["history_modifier"].cast(pl.Float64).to_numpy().copy()
    governments = policies["gvt_type"].to_numpy()
    lo = np.minimum(governments[left], governments[right])
    hi = np.maximum(governments[left], governments[right])
    for (a, b), adjustment in GVT_TYPE_RELATIONS.items():
        targets[(lo == a) & (hi == b)] += adjustment

    # Live laws override the serialized baseline. Keep one ordered addition
    # per law, including the shorter-vector rule for legacy records.
    laws = policies["internal_laws"].to_list()
    lengths = np.asarray([len(row) for row in laws])
    live = {0: "freedom_of_speech", 1: "freedom_of_demonstration", 6: "child_labor"}
    for index in range(max(lengths, default=0)):
        if index in live:
            values = policies[live[index]].cast(pl.Boolean).to_numpy()
        else:
            values = np.asarray([index < len(row) and bool(row[index]) for row in laws])
        same = values[left] == values[right]
        changes = np.where(same, RELATIONS_DIFF_IN_LAW, -RELATIONS_DIFF_IN_LAW)
        targets += np.where(
            (lengths[left] > index) & (lengths[right] > index), changes, 0.0
        )

    model = policies["country_economic_model"].cast(pl.Float64).to_numpy()
    targets -= np.abs(model[left] - model[right]) * RELATIONS_DIFF_ECON_IDEOLOGY
    for kind in ("religion", "language"):
        present = policies[kind + "_ids"].to_list()
        for owner, restrictions in enumerate(
            policies["illegal_" + kind + "_ids"].to_list()
        ):
            for item in restrictions:
                affected = np.asarray([item in entries for entries in present])
                targets[(left == owner) & affected[right]] -= (
                    RELATIONS_ILLEGAL_CULTURE_PENALTY
                )
                targets[(right == owner) & affected[left]] -= (
                    RELATIONS_ILLEGAL_CULTURE_PENALTY
                )
    closed = policies["emigration_closed"].cast(pl.Boolean).to_numpy()
    targets[closed[left] != closed[right]] -= RELATIONS_EMIGRATION_BORDER_PENALTY
    return targets.clip(-100.0, 100.0)


def _pair_bonuses(
    treaties: pl.DataFrame, ids: np.ndarray, left: np.ndarray, right: np.ndarray
) -> np.ndarray:
    """Project treaty membership onto the stored pairs without expanding every member combination."""
    bonus = np.zeros(len(left))
    canonical = ids[left] < ids[right]
    for kind, active, members in treaties.iter_rows():
        if not active or kind not in (TREATY_CULTURAL_EXCHANGES, TREATY_NOBLE_CAUSE):
            continue
        enrolled = np.isin(ids, members)
        a, b = enrolled[left], enrolled[right]
        if kind == TREATY_CULTURAL_EXCHANGES:
            bonus[canonical & a & b] += CULTURAL_EXCHANGE_RELATION_GAIN
        else:
            # SDK counts the shared benefit from each member's perspective.
            bonus[canonical & a & b] += 2 * NOBLE_CAUSE_RELATION_GAIN
            bonus[canonical & (a != b)] += NOBLE_CAUSE_RELATION_LOSS
    return bonus


def refresh_targets(state: GameState, pairs: pl.DataFrame) -> pl.DataFrame:
    """Recompute when target inputs change. Current relations never seed history."""
    if "history_modifier" not in pairs:
        return pairs
    policies = state.tables["sp2_countries"].select(
        "id",
        "gvt_type",
        "country_economic_model",
        "emigration_closed",
        "internal_laws",
        "religion_ids",
        "language_ids",
        "illegal_language_ids",
        "illegal_religion_ids",
        "freedom_of_speech",
        "freedom_of_demonstration",
        "child_labor",
    )
    hostile = active_war_pairs(state.tables.get("sp2_wars"))
    treaties = state.tables["sp2_treaties"].select(
        "treaty_type", "is_active", "side_a_active"
    )
    signature = [
        policies.hash_rows().to_list(),
        treaties.hash_rows().to_list(),
        [list(pair) for pair in sorted(hostile)],
    ]
    if (
        "expected_relation" in pairs
        and state.globals.get("sp2_relation_inputs") == signature
    ):
        return pairs

    ids = policies["id"].to_numpy()
    slots = {cid: index for index, cid in enumerate(policies["id"])}
    left = pairs["country_a"].replace_strict(slots, return_dtype=pl.Int64).to_numpy()
    right = pairs["country_b"].replace_strict(slots, return_dtype=pl.Int64).to_numpy()
    targets = _policy_targets(policies, pairs, left, right)
    targets += _pair_bonuses(treaties, ids, left, right)
    if hostile:
        enemies = [
            slots[a] * len(ids) + slots[b]
            for a, b in hostile
            if a in slots and b in slots
        ]
        targets[np.isin(left * len(ids) + right, enemies)] = -100.0
    state.globals["sp2_relation_inputs"] = signature
    return pairs.with_columns(
        pl.Series("expected_relation", targets.clip(-100.0, 100.0))
    )
