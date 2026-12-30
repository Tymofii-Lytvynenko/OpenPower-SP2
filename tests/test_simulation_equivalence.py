"""Scalar-reference properties for vectorized simulation calculations."""

import math

import numpy as np
import polars as pl
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.research_orders import BRANCHES, allocation_keys, funded_allocations
from sp2.systems.sp2_country_economy_system import (
    SP2_RESOURCE_YEARLY_GAIN,
    _production_plan,
)
from sp2.systems.sp2_diplomacy import compute_human_development_bonuses
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_research_and_design import (
    _advance_tracks,
    _track_budgets,
    compute_research_progression,
)
from sp2.systems.sp2_treaty_bonuses import compute_economic_partnership_bonuses
from src.shared.state import GameState

number = st.floats(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False)
ids = st.sampled_from([1, 7, 42, 999])
treaties = st.lists(
    st.tuples(st.sampled_from([6, 13, 2]), st.booleans(), st.lists(ids, max_size=6)),
    max_size=5,
)


@settings(max_examples=100, deadline=None)
@given(
    st.dictionaries(ids, st.lists(number, min_size=27, max_size=27), max_size=4),
    treaties,
    st.booleans(),
)
def test_economic_partnership_matches_scalar(production, agreements, reset):
    expected = {cid: [0.0] * 27 for cid in production}
    maxima = [0.0] * 27
    for kind, active, members in agreements:
        if kind != 6 or not active:
            continue
        if reset:
            maxima = [0.0] * 27
        for cid in members:
            if cid in production:
                maxima = [
                    max(a, b) for a, b in zip(maxima, production[cid], strict=True)
                ]
        for cid in members:
            if cid in production:
                for i in range(27):
                    ratio = min(
                        (maxima[i] + 1.0) / (float(production[cid][i]) + 1.0), 10.0
                    )
                    if ratio > 1.0:
                        expected[cid][i] += 0.001 * ratio / 10.0
    assert (
        compute_economic_partnership_bonuses(
            agreements, production, reset_max_per_treaty=reset
        )
        == expected
    )


@settings(max_examples=100, deadline=None)
@given(st.dictionaries(ids, number, max_size=4), treaties)
def test_human_development_matches_scalar(levels, agreements):
    expected = dict.fromkeys(levels, 0.0)
    for kind, active, members in agreements:
        if kind != 13 or not active:
            continue
        for higher in members:
            for lower in members:
                if (
                    higher in levels
                    and lower in levels
                    and levels[higher] > levels[lower]
                ):
                    expected[lower] += 0.001 * (levels[higher] - levels[lower])
    assert compute_human_development_bonuses(agreements, levels) == expected


def scalar_research(budget, level, dt, normal, days):
    if budget <= 0 or dt <= 0:
        return level
    if level >= 10:
        return 10.0
    idx = max(0, min(len(days) - 1, math.floor(level)))
    speed = max(0.05, math.log10((budget / max(1.0, normal) + 0.1) * 0.08) + 2.12)
    delta = (dt / max(1.0, days[idx])) * speed
    return min(10.0, float(idx + 1), level + delta)


@settings(max_examples=100, deadline=None)
@given(
    st.lists(
        st.tuples(
            number,
            st.floats(min_value=0, max_value=12, allow_nan=False, allow_infinity=False),
        ),
        max_size=12,
    ),
    number,
    number,
    st.lists(number, min_size=1, max_size=10),
)
def test_research_tracks_match_scalar(tracks, dt, normal, days):
    budgets = np.array([budget for budget, _ in tracks], dtype=np.float64)
    levels = np.array([level for _, level in tracks], dtype=np.float64)
    expected = [
        scalar_research(budget, level, dt, normal, days) for budget, level in tracks
    ]
    assert _advance_tracks(budgets, levels, dt, normal, days).tolist() == expected
    for (budget, level), result in zip(tracks, expected, strict=True):
        assert (
            compute_research_progression(
                budget, level, dt, normal_budget=normal, level_days=days
            )
            == result
        )


@settings(max_examples=50, deadline=None)
@given(
    st.lists(st.one_of(st.just(0.0), st.floats(1e-6, 1e10)), min_size=8, max_size=8),
    st.booleans(),
)
def test_batch_funding_matches_saved_weights(values, sparse):
    expenses = [allocation_keys(branch)[0] for branch in BRANCHES]
    fields = [*allocation_keys(""), *expenses]
    data = dict(zip(fields, values, strict=True))
    if sparse:
        del data["budget_naval"]
    rows = [{"id": cid, **data} for cid in (42, 1, 7, 0)]
    spending = {42: 100.0, 1: 0.0}
    bonuses = {42: 0.75, 1: 4.0, 7: 0.5}
    actual = _track_budgets(pl.DataFrame(rows), expenses, spending, bonuses)
    expected = []
    for row in rows:
        cid = row["id"]
        amount = spending.get(cid)
        funded = funded_allocations(row, amount)
        factor = 1.0 + bonuses.get(cid, 0.0) / (amount or 1.0)
        expected.append(
            [funded[name] * factor if cid and amount != 0 else 0.0 for name in expenses]
        )
    assert actual.tolist() == expected


@settings(max_examples=50, deadline=None)
@given(
    st.permutations([19, 2, 7, 31]),
    st.lists(st.booleans(), min_size=4, max_size=4),
    st.lists(st.one_of(st.none(), st.just(0.0), number), min_size=4, max_size=4),
)
def test_rank_order_preserves_ties_defaults_and_inactive_countries(
    order, active, scores
):
    countries = pl.DataFrame(
        {
            "id": order,
            "activated": active,
            "gdp_value": scores,
            "economic_health": scores,
            "gvt_stability": scores,
            "gvt_approval": scores,
            "corruption_level": scores,
            "gvt_type": scores,
            "military_strength": scores,
        }
    )
    state = GameState(tables={"sp2_countries": countries})
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(order[0], 1.0)]
    SP2RankingsSystem().update(state, 1.0)
    result = state.tables["sp2_countries"]
    assert result["id"].to_list() == order
    raw = [
        (s or 0.0) if enabled else 0.0
        for s, enabled in zip(scores, active, strict=True)
    ]
    expected = {
        "economic": [float(np.float32(x) * np.float32(x)) for x in raw],
        "politic": [x * (1.0 - x) * x for x in raw],
        "military": raw,
    }
    for name, values in expected.items():
        # SDK CalculateCountryInfo breaks ties toward higher country_id.
        ranked = sorted(range(4), key=lambda i: (-values[i], -order[i]))
        assert result[name + "_rank"].to_list() == [
            ranked.index(i) + 1 for i in range(4)
        ]
        if name != "economic":
            assert result[name + "_strength"].to_list() == values


def test_economic_rank_and_stored_strength_use_the_same_rounded_product():
    gdp = [100_000_003.0, 100_000_001.0, 900_000_000.0]
    countries = pl.DataFrame(
        {
            "id": [7, 2, 19],
            "activated": [True, True, False],
            "gdp_value": gdp,
            "economic_health": [0.61, 0.61, 1.0],
            "economic_strength": [9.0, 2.0, 37.0],
        }
    )
    state = GameState(tables={"sp2_countries": countries})
    state.globals["sp2_scheduled_countries"] = [(7, 1.0)]
    SP2RankingsSystem().update(state, 1.0)
    result = state.tables["sp2_countries"]
    score = float(np.float32(gdp[0]) * np.float32(0.61))
    assert result["economic_strength"].to_list() == [score, score, 37.0]
    assert result["economic_strength"].dtype == countries["economic_strength"].dtype
    # Tied float32 scores break toward higher country_id (id 7 outranks id 2).
    assert result["economic_rank"].to_list() == [1, 2, 3]


def test_rankings_keep_legacy_string_truthiness():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [7, 2, 19, 31],
                    "activated": ["F", "T", "", None],
                    "military_strength": [4.0, 2.0, 8.0, 10.0],
                }
            )
        }
    )
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(2, 1.0)]
    SP2RankingsSystem().update(state, 1.0)
    assert state.tables["sp2_countries"]["military_strength"].to_list() == [
        4.0,
        2.0,
        0.0,
        0.0,
    ]


@settings(max_examples=60, deadline=None)
@given(
    st.integers(0, 26),
    st.one_of(st.none(), st.floats(0.0, 1.0)),
    st.one_of(st.none(), st.booleans()),
    st.one_of(st.none(), st.floats(0.0, 0.1)),
)
def test_production_plan_keeps_only_formulas_across_market_changes(
    index, tax, public, bonus
):
    prefix = SP2_RESOURCE_PREFIXES[index]
    export = prefix + "_export_desired"
    demand = prefix + "_import_desired"
    inputs = {
        export: [10.0, 50.0],
        "_freq": [0.25, None],
        "_old_pop_pol": [10.0, None],
        "_pop_pol": [8.0, None],
        "_gtax": [0.1, None],
        "_env_r": [0.3, None],
        "_edu_r": [0.4, None],
        "_child_labor": [True, None],
        "_ehealth": [0.4, None],
    }
    for suffix, value in (
        ("_taxes", tax),
        ("_gvt_ctrl", public),
        ("_partnership_bonus", bonus),
    ):
        if value is not None:
            inputs[prefix + suffix] = [value, None]
    rate = SP2_RESOURCE_YEARLY_GAIN[index] * 0.8
    effective = (tax or 0.0) + 0.1
    rate *= effective * effective - 2.0 * effective + 0.75
    rate *= 0.8 if index <= 5 else (0.9 if index >= 21 else 1.0)
    rate *= 1.0 + (bonus or 0.0)
    rate *= 1.1
    rate *= 0.6 if public else 1.0
    # A non-scheduled country can flip the world gate. Aggregate growth
    # compares against the reduced population, regional growth against raw supply.
    for local, other in ((0.0, 60.0), (0.0, 61.0), (9.0, 0.0), (11.0, 0.0), (0.0, 0.0)):
        frame = pl.DataFrame({**inputs, demand: [local, other]})
        regional, aggregate = _production_plan(frame, set(frame.columns))
        result = frame.select(*regional, *aggregate)
        shortage = local + other > 60.0
        assert result[prefix][0] == (rate if shortage or local > 10 else None)
        expected = max(1.0, 8.0 + 8.0 * rate * 0.25) if shortage or local > 8 else 8.0
        assert result[export].to_list() == [expected, 50.0]
