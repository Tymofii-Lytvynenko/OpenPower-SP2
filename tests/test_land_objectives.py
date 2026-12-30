"""Managed land advances require an existing directional war and free troops."""

from dataclasses import replace

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.field_defense import DefenseMove, dispatch_defense
from sp2.land_objectives import advance_targets
from sp2.systems.sp2_military import _defense_order
from sp2.systems.sp2_movement import advance_group_movements
from test_field_defense import AI, conflict, orders


def offensive(*, enemy=0):
    state = conflict(home=1, enemy=enemy)
    t = state.tables
    t["sp2_wars"] = t["sp2_wars"].with_columns(
        pl.lit(2).alias("master_attacking"), pl.lit(1).alias("master_defending"),
        pl.Series("attacking_side", [[2]]), pl.Series("defending_side", [[1]]),
    )
    return state


def test_leave_a_garrison_and_secure_an_empty_hostile_region_without_new_war():
    state = offensive()
    t = state.tables
    before = t["sp2_wars"]
    assert orders(state) == [DefenseMove(AI, 2, 2, 3, 1, offensive=True)]
    assert dispatch_defense(state, lambda move: _defense_order(state, move)) == 1
    assert not orders(state)
    assert advance_group_movements(state, 1) == 1
    assert t["sp2_territories"].select("country_id", "military_owner_id").row(2) == (1, 2)
    assert t["sp2_unit_groups"].filter(pl.col("group_id") == 1)["region_id"].item() == 2
    assert t["sp2_wars"].equals(before)
    assert not orders(state)


def test_occupied_target_binds_marker_and_does_not_spend_the_home_guard():
    state = offensive(enemy=60)
    plan = orders(state)
    assert [move.group for move in plan] == [3, 2]
    assert all(move.offensive and move.marker == 4 and move.region == 3 for move in plan)
    assert not _defense_order(state, replace(plan[0], opponent=3))
    assert _defense_order(state, plan[0])


def test_recovery_before_advancing_and_no_double_assignment():
    state = offensive()
    t = state.tables
    t["sp2_territories"] = t["sp2_territories"].with_columns(
        pl.Series("country_id", [1, 2, 1, 2]), pl.Series("military_owner_id", [1, 2, 1, 1])
    )
    t["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [2, 2], "target_id": [3, 4], "distance": [1.0, 1.0],
    })
    assert orders(state) == [DefenseMove(AI, 2, 1, 4, 1), DefenseMove(AI, 2, 3, 3, 1, offensive=True)]


@pytest.mark.parametrize("reason", [
    "inactive", "peace", "unknown_date", "future", "not_principal", "ally", "opponent_inactive", "neutral", "player",
])
def test_stale_or_unproven_direction_never_causes_an_attack(reason):
    state = offensive()
    move, = orders(state)
    t = state.tables
    war = t["sp2_wars"]
    if reason == "unknown_date":
        t["sp2_wars"] = war.drop("declared_minute")
    elif reason == "opponent_inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [False, True, True]))
    elif reason == "neutral":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.Series("country_id", [1, 2, 3, 3]))
    elif reason == "player":
        state.globals["sp2_player_country_id"] = 2
    else:
        changes = {
            "inactive": [pl.lit(False).alias("is_active")],
            "peace": [pl.lit(True).alias("attacker_wants_peace")],
            "future": [pl.lit(1441).alias("declared_minute")],
            "not_principal": [pl.lit(3).alias("master_attacking"), pl.Series("attacking_side", [[2, 3]])],
            "ally": [pl.lit(3).alias("master_defending"), pl.Series("defending_side", [[1, 3]])],
        }
        t["sp2_wars"] = war.with_columns(*changes[reason])
    initial = t["sp2_wars"]
    assert not any(order.offensive and order.region == 3 for order in orders(state))
    assert not _defense_order(state, move)
    assert t["sp2_wars"].equals(initial)


def test_distinct_vertices_of_one_region_do_not_bridge_islands():
    state = offensive()
    t = state.tables
    t["sp2_regions"] = t["sp2_regions"].vstack(
        t["sp2_regions"].filter(pl.col("id") == 2).with_columns(
            pl.lit(5, dtype=pl.Int64).alias("node_index"), pl.lit(100.0).alias("longitude"),
        )
    )
    t["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [5, 3], "target_id": [3, 2], "distance": [1.0, 1.0],
    })
    assert not orders(state)


@settings(max_examples=100, deadline=None, derandomize=True)
@given(
    st.sets(st.tuples(st.integers(1, 4), st.integers(1, 4)), max_size=12),
    st.integers(0, 1000), st.integers(0, 1000), st.booleans(),
)
def test_target_order_matches_directed_reachability_and_border_priority(edges, first, third, alliance):
    state = offensive()
    t = state.tables
    if alliance:
        t["sp2_treaties"] = pl.DataFrame({"treaty_type": [0], "is_active": [True], "side_a_active": [[2, 3]]})
    t["sp2_territories"] = t["sp2_territories"].with_columns(
        pl.Series("population_15_65", [first, 10, third, 50])
    )
    t["sp2_region_adjacency"] = pl.DataFrame(
        [(a, b, 1.0) for a, b in sorted(edges)],
        schema={"source_id": pl.Int64, "target_id": pl.Int64, "distance": pl.Float64}, orient="row",
    )
    reached = {2}
    for _ in range(3):
        reached |= {b for a, b in edges if a in reached and (b != 4 or alliance)}
    weights = {1: first, 3: third * 3}
    expected = sorted(reached & {1, 3}, key=lambda r: (-weights[r], r))
    assert advance_targets(state, 2, {1}, {7: (2, (0.0, 0.0))}, {3: {2}}, set()) == [
        (r, 1, {7}) for r in expected
    ]


def test_only_groups_on_the_connected_vertex_can_advance():
    state = offensive()
    t = state.tables
    t["sp2_regions"] = t["sp2_regions"].vstack(
        t["sp2_regions"].filter(pl.col("id") == 2).with_columns(
            pl.lit(5, dtype=pl.Int64).alias("node_index"), pl.lit(1.1).alias("longitude"),
        )
    )
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.Series("longitude", [0.0, 1.1, 0.0, 1.25]))
    assert orders(state) == [DefenseMove(AI, 2, 3, 3, 1, offensive=True)]
    assert dispatch_defense(state, lambda move: _defense_order(state, move)) == 1
