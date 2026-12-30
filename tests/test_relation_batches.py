"""Ordered arithmetic and authority checks for batched diplomacy."""

from itertools import combinations
from random import Random
from struct import pack, unpack

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    compute_expected_relation_pair,
    compute_treaty_relation_modifiers,
    execute_foreign_departures,
    refresh_targets,
    relation_between_government_types,
)
from sp2.treaty_finance import relation_score
from src.shared.state import GameState
from test_alliance_policy import _state


def _single(value):
    return unpack("<f", pack("<f", value))[0]


@settings(max_examples=100, deadline=None)
@given(st.lists(st.floats(-100, 100, allow_subnormal=False), min_size=1, max_size=194), st.integers(1, 194))
def test_ordered_relation_score(values, divisor):
    total = 0.0
    for value in values:
        total = _single(total + _single(value))
    assert relation_score(values, divisor) == _single(total / divisor)


@pytest.mark.parametrize("size", (15, 16, 17, 193))
def test_sensitive_relation_sum(size):
    values = [90.0, 1e-6, -90.0] + [0.0] * (size - 3)
    assert relation_score(values, size) == 0.0
    assert relation_score(sorted(values, key=abs, reverse=True), 1) == _single(1e-6)


@pytest.mark.parametrize("problem", ["grant", "actor", "target", "extra", "duplicate", "inactive", "pending", "side_b"])
def test_late_invalid_exit_rolls_back_every_notice_and_membership(problem):
    state = _state(public=True)
    first = state.tables["sp2_treaties"]
    second = first.with_columns(
        treaty_id=pl.lit(7, pl.Int64), side_a_active=pl.lit([1, 2]), side_a_originals=pl.lit([1, 2]),
    )
    orders = [
        SP2DiplomaticAction("ai_fiscal_3", "leave_treaty", 3, treaty_id=6),
        SP2DiplomaticAction("ai_fiscal_2", "leave_treaty", 2, treaty_id=7),
    ]
    if problem == "grant":
        state.globals["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif problem == "actor":
        orders[1] = SP2DiplomaticAction("owner", "leave_treaty", 1, treaty_id=7)
    elif problem == "target":
        orders[1].treaty_id = 8
    elif problem == "extra":
        orders[1].target_country_id = 1
    elif problem == "duplicate":
        orders[1] = orders[0]
    elif problem == "inactive":
        second = second.with_columns(is_active=False)
    elif problem == "pending":
        second = second.with_columns(side_a_pending=pl.lit([3]))
    else:
        second = second.with_columns(side_b_active=pl.lit([3]))
    state.tables["sp2_treaties"] = pl.concat([first, second], how="vertical_relaxed")
    before = state.create_checkpoint()
    assert not execute_foreign_departures(state, orders).accepted
    assert state.globals == before.globals and state.tables.keys() == before.tables.keys()
    assert all(table.equals(state.tables[name]) for name, table in before.tables.items())


@pytest.mark.parametrize("seed", range(24))
def test_bulk_targets_match_individual_pairs(seed):
    rng = Random(seed)
    ids = rng.sample(range(1, 210), 26)
    policies = {}
    for cid in ids:
        policies[cid] = {
            "id": cid, "gvt_type": rng.randint(1, 10), "country_economic_model": rng.random(),
            "emigration_closed": rng.choice([True, False]),
            "internal_laws": rng.choices([True, False], k=rng.randint(7, 10)),
            "freedom_of_speech": True, "freedom_of_demonstration": False, "child_labor": False,
            **{kind + "_ids": rng.choices(range(5), k=rng.randint(0, 4))
               for kind in ("language", "religion", "illegal_language", "illegal_religion")},
        }
    treaties = [(kind, active, rng.choices(ids, k=18)) for kind in (14, 17, 0, 14, 17) for active in (True, False)]
    wars = pl.DataFrame({"is_active": [True], "attacking_side": [ids[:3]], "defending_side": [ids[5:9]]})
    state = GameState(tables={
        "sp2_countries": pl.DataFrame(list(policies.values())), "sp2_wars": wars,
        "sp2_treaties": pl.DataFrame(treaties, schema=["treaty_type", "is_active", "side_a_active"], orient="row"),
    })
    pairs = pl.DataFrame(
        [(a, b, rng.uniform(-120, 120)) for a, b in combinations(ids, 2)],
        schema=["country_a", "country_b", "history_modifier"], orient="row",
    )
    expected = scalar_targets(state, pairs)
    result = refresh_targets(state, pairs)
    assert result["expected_relation"].to_list() == expected
    assert refresh_targets(state, result) is result


def scalar_targets(state, pairs):
    """Independent pair iteration for generated and installed worlds."""
    policies = {row["id"]: row for row in state.tables["sp2_countries"].iter_rows(named=True)}
    treaties = state.tables["sp2_treaties"].select("treaty_type", "is_active", "side_a_active")
    bonuses = compute_treaty_relation_modifiers(treaties.rows(), list(policies))
    hostile = set()
    if "sp2_wars" in state.tables:
        for war in state.tables["sp2_wars"].filter(pl.col("is_active")).iter_rows(named=True):
            for a in war["attacking_side"]:
                for b in war["defending_side"]:
                    hostile.update(((a, b), (b, a)))
    expected = []
    for row in policies.values():
        row["internal_laws"][0:2] = [row["freedom_of_speech"], row["freedom_of_demonstration"]]
        row["internal_laws"][6] = row["child_labor"]
    for a, b, history in pairs.select("country_a", "country_b", "history_modifier").iter_rows():
        x, y = policies[a], policies[b]
        expected.append(compute_expected_relation_pair(
            is_hostile=(a, b) in hostile, db_history_mod=history,
            gvt_type_mod=relation_between_government_types(x["gvt_type"], y["gvt_type"]),
            laws_a=x["internal_laws"], laws_b=y["internal_laws"],
            econ_model_a=x["country_economic_model"], econ_model_b=y["country_economic_model"],
            religions_a=x["religion_ids"], religions_b=y["religion_ids"],
            languages_a=x["language_ids"], languages_b=y["language_ids"],
            illegal_religions_a=x["illegal_religion_ids"], illegal_religions_b=y["illegal_religion_ids"],
            illegal_languages_a=x["illegal_language_ids"], illegal_languages_b=y["illegal_language_ids"],
            emigration_closed_a=x["emigration_closed"], emigration_closed_b=y["emigration_closed"],
            treaty_bonus=bonuses.get((a, b), 0.0),
        ))
    return expected
