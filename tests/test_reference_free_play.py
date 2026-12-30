"""Coverage checks for the local evidence probe using synthetic inputs only."""

import polars as pl
import pytest
from reference_free_play import _relations, _settlements


def test_budget_windows_keep_same_minute_postings_without_counting_them_twice():
    history = pl.DataFrame({
        "country_id": [184, 184, 184, 1, 184],
        "commit_minute": [1, 2, 2, 2, 3],
        "elapsed_days": [1.0] * 5,
        "before": [7.0, 8.0, 11.0, 25.0, 9.0],
        "after": [8.0, 11.0, 9.0, 30.0, 10.0],
    })
    assert _settlements(None, 0, 1) == []
    assert _settlements(history, 1, 2) == [(2, 1.0, 8.0, 11.0), (2, 1.0, 11.0, 9.0)]
    assert _settlements(history, 2, 3) == [(3, 1.0, 9.0, 10.0)]
    with pytest.raises(AssertionError, match="after"):
        _settlements(history.with_columns(pl.lit(float("nan")).alias("after")), 1, 2)


def test_relation_probe_refuses_partial_coverage_even_when_all_arms_agree():
    partial = pl.DataFrame({"country_a": [1], "country_b": [2], "relation": [0.5]})
    with pytest.raises(AssertionError):
        _relations(partial, partial, partial)
