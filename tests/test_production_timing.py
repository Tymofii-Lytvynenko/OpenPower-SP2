"""Compare production estimates to daily work and to live queue actions."""

from dataclasses import replace

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.production_timing import ProductionWork, estimate_delivery
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import (
    builder_capacity,
    iterate_unit_production,
    production_days,
    production_status,
    remaining_capacity,
)
from test_foreign_production import ORDER, world


def test_final_unshipped_whole_unit_has_an_estimate_and_ships_once():
    state = world()
    assert execute_military_action(state, ORDER).accepted
    tables = state.tables
    tables["sp2_production_queue"] = tables["sp2_production_queue"].with_columns(
        qty_shipped=pl.lit(1, pl.Int64), qty_accumulated=pl.lit(2.0), days_in_production=pl.lit(20.0),
    )
    assert production_status(tables, 2)[1].days == 1
    assert iterate_unit_production(state, 1) == 1
    assert tables["sp2_production_queue"].is_empty()
    assert iterate_unit_production(state, 1) == 0


@given(
    st.integers(1, 10),
    st.lists(st.tuples(
        st.integers(0, 16), st.integers(0, 16), st.integers(1, 16),
        st.integers(0, 4), st.integers(1, 6),
    ), min_size=1, max_size=8),
)
@settings(max_examples=120, deadline=None, derandomize=True)
def test_delivery_boundaries_match_daily_allocation(half_points, cases):
    capacity = half_points / 2
    work = [
        ProductionWork(i, setup / 2, age / 2, wanted, 0, 0.25, points, rate / 4)
        for i, (setup, age, wanted, points, rate) in enumerate(cases)
    ]
    status = estimate_delivery(work, capacity)
    left = {job.request: job.wanted - job.accumulated for job in work if job.points}
    actual = {job.request: None for job in work}
    for day in range(1, 1100):
        room = capacity
        for job in work:
            key = job.request
            if key not in left or job.age + day <= job.setup:
                continue
            used = min(room, job.points)
            room -= used
            left[key] -= used * job.rate
            if left[key] <= 0:
                actual[key] = day
                del left[key]
        if not left:
            break
    assert not left
    assert {key: value.days for key, value in status.items()} == actual


@pytest.mark.parametrize("gdp,infra,points,days", [
    (0.0, 1.0, 0.0, None),
    (1e9, 0.0, 0.0, None),
    (1e10, 0.0, 0.5, 4),
    (1e11, 0.0, 1.0, 2),
    (1e9, 0.5, 0.5, 4),
    (1e9, 1.0, 2.0, 2),
])
def test_current_builder_capacity_drives_export_dates_and_delivery(gdp, infra, points, days):
    state = world()
    assert execute_military_action(state, ORDER).accepted
    assert iterate_unit_production(state, 1) == 0
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(
        pl.Series("gdp_value", [1e10, gdp]), pl.Series("infrastructure", [1.0, infra]),
    )
    assert builder_capacity(gdp, infra) == points
    assert production_status(t, 2)[1].days == days
    funds = t["sp2_countries"]["available_money"]
    shipped = [iterate_unit_production(state, 1) for _ in range(days or 4)]
    if days:
        assert sum(shipped) == 2 and shipped[-1] == 1
        assert t["sp2_production_queue"].is_empty()
    else:
        assert not any(shipped)
        assert t["sp2_production_queue"]["qty_accumulated"].item() == 0.0
    remaining = state.globals["sp2_production_remaining"]
    assert remaining == {"2": 0.5 if points == 2 else 0.0}
    assert remaining_capacity(t["sp2_countries"].row(1, named=True), remaining) == remaining["2"]
    assert t["sp2_countries"]["available_money"].equals(funds)


@pytest.mark.parametrize("fault", ["missing", "duplicate", "column", "null", "nan", "range", "zero"])
def test_interrupted_export_preserves_partial_work_then_resumes_once_across_restore(fault):
    state = world()
    assert execute_military_action(state, ORDER).accepted
    t = state.tables
    countries = t["sp2_countries"]
    t["sp2_countries"] = countries.with_columns(pl.lit(0.0).alias("infrastructure"))
    for _ in range(2):
        assert iterate_unit_production(state, 1) == 0
    assert t["sp2_production_queue"]["qty_accumulated"].item() == 0.5
    if fault == "missing":
        t["sp2_countries"] = countries.head(1)
    elif fault == "duplicate":
        t["sp2_countries"] = countries.vstack(countries.tail(1))
    elif fault == "column":
        t["sp2_countries"] = countries.drop("infrastructure")
    elif fault == "zero":
        t["sp2_countries"] = countries.with_columns(pl.lit(0.0).alias("gdp_value"))
    else:
        value = {"null": None, "nan": float("nan"), "range": 1.5}[fault]
        t["sp2_countries"] = countries.with_columns(pl.lit(value, pl.Float64).alias("infrastructure"))
    original = t["sp2_units"]
    for _ in range(3):
        assert iterate_unit_production(state, 1) == 0
    assert t["sp2_units"].equals(original)
    assert t["sp2_production_queue"].select("qty_shipped", "qty_accumulated", "days_in_production").row(0) == (
        0, 0.5, 5.0,
    )
    assert state.globals["sp2_production_remaining"] == ({"2": 0.0} if fault == "zero" else {})
    restored = world()
    restored.restore_checkpoint(state.create_checkpoint())
    for session in (state, restored):
        session.tables["sp2_countries"] = countries
        assert production_status(session.tables, 2)[1].days == 2
        assert [iterate_unit_production(session, 1) for _ in range(3)] == [1, 1, 0]
        assert session.tables["sp2_production_queue"].is_empty()
        assert session.tables["sp2_countries"]["available_money"].equals(countries["available_money"])
    assert all(table.equals(restored.tables[name]) for name, table in state.tables.items())


def test_quotes_include_competing_exports_and_use_existing_insertion_order():
    game = world()
    tables = game.tables
    item = tables["sp2_unit_designs"].row(1, named=True)
    local = SP2MilitaryAction("ai", "build_units", 2, design_id=2, qty=1)
    for action in (local, replace(local, priority=3), local, ORDER, ORDER):
        assert execute_military_action(game, action).accepted
    original = dict(tables)
    assert production_days(tables, 2, item, 2, 0, buyer=1, priority=3) == 7
    assert production_days(tables, 2, item, 2, 0, buyer=2, priority=3) == 8
    assert production_days(tables, 2, item, 2, 0, buyer=2, priority=1) == 10
    expected = {4: 3, 5: 5, 2: 6, 1: 7, 3: 8}
    for day in range(8):
        status = production_status(tables, 2)
        assert {k: v.days for k, v in status.items()} == {k: d - day for k, d in expected.items() if d > day}
        if not day:
            assert status[4].preparing and status[4].fraction == 0
            assert all(tables[name].equals(frame) for name, frame in original.items())
        if day == 2:
            assert not status[4].preparing and status[4].fraction == 0.5
        iterate_unit_production(game, 1)
    assert tables["sp2_production_queue"].is_empty()


def test_hold_and_partial_work_are_local_to_each_factory():
    game = world()
    assert execute_military_action(game, ORDER).accepted
    first = game.tables["sp2_production_queue"]
    game.tables["sp2_production_queue"] = pl.concat([
        first.with_columns(pl.lit(0, pl.Int64).alias("priority")),
        first.with_columns(
            pl.lit(2, pl.Int64).alias("request_id"), pl.lit(0.5).alias("days_in_production"),
            pl.lit(0.5).alias("bonus_from_tech"),
        ),
        first.with_columns(pl.lit(1, pl.Int64).alias("builder_country_id"), pl.lit(3, pl.Int64).alias("request_id")),
    ])
    status = production_status(game.tables, 2)
    assert status[1].days is None
    assert status[2].days == 4 and status[2].preparing and status[2].fraction == 0.5
    assert production_status(game.tables, 1)[3].days == 3
    game.tables["sp2_countries"] = game.tables["sp2_countries"].with_columns(pl.lit(1.0).alias("gdp_value"))
    assert production_status(game.tables, 2)[2].days is None
    for field in ("bonus_from_tech", "qty_shipped", "priority"):
        assert not production_status({**game.tables, "sp2_production_queue": first.drop(field)}, 2)
    del game.tables["sp2_production_table"]
    assert not production_status(game.tables, 2)
