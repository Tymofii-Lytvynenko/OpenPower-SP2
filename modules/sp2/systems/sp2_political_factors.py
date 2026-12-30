"""Pure SDK 1.5.7 domestic political calculation functions for OpenPower-SP2.

Independently implemented from verified SDK 1.5.7 formulas:
- FindResourceFactor (sp2_world_behavior.cpp L19-59, L3673-3834)
- CalculateProbabilityOfAction (sp2_data_control_layer.cpp L5933-6010)
- Iterate_Pop_15_65_Unemployed (sp2_world_behavior.cpp L1100-1112)
- Iterate_Human_Development (sp2_world_behavior.cpp L1157-1201)
- Iterate_Gvt_Stability_Expected (sp2_world_behavior.cpp L1203-1297)
- Iterate_Gvt_Approval_Expected (sp2_world_behavior.cpp L574-744)
- ExecuteElections (sp2_world_behavior.cpp L4326-4410)
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from sp2.systems.sp2_politics_system import (
    GVT_MULTI_PARTY_DEMOCRACY,
    GVT_THEOCRACY,
    gdp_population_factor,
    human_development_factor,
    population_density_factor,
    tax_budget_factor,
    unemployment_factor,
)

# SDK sp2_constants.h L681-685, L871-872
AI_DOUBLE_MINUS = 0.0
AI_MINUS = 0.25
AI_NEUTRAL = 0.5
AI_PLUS = 0.75
AI_DOUBLE_PLUS = 1.0
PROPAGANDA_EFFECT_SPEECH = 2.0
PROPAGANDA_EFFECT_DEMO = 2.0

# SDK sp2_world_behavior.cpp L20-59: 27 resource weights grouped into 6 sectors.
_SECTOR_WEIGHTS: tuple[tuple[float, tuple[tuple[int, float], ...]], ...] = (
    (0.45, ((0, 0.25), (1, 0.20), (3, 0.15), (2, 0.20), (4, 0.10), (5, 0.10))),  # Food/Agri
    (0.20, ((6, 0.50), (7, 0.50))),  # Energy
    (0.10, ((8, 0.25), (9, 0.25), (10, 0.40), (11, 0.10))),  # Raw Materials
    (0.10, ((12, 0.20), (13, 0.25), (14, 0.40), (15, 0.15))),  # Industrial Materials
    (0.10, ((16, 0.10), (17, 0.20), (18, 0.20), (19, 0.40), (20, 0.10))),  # Finished Goods
    (0.05, ((21, 0.25), (22, 0.10), (23, 0.40), (24, 0.10), (25, 0.10), (26, 0.05))),  # Services
)


def _clamp01(val: float) -> float:
    if val > 1.0:
        return 1.0
    if val < 0.0:
        return 0.0
    return val


def find_resource_factor(
    production: Sequence[float],
    imports: Sequence[float],
    exports: Sequence[float],
    demand: Sequence[float],
) -> float:
    """SDK FindResourceFactor (sp2_world_behavior.cpp L3673-3834)."""
    total = 0.0
    for sector_weight, items in _SECTOR_WEIGHTS:
        sec_sum = 0.0
        for idx, res_w in items:
            avail = float(production[idx]) + float(imports[idx]) - float(exports[idx])
            ratio = _clamp01(avail / (float(demand[idx]) + 1.0))
            sec_sum += res_w * ratio
        total += sec_sum * sector_weight
    # SDK L3680 & L3808: l_fMoneyFactor = 0.5 -> l_fResMod = 4*0.5 - 2 = 0.0 (zero adjustment).
    return _clamp01(total)


def calculate_probability_of_action(
    individualism: float,
    hierarchical_distance: float,
    male_female: float,
    gvt_stability: float,
    p_indiv: float,
    p_hier: float,
    p_mf: float,
    p_incert: float,
) -> float:
    """SDK GDataControlLayer::CalculateProbabilityOfAction (L5933-6010)."""
    pairs = (
        (individualism, p_indiv),
        (hierarchical_distance, p_hier),
        (male_female, p_mf),
        (1.0 - gvt_stability, p_incert),
    )
    active = [(r, p) for r, p in pairs if p != AI_NEUTRAL]
    if not active:
        return 0.5
    inv_n = 1.0 / float(len(active))
    prob = 0.0
    for rating, param in active:
        if param < AI_NEUTRAL:
            if rating <= param:
                prob += inv_n
            else:
                prob += (1.0 - ((rating - param) / (1.0 - param))) * inv_n
        else:
            if rating >= param:
                prob += inv_n
            else:
                prob += (1.0 - ((param - rating) / param)) * inv_n
    return _clamp01(prob)


def compute_unemployment(economic_health: float) -> float:
    """SDK Iterate_Pop_15_65_Unemployed (sp2_world_behavior.cpp L1100-1112)."""
    if economic_health >= 0.5:
        return max(0.0, (-0.04 * economic_health) + 0.06)
    return max(0.0, (-0.32 * economic_health) + 0.20)


def compute_human_development(
    current_hdi: float,
    hc_ratio: float,
    edu_ratio: float,
    tel_ratio: float,
    resource_factor: float,
    gvt_stability: float,
    child_labor: bool,
    hd_treaty_bonus: float,
    freq: float,
) -> float:
    """SDK Iterate_Human_Development (sp2_world_behavior.cpp L1157-1201)."""
    demo_fin = (hc_ratio + edu_ratio + tel_ratio) / 3.0
    res = (0.4 * demo_fin) + (0.35 * resource_factor) + (0.25 * gvt_stability)
    res = (res / 2.0) + 0.75
    if child_labor:
        res -= 0.05
    res += hd_treaty_bonus

    if current_hdi == 0.0:
        new_hd = (res * freq / 10.0) if res > 1.0 else 0.0
    else:
        new_hd = current_hdi + (((current_hdi * res) - current_hdi) * freq)
    return _clamp01(new_hd)


def compute_gvt_stability_expected(
    resource_factor: float,
    hdi: float,
    gdp_value: float,
    pop_pol_ctrl: int,
    max_religion_pct: float,
    max_language_pct: float,
    gvt_type: int,
    is_at_war: bool,
    martial_law: bool,
    personal_income_tax: float,
) -> float:
    """SDK Iterate_Gvt_Stability_Expected (sp2_world_behavior.cpp L1203-1297)."""
    f_wars = 0.0 if is_at_war else 1.0
    f_gdp = gdp_population_factor(gdp_value, pop_pol_ctrl)
    f_hd = human_development_factor(hdi)

    if gvt_type == GVT_THEOCRACY:
        e_val = math.exp(3.5 * max_religion_pct)
        f_rel = ((e_val - 30.0) / (e_val + 30.0)) + 0.95
        mod_rel_plus = 2.0
        mod_rel_minus = 0.5
    else:
        f_rel = f_hd + ((1.0 - f_hd) * max_religion_pct)
        mod_rel_plus = 1.0
        mod_rel_minus = 1.0

    f_lang = f_hd + ((1.0 - f_hd) * max_language_pct)

    res = (
        (resource_factor * 0.30)
        + (f_hd * 0.30)
        + (f_gdp * 0.20 * mod_rel_minus)
        + (f_rel * 0.10 * mod_rel_plus)
        + (f_lang * 0.10)
        + (f_wars * 0.20)
    ) - 0.10
    res = _clamp01(res)

    if martial_law:
        res *= 0.9
    if personal_income_tax > 0.4:
        res *= 1.0 - ((personal_income_tax * personal_income_tax) - 0.16)
    return _clamp01(res)


def _expense_score(ratio: float, best_val: float) -> float:
    if best_val <= 0.0:
        return 1.0
    if ratio <= best_val:
        return ratio / best_val
    denom = max(1e-6, 1.0 - best_val)
    return 1.0 + (((ratio - best_val) / denom) * 0.5)


def compute_gvt_approval_expected(
    personal_income_tax: float,
    unemp: float,
    gvt_stability: float,
    hdi: float,
    population: int,
    area_total: float,
    country_pol_ideology: float,
    pop_pol_ideology: float,
    freedom_of_speech: bool,
    freedom_of_demonstration: bool,
    martial_law: bool,
    tel_ratio: float,
    infra_ratio: float,
    env_ratio: float,
    hc_ratio: float,
    edu_ratio: float,
    prop_ratio: float,
    ai_indiv: float,
    ai_hier: float,
    ai_mf: float,
) -> float:
    """SDK Iterate_Gvt_Approval_Expected (sp2_world_behavior.cpp L574-744)."""
    f_tax = tax_budget_factor(personal_income_tax, edu_ratio, env_ratio, hc_ratio, tel_ratio, infra_ratio)
    f_unemp = unemployment_factor(unemp)
    f_density = population_density_factor(population, area_total)
    f_speech = 1.0 if freedom_of_speech else 0.0
    f_demo = 1.0 if freedom_of_demonstration else 0.0

    best_tel = 0.5 * (
        1.0
        + calculate_probability_of_action(
            ai_indiv, ai_hier, ai_mf, gvt_stability, AI_DOUBLE_PLUS, AI_MINUS, AI_NEUTRAL, AI_NEUTRAL
        )
    )
    best_infra = 0.5 * (1.0 + hdi)
    best_env = 0.5 * (
        1.0
        + calculate_probability_of_action(
            ai_indiv, ai_hier, ai_mf, gvt_stability, AI_NEUTRAL, AI_MINUS, AI_DOUBLE_MINUS, AI_DOUBLE_MINUS
        )
    )
    best_hc = 0.5 * (
        1.0
        + calculate_probability_of_action(
            ai_indiv, ai_hier, ai_mf, gvt_stability, AI_NEUTRAL, AI_MINUS, AI_DOUBLE_MINUS, AI_NEUTRAL
        )
    )
    best_edu = best_hc
    best_prop = best_infra

    expenses = (
        _expense_score(tel_ratio, best_tel)
        + _expense_score(infra_ratio, best_infra)
        + _expense_score(env_ratio, best_env)
        + _expense_score(hc_ratio, best_hc)
        + _expense_score(edu_ratio, best_edu)
    )
    bonus_freedoms = 0.0
    if not freedom_of_demonstration:
        bonus_freedoms += PROPAGANDA_EFFECT_DEMO
    if not freedom_of_speech:
        bonus_freedoms += PROPAGANDA_EFFECT_SPEECH
    if bonus_freedoms == 0.0:
        bonus_freedoms = 1.0
    expenses += bonus_freedoms * _expense_score(prop_ratio, best_prop)
    expenses = min(1.0, expenses / 6.0)

    phil_diff = abs(country_pol_ideology - pop_pol_ideology)
    if phil_diff > 0.5:
        f_phil = 0.0
    elif phil_diff < 0.02:
        f_phil = 1.0
    elif phil_diff > 0.25:
        f_phil = (-2.0 * phil_diff) + 1.0
    else:
        f_phil = (-2.17391304347 * phil_diff) + 1.0434782608694

    res = (
        (0.20 * f_tax)
        + (0.10 * f_unemp)
        + (0.15 * gvt_stability)
        + (0.05 * f_phil)
        + (0.35 * expenses)
        + (0.06 * f_demo)
        + (0.04 * f_speech)
        + (0.05 * f_density)
        + (-0.15 * personal_income_tax)
    )
    if martial_law:
        res -= 0.05
    return _clamp01(res)


@dataclass(frozen=True)
class SP2PartyRecord:
    party_id: int
    gvt_type: int
    status: int  # 2 == banned/illegal
    political_ideology: float
    percentage: float = 0.0


def execute_democratic_election(
    parties: Sequence[SP2PartyRecord],
    former_leader_id: int,
    gvt_approval: float,
    gov_budget_ratio: float,
    pop_political_ideology: float,
) -> tuple[int, dict[int, float]]:
    """SDK GWorldBehavior::ExecuteElections (sp2_world_behavior.cpp L4326-4410).

    Returns (new_leader_party_id, {party_id: normalized_vote_share}).
    """
    result = tally_democratic_election(
        parties, former_leader_id, gvt_approval, gov_budget_ratio, pop_political_ideology
    )
    if result is None:
        return former_leader_id, {p.party_id: p.percentage for p in parties}
    return result


def tally_democratic_election(
    parties: Sequence[SP2PartyRecord],
    former_leader_id: int,
    gvt_approval: float,
    gov_budget_ratio: float,
    pop_political_ideology: float,
) -> tuple[int, dict[int, float]] | None:
    """Distinguish a re-elected incumbent from a ballot without valid votes."""
    approval = _clamp01(gvt_approval + (-0.05 + 0.10 * gov_budget_ratio))
    votes: dict[int, float] = {}
    total_votes = 0.0
    for p in parties:
        if p.gvt_type != GVT_MULTI_PARTY_DEMOCRACY:
            continue
        if p.status == 2:
            v = 0.0
        else:
            ideo_match = max(0.0, 1.0 - abs(p.political_ideology - pop_political_ideology))
            v = (approval * ideo_match) if p.party_id == former_leader_id else ((1.0 - approval) * ideo_match)
        votes[p.party_id] = v
        total_votes += v

    if total_votes <= 0.0:
        return None

    shares = {pid: v / total_votes for pid, v in votes.items()}
    winner_id = max(shares.items(), key=lambda kv: kv[1])[0]
    return winner_id, shares
