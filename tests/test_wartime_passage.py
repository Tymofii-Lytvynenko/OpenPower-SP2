"""Wartime crossings use live support and the same atomic group order as the globe."""

from dataclasses import replace
from itertools import product
from math import degrees

import polars as pl
import pytest
from sp2.systems.sea_passage import INSUFFICIENT, NO_SUPPORT, TOO_CLOSE
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_land_attack import attack, border
from test_land_routes import group
from test_player_movement import order
from test_sea_passage import links, war


def _append(state, table, source, **overrides):
    frame = state.tables[table]
    row = frame.row(source, named=True) | overrides
    state.tables[table] = frame.vstack(pl.DataFrame([row], schema=frame.schema))


def fleet(state, gid=4, *, owner=1, lat=0.0, kind=16, price=2000.0, count=1, status=1):
    types = state.tables["sp2_unit_type_defs"]
    if kind not in types["id"]:
        _append(state, "sp2_unit_type_defs", 1, id=kind)
    _append(state, "sp2_unit_designs", 1, design_id=gid, unit_type_id=kind, cost=price)
    _append(state, "sp2_units", 0, owner_id=owner, group_id=gid, design_id=gid, unit_id=100 + gid, qty=count)
    _append(state, "sp2_unit_groups", 0, group_id=gid, region_id=0, owner_id=owner,
            longitude=-179.0, latitude=lat, status=status)


def channel():
    state = border()
    state.tables["sp2_region_adjacency"] = links((0, 0))
    state.tables["sp2_shore_links"] = links((103, 0), (0, 20))
    return state


def _reject(state, reason):
    before = dict(state.tables)
    outcome = execute_military_action(state, attack())
    assert not outcome.accepted and outcome.reason == reason
    assert before.keys() == state.tables.keys()
    assert all(table.equals(state.tables[key]) for key, table in before.items())


@pytest.mark.parametrize("unsupported", [
    {}, {"owner": 2}, {"kind": 9}, {"status": 4}, {"status": 5}, {"status": 10}, {"count": 0},
    {"lat": 8.0}, {"lat": float("nan")},
])
def test_ineligible_support_rolls_back_the_entire_declaration(unsupported):
    state = channel()
    if unsupported:
        fleet(state, **unsupported)
    _reject(state, NO_SUPPORT)


@pytest.mark.parametrize("support,hostile,price,kind", list(product(
    [749.99, 750.01], [None, 1499.99, 1500.01], [1999.0, 2000.0, 2001.0], [16, 19],
)))
def test_distance_and_value_branches(support, hostile, price, kind):
    state = channel()
    fleet(state, lat=degrees(support / 6371), kind=kind, price=price, count=3)
    if hostile is not None:
        fleet(state, 5, owner=2, lat=degrees((support - hostile) / 6371), kind=9)
    if support > 750:
        _reject(state, NO_SUPPORT)
    elif hostile is not None and hostile <= 1500:
        _reject(state, TOO_CLOSE)
    elif hostile is not None and price < 2000:
        _reject(state, INSUFFICIENT)
    else:
        assert execute_military_action(state, attack()).accepted
        assert group(state)["wartime_passage"]
        assert group(state)["path_waypoints"] == [0, 2]
        assert advance_group_movements(state, 1) == 0
        assert group(state)["region_id"] == 1
        assert advance_group_movements(state, 1) == 1
        assert group(state)["region_id"] == 2 and not group(state)["wartime_passage"]
        assert state.tables["sp2_combat_arenas"]["region_id"].to_list() == [2]


def test_capital_records_count_once_each_and_never_pool_separate_fleets():
    state = channel()
    fleet(state, 4, price=1000.0, count=25)
    fleet(state, 5, kind=19, price=1000.0)
    fleet(state, 6, kind=9, owner=2, lat=20.0)
    _reject(state, INSUFFICIENT)
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.when(pl.col("group_id") == 5).then(4).otherwise(pl.col("group_id")).alias("group_id")
    )
    assert execute_military_action(state, attack()).accepted


@pytest.mark.parametrize("reverse", [False, True])
def test_pairwise_separation_does_not_depend_on_contact_order(reverse):
    state = channel()
    fleet(state)
    fleet(state, 5, owner=2, lat=0.2)
    fleet(state, 6, owner=2, lat=20.0)
    if reverse:
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].reverse()
    assert execute_military_action(state, attack()).accepted


@pytest.mark.parametrize("failure", ["reserve", "sunk", "battle", "range", "enemy", "unpriced"])
def test_lost_support_cancels_at_last_land_position(failure):
    state = channel()
    fleet(state)
    assert execute_military_action(state, attack()).accepted
    advance_group_movements(state, 1)
    if failure == "sunk":
        state.tables["sp2_units"] = state.tables["sp2_units"].filter(pl.col("group_id") != 4)
    elif failure in ("enemy", "unpriced"):
        fleet(state, 5, owner=2, lat=20.0 if failure == "unpriced" else 0.0)
        if failure == "unpriced":
            state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].drop("cost")
    elif failure == "battle":
        state.tables["sp2_combat_arenas"] = pl.DataFrame({
            "region_id": [0], "arena_id": [9], "is_active": [True], "fleet_ids": [[4]],
        })
    else:
        field, value = ("status", 10) if failure == "reserve" else ("latitude", 30.0)
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.when(pl.col("group_id") == 4).then(value).otherwise(pl.col(field)).alias(field)
        )
    assert advance_group_movements(state, 1) == 0
    row = group(state)
    assert row["region_id"] == 1 and not row["wartime_passage"] and not row["path_waypoints"]
    assert not row["attack_country_id"] and row["status"] == 1


def test_cancel_and_peace_clear_support_without_granting_new_crossings():
    state = channel()
    fleet(state)
    assert execute_military_action(state, attack()).accepted
    assert execute_military_action(state, order(action_type="cancel_move", target_region_id=0)).accepted
    assert not group(state)["wartime_passage"]
    assert execute_military_action(state, attack()).accepted
    assert execute_military_action(state, SP2MilitaryAction("me", "offer_peace", 1, war_id=1)).accepted
    assert not group(state)["wartime_passage"] and not group(state)["path_waypoints"]
    assert not execute_military_action(state, replace(attack(), attack_country_id=0, attack_group_id=0)).accepted


def test_even_available_support_cannot_convert_an_existing_peaceful_order():
    state = channel()
    fleet(state)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.lit(1).alias("military_owner_id")
    )
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 1) == 0
    war(state)
    assert advance_group_movements(state, 1) == 0
    assert group(state)["region_id"] == 1 and not group(state)["path_waypoints"]
    assert execute_military_action(state, order()).accepted
    assert group(state)["wartime_passage"]
    assert advance_group_movements(state, 2) == 1
    assert not group(state)["wartime_passage"]


def test_withdrawal_checks_support_at_the_resolved_destination():
    state = channel()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [2, 1, 2, 2, 2])
    )
    war(state)
    assert order_group_movement(state, 1, 1, 0, withdraw_from=2) == (False, NO_SUPPORT)
    fleet(state)
    assert order_group_movement(state, 1, 1, 0, withdraw_from=2)[0]
    assert group(state)["wartime_passage"] and group(state)["move_region_id"] == 2
    assert advance_group_movements(state, 2) == 1
    assert group(state)["region_id"] == 2 and not group(state)["wartime_passage"]


def test_expensive_group_cannot_replace_a_valid_order_after_support_changes():
    state = channel()
    fleet(state)
    assert execute_military_action(state, attack()).accepted
    fleet(state, 5, owner=2, lat=20.0)
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.when(pl.col("group_id") == 1).then(5).otherwise(pl.col("qty")).alias("qty")
    )
    _reject(state, INSUFFICIENT)
    assert advance_group_movements(state, 2) == 0
    assert group(state)["region_id"] == 1 and not group(state)["wartime_passage"]
