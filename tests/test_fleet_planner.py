"""Scheduled naval response, current belligerents and player authority."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.field_defense import DefenseMove, dispatch_defense
from sp2.fleet_planner import Fleet, assign_fleets
from sp2.systems.sp2_military import _defense_order
from test_field_defense import AI, conflict, orders


def naval_conflict():
    state = conflict(enemy=100, groups=(10, 90, 40))
    t = state.tables
    t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].with_columns(
        pl.lit(3).alias("category")
    )
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("region_id"), pl.Series("longitude", [0.0, 1.0, 4.0, 1.25])
    )
    t["sp2_regions"] = t["sp2_regions"].with_columns(pl.lit(0).alias("id"))
    return state


def alter(state, gid, **fields):
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.when(pl.col("group_id") == gid)
        .then(pl.lit(value))
        .otherwise(pl.col(key) if key in groups else None)
        .alias(key)
        for key, value in fields.items()
    )


@pytest.mark.parametrize("efficiency", [0.0, 0.25, None])
def test_only_confirmed_ineffective_fleets_skip_the_target(efficiency):
    state = naval_conflict()
    state.tables["sp2_combat_efficiency"] = pl.DataFrame({
        "attacker_type_id": [2], "target_type_id": [2],
        "gun_efficiency": [0.0], "missile_efficiency": [efficiency],
    }, schema_overrides={"missile_efficiency": pl.Float64})
    assert [move.group for move in orders(state)] == ([] if efficiency == 0.0 else [2, 1])


def test_nearest_groups_only_until_value_is_matched_and_no_player_control():
    state = naval_conflict()
    plan = orders(state)
    assert plan == [DefenseMove(AI, 2, gid, 0, 1, 4, (1.25, 0.0)) for gid in (2, 1)]
    assert dispatch_defense(state, lambda order: _defense_order(state, order)) == 2
    groups = state.tables["sp2_unit_groups"].sort("group_id")
    assert groups["attack_country_id"].to_list() == [1, 1, 0, 0]
    assert groups["attack_longitude"].to_list() == [1.25, 1.25, None, None]
    assert not orders(state)
    assert not _defense_order(state, plan[0])
    assert state.tables["sp2_wars"].height == 1


def test_unreachable_nearest_fleet_does_not_count_as_support():
    state = naval_conflict()
    attempted = []

    def submit(order):
        attempted.append(order.group)
        return order.group != 2

    assert dispatch_defense(state, submit) == 2
    assert attempted == [2, 1, 3]


@pytest.mark.parametrize(
    "cause",
    [
        "manual",
        "paused",
        "early",
        "revoked",
        "player",
        "peace",
        "reserve",
        "moving",
        "land",
        "unknown_price",
        "inactive",
        "stale_owner",
        "stale_point",
    ],
)
def test_orders_cannot_create_a_war_or_retarget_without_permission(cause):
    state = naval_conflict()
    plan = orders(state)[0]
    t = state.tables
    if cause == "manual":
        state.globals["sp2_foreign_management"] = False
    elif cause == "paused":
        state.time.is_paused = True
    elif cause == "early":
        state.globals["sp2_scheduled_countries"] = [(2, 4.0)]
    elif cause == "revoked":
        del state.globals["sp2_controller_countries"][AI]
    elif cause == "player":
        state.globals["sp2_player_country_id"] = 2
    elif cause == "peace":
        t["sp2_wars"] = t["sp2_wars"].clear()
    elif cause == "reserve":
        alter(state, 4, status=10)
    elif cause == "moving":
        alter(state, 4, status=3)
    elif cause == "land":
        alter(state, 4, region_id=1)
    elif cause == "unknown_price":
        t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(
            pl.lit(None).alias("cost")
        )
    elif cause == "inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(
            (pl.col("id") != 2).alias("activated")
        )
    elif cause == "stale_owner":
        alter(state, 4, owner_id=3)
    else:
        alter(state, 4, longitude=4.1)
    before = dict(t)
    if cause != "stale_point":
        assert orders(state) == []
    if cause != "unknown_price":
        assert not _defense_order(state, plan)
    assert before.keys() == t.keys()
    assert all(table.equals(t[key]) for key, table in before.items())


@pytest.mark.parametrize(
    "change",
    [
        {"status": 10},
        {"status": 3},
        {"status": 5},
        {"status": 4},
        {"readiness_target": 2},
        {"status": 0, "path_node_ids": [4]},
        {"deploy_due_day": 1.0},
    ],
)
def test_busy_source_does_not_receive_a_replacement_route(change):
    state = naval_conflict()
    alter(state, 2, **change)
    assert [order.group for order in orders(state)] == [1, 3]


def test_exact_allied_destination_offsets_value_and_changed_position_restores_need():
    state = naval_conflict()
    t = state.tables
    t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit([2, 3]).alias("defending_side"))
    alter(
        state,
        2,
        owner_id=3,
        status=3,
        path_node_ids=[3],
        attack_longitude=1.25,
        attack_latitude=0.0,
    )
    t["sp2_units"] = t["sp2_units"].with_columns(pl.Series("owner_id", [2, 3, 2, 1]))
    assert [order.group for order in orders(state)] == [1]
    alter(state, 2, attack_longitude=1.25001)
    assert [order.group for order in orders(state)] == [1, 3]


def test_highest_value_target_first_then_distance_across_the_date_line():
    own = Fleet(2, 2, (179.0, 0.0), 80.0, True, True, None)
    near = replace(own, ident=1, point=(-175.0, 0.0))
    enemy = Fleet(3, 1, (-179.0, 0.0), 80.0, True, True, None)
    lesser = replace(enemy, ident=4, point=(179.0, 0.0), value=50.0)
    partner = replace(own, ident=5, owner=3)
    for fleets in (
        [own, near, enemy, lesser, partner],
        [lesser, partner, near, enemy, own],
    ):
        sent = []
        committed = {}
        for actor in (2, 3):
            assign_fleets(
                fleets,
                actor,
                {1},
                {2, 3},
                committed,
                lambda source, target, sent=sent: (
                    sent.append((source.ident, target.ident)) is None
                ),
            )
        assert sent == [(2, 3), (1, 4)]
