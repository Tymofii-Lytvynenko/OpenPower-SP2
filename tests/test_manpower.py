"""Enrollment and release preserve people and reject unaffordable orders."""

from dataclasses import replace
from struct import pack, unpack

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.military_orders import order_blocker
from sp2.systems.sp2_manpower import (
    MANPOWER,
    adjust_manpower,
    apply_reserve_changes,
    eligible_change,
)
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_military_commerce import commerce


def build(qty):
    return SP2MilitaryAction("me", "build_units", 1, design_id=1, qty=qty)


@given(st.lists(st.tuples(st.integers(1, 3), st.integers(-100_000_000, 100_000_000)), min_size=1, max_size=30))
@settings(max_examples=100, deadline=None)
def test_reserve_changes_match_signed_single_precision_per_region(rows):
    def single(value):
        return unpack("<f", pack("<f", value))[0]

    countries = pl.DataFrame({"id": [3, 1, 2], MANPOWER: [0, 100_000_000, None]})
    regions = pl.DataFrame(rows, schema=["country_id", "flow"], orient="row")
    result = apply_reserve_changes(countries, regions, eligible_change(pl.col("flow")))
    expected = {3: 0, 1: 100_000_000}
    for cid, flow in rows:
        if cid in expected:
            expected[cid] += int(single(single(flow) * 0.75))
    assert result[MANPOWER].to_list() == [max(0, expected[3]), max(0, expected[1]), None]
    assert result.schema == countries.schema


def populated_world():
    state = commerce()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("population", [100, 297]), pl.Series("pop_15_65", [70, 99]),
        pl.Series("pop_political_control", [84, 297]),
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [1, 2, 2]),
        pl.Series("resource_production", [[84.0] * 27, [16.0] * 27, [1.0] * 27]),
    )
    return state


@given(st.lists(st.integers(min_value=1, max_value=12), min_size=1, max_size=5))
@settings(max_examples=30, deadline=None)
def test_population_output_and_occupation_are_consistent_through_repeated_orders(quantities):
    def single(value):
        return unpack("<f", pack("<f", value))[0]

    state = populated_world()
    for amount in quantities:
        for delta in (-amount, amount):
            previous = state.tables["sp2_territories"]
            assert adjust_manpower(state, 1, delta) is None
            regions = state.tables["sp2_territories"]
            country = state.tables["sp2_countries"].row(0, named=True)
            adults = regions["population_15_65"][:2].sum()
            assert country["pop_15_65"] == adults == 70 - (amount if delta < 0 else 0)
            assert country["population"] == adults + 30
            assert country["pop_political_control"] == regions["population_15_65"][0] + 17
            assert regions.tail(1).equals(previous.tail(1))
            for old, new in zip(previous.head(2).to_dicts(), regions.head(2).to_dicts(), strict=True):
                difference = new["population_15_65"] - old["population_15_65"]
                total = old["population_15_65"] + old["population_15"] + old["population_65"]
                factor = single(1 + single(difference / total))
                assert new["resource_production"] == [v * factor for v in old["resource_production"]]


def test_bad_local_production_rejects_without_charging_or_publishing_tables():
    state = populated_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(1.0).alias("production_factor"))
    state.tables["sp2_country_resources"] = pl.DataFrame({"id": [1, 2]})
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.col("resource_production").list.head(26)
    )
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    result = execute_military_action(state, build(5))
    assert not result.accepted
    assert state._table_revisions == revisions
    assert all(table.equals(state.tables[key]) for key, table in before.items())


def test_order_and_cancellation_account_for_exact_remaining_people():
    state = populated_world()
    initial = state.tables["sp2_territories"]
    action = build(11)
    assert execute_military_action(state, action).accepted
    assert state.tables["sp2_countries"][MANPOWER].to_list() == [1, 100]
    assert state.tables["sp2_countries"]["population"].to_list() == [89, 297]
    # Regional populations 84 and 16 receive nine and two of the eleven debits.
    assert state.tables["sp2_territories"]["population_15_65"].to_list() == [58, 1, 99]
    assert state.tables["sp2_territories"].schema == initial.schema
    state.tables["sp2_production_queue"] = state.tables[
        "sp2_production_queue"
    ].with_columns(pl.lit(4).alias("qty_shipped"))
    cancel = replace(action, action_type="cancel_production", request_id=1)
    assert execute_military_action(state, cancel).accepted
    assert state.tables["sp2_countries"][MANPOWER].to_list() == [8, 100]
    assert state.tables["sp2_countries"]["population"].to_list() == [96, 297]
    assert state.tables["sp2_countries"]["pop_15_65"].to_list() == [66, 99]
    assert state.tables["sp2_territories"]["population_15_65"].sum() == 165
    assert not execute_military_action(state, cancel).accepted
    assert state.tables["sp2_countries"][MANPOWER].to_list() == [8, 100]


@pytest.mark.parametrize("fault", ["missing", "excess", "invalid", "reserve"])
def test_no_debit_or_partial_enrollment(fault):
    state = commerce()
    if fault == "missing":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(MANPOWER)
    if fault == "invalid":
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.Series("population_15", [None, 8, 9])
        )
    if fault == "reserve":
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].head(3)
    action = build(13 if fault == "excess" else 1)
    if fault != "invalid":
        assert order_blocker(state.tables, action)
    before = dict(state.tables)
    assert not execute_military_action(state, action).accepted
    assert state.tables.keys() == before.keys()
    assert all(state.tables[k].equals(v) for k, v in before.items())


def test_small_enrollment_uses_stable_region_id_and_skips_exhausted_cohort():
    state = commerce()
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [3, 2, 1],
            "country_id": [1, 1, 1],
            "population_15": [90, 0, 0],
            "population_15_65": [0, 5, 5],
            "population_65": [3, 2, 2],
        }
    )
    assert adjust_manpower(state, 1, -3) is None
    assert state.tables["sp2_territories"]["population_15_65"].to_list() == [0, 4, 3]
    assert adjust_manpower(state, 1, -8)
    assert state.tables["sp2_countries"][MANPOWER][0] == 9
    assert adjust_manpower(state, 1, 3) is None
    assert state.tables["sp2_countries"][MANPOWER][0] == 12
    assert state.tables["sp2_territories"]["population_15_65"].sum() == 10
