"""Delta-based original-game differential verification: usa_day0.gss -> usa_day15.gss.

Verifies:
1. All 194 GCountryData records and 2,605 GRegion records decode in both saves.
2. Delta-based comparison rejects a no-op baseline (proving non-trivial sensitivity).
3. Reports real country financial/demographic/scheduling changes over 14.235 days.
"""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl
import pytest

SP2_REPO = Path(__file__).resolve().parents[1]
ENGINE_REPO = SP2_REPO.parent / "OpenPower-Core"
for p in (str(SP2_REPO), str(SP2_REPO / "modules"), str(ENGINE_REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_clock_system import SP2ClockSystem
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_imf_system import SP2IMFSystem
from sp2.systems.sp2_market_system import SP2MarketSystem
from sp2.systems.sp2_migration_system import SP2MigrationSystem
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.engine.simulator import Engine
from src.shared.state import GameState

from sp2_importer.comparison import compare_deltas
from sp2_importer.country_save_decoder import countries_to_polars, parse_countries
from sp2_importer.save_importer import (
    parse_cities,
    parse_regions,
    parse_server_save_block,
    parse_unit_designs,
    parse_unit_groups,
    regions_to_polars,
)


def decode_snapshot_records(path: Path):
    raw = path.read_bytes()
    srv = parse_server_save_block(raw)
    assert srv.dal_unit_design_count is not None
    _, d_end, g_cnt = parse_unit_designs(raw, 181, srv.dal_unit_design_count)
    ug = parse_unit_groups(raw, d_end + 4, g_cnt)
    _, c_end, nb_reg = parse_cities(raw, ug.end_offset + 4, ug.next_city_count)
    regions, r_end, nb_c = parse_regions(raw, c_end + 4, nb_reg)
    assert nb_c == 194
    countries, countries_end = parse_countries(raw, r_end + 4, nb_c)
    assert len(countries) == 194
    return srv.game_time_days, regions, countries, countries_end


def _decode_full_snapshot(path: Path) -> tuple[float, pl.DataFrame, pl.DataFrame, int]:
    day, regions, countries, countries_end = decode_snapshot_records(path)
    # Independent cached total exposes omitted or double-counted demand factors.
    assert all(
        c.demand_total == pytest.approx(c.resource_demand_total, rel=1e-12)
        for c in countries
    )
    return (
        day,
        regions_to_polars(regions),
        countries_to_polars(countries),
        countries_end,
    )


def test_delta_based_differential_countries_and_territories_rejects_noop(
    tmp_path: Path,
) -> None:
    save_dir = Path(
        r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save"
    )
    from sp2_importer.save_importer import discover_sp2_saves

    captures = [
        p for p in discover_sp2_saves(save_dir.parents[2]) if p.suffix.lower() == ".gss"
    ]
    for capture in captures:
        try:
            stamp = parse_server_save_block(capture.read_bytes()).game_time_days
        except (ValueError, OSError) as exc:
            print("Unreadable capture", capture.name, exc)
        else:
            print("Local save candidate", capture.name, stamp)
    day0_path = save_dir / "usa_day0.gss"
    day15_path = save_dir / "usa_day15.gss"
    if not (day0_path.is_file() and day15_path.is_file()):
        pytest.skip("Local captured SP2 saves not present.")

    t0, reg0, c0, end0 = _decode_full_snapshot(day0_path)
    t15, reg15, c15, end15 = _decode_full_snapshot(day15_path)
    from fiscal_report import category_report, report

    category_report(c0, tmp_path / "categories-day0.csv")
    category_report(c15, tmp_path / "categories-day15.csv")
    report(c0, tmp_path / "day0.csv")
    report(c15, tmp_path / "day15.csv")
    assert end0 == 3_274_908
    assert end15 > 3_274_908
    elapsed_days = t15 - t0
    assert elapsed_days == pytest.approx(14.2350156, abs=1e-5)

    # 1. Verify no-op baseline is strictly REJECTED by delta comparison on territories & countries!
    noop_territory_report = compare_deltas(
        "noop_territories",
        "sp2_territories",
        reg0,
        reg15,
        reg0,
        fields=("population_15",),
        abs_tol=1.0,
        rel_tol=0.05,
    )
    assert noop_territory_report.is_within_tolerance is False
    assert noop_territory_report.divergence_count > 100

    noop_country_report = compare_deltas(
        "noop_countries",
        "sp2_countries",
        c0,
        c15,
        c0,
        fields=("population", "gdp_value", "resource_production_total"),
        abs_tol=1.0,
        rel_tol=0.05,
    )
    assert noop_country_report.is_within_tolerance is False
    assert noop_country_report.divergence_count >= 153

    # 2. Verify real SP2 scheduling findings from decoded timestamps & reserves:
    #    - 153/194 countries executed staggered round-robin CountryIterate between t=0.228d and t=14.463d.
    #    - 0/194 countries executed IterateBudget yet at t=14.463d (proving budget is NOT daily).
    iterated_countries = c15.filter(pl.col("last_iteration") > c0["last_iteration"])
    assert iterated_countries.height == 153
    assert int((c15["available_money"] != c0["available_money"]).sum()) == 0

    # This synthetic cursor checks coverage only. The save deadline is not decoded.
    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame(
                {"id": ["sp2_world"], "starting_year": [2001]}
            ),
            "sp2_countries": c0,
            "sp2_territories": reg0,
        }
    )
    state.time.total_minutes = round(t0 * 1440.0)
    # Use the exact observed per-country step (elapsed_days / 153) to verify round-robin fidelity
    # and prove that unscheduled countries (1..4, 158..194) and available_money remain untouched!
    scheduler = SP2SchedulerSystem(
        internal_counter=5,
        next_iteration_days=t0,
        last_budget_iteration_days=0.0,
        iteration_step_days=elapsed_days / 153.0,
    )
    engine = Engine(dev_mode=True)
    engine.register_systems(
        [
            SP2ClockSystem(),
            scheduler,
            SP2RankingsSystem(),
            SP2MarketSystem(),
            SP2IMFSystem(),
            SP2BudgetSystem(),
            SP2MigrationSystem(),
            SP2DemographicsSystem(),
            SP2CountryEconomySystem(),
        ]
    )
    assert engine.step(state, [], elapsed_days * 24.0).success is True

    # Authentic scheduling matches original usa_day15.gss:
    # - 0/194 countries changed available_money (no global budget wrap occurred!)
    # - Unscheduled countries (1..4, 158..194) did NOT change last_iteration!
    sim_c = state.tables["sp2_countries"]
    assert int((sim_c["available_money"] != c0["available_money"]).sum()) == 0
    # This fixture calibrates cadence, so it verifies cursor coverage only.
    actual = sim_c.filter(pl.col("last_iteration") > c0["last_iteration"])
    assert sorted(actual["id"]) == sorted(iterated_countries["id"])
    unscheduled_ids = sorted(set(c0["id"]) - set(iterated_countries["id"]))
    for uid in unscheduled_ids:
        assert float(sim_c.filter(pl.col("id") == uid)["last_iteration"][0]) == float(
            c0.filter(pl.col("id") == uid)["last_iteration"][0]
        )
    ref_delta_p15 = int(reg15["population_15"].sum()) - int(reg0["population_15"].sum())
    sim_delta_p15 = int(state.tables["sp2_territories"]["population_15"].sum()) - int(
        reg0["population_15"].sum()
    )
    assert ref_delta_p15 > 0 and sim_delta_p15 > 0

    # Change only timestamps, keeping the same initial rates and territory cohort.
    replay = GameState(tables={"sp2_countries": c0, "sp2_territories": reg0})
    replay.globals["sp2_scheduled_countries"] = (
        iterated_countries.select("id", "last_iteration").sort("last_iteration").rows()
    )
    SP2DemographicsSystem().update(replay, 0.0)
    reference = reg15.sort("id")
    errors = []
    for candidate in (state, replay):
        frame = candidate.tables["sp2_territories"].sort("id")
        assert (
            frame["id"].equals(reference["id"])
            and frame["id"].n_unique() == frame.height
        )
        delta = frame["population_15"] - reference["population_15"]
        errors.append((delta.sum(), delta.abs().sum(), (delta != 0).sum()))
    print("Under-15 signed error, absolute error, differing regions", errors)
    assert errors[1][1] < errors[0][1]

    # Independent cadence uses the module default and day-zero cursor only.
    independent = GameState(tables={"sp2_countries": c0, "sp2_territories": reg0})
    latest = c0.sort("last_iteration").tail(1)
    free = SP2SchedulerSystem(internal_counter=latest["id"][0] % c0.height + 1)
    free.next_iteration_days = latest["last_iteration"][0] + free.iteration_step_days
    independent.time.total_minutes = round(t15 * 1440)
    free.update(independent, 0.0)
    SP2DemographicsSystem().update(independent, 0.0)
    frame = independent.tables["sp2_territories"].sort("id")
    assert frame["id"].equals(reference["id"])
    diff = frame["population_15"] - reference["population_15"]
    print(
        "Independent turns and errors",
        len(independent.globals["sp2_scheduled_countries"]),
        diff.sum(),
        diff.abs().sum(),
        (diff != 0).sum(),
    )

    # Vary only callback partition. The same elapsed time can yield different
    # counts because the next deadline starts at the actual observation.
    for minutes in (60, 120, 180):
        cursor = SP2SchedulerSystem(
            callback_mode=True,
            internal_counter=5,
            next_iteration_days=t0 + free.iteration_step_days,
        )
        probe = GameState(tables={"sp2_countries": c0})
        turns = 0
        for now in range(round(t0 * 1440) + minutes, round(t15 * 1440) + 1, minutes):
            probe.time.total_minutes = now
            cursor.update(probe, 0.0)
            turns += len(probe.globals["sp2_scheduled_countries"])
        print("Callback minutes and turns", minutes, turns)

    # Compare the independent full-world path before and after its first wrap.
    from test_controller_host import engine
    from world_endurance import world

    live = world()
    host = engine()
    host.snapshot_system_state(live)
    clock = next(
        system for system in host.execution_order if system.id == "sp2.scheduler"
    )
    clock.internal_counter = latest["id"][0] + 1
    clock.next_iteration_days = latest["last_iteration"][0] + clock.iteration_step_days
    initial = live.tables["sp2_countries"].sort("id")
    assert host.step(live, [], 240.0).success
    assert (
        live.tables["sp2_countries"]
        .sort("id")["available_money"]
        .equals(initial["available_money"])
    )
    assert host.step(
        live, [], (round(t15 * 1440) - live.time.total_minutes) / 60
    ).success
    simulated = live.tables["sp2_countries"].sort("id")
    report(simulated, tmp_path / "independent-day15.csv")
    diff = simulated["available_money"] - c15.sort("id")["available_money"]
    print(
        "Independent budget intervals, changed reserves, signed and absolute differences",
        live.globals["sp2_global_cycles_elapsed_days"],
        (diff != 0).sum(),
        diff.sum(),
        diff.abs().sum(),
    )
    assert simulated["id"].equals(initial["id"])

    # Sample the virtual clock at the exact reference minute independently of
    # the full host, which publishes complete days only.
    virtual = GameState(tables={"sp2_countries": c0, "sp2_territories": reg0})
    virtual.globals["sp2_hourly_callbacks"] = True
    virtual.time.total_minutes = round(t15 * 1440)
    grid = SP2SchedulerSystem(
        internal_counter=latest["id"][0] + 1,
        next_iteration_days=latest["last_iteration"][0] + 0.0705,
    )
    grid.update(virtual, 0.0)
    assert not virtual.globals["sp2_global_cycles_elapsed_days"]
    SP2DemographicsSystem().update(virtual, 0.0)
    diff = (
        virtual.tables["sp2_territories"].sort("id")["population_15"]
        - reference["population_15"]
    )
    print(
        "Grid turns, signed, absolute, differing",
        len(virtual.globals["sp2_scheduled_countries"]),
        diff.sum(),
        diff.abs().sum(),
        (diff != 0).sum(),
    )

    from sp2.simulation import advance

    host, live = engine(), world()
    cursor = host.systems_map["sp2.scheduler"]
    cursor.internal_counter = latest["id"][0] + 1
    cursor.next_iteration_days = (
        latest["last_iteration"][0] + cursor.iteration_step_days
    )
    batch = advance(host, live, 15 * 1440)
    assert batch[-1][0] < 194
    assert (
        live.tables["sp2_countries"]
        .sort("id")["available_money"]
        .equals(initial["available_money"])
    )
    batch = advance(host, live, 1440)
    assert (1, 388 / 24) in batch
    assert live.globals["sp2_global_cycles_elapsed_days"] == [388 / 24 - initial['last_iteration'][0]]
    assert (
        not live.tables["sp2_countries"]
        .sort("id")["available_money"]
        .equals(initial["available_money"])
    )
    report(live.tables["sp2_countries"], tmp_path / "first-cycle.csv")

    # Compare an uninterrupted bulk run with a checkpoint half-way through
    # a day followed by hourly requests, through the first economic rotation.
    from test_controller_host import resume

    other, restored = engine(), world()
    other_cursor = other.systems_map["sp2.scheduler"]
    other_cursor.internal_counter = latest["id"][0] + 1
    other_cursor.next_iteration_days = (
        latest["last_iteration"][0] + other_cursor.iteration_step_days
    )
    advance(other, restored, 7 * 1440 + 720)
    other, restored = resume(other, restored, tmp_path / "midday")
    for _ in range(204):
        advance(other, restored, 60)
    host.snapshot_system_state(live)
    other.snapshot_system_state(restored)
    assert restored.system_state == live.system_state
    assert restored.globals == live.globals
    assert restored.events == live.events
    assert restored.tables.keys() == live.tables.keys()
    for key, table in live.tables.items():
        assert table.equals(restored.tables[key]), key

    # The IMF has no independent spending authority. Redistribution cannot
    # exceed contributions and no second cycle can occur in this interval.
    pool = host.systems_map["sp2.imf"].imf_funds
    countries = live.tables["sp2_countries"]
    distribution = countries["budget_revenue_imf_pool"]
    received = countries["budget_revenue_foreign_aid"]
    paid = countries["budget_expense_foreign_aid"]
    assert 0 < distribution.sum() <= pool + 0.01
    assert distribution.min() >= 0 and received.min() >= 0 and paid.min() >= 0
    assert paid.sum() > 0 and abs(received.sum() - paid.sum()) < 0.01
    assert countries["budget_revenue_imf"].equals(distribution + received)
    assert countries["budget_revenue_imf"].sum() - paid.sum() <= pool + 0.01
