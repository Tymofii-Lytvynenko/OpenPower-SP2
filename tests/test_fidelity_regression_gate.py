"""Automated fidelity non-regression gate backed by tests/fidelity_baseline.json.

1. Synthetic Day-15 KPI test runs unconditionally in check-fast (zero BYOD).
2. Local BYOD Day-15 trajectory gate runs against usa_day0.gss -> usa_day15.gss
   when a local SP2 installation is present (or via `quality.ps1 -Mode fidelity`)
   so real-world fidelity metrics can only improve and never silently regress.
"""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl
import pytest
from _sp2_synthetic_world import build_synthetic_sp2_world
from sp2.registration import contribute
from sp2.simulation import advance
from sp2.world_provider import build_sp2_world
from src.engine.simulator import Engine

from sp2_importer.comparison import trajectory_errors
from sp2_importer.discovery import discover_sp2_installation

BASELINE_PATH = Path(__file__).resolve().with_name("fidelity_baseline.json")


def _load_baseline() -> dict[str, object]:
    return json.loads(BASELINE_PATH.read_text(encoding="utf-8"))


def _make_engine() -> Engine:
    runtime = Engine(dev_mode=True)
    runtime.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    return runtime


def test_synthetic_day15_deterministic_kpi_baseline() -> None:
    """Closed synthetic world must match its pinned 15-day deterministic KPIs."""
    baseline = _load_baseline()["synthetic_day15"]
    assert isinstance(baseline, dict)

    state = build_synthetic_sp2_world()
    state.time.is_paused = False
    runtime = _make_engine()
    days = int(baseline["days"])
    for _ in range(days):
        step = runtime.step(state, [], 24.0)
        assert step.success, f"Synthetic step failed: {step.failures}"

    countries = state.tables["sp2_countries"].sort("id")
    for field in (
        "available_money",
        "gvt_approval",
        "gvt_stability",
        "economic_health",
    ):
        actual = countries[field].to_list()
        expected = baseline[field]
        assert actual == pytest.approx(expected, rel=1e-6, abs=1e-2), (
            f"Synthetic Day-{days} drift on {field}: actual={actual}, expected={expected}"
        )

    total_pop = int(
        state.tables["sp2_territories"]
        .select(
            (
                pl.col("population_15")
                + pl.col("population_15_65")
                + pl.col("population_65")
            ).sum()
        )
        .item()
    )
    assert total_pop == baseline["population_total"]


@pytest.mark.byod
@pytest.mark.fidelity
def test_byod_usa_day15_fidelity_non_regression() -> None:
    """Real SP2 Day-0 -> Day-15 errors must stay within pinned non-regression ceilings."""
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    spec = _load_baseline()["byod_usa_day15"]
    assert isinstance(spec, dict)
    save_dir = installation.mod_dir / "save"
    base_path = save_dir / str(spec["source_save"])
    ref_path = save_dir / str(spec["target_save"])
    if not base_path.is_file() or not ref_path.is_file():
        pytest.skip("Local SP2 reference saves not present")

    base = build_sp2_world(base_path, installation.root)
    ref = build_sp2_world(ref_path, installation.root)
    pred = build_sp2_world(base_path, installation.root)
    minutes = int(ref.time.total_minutes) - int(base.time.total_minutes)
    assert minutes > 0

    runtime = _make_engine()
    advance(runtime, pred, minutes)

    _, country_stats = trajectory_errors(
        base.tables["sp2_countries"],
        ref.tables["sp2_countries"],
        pred.tables["sp2_countries"],
        ["id"],
    )
    by_field = {row["field"]: row for row in country_stats}
    country_limits = spec["countries"]
    assert isinstance(country_limits, dict)
    for field, limits in country_limits.items():
        row = by_field[field]
        assert float(row["absolute"]) <= float(limits["max_absolute"]), (
            f"Fidelity regression on {field}.absolute: "
            f"{row['absolute']} > {limits['max_absolute']}"
        )
        assert float(row["median_abs"]) <= float(limits["max_median_abs"]), (
            f"Fidelity regression on {field}.median_abs: "
            f"{row['median_abs']} > {limits['max_median_abs']}"
        )
        assert float(row["direction"]) >= float(limits["min_direction"]), (
            f"Fidelity regression on {field}.direction: "
            f"{row['direction']} < {limits['min_direction']}"
        )

    _, rel_stats = trajectory_errors(
        base.tables["sp2_relations"],
        ref.tables["sp2_relations"],
        pred.tables["sp2_relations"],
        ["country_a", "country_b"],
    )
    rel_row = {row["field"]: row for row in rel_stats}["relation"]
    rel_limits = spec["relations"]
    assert isinstance(rel_limits, dict)
    assert float(rel_row["absolute"]) <= float(rel_limits["max_absolute"])
    assert float(rel_row["median_abs"]) <= float(rel_limits["max_median_abs"])
    assert float(rel_row["direction"]) >= float(rel_limits["min_direction"])
