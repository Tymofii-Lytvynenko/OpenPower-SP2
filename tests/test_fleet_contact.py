"""A sea encounter binds fleets, never all of region zero."""

from dataclasses import replace
from random import Random

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.battle_map import battle_markers
from sp2.battle_window import BattleOverview, battle_for_region
from sp2.map_groups import move_selected
from sp2.military_orders import order_blocker
from sp2.systems.battle_orders import (
    active_battle,
    disengage_after_peace,
    reconcile_fleet_contacts,
)
from sp2.systems.fleet_tracks import Track, closest_passage
from sp2.systems.naval_routes import fleet_engagements, near_contact
from sp2.systems.sp2_combat import join_combat_arena, resolve_combat_rounds
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_naval_routes import SAIL, fleet, sea_world
from test_sp2_pillars import ui_frame

ATTACK = replace(SAIL, naval_node=None, attack_group_id=3, attack_country_id=2)


def fleets():
    state = sea_world()
    state.globals["sp2_player_country_id"] = 1
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("region_id"),
        pl.Series("longitude", [179.0, 179.0, -175.125]),
    )
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.lit(2).alias("design_id")
    )
    return state


def coalition():
    state = fleets()
    tables = state.tables
    state.globals["sp2_controller_countries"]["third"] = 3
    countries = tables["sp2_countries"]
    tables["sp2_countries"] = countries.vstack(
        countries.tail(1).with_columns(pl.lit(3, dtype=countries.schema["id"]).alias("id"))
    )
    for name in ("sp2_units", "sp2_unit_groups"):
        tables[name] = tables[name].with_columns(pl.Series("owner_id", [1, 3, 2]))
    tables["sp2_unit_groups"] = tables["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [-175.0, -175.0, -175.125])
    )
    assert execute_military_action(state, ATTACK).accepted
    assert execute_military_action(state, SP2MilitaryAction("third", "declare_war", 3, 2)).accepted
    assert advance_group_movements(state, 4) == 1
    assert fleet_engagements(tables) == {1: 1, 2: 1, 3: 1}
    return state


@given(st.lists(st.sampled_from(["lost", "withdrew", "active", "duplicate"]), min_size=1, max_size=16))
@settings(max_examples=100, deadline=None)
def test_contact_repair_preserves_other_fleets_and_history(outcomes):
    state = fleets()
    # Fleets 1 and 3 keep the encounter active even if all reinforcements leave.
    ids = [1, 3]
    owners = [1, 2]
    recorded = [1, 3]
    expected = [1, 3]
    for gid, outcome in enumerate(outcomes, 4):
        recorded.append(gid)
        if outcome == "lost":
            continue
        ids.append(gid)
        owners.append(3 if outcome == "withdrew" else 1)
        if outcome != "withdrew":
            expected.append(gid)
        if outcome == "duplicate":
            recorded.append(gid)
    state.tables["sp2_unit_groups"] = pl.DataFrame({
        "group_id": ids, "owner_id": owners, "region_id": [0] * len(ids),
    })
    arenas = pl.DataFrame({
        "arena_id": [1, 2], "region_id": [0, 0], "is_active": [True, False],
        "attacker_country_id": [1, 1], "defender_country_id": [2, 2],
        "attacker_countries": [[1], [1]], "defender_countries": [[2], [2]],
        "attacker_participants": [[1, 3], [1, 3]], "fleet_ids": [recorded, recorded],
    })
    state.tables["sp2_combat_arenas"] = arenas
    reconcile_fleet_contacts(state)
    clean = state.tables["sp2_combat_arenas"]
    assert clean.equals(arenas.with_columns(pl.Series("fleet_ids", [expected, recorded])))
    assert fleet_engagements(state.tables) == dict.fromkeys(expected, 1)
    reconcile_fleet_contacts(state)
    assert state.tables["sp2_combat_arenas"] is clean


@pytest.mark.parametrize("destroyed", [False, True])
def test_coalition_contact_keeps_only_fleets_still_fighting(destroyed):
    state = coalition()
    tables = state.tables
    if destroyed:
        tables["sp2_units"] = tables["sp2_units"].with_columns(pl.Series("qty", [1, 300, 200]))
        assert resolve_combat_rounds(state) == 1
        assert 1 not in tables["sp2_unit_groups"]["group_id"]
    else:
        assert execute_military_action(state, SP2MilitaryAction("me", "offer_peace", 1, war_id=1)).accepted
    arena = tables["sp2_combat_arenas"].row(0, named=True)
    assert arena["is_active"] and arena["attacker_country_id"] == 3
    assert arena["attacker_participants"] == [1, 3]
    assert arena["attacker_countries"] == [3]
    assert arena["fleet_ids"] == [2, 3]
    assert not active_battle(tables, 1, 0, 1)
    assert fleet_engagements(tables) == {2: 1, 3: 1}
    if not destroyed:
        assert execute_military_action(state, SP2MilitaryAction("me", "declare_war", 1, 2)).accepted
        assert join_combat_arena(state, 1, 1, 1, is_naval_group=True)[0]
        assert tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 2, 3]]


def test_peace_stops_interception_at_current_position_and_preserves_other_voyages():
    state = fleets()
    assert execute_military_action(state, ATTACK).accepted
    assert advance_group_movements(state, 4) == 1
    assert execute_military_action(state, replace(SAIL, group_id=2)).accepted
    position = fleet(state)["longitude"]
    other = state.tables["sp2_unit_groups"].filter(pl.col("group_id") != 1)
    peace = SP2MilitaryAction(ATTACK.player_id, "offer_peace", 1, war_id=1)
    assert execute_military_action(state, peace).accepted
    stopped = fleet(state)
    assert stopped["longitude"] == position and stopped["status"] == 1
    assert stopped["path_node_ids"] == stopped["path_waypoints"] == []
    assert stopped["attack_longitude"] is stopped["attack_latitude"] is None
    assert not stopped["attack_country_id"] and not stopped["action_at_dest"]
    assert state.tables["sp2_unit_groups"].filter(pl.col("group_id") != 1).equals(other)


def test_marker_issues_local_attack_without_committing_distant_fleet():
    state = fleets()
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="1",
        context_unit_id="3",
        selected_region_id=None,
        context_geo=(-175.0, 0.0),
    )
    frame.ui.menu_item.return_value = True
    before = dict(state.tables)
    move_selected(state, frame, 2)
    frame.ui.menu_item.assert_called_once_with("Attack", test_id="map.attack_selected")
    frame.net_client.send_action.assert_called_once_with(ATTACK)
    assert all(table.equals(state.tables[key]) for key, table in before.items())
    assert order_blocker(state.tables, ATTACK) is None
    result = execute_military_action(state, ATTACK)
    assert result.accepted and result.war_id == 1
    assert fleet(state)["path_node_ids"] == [1, 2]
    assert advance_group_movements(state, 4) == 1
    assert "sp2_combat_arenas" not in state.tables
    assert advance_group_movements(state, 4) == 1
    assert fleet(state)["longitude"] == -175.125
    assert not fleet(state)["attack_country_id"]
    assert active_battle(state.tables, 1, 0, 1)
    assert not active_battle(state.tables, 1, 0, 2)
    assert order_blocker(state.tables, SAIL)
    assert order_blocker(state.tables, replace(SAIL, group_id=2)) is None
    assert battle_markers(state)["anchor_longitude"].item() == -175.125
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 3]]
    assert resolve_combat_rounds(state) == 1
    assert (
        state.tables["sp2_units"]
        .filter(pl.col("group_id") == 2)
        .equals(before["sp2_units"].filter(pl.col("group_id") == 2))
    )
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])


@pytest.mark.parametrize(
    "change",
    [
        {"attack_group_id": 0},
        {"attack_country_id": 1},
        {"attack_group_id": 2},
        {"naval_node": 2},
        {"target_region_id": 2},
        {"group_id": 3},
        {"travel_days": 0.1},
        {"merge_with_group_id": 2},
    ],
)
def test_invalid_fleet_attacks_leave_diplomacy_and_routes_unchanged(change):
    state = fleets()
    before = dict(state.tables)
    order = replace(ATTACK, **change)
    assert not execute_military_action(state, order).accepted
    assert state.tables.keys() == before.keys()
    assert all(table.equals(state.tables[key]) for key, table in before.items())


def test_target_moving_out_of_range_does_not_drag_an_attack_across_the_ocean():
    state = fleets()
    assert execute_military_action(state, ATTACK).accepted
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, 179.0, -175.5]), pl.Series("latitude", [0.0, 0.0, 0.5])
    )
    advance_group_movements(state, 8)
    assert fleet(state)["longitude"] == -175.125
    assert fleet(state)["status"] == 1
    assert "sp2_combat_arenas" not in state.tables


@pytest.mark.parametrize("separate", [True, False])
def test_simultaneous_contacts_and_reinforcement_through_peace(separate):
    state = fleets()
    for name in ("sp2_unit_groups", "sp2_units"):
        table = state.tables[name]
        fields = {"group_id": 4}
        if name == "sp2_unit_groups":
            fields["longitude"] = -179.0
        else:
            fields["unit_id"] = 4
        state.tables[name] = table.vstack(
            table.tail(1).with_columns(
                [
                    pl.lit(value, dtype=table.schema[key]).alias(key)
                    for key, value in fields.items()
                ]
            )
        )
    if separate:
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.Series("longitude", [-175.0, 179.0, -175.125, -179.0])
        )
    assert execute_military_action(state, ATTACK).accepted
    assert execute_military_action(
        state, replace(ATTACK, group_id=2, attack_group_id=4)
    ).accepted
    advance_group_movements(state, 4)
    expected = [[1, 3], [2, 4]] if separate else [[1, 2, 4]]
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == expected
    assert active_battle(state.tables, 2, 0, 3) == separate
    if separate:
        assert battle_markers(state)["anchor_longitude"].to_list() == [-175.125, -179.0]
        assert resolve_combat_rounds(state) == 2
    before = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 3)
    disengage_after_peace(state, {(1, 2)})
    assert not active_battle(state.tables, 1, 0, 1)
    assert before.equals(
        state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 3)
    )


def test_contact_uses_quarter_degree_threshold_across_date_line():
    assert near_contact((179.875, 0), (-179.875, 0))
    assert not near_contact((179.875, 0), (-179.874, 0))


def test_no_sea_route_rolls_back_war_and_peace_cancels_before_next_leg():
    state = fleets()
    graph = state.tables["sp2_region_adjacency"]
    state.tables["sp2_region_adjacency"] = graph.clear()
    before = dict(state.tables)
    result = execute_military_action(state, ATTACK)
    assert not result.accepted and "route" in result.reason
    assert state.tables.keys() == before.keys()
    assert all(state.tables[key].equals(table) for key, table in before.items())
    state.tables["sp2_region_adjacency"] = graph
    assert execute_military_action(state, ATTACK).accepted
    advance_group_movements(state, 4)
    state.tables["sp2_wars"] = state.tables["sp2_wars"].clear()
    assert advance_group_movements(state, 4) == 0
    assert fleet(state)["longitude"] == -179.0
    assert not fleet(state)["attack_country_id"] and not fleet(state)["path_node_ids"]
    assert "sp2_combat_arenas" not in state.tables


def test_defender_is_locked_only_at_contact_and_can_receive_reinforcements():
    state = fleets()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.Series("longitude", [-175.0, 179.0, -175.125])
    )
    assert execute_military_action(state, ATTACK).accepted
    advance_group_movements(state, 4)
    assert active_battle(state.tables, 2, 0, 3)
    assert order_blocker(state.tables, replace(SAIL, group_id=3, actor_country_id=2))
    assert execute_military_action(state, replace(ATTACK, group_id=2)).accepted
    advance_group_movements(state, 8)
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 2, 3]]


def test_land_group_or_production_reserve_cannot_be_a_sea_target():
    reserve = fleets()
    reserve.tables["sp2_unit_groups"] = reserve.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [1, 1, 10])
    )
    for state in (sea_world(), reserve):
        before = dict(state.tables)
        assert order_blocker(state.tables, ATTACK)
        assert not execute_military_action(state, ATTACK).accepted
        assert before.keys() == state.tables.keys()
        assert all(table.equals(state.tables[key]) for key, table in before.items())


def test_region_zero_cannot_select_an_arbitrary_encounter():
    state = fleets()
    state.tables["sp2_combat_arenas"] = pl.DataFrame(
        {
            "arena_id": [1, 2, 3],
            "region_id": [0, 0, 878],
            "is_active": [True] * 3,
            "attacker_country_id": [1, 1, 1],
            "defender_country_id": [2, 2, 2],
        }
    )
    rows = state.tables["sp2_combat_arenas"].to_dicts()
    assert battle_for_region(rows, 0) is None
    assert battle_for_region(rows, 878) == rows[2]
    assert battle_for_region(rows[:1], None) == rows[0]
    frame = replace(ui_frame(target="1"), selected_region_id=0, activated_battle_id="2")
    panel = BattleOverview()
    assert panel._select(state, frame, 1) is None
    panel.activate(state, frame)
    assert panel._select(state, frame, 1) == rows[1]


def test_displaced_target_on_the_original_route_can_be_intercepted():
    state = fleets()
    assert execute_military_action(state, ATTACK).accepted
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, 179.0, -175.5])
    )
    assert advance_group_movements(state, 8) == 1
    assert fleet(state)["longitude"] == -175.5
    assert not fleet(state)["path_node_ids"]
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 3]]


def _opposite_routes(offset=0.0):
    state = fleets()
    t = state.tables
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, 170.0, -179.0]),
        pl.Series("latitude", [0.0, 0.0, offset]),
    )
    t["sp2_regions"] = pl.DataFrame({
        "id": [0] * 4, "node_index": [0, 1, 2, 3],
        "longitude": [179.0, -179.0, -179.0, 179.0], "latitude": [0.0, 0.0, offset, offset],
    })
    t["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [0, 1, 2], "target_id": [1, 0, 3], "distance": [2.0] * 3,
    })
    assert execute_military_action(state, replace(SAIL, naval_node=1)).accepted
    assert order_group_movement(state, 2, 3, 0, naval_node=3 if offset else 0)[0]
    t["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]], "is_active": [True]})
    return state


@pytest.mark.parametrize("offset", [0.0, 0.25, 0.250001])
def test_simultaneous_opposite_passage_wraps_and_survives_partitions(offset):
    live = _opposite_routes(offset)
    split = _opposite_routes(offset)
    before = live.tables["sp2_territories"].clone()
    advance_group_movements(live, 4)
    advance_group_movements(split, 1.875)
    assert "sp2_combat_arenas" not in split.tables
    advance_group_movements(split, 0.125)
    assert ("sp2_combat_arenas" in split.tables) == (offset <= 0.25)
    advance_group_movements(split, 2)
    assert live.tables.keys() == split.tables.keys()
    for name, table in live.tables.items():
        assert table.equals(split.tables[name]), name
    assert live.tables["sp2_territories"].equals(before)
    if offset > 0.25:
        assert fleet(live)["longitude"] == -179.0
        return
    arena, = live.tables["sp2_combat_arenas"].iter_rows(named=True)
    assert arena["fleet_ids"] == [1, 3] and arena["longitude"] == -180
    assert arena["latitude"] == offset / 2
    for row in live.tables["sp2_unit_groups"].filter(pl.col("group_id") != 2).iter_rows(named=True):
        assert not row["path_node_ids"] and row["longitude"] == -180


def test_crossing_different_times_and_parallel_courses_do_not_trigger_contact():
    ship = Track((-2, 0), (2, 0), 4, 4)
    for other in (
        Track((0, -1), (0, 3), 4, 4),
        Track((-2, 1), (2, 1), 4, 4),
        Track((0, -2), (0, 2), 3, 4),
    ):
        assert closest_passage(ship, other, 0, 4) is None
    crossing = closest_passage(ship, Track((0, -2), (0, 2), 4, 4), 0, 4)
    assert crossing is not None and crossing.elapsed == 2
    assert closest_passage(ship, (0, 0), 0, 1) is None


def test_peace_prevents_interception_during_the_leg():
    state = _opposite_routes()
    advance_group_movements(state, 1)
    state.tables["sp2_wars"] = state.tables["sp2_wars"].clear()
    assert advance_group_movements(state, 3) == 2
    assert "sp2_combat_arenas" not in state.tables


@settings(max_examples=240, deadline=None, derandomize=True)
@given(
    st.integers(-160, 160), st.integers(-60, 60), st.integers(1, 16),
    st.integers(1, 15), st.integers(0, 9),
)
def test_passage_at_a_known_fraction_of_a_water_leg(lon, lat, span, tick, separation):
    x = lon + span * tick / 16
    other = (x, lat + separation / 32)
    leg = Track((lon, lat), (lon + span, lat), 4, 4)
    when = closest_passage(leg, other, 0, 4)
    if separation > 8:
        assert when is None
        return
    assert when is not None and when.elapsed == tick / 4
    assert leg.at(when) == (x, lat)
    split = replace(leg, remaining=leg.remaining - 1 / 24)
    later = closest_passage(split, other, 0, 4)
    assert later is not None and split.at(later) == leg.at(when)


def test_first_contact_precedes_a_lower_group_id_farther_along_the_route():
    state = fleets()
    t = state.tables
    for name in ("sp2_unit_groups", "sp2_units"):
        t[name] = t[name].with_columns(pl.Series("owner_id", [1, 2, 2]))
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, -179.5, 179.5]),
    )
    assert execute_military_action(state, ATTACK).accepted
    assert execute_military_action(state, replace(SAIL, naval_node=1)).accepted
    advance_group_movements(state, 4)
    assert fleet(state)["longitude"] == 179.5
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 3]]


def test_late_fleet_reinforces_at_the_projected_contact_point():
    state = _opposite_routes()
    t = state.tables
    # A trailing group starts farther back and reaches the encounter later.
    t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, 177.0, -179.0]),
    )
    assert execute_military_action(state, replace(SAIL, group_id=2, naval_node=1)).accepted
    advance_group_movements(state, 4)
    assert state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1, 2, 3]]
    assert state.tables["sp2_unit_groups"]["longitude"].to_list() == [-180.0] * 3


def test_oblique_passage_preserves_exact_contact_coordinates_after_an_arbitrary_split():
    # A near pass need not land on a representable midpoint. Interpolating
    # from elapsed time a second time used to change low bits of the latitude.
    rng = Random(781)
    encounters = 0
    for _ in range(20_000):
        origin = (rng.uniform(-150, 150), rng.uniform(-55, 55))
        target = (origin[0] + rng.uniform(-20, 20), origin[1] + rng.uniform(-20, 20))
        fraction = rng.uniform(0.06, 0.94)
        x, y = (origin[i] + (target[i] - origin[i]) * fraction for i in (0, 1))
        other = (x, y + 0.1)
        leg = Track(origin, target, 4, 4)
        split = replace(leg, remaining=4 - fraction * 3)
        first = closest_passage(leg, other, 0, 4)
        second = closest_passage(split, other, 0, split.remaining)
        if first is None or first.elapsed <= 4 - split.remaining:
            assert second is None
            continue
        assert second is not None
        assert leg.at(first) == split.at(second)
        encounters += 1
    assert encounters > 19_000
