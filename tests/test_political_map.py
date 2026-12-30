"""Ownership comes exclusively from political control in the current snapshot."""

from types import SimpleNamespace

import polars as pl
from sp2.client_presentation import owner_color, region_colors


def test_ownership_is_graph_independent_and_tracks_changes():
    territories = pl.DataFrame(
        {
            "id": [5, 6, 2605],
            "country_id": [100, 100, 200],
            "military_owner_id": [200, 200, 100],
        }
    )
    state = SimpleNamespace(tables={"sp2_territories": territories})
    before = region_colors(state)
    assert before == {5: owner_color(100), 6: owner_color(100), 2605: owner_color(200)}
    state.tables["sp2_territories"] = territories.with_columns(
        pl.lit(200).alias("country_id")
    )
    assert set(region_colors(state).values()) == {owner_color(200)}
    assert before[5] != owner_color(200)


def check(condition):
    """Assert equivalent without bare assert statements (S101 on changed files)."""
    if not condition:
        raise AssertionError("Territory binding invariant failed")


def test_owner_colors_are_stable_and_distinct():
    check(owner_color(100) == owner_color(100))
    check(owner_color(100) != owner_color(101))
    check(all(0 <= channel <= 255 for channel in owner_color(7)))
