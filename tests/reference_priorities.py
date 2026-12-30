"""Rank repeated deviations in an existing local reference_timeline report."""

import json
import sys
from pathlib import Path

import polars as pl

_KEYS = ["capture", "table", "field"]


def classify(metrics: pl.DataFrame, captures: pl.DataFrame) -> pl.DataFrame:
    def series(label: str) -> pl.DataFrame:
        return metrics.filter(pl.col("comparison").str.ends_with(label)).with_columns(
            pl.col("comparison").str.strip_suffix(label).alias("capture"),
        )

    # Comparing subset sums can hide missing countries or manufacture an improvement.
    complete = (
        (pl.col("status") == "numeric") & (pl.col("union") > 0)
        & (pl.col("matched") == pl.col("union")) & pl.col("absolute").is_finite()
    ).fill_null(False)
    baseline = series("-initial").filter(complete).select(
        *_KEYS, pl.col("absolute").alias("initial_error"), pl.col("union").alias("initial_size"),
    )
    rows = series("-independent").join(baseline, on=_KEYS, how="left", validate="1:1").join(
        captures.select("capture", "days"), on="capture", how="left", validate="m:1",
    )
    if rows.is_empty() or rows["days"].null_count():
        raise ValueError("Missing independent results or capture dates")
    error, initial = pl.col("absolute"), pl.col("initial_error")
    return rows.with_columns(
        pl.when(pl.col("status") != "numeric").then(pl.lit("unavailable"))
        .when(~complete | initial.is_null() | (pl.col("union") != pl.col("initial_size")))
        .then(pl.lit("incomplete"))
        .when((initial == 0) & (error > 0)).then(pl.lit("drift"))
        .when(error > initial).then(pl.lit("worse"))
        .when(error < initial).then(pl.lit("better"))
        .when(error == 0).then(pl.lit("unchanged"))
        .otherwise(pl.lit("tie")).alias("outcome"),
    ).select("days", *_KEYS, "outcome", "matched", "union", "changed", "absolute", "initial_error").sort(
        "days", "table", "field",
    )


def priorities(rows: pl.DataFrame) -> pl.DataFrame:
    outcome = pl.col("outcome")
    adverse = outcome.is_in(["worse", "drift"])
    return rows.group_by("table", "field").agg(
        pl.len().alias("observations"),
        adverse.sum().alias("adverse"),
        pl.col("days").filter(adverse).min().alias("first_adverse_day"),
        *((outcome == tag).sum().alias(tag) for tag in (
            "worse", "drift", "tie", "better", "unchanged", "incomplete", "unavailable",
        )),
    ).sort(
        "adverse", "first_adverse_day", "table", "field",
        descending=[True, False, False, False], nulls_last=True,
    )


def report(folder: Path) -> None:
    captures = json.loads((folder / "timeline.json").read_text(encoding="utf8"))
    dates = pl.DataFrame([{"capture": c["capture"], "days": c["days"]} for c in captures])
    rows = classify(pl.read_csv(folder / "metrics.csv", infer_schema_length=None), dates)
    rows.write_csv(folder / "comparison_outcomes.csv")
    ranked = priorities(rows)
    ranked.write_csv(folder / "comparison_priorities.csv")
    print(rows.group_by("outcome").len().sort("outcome").write_csv())
    print(ranked.filter(pl.col("adverse") > 0).head(10).write_csv())


if __name__ == "__main__":
    report(Path(sys.argv[1]))
