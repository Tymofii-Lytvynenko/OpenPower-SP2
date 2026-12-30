"""Reproducible behavioral comparison toolkit for original SP2 vs OpenPower-SP2 states."""

from __future__ import annotations

import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import polars as pl


@dataclass(frozen=True)
class FieldDivergence:
    table: str
    entity_id: Any
    field: str
    reference_value: float
    actual_value: float
    abs_diff: float
    rel_diff: float


@dataclass(frozen=True)
class ComparisonReport:
    scenario_name: str
    is_within_tolerance: bool
    fields_compared: int
    divergence_count: int
    earliest_divergence: FieldDivergence | None
    divergences: tuple[FieldDivergence, ...]

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


def _validate_inputs(key: str, fields: Sequence[str], *frames: pl.DataFrame) -> None:
    # Inner joins can otherwise report perfect agreement after losing entire entities.
    if not fields or len(set(fields)) != len(fields) or key in fields:
        raise ValueError("Expected distinct numeric fields separate from the key")
    reference_keys = frames[0][key].sort()
    for frame in frames:
        ids = frame[key]
        if frame.is_empty() or ids.null_count() or ids.n_unique() != frame.height:
            raise ValueError("Expected nonempty tables with unique, non-null keys")
        if not ids.sort().equals(reference_keys):
            raise ValueError("Comparison entity sets differ")
        for field in fields:
            values = frame[field].cast(pl.Float64)
            if values.null_count() or not values.is_finite().all():
                raise ValueError(f"Missing or non-finite comparison value in {field}")


def compare_tables(
    scenario_name: str,
    table_name: str,
    reference: pl.DataFrame,
    actual: pl.DataFrame,
    *,
    key_column: str = "id",
    fields: Sequence[str],
    abs_tol: float = 1e-6,
    rel_tol: float = 1e-4,
) -> ComparisonReport:
    """Compare numeric fields of reference vs actual tables keyed by key_column."""
    _validate_inputs(key_column, fields, reference, actual)
    joined = reference.select([key_column, *fields]).join(
        actual.select([key_column, *fields]),
        on=key_column,
        how="inner",
        suffix="_actual",
        maintain_order="left",
    )

    divergences: list[FieldDivergence] = []
    fields_compared = 0

    for row in joined.iter_rows(named=True):
        eid = row[key_column]
        for field in fields:
            ref_val = float(row[field])
            act_val = float(row[f"{field}_actual"])
            fields_compared += 1
            abs_diff = abs(act_val - ref_val)
            denom = max(abs(ref_val), 1e-12)
            rel_diff = abs_diff / denom
            if not math.isclose(act_val, ref_val, rel_tol=rel_tol, abs_tol=abs_tol):
                divergences.append(
                    FieldDivergence(
                        table=table_name,
                        entity_id=eid,
                        field=field,
                        reference_value=ref_val,
                        actual_value=act_val,
                        abs_diff=abs_diff,
                        rel_diff=rel_diff,
                    )
                )

    return ComparisonReport(
        scenario_name=scenario_name,
        is_within_tolerance=len(divergences) == 0,
        fields_compared=fields_compared,
        divergence_count=len(divergences),
        earliest_divergence=divergences[0] if divergences else None,
        divergences=tuple(divergences),
    )


def compare_deltas(
    scenario_name: str,
    table_name: str,
    initial: pl.DataFrame,
    reference_final: pl.DataFrame,
    actual_final: pl.DataFrame,
    *,
    key_column: str = "id",
    fields: Sequence[str],
    abs_tol: float = 1.0,
    rel_tol: float = 0.05,
) -> ComparisonReport:
    """Compare simulated state changes (final - initial) so no-op baselines are rejected."""
    _validate_inputs(key_column, fields, initial, reference_final, actual_final)
    ref_delta = (
        reference_final.select([key_column, *fields])
        .join(
            initial.select([key_column, *fields]),
            on=key_column,
            how="inner",
            suffix="_init",
        )
        .select(
            [
                pl.col(key_column),
                *[
                    (
                        pl.col(f).cast(pl.Float64)
                        - pl.col(f"{f}_init").cast(pl.Float64)
                    ).alias(f)
                    for f in fields
                ],
            ]
        )
    )
    act_delta = (
        actual_final.select([key_column, *fields])
        .join(
            initial.select([key_column, *fields]),
            on=key_column,
            how="inner",
            suffix="_init",
        )
        .select(
            [
                pl.col(key_column),
                *[
                    (
                        pl.col(f).cast(pl.Float64)
                        - pl.col(f"{f}_init").cast(pl.Float64)
                    ).alias(f)
                    for f in fields
                ],
            ]
        )
    )
    return compare_tables(
        scenario_name,
        table_name,
        ref_delta,
        act_delta,
        key_column=key_column,
        fields=fields,
        abs_tol=abs_tol,
        rel_tol=rel_tol,
    )


def write_comparison_report(report: ComparisonReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report.to_json(), encoding="utf-8")


def trajectory_errors(
    baseline: pl.DataFrame,
    observed: pl.DataFrame,
    predicted: pl.DataFrame,
    keys: list[str],
) -> tuple[pl.DataFrame, list[dict]]:
    """Preserve unmatched keys and report errors against the same starting population."""
    frames = (baseline, observed, predicted)
    for frame in frames:
        if frame.select(keys).is_duplicated().any() or any(
            frame[k].null_count() for k in keys
        ):
            raise ValueError("Invalid trajectory keys")
    fields = sorted(set().union(*(frame.columns for frame in frames)) - set(keys))
    numeric = [
        k
        for k in fields
        if all(
            k in f and (f.schema[k].is_numeric() or f.schema[k] == pl.Boolean)
            for f in frames
        )
    ]
    joined = None
    for prefix, frame in zip(("base", "ref", "sim"), frames, strict=True):
        part = frame.select(
            *keys,
            pl.lit(True).alias(prefix),
            *(pl.col(k).cast(pl.Float64).alias(prefix + "_" + k) for k in numeric),
        )
        joined = (
            part
            if joined is None
            else joined.join(part, on=keys, how="full", coalesce=True)
        )
    stats = []
    for k in fields:
        row = {
            "field": k,
            "union": joined.height,
            **{p + "_missing": joined[p].null_count() for p in ("base", "ref", "sim")},
        }
        if k not in numeric:
            stats.append(row | {"status": "absent or nonnumeric"})
            continue
        base, ref, sim = (joined[p + "_" + k] for p in ("base", "ref", "sim"))
        valid = base.is_finite() & ref.is_finite() & sim.is_finite()
        actual = (ref - base).filter(valid)
        estimate = (sim - base).filter(valid)
        error = estimate - actual
        stats.append(
            row
            | {
                "status": "numeric",
                "matched": len(error),
                "reference_delta": actual.sum(),
                "predicted_delta": estimate.sum(),
                "signed": error.sum(),
                "absolute": error.abs().sum(),
                "median_abs": error.abs().median(),
                "max_abs": error.abs().max(),
                "direction": (actual.sign() == estimate.sign()).mean(),
                "changed": (actual != 0).sum(),
            }
        )
    return joined.sort(keys), stats


def require_diplomatic_comparison_inputs(
    relations: pl.DataFrame | None,
    *,
    territories: pl.DataFrame | None = None,
    require_expected: bool = False,
    require_geography: bool = False,
) -> None:
    """Prevent differential verification from silently passing when diplomatic inputs are missing."""
    if relations is None or relations.is_empty():
        raise ValueError("Missing or empty sp2_relations table for diplomatic comparison.")
    if "history_modifier" not in relations.columns:
        raise ValueError(
            "Missing required 'history_modifier' column in sp2_relations; "
            "attach BYOD RELATIONS.tsv modifiers before running diplomatic comparison."
        )
    if require_expected and "expected_relation" not in relations.columns:
        raise ValueError(
            "Missing required 'expected_relation' column in sp2_relations; "
            "diplomatic target convergence did not execute."
        )
    if require_geography:
        if territories is None or territories.is_empty():
            raise ValueError("Missing or empty sp2_territories table for geographic verification.")
        has_cont = "continent_id" in territories.columns or "continent" in territories.columns
        has_geo = "geo_group_id" in territories.columns or "geo_group" in territories.columns
        if not (has_cont and has_geo):
            raise ValueError(
                "Missing required geographic metadata ('continent_id' and 'geo_group_id') "
                "in sp2_territories."
            )
