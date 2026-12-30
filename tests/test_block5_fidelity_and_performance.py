"""Block 5 tests: FG-1 program funding/inflation formula & N-01 latency/checkpoint isolation."""

from __future__ import annotations

import hashlib
import statistics
import time

import polars as pl
import pytest
from sp2.funding import (
    HIGH_FUNDING_THRESHOLD,
    INFLATION_COST_THRESHOLD,
    WEIGHTS,
    average_program_cost,
    funding_multiplier,
    inflation_multiplier,
    program_cost,
    ratio_for_spending,
)
from sp2.registration import contribute
from sp2.simulation import advance
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.world_provider import build_sp2_world
from src.engine.simulator import Engine
from src.shared.state import GameState

from sp2_importer.comparison import trajectory_errors
from sp2_importer.discovery import discover_sp2_installation


def _make_runtime(*, dev_mode: bool = False) -> Engine:
    runtime = Engine(dev_mode=dev_mode)
    runtime.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    return runtime


def _table_hashes(state: GameState) -> dict[str, str]:
    return {
        name: hashlib.sha256(df.write_ipc(None).getvalue()).hexdigest()
        for name, df in sorted(state.tables.items())
    }


def test_fg1_funding_multiplier_piecewise_and_surcharge() -> None:
    """Ratios <= 0.5 scale linearly; ratios > 0.5 incur the SDK quadratic surcharge."""
    assert funding_multiplier(0.0) == pytest.approx(0.0)
    assert funding_multiplier(0.25) == pytest.approx(0.25)
    assert funding_multiplier(HIGH_FUNDING_THRESHOLD) == pytest.approx(0.5)
    assert funding_multiplier(0.8) == pytest.approx(0.8 * 1.3)
    assert funding_multiplier(1.0) == pytest.approx(1.5)
    # Strictly increasing over [0, 1].
    samples = [funding_multiplier(i / 20.0) for i in range(21)]
    assert all(a < b for a, b in zip(samples, samples[1:], strict=False))


def test_fg1_inflation_multiplier_threshold() -> None:
    """Inflation only scales program costs when strictly above 2%."""
    assert inflation_multiplier({"inflation_level": -0.05}) == 1.0
    assert inflation_multiplier({"inflation_level": 0.0}) == 1.0
    assert inflation_multiplier({"inflation_level": INFLATION_COST_THRESHOLD}) == 1.0
    assert inflation_multiplier({"inflation_level": 0.025}) == pytest.approx(1.025)
    assert inflation_multiplier({"inflation_level": 0.35}) == pytest.approx(1.35)


@pytest.mark.parametrize("inflation", [0.01, 0.02, 0.08, 0.25])
@pytest.mark.parametrize("ratio", [0.0, 0.2, 0.5, 0.75, 1.0])
def test_fg1_program_cost_and_ratio_for_spending_roundtrip(
    inflation: float, ratio: float
) -> None:
    """ratio_for_spending must invert program_cost across both piecewise regimes."""
    row = {
        "resource_demand_total": 1000.0,
        "inflation_level": inflation,
        "budget_expense_ratio_research": ratio,
    }
    key = "budget_expense_ratio_research"
    cost = program_cost(row, key)
    expected = (
        1000.0
        * 0.15
        * WEIGHTS[key]
        * funding_multiplier(ratio)
        * inflation_multiplier(row)
    )
    assert cost == pytest.approx(expected, rel=1e-12, abs=1e-12)
    recovered = ratio_for_spending(row, key, cost)
    assert recovered == pytest.approx(ratio, rel=1e-12, abs=1e-12)


def test_fg1_average_program_cost_evaluates_at_half_ratio_with_inflation() -> None:
    """OnAverage evaluates every program at r=0.5 (no surcharge) with inflation scaling."""
    frame = pl.DataFrame(
        {
            "resource_demand_total": [1000.0, 2000.0],
            "inflation_level": [0.01, 0.15],
        }
    )
    actual = frame.select(average_program_cost(frame.columns).alias("avg"))[
        "avg"
    ].to_list()
    expected = [
        sum(
            program_cost(
                {"resource_demand_total": dem, "inflation_level": inf}, key, 0.5
            )
            for key in WEIGHTS
        )
        for dem, inf in ((1000.0, 0.01), (2000.0, 0.15))
    ]
    assert actual == pytest.approx(expected, rel=1e-12, abs=1e-12)


def test_fg1_budget_system_settlement_high_funding_and_inflation() -> None:
    """SP2BudgetSystem settles quadratic high-funding costs and >2% inflation scaling."""
    countries = pl.DataFrame(
        {
            "id": [1, 2],
            "activated": [True, True],
            "available_money": [0.0, 0.0],
            "resource_demand_total": [1000.0, 1000.0],
            "inflation_level": [0.01, 0.10],
            "corruption_level": [0.0, 0.0],
            "budget_revenue_tax": [0.0, 0.0],
            "budget_expense_ratio_research": [1.0, 1.0],
        }
    )
    state = GameState(tables={"sp2_countries": countries})
    state.globals["sp2_global_cycles_elapsed_days"] = [365.0]
    SP2BudgetSystem().update(state, 1.0)
    money = state.tables["sp2_countries"]["available_money"].to_list()
    # Program share 0.15, research weight 0.09, r=1.0 -> funding_multiplier=1.5 -> 20.25 base,
    # scaled by 1.0 (inf=1%) and 1.10 (inf=10%).
    base = 1000.0 * 0.15 * WEIGHTS["budget_expense_ratio_research"] * 1.5
    assert money[0] == pytest.approx(-base)
    assert money[1] == pytest.approx(-base * 1.10)


def test_n01_game_state_fast_checkpoint_isolates_nested_containers() -> None:
    """Fast checkpointing must deeply isolate nested mutable dicts, lists, sets, and tuples."""
    state = GameState()
    state.globals["nested"] = {
        "list": [1, {"k": [2, 3]}],
        "set": {10, 20},
        "tuple_with_mut": ({"a": 1}, [4, 5]),
    }
    state.globals["readonly_shared"] = {"big": [1, 2, 3]}
    state.system_state["sys"] = {"seen": [1, 2], "meta": {"x": 5}}

    ckpt = state.create_checkpoint(shallow_global_keys=("readonly_shared",))

    # Mutate live state aggressively after checkpointing.
    state.globals["nested"]["list"][1]["k"].append(99)
    state.globals["nested"]["set"].add(30)
    state.globals["nested"]["tuple_with_mut"][0]["a"] = 999
    state.globals["nested"]["tuple_with_mut"][1].append(88)
    state.globals["readonly_shared"]["big"].append(4)
    state.system_state["sys"]["seen"].append(3)
    state.system_state["sys"]["meta"]["x"] = -1
    state.time.total_minutes = 5000

    state.restore_checkpoint(ckpt)

    assert state.globals["nested"]["list"] == [1, {"k": [2, 3]}]
    assert state.globals["nested"]["set"] == {10, 20}
    assert state.globals["nested"]["tuple_with_mut"] == ({"a": 1}, [4, 5])
    # Shallow key intentionally retained reference.
    assert state.globals["readonly_shared"]["big"] == [1, 2, 3, 4]
    assert state.system_state["sys"] == {"seen": [1, 2], "meta": {"x": 5}}
    assert state.time.total_minutes == 0


@pytest.mark.byod
@pytest.mark.fidelity
def test_byod_fg1_usa_day20_and_day30_cash_accuracy() -> None:
    """FG-1 fix must hold USA (cid=184) cash drift far below historical +20.2B/+25.8B."""
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    save_dir = installation.mod_dir / "save"
    base_path = save_dir / "usa_day0.gss"
    day20_path = save_dir / "usa_day_20.gss"
    day30_path = save_dir / "usa_day_30.gss"
    if not (base_path.is_file() and day20_path.is_file() and day30_path.is_file()):
        pytest.skip("Local SP2 Day-0/20/30 reference saves not present")

    base = build_sp2_world(base_path, installation.root)
    ref20 = build_sp2_world(day20_path, installation.root)
    ref30 = build_sp2_world(day30_path, installation.root)
    pred = build_sp2_world(base_path, installation.root)
    runtime = _make_runtime(dev_mode=False)

    m20 = int(ref20.time.total_minutes) - int(base.time.total_minutes)
    m30 = int(ref30.time.total_minutes) - int(ref20.time.total_minutes)
    assert m20 > 0 and m30 > 0

    advance(runtime, pred, m20)
    usa_ref20 = float(
        ref20.tables["sp2_countries"]
        .filter(pl.col("id") == 184)["available_money"]
        .item()
    )
    usa_pred20 = float(
        pred.tables["sp2_countries"]
        .filter(pl.col("id") == 184)["available_money"]
        .item()
    )
    _, stats20 = trajectory_errors(
        base.tables["sp2_countries"],
        ref20.tables["sp2_countries"],
        pred.tables["sp2_countries"],
        ["id"],
    )
    cash20 = {row["field"]: row for row in stats20}["available_money"]
    assert abs(usa_pred20 - usa_ref20) < 5.0e9
    assert float(cash20["direction"]) >= 0.97

    advance(runtime, pred, m30)
    usa_ref30 = float(
        ref30.tables["sp2_countries"]
        .filter(pl.col("id") == 184)["available_money"]
        .item()
    )
    usa_pred30 = float(
        pred.tables["sp2_countries"]
        .filter(pl.col("id") == 184)["available_money"]
        .item()
    )
    assert abs(usa_pred30 - usa_ref30) < 10.0e9


@pytest.mark.byod
def test_byod_n01_day_commit_latency_and_bit_exact_replay() -> None:
    """N-01: day-commit mean latency < 100 ms/day and bit-for-bit deterministic replay."""
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    save_path = installation.mod_dir / "save" / "usa_day0.gss"
    if not save_path.is_file():
        pytest.skip("Local SP2 usa_day0.gss save not present")

    state_a = build_sp2_world(save_path, installation.root)
    state_a.time.is_paused = False
    runtime_a = _make_runtime(dev_mode=False)

    times_ms: list[float] = []
    hashes_day5_a: dict[str, str] = {}
    for day in range(1, 16):
        t0 = time.perf_counter()
        advance(runtime_a, state_a, 1440)
        times_ms.append((time.perf_counter() - t0) * 1000.0)
        if day == 5:
            hashes_day5_a = _table_hashes(state_a)

    steady_mean_ms = statistics.mean(times_ms[1:])
    assert steady_mean_ms < 100.0, (
        f"Day-commit steady-state latency {steady_mean_ms:.2f} ms/day exceeded 100 ms target "
        f"(all days: {[round(t, 1) for t in times_ms]})"
    )

    state_b = build_sp2_world(save_path, installation.root)
    state_b.time.is_paused = False
    runtime_b = _make_runtime(dev_mode=False)
    for _ in range(5):
        advance(runtime_b, state_b, 1440)
    assert _table_hashes(state_b) == hashes_day5_a
