"""Unit tests for the SP2 behavioral comparison and divergence-diagnostic toolkit."""

from __future__ import annotations

import json
from pathlib import Path

import polars as pl

from sp2_importer.comparison import compare_tables, write_comparison_report


def test_comparison_toolkit_passes_within_tolerance_and_reports_earliest_divergence(
    tmp_path: Path,
) -> None:
    ref = pl.DataFrame(
        {
            "id": [1, 2],
            "available_money": [1000.0, 2000.0],
            "population_15": [500.0, 800.0],
        }
    )
    close_actual = pl.DataFrame(
        {
            "id": [1, 2],
            "available_money": [1000.05, 1999.95],
            "population_15": [500.0, 800.0],
        }
    )
    ok_report = compare_tables(
        "matching_scenario",
        "sp2_countries",
        ref,
        close_actual,
        fields=("available_money", "population_15"),
        rel_tol=1e-3,
    )
    assert ok_report.is_within_tolerance is True
    assert ok_report.divergence_count == 0
    assert ok_report.earliest_divergence is None

    divergent_actual = pl.DataFrame(
        {
            "id": [1, 2],
            "available_money": [1000.0, 2500.0],
            "population_15": [500.0, 800.0],
        }
    )
    bad_report = compare_tables(
        "divergent_scenario",
        "sp2_countries",
        ref,
        divergent_actual,
        fields=("available_money", "population_15"),
        rel_tol=1e-4,
    )
    assert bad_report.is_within_tolerance is False
    assert bad_report.divergence_count == 1
    assert bad_report.earliest_divergence is not None
    assert bad_report.earliest_divergence.entity_id == 2
    assert bad_report.earliest_divergence.field == "available_money"

    out_path = tmp_path / "report.json"
    write_comparison_report(bad_report, out_path)
    parsed = json.loads(out_path.read_text(encoding="utf-8"))
    assert parsed["divergence_count"] == 1
