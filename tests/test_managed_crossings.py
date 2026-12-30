"""Foreign sea passage stays subject to directed routes, authority and live support."""

from itertools import pairwise, product

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.field_defense import DefenseMove, dispatch_defense
from sp2.land_objectives import advance_targets
from sp2.systems.land_routes import shortest_path
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    _defense_order,
    execute_military_action,
)
from sp2.systems.sp2_movement import (
    advance_group_movements,
    cancel_group_movement,
    order_group_movement,
)
from src.shared.state import GameState
from test_field_defense import AI, orders
from test_land_objectives import offensive
from test_sea_passage import links


def _append(state, table, row):
    frame = state.tables[table]
    state.tables[table] = frame.vstack(pl.DataFrame([row], schema=frame.schema, orient="row"))


def _fleet(state, gid, owner, longitude, cost=50.0):
    _append(state, "sp2_unit_groups", (gid, owner, 0, 1, longitude, 0.0))
    _append(state, "sp2_units", (gid, owner, gid, 1))
    _append(state, "sp2_unit_designs", (gid, 16, cost))


def _islands():
    state = offensive()
    _append(state, "sp2_unit_type_defs", (16, 3))
    for vertex, x in ((10, 0.5), (11, 1.0), (12, 25.0)):
        _append(state, "sp2_regions", (0, vertex, x, 0.0))
    state.tables["sp2_region_adjacency"] = links((10, 11), (11, 12))
    state.tables["sp2_shore_links"] = links((2, 10), (11, 3))
    _fleet(state, 5, 2, 1.0)
    return state


def _commit(state):
    sent = []

    def submit(move):
        if not _defense_order(state, move):
            return False
        sent.append(move)
        return True

    assert dispatch_defense(state, submit) == len(sent)
    return sent


def _sail(state, gid, node):
    result = execute_military_action(state, SP2MilitaryAction(
        AI, "move_unit_group", 2, group_id=gid, naval_node=node,
    ))
    assert result.accepted, result.reason


@pytest.mark.parametrize("elapsed", [0, 0.5, 1, 1.5, 2, 3.5])
@pytest.mark.parametrize("parked", [False, True])
def test_departing_support_is_checked_at_landfall_including_readiness(elapsed, parked):
    state = _islands()
    if parked:
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.when(pl.col("group_id") == 2).then(0).otherwise(pl.col("status")).alias("status")
        )
    _sail(state, 5, 12)
    advance_group_movements(state, elapsed)
    before = dict(state.tables)
    move = DefenseMove(AI, 2, 2, 3, 1, offensive=True)
    # The server checks the snapshot before simultaneous arrivals.
    if 4 - elapsed < 2:
        assert orders(state) == []
    expected = 4 - elapsed >= (7 if parked else 3)
    assert _defense_order(state, move) == expected
    if expected:
        advance_group_movements(state, 3)
        assert state.tables["sp2_territories"]["military_owner_id"][2] == 2
    else:
        assert all(state.tables[name].equals(frame) for name, frame in before.items())


@pytest.mark.parametrize("land_parked,ship_parked,two_legs", list(product([False, True], repeat=3)))
@pytest.mark.parametrize("elapsed", [0.0, 0.5, 1.0, 1.5, 2.0, 3.5])
def test_forecast_matches_the_executed_route(land_parked, ship_parked, two_legs, elapsed):
    state = _islands()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.Series("status", [1, int(not land_parked), 1, 1, int(not ship_parked)]),
        pl.Series("longitude", [0.0, 0.0, 0.0, 1.25, 0.5 if two_legs else 1.0]),
    )
    _sail(state, 5, 12)
    advance_group_movements(state, elapsed)
    # Independently execute the same route with live landfall checks only.
    actual = GameState()
    actual.restore_checkpoint(state.create_checkpoint())
    assert order_group_movement(actual, 2, 2, 3, attack_country_id=1)[0]
    advance_group_movements(actual, 8)
    arrived = actual.tables["sp2_unit_groups"].filter(pl.col("group_id") == 2)["region_id"].item() == 3
    assert _defense_order(state, DefenseMove(AI, 2, 2, 3, 1, offensive=True)) == arrived


@pytest.mark.parametrize("elapsed", [0, 1])
def test_second_landfall_also_needs_support(elapsed):
    state = _islands()
    t = state.tables
    t["sp2_territories"] = t["sp2_territories"].with_columns(pl.Series("military_owner_id", [1, 2, 1, 2]))
    t["sp2_shore_links"] = links((2, 10), (10, 4), (4, 11), (11, 3))
    t["sp2_region_adjacency"] = links((11, 12))
    _sail(state, 5, 12)
    advance_group_movements(state, elapsed)
    assert _defense_order(state, DefenseMove(AI, 2, 2, 3, 1, offensive=True)) == (elapsed == 0)
    if elapsed == 0:
        group = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 2)
        assert group["path_waypoints"].to_list() == [[0, 4, 0, 3]]
        advance_group_movements(state, 4)
        assert state.tables["sp2_territories"]["military_owner_id"][2] == 2


@pytest.mark.parametrize("inbound", [False, True])
def test_another_fleet_can_cover_an_existing_departure(inbound):
    state = _islands()
    _fleet(state, 6, 2, 25.0 if inbound else 1.0)
    state.tables["sp2_region_adjacency"] = links((10, 11), (11, 12), (12, 11))
    _sail(state, 5, 12)
    if inbound:
        _sail(state, 6, 11)
    advance_group_movements(state, 2)
    assert _defense_order(state, DefenseMove(AI, 2, 2, 3, 1, offensive=True))
    advance_group_movements(state, 3)
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 2


def test_batch_screen_keeps_ready_groups_when_only_parked_groups_would_be_late():
    state = _islands()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(pl.Series("status", [1, 0, 1, 1, 1]))
    _sail(state, 5, 12)
    origins = {i: (2, (0.0, 0.0)) for i in (2, 3)}
    assert advance_targets(state, 2, {1}, origins, {}, set()) == [(3, 1, {3})]
    assert _commit(state) == [DefenseMove(AI, 2, 3, 3, 1, offensive=True)]
    advance_group_movements(state, 3)
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 2


def test_manual_crossing_is_still_allowed_and_can_be_saved_by_cancelling_departure():
    state = _islands()
    _sail(state, 5, 12)
    advance_group_movements(state, 2)
    state.globals.update(sp2_player_country_id=2, sp2_controller_countries={"player": 2}, sp2_controllers={})
    order = SP2MilitaryAction("player", "move_unit_group", 2, group_id=2, target_region_id=3, attack_country_id=1)
    assert execute_military_action(state, order).accepted
    assert cancel_group_movement(state, 2, 5)[0]
    advance_group_movements(state, 3)
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 2


@pytest.mark.parametrize("depart,sea,arrive", list(product(range(4), repeat=3)))
def test_only_authorized_directions_can_connect_islands(depart, sea, arrive):
    state = _islands()
    links_by_water = [(11, 12)]
    shores = [(1, 10)]
    for mode, a, b, pairs in [(depart, 2, 10, shores), (sea, 10, 11, links_by_water), (arrive, 11, 3, shores)]:
        if mode & 1:
            pairs.append((a, b))
        if mode & 2:
            pairs.append((b, a))
    state.tables["sp2_region_adjacency"] = links(*links_by_water)
    state.tables["sp2_shore_links"] = links(*shores)
    move = DefenseMove(AI, 2, 2, 3, 1, offensive=True)
    allowed = all(n & 1 for n in (depart, sea, arrive))
    assert orders(state) == ([move] if allowed else [])
    assert _defense_order(state, move) == allowed


@pytest.mark.parametrize("reason", ["support", "access", "owner", "manual", "peace", "profile"])
def test_stale_plans_cannot_grant_authority_or_start_wars(reason):
    state = _islands()
    move, = orders(state)
    tables = state.tables
    if reason == "support":
        tables["sp2_unit_groups"] = tables["sp2_unit_groups"].filter(pl.col("group_id") != 5)
    elif reason == "access":
        tables["sp2_shore_links"] = links((2, 10), (11, 4), (4, 10))
    elif reason == "owner":
        tables["sp2_territories"] = tables["sp2_territories"].with_columns(
            pl.Series("military_owner_id", [1, 2, 3, 3])
        )
    elif reason == "manual":
        state.globals["sp2_player_country_id"] = 2
    elif reason == "peace":
        tables["sp2_wars"] = tables["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    else:
        state.globals["sp2_foreign_management"] = False
    before = dict(tables)
    assert not orders(state)
    assert not _defense_order(state, move)
    assert all(state.tables[key].equals(frame) for key, frame in before.items())


def test_one_fleet_stays_on_station_and_is_available_after_landing_or_cancellation():
    for cancel in (False, True):
        state = _islands()
        _fleet(state, 6, 1, 25.0)
        _fleet(state, 7, 2, 1.0, cost=10.0)
        # Both groups can reach the shore. Only group 2 fits the carrier limit.
        assert advance_targets(state, 2, {1}, {i: (2, (0.0, 0.0)) for i in (2, 3)}, {}, set()) == [
            (3, 1, {2})
        ]
        moves = _commit(state)
        assert [(o.group, o.region) for o in moves] == [(2, 3), (7, 0)]
        assert not orders(state)
        if cancel:
            assert cancel_group_movement(state, 2, 2)[0]
            # Stop planning advances to isolate release of the escort.
            state.tables["sp2_wars"] = state.tables["sp2_wars"].with_columns(
                pl.lit(True).alias("attacker_wants_peace")
            )
        else:
            assert advance_group_movements(state, 3) == 1
            assert state.tables["sp2_territories"]["military_owner_id"].to_list() == [1, 2, 2, 3]
        assert [(o.group, o.region) for o in orders(state)] == [(5, 0)]


def test_support_does_not_displace_a_land_route_or_the_home_guard():
    state = _islands()
    _fleet(state, 6, 1, 25.0)
    state.tables["sp2_region_adjacency"] = links((2, 3), (10, 11), (11, 12))
    sent = _commit(state)
    assert [(o.group, o.region) for o in sent] == [(2, 3), (5, 0)]
    groups = state.tables["sp2_unit_groups"]
    assert groups.filter(pl.col("group_id") == 2)["path_waypoints"].to_list() == [[3]]
    assert groups.filter(pl.col("group_id") == 1)["status"].item() == 1


@settings(max_examples=160, deadline=None, derandomize=True)
@given(
    st.lists(st.tuples(st.integers(0, 6), st.integers(0, 6), st.integers(1, 50)), min_size=1, max_size=32),
    st.lists(st.integers(1, 10), min_size=7, max_size=7),
    st.sets(st.integers(0, 5), max_size=4),
)
def test_columnar_paths_match_independent_weighted_relaxation(edges, weights, exits):
    graph = pl.DataFrame(edges, schema=["source_id", "target_id", "distance"], orient="row")
    path = shortest_path(graph, dict(enumerate(weights)), 0, {6: (0.0, 6)}, exits)
    costs = [0.0] + [float("inf")] * 6
    pairs = {}
    for a, b, length in edges:
        if b not in exits or a in exits:
            pairs[a, b] = min(pairs.get((a, b), float("inf")), weights[b] * length)
    for _ in range(6):
        for (a, b), length in pairs.items():
            costs[b] = min(costs[b], costs[a] + length)
    if costs[6] == float("inf"):
        assert not path
    else:
        assert path[0] == 0 and path[-1] == 6
        assert sum(pairs[a, b] for a, b in pairwise(path)) == costs[6]
    assert path == shortest_path(graph.reverse(), dict(enumerate(weights)), 0, {6: (0.0, 6)}, exits)
