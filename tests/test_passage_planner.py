"""An unassigned ship may enable a later crossing, never grant one by itself."""

from dataclasses import replace
from itertools import product

import polars as pl
import pytest
from sp2.field_defense import DefenseMove
from sp2.passage_planner import Station
from sp2.systems.sea_passage import passage_support
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    _defense_order,
    execute_military_action,
)
from sp2.systems.sp2_movement import advance_group_movements
from test_field_defense import AI, orders
from test_managed_crossings import _commit, _fleet, _islands
from test_sea_passage import links


def distant():
    state = _islands()
    t = state.tables
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 5).then(25.0).otherwise(pl.col("longitude")).alias("longitude")
    )
    t["sp2_regions"] = t["sp2_regions"].with_columns(
        pl.when(pl.col("id") == 3).then(pl.lit(11, dtype=pl.Int64)).alias("coastal_node")
    )
    t["sp2_region_adjacency"] = links((10, 11), (12, 11))
    return state


def ship(state):
    return state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 5).row(0, named=True)


def test_station_then_landfall_uses_two_independent_orders():
    state = distant()
    plan = Station(5, 2, 3, 1, 11)
    assert _commit(state) == [DefenseMove(AI, 2, 5, 3, 1, station=plan)]
    assert ship(state)["path_node_ids"] == [11]
    assert ship(state)["attack_country_id"] == 1 and ship(state)["action_at_dest"] == 0
    assert not orders(state)
    assert advance_group_movements(state, 4) == 1
    assert ship(state)["attack_country_id"] == 0 and ship(state)["longitude"] == 1.0
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 1
    assert _commit(state) == [DefenseMove(AI, 2, 2, 3, 1, offensive=True)]
    assert advance_group_movements(state, 3) == 1
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 2


@pytest.mark.parametrize("departure,transit,landing,sea", list(product([False, True], repeat=4)))
def test_directed_land_and_ship_routes_are_independently_required(departure, transit, landing, sea):
    state = distant()
    t = state.tables
    t["sp2_shore_links"] = links((2, 10) if departure else (10, 2), (11, 3) if landing else (3, 11))
    t["sp2_region_adjacency"] = links((10, 11) if transit else (11, 10), (12, 11) if sea else (11, 12))
    before = dict(t)
    assert bool(_commit(state)) == all((departure, transit, landing, sea))
    if not all((departure, transit, landing, sea)):
        assert all(state.tables[k].equals(frame) for k, frame in before.items())


@pytest.mark.parametrize("change", ["grant", "peace", "paused", "owner", "node", "cargo", "mixed", "scheduled", "intent"])
def test_stale_station_refused_atomically(change):
    state = distant()
    move, = orders(state)
    t = state.tables
    if change == "grant":
        state.globals["sp2_player_country_id"] = 2
    elif change == "peace":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    elif change == "paused":
        state.time.is_paused = True
    elif change == "owner":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif change == "node":
        move = replace(move, station=replace(move.station, node=10))
    elif change == "cargo":
        t["sp2_units"] = t["sp2_units"].filter(pl.col("group_id") != move.station.army)
    elif change == "scheduled":
        state.globals["sp2_scheduled_countries"] = []
    elif change == "intent":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(True).alias("attacker_wants_peace"))
    else:
        move = replace(move, bombardment=True)
    before = dict(t)
    assert not _defense_order(state, move)
    assert all(state.tables[k].equals(frame) for k, frame in before.items())


def test_peace_cancels_support_and_leaves_an_independent_fleet_order_intact():
    state = distant()
    _fleet(state, 6, 2, 25.0)
    assert len(_commit(state)) == 1
    assert not _commit(state)
    assert execute_military_action(state, SP2MilitaryAction(AI, "move_unit_group", 2, group_id=6, naval_node=11)).accepted
    assert execute_military_action(state, SP2MilitaryAction(AI, "offer_peace", 2, war_id=1)).accepted
    assert ship(state)["path_waypoints"] == [] and ship(state)["attack_country_id"] == 0
    assert advance_group_movements(state, 4) == 1
    assert ship(state)["longitude"] == 25.0
    assert state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 6)["longitude"].item() == 1.0


@pytest.mark.parametrize("cost,enemy,allowed", [(49.0, 25.0, False), (50.0, 25.0, True), (50.0, 2.0, False)])
def test_station_uses_separation_and_value_at_destination(cost, enemy, allowed):
    state = distant()
    _fleet(state, 6, 1, enemy)
    t = state.tables
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(
        pl.when(pl.col("design_id") == 5).then(cost).otherwise(pl.col("cost")).alias("cost")
    )
    plan = Station(5, 2, 3, 1, 11)
    assert _defense_order(state, DefenseMove(AI, 2, 5, 3, 1, station=plan)) == allowed
    if allowed:
        assert advance_group_movements(state, 4) == 1
        assert passage_support(t, 2, {2}, {1}).choices((1.0, 0.0), 2) == (5,)


@pytest.mark.parametrize("control", ["country_id", "military_owner_id"])
def test_loss_of_the_coast_cancels_the_ship_without_a_landing(control):
    state = distant()
    assert len(_commit(state)) == 1
    advance_group_movements(state, 2)
    t = state.tables
    t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(3).alias(control))
    assert advance_group_movements(state, 2) == 0
    assert ship(state)["longitude"] == 25.0 and not ship(state)["path_node_ids"]
    assert not ship(state)["attack_country_id"]


def test_existing_inbound_coverage_does_not_send_a_duplicate():
    state = distant()
    _fleet(state, 6, 2, 25.0)
    assert execute_military_action(state, SP2MilitaryAction(AI, "move_unit_group", 2, group_id=6, naval_node=11)).accepted
    assert not _commit(state)
    assert not ship(state)["path_waypoints"]


@pytest.mark.parametrize("reason", ["land", "coast", "taken", "grant", "garrison"])
def test_no_new_station_when_the_plan_is_unneeded_or_unknown(reason):
    state = distant()
    t = state.tables
    if reason == "land":
        t["sp2_region_adjacency"] = links((2, 3), (10, 11), (12, 11))
    elif reason == "coast":
        t["sp2_regions"] = t["sp2_regions"].drop("coastal_node")
    elif reason == "taken":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif reason == "grant":
        state.globals["sp2_foreign_management"] = False
    else:
        t["sp2_unit_groups"] = t["sp2_unit_groups"].filter(~pl.col("group_id").is_in([2, 3]))
    assert not any(order.station for order in _commit(state))
