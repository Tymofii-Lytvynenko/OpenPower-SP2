"""Bilateral graph evidence, from v7 triangle offsets to the visible weekly window."""

from dataclasses import replace
from struct import pack

import polars as pl
import pytest
from reference_timeline import compare
from sp2.politics_ui_diplomacy import Relations
from sp2.relation_series import TABLE, imported, points, sample
from sp2.systems.sp2_diplomacy import SP2DiplomacySystem
from src.shared.state import GameState
from test_politics_panels import _frame, _state


def pairs():
    return pl.DataFrame(
        {
            "country_a": [1, 1, 1, 2, 2, 3],
            "country_b": [2, 3, 4, 3, 4, 4],
            "relation": [0.0, 21.25, 33.0, 8.5, 4.0, 5.0],
        }
    )


def test_timeline_preserves_each_country_pair(tmp_path):
    history = pairs().select("country_a", "country_b", pl.col("relation").alias("week_0"))
    state = GameState(tables={TABLE: history})
    compare(tmp_path, "history", state, state, state, [])
    detail = pl.read_parquet(tmp_path / f"history-{TABLE}.parquet")
    assert detail.height == detail.select("country_a", "country_b").n_unique() == 6


def test_v7_observations_have_distinct_offsets_and_ignore_unused_slots():
    newest = pack("<6f", 11, 12, 13, 0, 0, 0)
    earlier = pack("<6f", 1, 2, 0, 0, 0, 0)
    tables = {TABLE: imported(pairs(), (newest, earlier, bytes(24)), 14.0, 4)}
    assert points(tables, 3, 1) == ((18, 2.0), (19, 12.0))
    assert points(tables, 2, 3) == ((18, 0.0), (19, 13.0))
    assert not points(tables, 4, 1)
    assert not points({}, 1, 2)
    with pytest.raises(ValueError, match="size"):
        imported(pairs(), (newest[:-1],), 7, 4)
    with pytest.raises(ValueError, match="values"):
        imported(pairs(), (pack("<6f", 0, 0, 101, 0, 0, 0),), 7, 4)


def test_history_stays_with_each_pair_across_reordering_and_skipped_weeks():
    prior = sample(pairs(), None, 1)
    current = pairs().reverse().with_columns(pl.lit(90.0).alias("relation"))
    history = sample(current, prior, 3)
    assert points({TABLE: history}, 3, 1) == ((16, 21.25), (19, 90.0))
    for week in range(25):
        history = sample(
            current.with_columns(pl.lit(float(week)).alias("relation")), history, 1
        )
    assert points({TABLE: history}, 1, 3) == tuple(
        (week, week + 5.0) for week in range(20)
    )
    assert history.height == 6
    assert history.width == 22


def test_observations_are_weekly_and_ui_uses_original_fixed_scale():
    state = _state()
    state.time.is_paused = False
    system = SP2DiplomacySystem()
    for day in (6.0, 7.0, 7.5, 14.0):
        state.globals["sp2_game_time_days"] = day
        system.update(state, 1.0)
        assert len(points(state.tables, 1, 2)) == int(day // 7)
    expected = points(state.tables, 1, 2)
    context = replace(_frame(), target_tag="2", is_own_country=False)
    assert Relations().render(state, context)
    context.ui.trend.assert_called_once_with(
        "Relations_Window/frmInner/frmRelations/UIGraph",
        expected,
        0,
        19,
        step=False,
        test_id="relations.chart",
        value_range=(-100.0, 100.0),
    )
    context.net_client.send_action.assert_not_called()
