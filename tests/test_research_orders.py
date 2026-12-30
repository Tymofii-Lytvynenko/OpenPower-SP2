"""Budget-neutral edits and SDK binary order against synthetic country data."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.research_orders import (
    ResearchAction,
    allocation_keys,
    execute_research,
    research_record,
)
from test_politics_panels import _state


def research_world():
    state = _state()
    values = (30.0, 50.0, 20.0, 0.0, *((float("nan"),) * 24), *((1.0, 2.5) * 48), 0.0)
    state.tables["sp2_country_research"] = pl.DataFrame(
        [research_record(i, values) for i in (1, 2)]
    )
    return state


def test_research_conserves_total_and_levels():
    state = research_world()
    action = ResearchAction(
        "p", 1, (("budget_air", 0.5), ("expense_air_gunrange", 0.25))
    )
    before = state.tables["sp2_country_research"]
    assert before["budget_air"][0] == 30
    assert before["budget_ground"][0] == 50
    assert not execute_research(state, replace(action, actor_country_id=2)).accepted
    assert execute_research(state, action).accepted
    after = state.tables["sp2_country_research"]
    assert after.row(1) == before.row(1)
    row = after.row(0, named=True)
    assert row["budget_air"] == 50 and row["expense_air_gunrange"] == 12.5
    assert sum(row[k] for k in allocation_keys("")) == pytest.approx(100)
    for branch in ("air", "ground", "naval"):
        assert sum(row[k] for k in allocation_keys(branch)) == pytest.approx(
            row["budget_" + branch]
        )
    assert all(v == 2.5 for k, v in row.items() if k.startswith("max_"))


@pytest.mark.parametrize(
    "bad",
    [
        ("budget_nuclear", 0.2),
        ("budget_air", float("nan")),
        ("budget_air", True),
        ("budget_ground", 1.1),
        ("expense_ground_stealth", 0.5),
        ("max_air_speed", 1.0),
        ("id", 1.0),
        ("budget_air",),
    ],
)
def test_malformed_allocations_are_atomic(bad):
    state = research_world()
    before = state.tables["sp2_country_research"]
    assert not execute_research(
        state, ResearchAction("p", 1, (("budget_naval", 0.5), bad))
    ).accepted
    assert before.equals(state.tables["sp2_country_research"])
