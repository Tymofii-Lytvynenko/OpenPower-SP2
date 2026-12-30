"""The decision to launch and the decision to continue share one risk model."""

import polars as pl
import pytest
from sp2 import war_positions
from sp2.conflict_review import review_conflicts
from sp2.country_management import CONFLICT_CLOCK, PARTNERSHIP_INTERVAL
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_conflict_review import _review
from test_war_positions import DAY, conflict


@pytest.mark.parametrize(("tax", "launch"), [(0.0, False), (1e9, True), (None, False)])
def test_launch_requires_a_viable_war_with_current_resources(tax, launch):
    state = _review()
    budget = (
        conflict()
        .tables["sp2_countries"]
        .with_columns(pl.lit(tax, dtype=pl.Float64).alias("budget_revenue_tax"))
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].join(
        budget.drop("activated"), on="id", how="left"
    )
    review_conflicts(state)
    assert ("sp2_wars" in state.tables) == launch


def test_fresh_target_must_wait_for_peace_interval_even_after_news_eviction():
    state = _review()
    review_conflicts(state)
    state.time.total_minutes += 32 * DAY
    assert execute_military_action(
        state, SP2MilitaryAction("ai_fiscal_2", "offer_peace", 2, war_id=1)
    ).accepted
    settled = state.time.total_minutes
    assert state.tables["sp2_wars"]["settled_minute"].item() == settled
    state.globals["sp2_war_events"] = []
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.Series("relation", [-100.0, 10.0, -93.0])
    )
    for extra in (-1, 0):
        minute = settled + PARTNERSHIP_INTERVAL + extra
        state.time.total_minutes = minute
        state.globals["sp2_scheduled_countries"] = [(2, minute / DAY)]
        review_conflicts(state)
        if extra < 0:
            assert state.tables["sp2_wars"].height == 1
            assert state.globals[CONFLICT_CLOCK]["2"] == 2 * PARTNERSHIP_INTERVAL
    assert state.tables["sp2_wars"]["master_defending"].to_list() == [1, 3]


def test_new_coalition_cannot_recruit_a_recently_demobilized_partner():
    state = _review(third=-95.0)
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "war_id": [1],
            "is_active": [False],
            "master_attacking": [3],
            "master_defending": [4],
            "attacking_side": [[3]],
            "defending_side": [[4]],
            "settled_minute": [state.time.total_minutes - 1],
        }
    )
    review_conflicts(state)
    assert state.tables["sp2_wars"]["attacking_side"].to_list() == [[3], [2]]


def test_war_and_turn_select_the_draw_even_at_zero_strength(monkeypatch):
    state = conflict(reverse=True, age=40 * DAY)
    war = state.tables["sp2_wars"].row(0, named=True)
    values = war_positions.Forces({1: 100, 2: 1}, {})
    draws = []
    original = war_positions.SeededRandomSource.uniform_unit

    def observe(source):
        draw = original(source)
        draws.append(draw)
        return draw

    monkeypatch.setattr(war_positions.SeededRandomSource, "uniform_unit", observe)
    for ident, day in ((1, 40), (1, 40), (2, 40), (1, 56)):
        war["war_id"] = ident
        war_positions.offensive_peace(state, war, values, {1, 2, 3}, day * DAY)
    assert draws[0] == draws[1] and len(set(draws)) == 3
