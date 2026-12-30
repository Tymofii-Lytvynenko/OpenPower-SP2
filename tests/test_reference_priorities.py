"""Check prioritisation independently of the installed reference captures."""

import polars as pl
import pytest
from reference_priorities import classify, priorities

from sp2_importer.comparison import trajectory_errors


def _metrics():
    start = pl.DataFrame({
        "id": [1, 2], "cash": [1, 3], "tax": [2, 2], "approval": [4, 4], "policy": [0, 0],
        "level": [2, 2], "missing": [3, 4], "label": ["a", "b"],
    })
    ref = start.with_columns(cash=pl.Series([3, 1]), tax=pl.Series([3, 3]), level=pl.Series([3, 3]))
    actual = ref.with_columns(
        cash=pl.Series([8, 1]), approval=pl.Series([3, 4]), level=pl.Series([4, 4]),
        missing=pl.Series([3, None]),
    )
    rows = []
    for tag, estimate in (("initial", start), ("independent", actual)):
        _, stats = trajectory_errors(start, ref, estimate, ["id"])
        rows.extend({"comparison": "save-" + tag, "table": "test", **row} for row in stats)
    return pl.DataFrame(rows)


def test_compare_only_complete_pairs_and_preserve_opposite_country_deltas():
    dates = pl.DataFrame({"capture": ["save"], "days": [8.2]})
    rows = classify(_metrics(), dates)
    assert dict(rows.select("field", "outcome").iter_rows()) == {
        "approval": "drift", "cash": "worse", "level": "tie", "policy": "unchanged",
        "tax": "better", "missing": "incomplete", "label": "unavailable",
    }
    assert rows.filter(pl.col("field") == "cash")["initial_error"].item() == 4
    earlier = rows.filter(pl.col("field") == "cash").with_columns(days=pl.lit(2.1), capture=pl.lit("first"))
    ranked = priorities(pl.concat([rows, earlier]))
    assert ranked.select("field", "adverse", "first_adverse_day").head(2).rows() == [
        ("cash", 2, 2.1), ("approval", 1, 8.2),
    ]


def test_missing_baseline_or_time_cannot_be_scored():
    data = _metrics().filter(pl.col("comparison") == "save-independent")
    dates = pl.DataFrame({"capture": ["save"], "days": [8.2]})
    assert set(classify(data, dates)["outcome"]) == {"unavailable", "incomplete"}
    with pytest.raises(ValueError, match="dates"):
        classify(data, dates.clear())
