"""The client names a fleet and target. Only the server selects the route and settles damage."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.fleet_planner import Fleet, coastal_assignments
from sp2.military_orders import order_blocker
from sp2.systems.offshore_orders import review_offshore_orders
from sp2.systems.sp2_bombardment import perform_offshore_bombardment
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from sp2.systems.sp2_random_events import SeededRandomSource
from test_sp2_combat_fidelity import offshore_world

ORDER = SP2MilitaryAction("player", "bombard_region", 1, target_region_id=10, group_id=100, target_country_id=2)


def _world():
    state = offshore_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(True).alias("activated"), pl.lit(9).alias("gvt_type"),
    )
    state.globals.update(sp2_controller_countries={"player": 1}, sp2_player_country_id=1, sp2_player_id="player")
    return state


@pytest.mark.parametrize("case", [
    "enemy", "owner", "not_naval", "foreign", "water", "inland", "deployment", "mixed", "duplicate",
    "unavailable", "occupied", "missing", "clock", "override", "allied", "anarchy", "disconnected",
])
def test_failed_order_does_not_create_a_war_or_damage_any_table(case):
    state = _world()
    t = state.tables
    t["sp2_wars"] = t["sp2_wars"].clear()
    order = ORDER
    parameters = {
        "enemy": {"target_country_id": 1}, "owner": {"actor_country_id": 2},
        "not_naval": {"group_id": 101}, "foreign": {"group_id": 200}, "water": {"target_region_id": 0},
        "clock": {"travel_days": 5.0}, "override": {"naval_node": 2},
    }
    if case in parameters:
        order = replace(ORDER, **parameters[case])
    elif case == "inland":
        t["sp2_bombardment_points"] = t["sp2_bombardment_points"].clear()
    elif case == "deployment":
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.lit(1.0).alias("deploy_due_day"))
    elif case == "mixed":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.Series("group_id", [100, 100, 200]))
    elif case == "duplicate":
        t["sp2_unit_groups"] = t["sp2_unit_groups"].vstack(t["sp2_unit_groups"].head(1))
    elif case == "unavailable":
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.lit(5).alias("status"))
    elif case == "occupied":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(3).alias("military_owner_id"))
    elif case == "missing":
        del t["sp2_bombardment_points"]
    elif case == "allied":
        t["sp2_treaties"] = pl.DataFrame({
            "treaty_id": [1], "treaty_type": [0], "is_active": [True],
            "side_a_active": [[1, 2]], "side_b_active": [[]],
        })
    elif case == "anarchy":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(1).alias("gvt_type"))
    else:
        t["sp2_region_adjacency"] = t["sp2_region_adjacency"].clear()
    before = state.create_checkpoint()
    if case != "disconnected":
        assert order_blocker(state.tables, order)
    result = execute_military_action(state, order)
    assert not result.accepted
    if case == "disconnected":
        assert "route" in result.reason
    assert state._table_revisions == before.table_revisions
    assert state.globals == before.globals
    assert state.tables.keys() == before.tables.keys()
    for key, table in before.tables.items():
        assert table.equals(state.tables[key]), key


@pytest.mark.parametrize("stop", ["cancel_move", "ready_group", "park_group", "offer_peace", "control", "displaced"])
def test_an_order_stops_before_settlement_if_consent_or_position_changes(stop):
    state = _world()
    assert order_blocker(state.tables, ORDER) is None
    assert execute_military_action(state, ORDER).accepted
    assert not execute_military_action(state, ORDER).accepted
    assert advance_group_movements(state, 4) == 1
    rng = SeededRandomSource(2001)
    review_offshore_orders(state, 4, rng)
    assert state.globals["sp2_next_bombardment_minute"] == 5 * 1440
    t = state.tables
    if stop == "control":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(3).alias("military_owner_id"))
    elif stop == "displaced":
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.lit(45.0).alias("longitude"))
    else:
        if stop == "offer_peace":
            t["sp2_wars"] = t["sp2_wars"].with_columns(
                pl.lit(False).alias("attacker_wants_peace"), pl.lit(True).alias("defender_wants_peace")
            )
            action = SP2MilitaryAction("player", stop, 1, war_id=1)
        else:
            action = SP2MilitaryAction("player", stop, 1, group_id=100)
        assert order_blocker(t, action) is None
        assert execute_military_action(state, action).accepted
    before = state.tables["sp2_territories"]
    review_offshore_orders(state, 5, rng)
    assert state.tables["sp2_territories"].equals(before)
    assert "sp2_next_bombardment_minute" not in state.globals
    assert (state.tables["sp2_unit_groups"]["bombard_region_id"] == 0).all()


def test_planner_reserves_existing_missions_and_prioritizes_fleets_before_coasts():
    state = _world()
    t = state.tables
    state.globals["sp2_scheduled_countries"] = [(1, 0.0)]
    t["sp2_wars"] = t["sp2_wars"].with_columns(
        pl.lit(0).alias("declared_minute"), pl.lit(False).alias("attacker_wants_peace"),
    )
    regions = t["sp2_territories"]
    t["sp2_territories"] = pl.concat([regions, regions.with_columns((pl.col("id") + 1).alias("id"))]).with_columns(
        pl.Series("population_15", [5, 0]), pl.Series("population_15_65", [2, 4]), pl.Series("population_65", [0, 5]),
    )
    sites = t["sp2_bombardment_points"]
    t["sp2_bombardment_points"] = pl.concat([sites, sites.with_columns(
        (pl.col("region_id") + 1).alias("region_id")
    )])
    own = Fleet(100, 1, (0.0, 0.0), 10.0, True, True, None)
    enemy = replace(own, ident=300, owner=2)
    assert coastal_assignments(state, [own, enemy], 1, {2}) == []
    assert coastal_assignments(state, [own], 1, {2}) == [(100, 11, 2)]
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.Series("bombard_region_id", [0, 11, 10]))
    assert coastal_assignments(state, [own], 1, {2}) == [(100, 10, 2)]
    t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(True).alias("attacker_wants_peace"))
    assert coastal_assignments(state, [own], 1, {2}) == []
    t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("attacker_wants_peace"))
    state.globals["sp2_scheduled_countries"] = []
    assert coastal_assignments(state, [own], 1, {2}) == []


def test_damage_removes_only_destroyed_defenders_and_keeps_unrelated_rows():
    state = _world()
    units = state.tables["sp2_units"].with_columns(
        pl.Series("qty", [2, 0, 1]), pl.Series("hp", [10, 0, 1], dtype=pl.Int32),
    )
    state.tables["sp2_units"] = units
    result = perform_offshore_bombardment(state, 100, 10, SeededRandomSource(7))
    assert result.units_destroyed == 1
    remaining = state.tables["sp2_units"]
    assert remaining.schema == units.schema and remaining.equals(units.head(2))
