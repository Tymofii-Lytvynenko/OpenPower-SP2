"""Immediate political effects of player and controller funding decisions."""

import polars as pl
import pytest
from sp2.budget_effects import PROGRAM_ORDER
from sp2.domestic import (
    RATIO_EXPENSE_COLUMNS,
    BudgetAction,
    DomesticAction,
    execute_budget,
    execute_domestic,
)
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.shared.state import GameState

R = "budget_expense_ratio_"


def world():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [3, 2, 1, 4],
                    "activated": [True, True, True, False],
                    "gvt_approval": [0.1, 0.8, 0.7, 0.0],
                    "ai_individualism": [0.5, 0.25, 0.0, 0.0],
                    "ai_hierarchical_distance": [0.0, 0.625, 0.0, 0.0],
                    "ai_male_female": [0.5, 0.25, 0.0, 0.0],
                    "gvt_stability": [0.5, 0.25, 0.0, 0.0],
                    "available_money": [100.0] * 4,
                    **{k: [0.25] * 4 for k in RATIO_EXPENSE_COLUMNS},
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 2, 1, 2],
                    "country_b": [2, 3, 3, 4],
                    "relation": [99.0, -99.0, 21.0, 35.0],
                    "expected_relation": [0.1] * 4,
                }
            ),
        }
    )
    state.globals["sp2_controller_countries"] = {"finance": 2, "other": 1}
    return state


@pytest.mark.parametrize(
    ("program", "weight"),
    [
        ("infra", 1.0),
        ("tourism", 1.0),
        ("education", 1.125),
        ("healthcare", 1.125),
        ("environ", 1.0),
        ("telecom", 0.875),
        ("research", 0),
        ("government", 0),
        ("imf", 0),
        ("propaganda", 0),
    ],
)
@pytest.mark.parametrize("new", [0.0, 0.75])
def test_direct_program_effects(program, weight, new):
    assert set(PROGRAM_ORDER) == set(RATIO_EXPENSE_COLUMNS)
    state = world()
    previous = state.tables.copy()
    action = DomesticAction("finance", 2, R + program, new)
    assert execute_domestic(state, action).accepted
    frame = state.tables["sp2_countries"]
    assert frame["gvt_approval"].to_list() == pytest.approx(
        [0.1, 0.8 * (1 + (new - 0.25) * 0.25 * weight), 0.7, 0]
    )
    assert frame[R + program].to_list() == [0.25, new, 0.25, 0.25]
    assert frame["available_money"].to_list() == [100.0] * 4
    pairs = state.tables["sp2_relations"]
    change = {"imf": 15, "propaganda": -15}.get(program, 0) * (new - 0.25)
    assert pairs["relation"].to_list() == [
        min(100, 99 + change),
        max(-100, -99 + change),
        21,
        35,
    ]
    assert pairs.drop("relation").equals(previous["sp2_relations"].drop("relation"))
    revisions = dict(state.table_revisions)
    assert execute_domestic(state, action).accepted
    assert dict(state.table_revisions) == revisions


def test_apply_uses_server_order_even_when_draft_is_reversed():
    edits = (
        (R + "education", 1.0),
        (R + "imf", 0.75),
        (R + "infra", 0.0),
        (R + "propaganda", 0.75),
    )
    a, b = world(), world()
    for state, ordered in ((a, edits), (b, tuple(reversed(edits)))):
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(0.99).alias("gvt_approval")
        )
        assert execute_budget(state, BudgetAction("finance", 2, ordered)).accepted
        assert state.tables["sp2_relations"]["relation"].to_list() == [
            92.5,
            -99,
            21,
            35,
        ]
        assert state.tables["sp2_countries"]["gvt_approval"][1] == pytest.approx(0.9375)
    for name, table in a.tables.items():
        assert table.equals(b.tables[name])


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "duplicate",
        "invalid",
        "null",
        "no_table",
        "preference",
        "unauthorized",
        "invalid_last",
    ],
)
def test_funding_failure_rolls_back_all_tables_and_revisions(problem):
    state = world()
    edits = ((R + "education", 1.0), (R + "imf", 0.75), (R + "tourism", 0.8))
    pairs = state.tables["sp2_relations"]
    if problem == "missing":
        state.tables["sp2_relations"] = pairs.slice(1)
    if problem == "duplicate":
        state.tables["sp2_relations"] = pl.concat(
            [pairs.head(1), pairs.head(1), pairs.tail(2)]
        )
    if problem in ("invalid", "null"):
        state.tables["sp2_relations"] = pairs.with_columns(
            pl.lit(None if problem == "null" else float("nan"), dtype=pl.Float64).alias(
                "relation"
            )
        )
    if problem == "no_table":
        del state.tables["sp2_relations"]
    if problem == "preference":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(
            "ai_hierarchical_distance"
        )
    if problem == "invalid_last":
        edits = edits[:-1] + ((R + "tourism", 2.0),)
    previous = state.tables.copy()
    revisions = dict(state.table_revisions)
    player = "other" if problem == "unauthorized" else "finance"
    assert not execute_budget(state, BudgetAction(player, 2, edits)).accepted
    assert state.tables.keys() == previous.keys()
    for key, table in previous.items():
        assert table.equals(state.tables[key])
    assert dict(state.table_revisions) == revisions


def test_scheduled_actions_have_the_same_effects_as_player_apply():
    scheduled, player = world(), world()
    edits = ((R + "healthcare", 0.75), (R + "propaganda", 0.125))
    scheduled.current_actions = [DomesticAction("finance", 2, k, v) for k, v in edits]
    SP2SchedulerSystem().update(scheduled, 0)
    assert [
        e["accepted"] for e in scheduled.globals["sp2_domestic_action_results"]
    ] == [True, True]
    assert execute_budget(player, BudgetAction("finance", 2, edits)).accepted
    for name, table in player.tables.items():
        assert table.equals(scheduled.tables[name])


def test_float32_duplicate_cannot_repeatedly_increase_support():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.col(R + "infra").cast(pl.Float32)
    )
    action = DomesticAction("finance", 2, R + "infra", 0.7)
    assert execute_domestic(state, action).accepted
    revisions = dict(state.table_revisions)
    assert execute_domestic(state, action).accepted
    assert dict(state.table_revisions) == revisions
