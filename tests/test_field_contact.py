"""Regional control is settled from the forces present at the same movement stop."""

import polars as pl
import pytest
from sp2.systems.sp2_combat import resolve_combat_rounds, retreat_group_from_arena
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_sp2_combat_and_movement import _make_contested_war_state


def world(*groups, political=2, holder=2, allies=(2,)):
    state = _make_contested_war_state()
    t = state.tables
    t["sp2_countries"] = pl.DataFrame({"id": [1, 2, 3, 4], "gvt_stability": [0.8] * 4})
    t["sp2_territories"] = pl.DataFrame({
        "id": [10, 20, 30, 40], "country_id": [1, political, 2, 3],
        "military_owner_id": [1, holder, 2, 3],
    })
    t["sp2_wars"] = t["sp2_wars"].with_columns(pl.Series("defending_side", [list(allies)]))
    t["sp2_unit_groups"] = pl.DataFrame([
        {"group_id": ident, "owner_id": owner, "region_id": region, "status": 1}
        for ident, owner, region in groups
    ])
    t["sp2_units"] = pl.DataFrame([
        {"unit_id": ident, "group_id": ident, "owner_id": owner, "qty": 10, "training": 1, "design_id": 1}
        for ident, owner, _ in groups
    ])
    return state


def enter(state, *moves):
    for actor, group, target in moves:
        ok, reason = order_group_movement(state, actor, group, target)
        assert ok, reason
    assert advance_group_movements(state, 1) == len(moves)


def control(state):
    return state.tables["sp2_territories"]["military_owner_id"][1]


def reports(state):
    return [(r["region"], r["previous"], r["country"]) for r in state.globals.get("sp2_control_events", ())]


@pytest.mark.parametrize("fight", ["empty", "retreat", "defeat"])
def test_coalition_relief_restores_the_political_owner(fight):
    state = world((300, 3, 40), (100, 1, 10 if fight == "empty" else 20), holder=1, allies=(2, 3))
    enter(state, (3, 300, 20))
    if fight != "empty":
        assert control(state) == 1 and not reports(state)
        if fight == "retreat":
            assert retreat_group_from_arena(state, 1, 100, 10)[0]
        else:
            state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(pl.Series("qty", [200, 1]))
            resolve_combat_rounds(state, rounds=10)
        assert state.tables["sp2_combat_arenas"]["winner_country_id"].item() == 3
    assert control(state) == 2
    assert reports(state) == [(20, 1, 2)]


@pytest.mark.parametrize("reverse", [False, True])
def test_simultaneous_home_reinforcement_prevents_transient_capture(reverse):
    groups = [(100, 1, 10), (200, 2, 30)]
    state = world(*(groups[::-1] if reverse else groups))
    enter(state, (1, 100, 20), (2, 200, 20))
    assert control(state) == 2 and not reports(state)
    arena = state.tables["sp2_combat_arenas"].row(0, named=True)
    assert (arena["attacker_country_id"], arena["defender_country_id"]) == (1, 2)
    assert arena["is_active"]
    assert state.tables["sp2_unit_groups"]["status"].to_list() == [5, 5]


@pytest.mark.parametrize("reverse", [False, True])
def test_departing_group_is_not_a_phantom_defender(reverse):
    groups = [(100, 1, 10), (200, 2, 20)]
    state = world(*(groups[::-1] if reverse else groups))
    enter(state, (1, 100, 20), (2, 200, 30))
    assert "sp2_combat_arenas" not in state.tables
    assert control(state) == 1 and reports(state) == [(20, 2, 1)]


@pytest.mark.parametrize("remaining,expected", [(None, 1), (1, 1), (2, 2), (3, 2)])
def test_departure_requires_remaining_presence_and_no_hostile_garrison(remaining, expected):
    groups = [(100, 1, 20)]
    if remaining:
        groups.append((400, remaining, 20))
    state = world(*groups, holder=1)
    enter(state, (1, 100, 10))
    assert control(state) == expected
    assert reports(state) == ([(20, 1, 2)] if expected == 2 else [])


def test_both_hostile_owners_allow_replacement_without_home_control_event():
    state = world((100, 1, 10), political=3, allies=(2, 3))
    enter(state, (1, 100, 20))
    assert control(state) == 1 and not reports(state)


def test_all_present_coalition_defenders_are_in_the_fight():
    state = world((100, 1, 10), (300, 3, 20), (200, 2, 20), allies=(2, 3))
    enter(state, (1, 100, 20))
    arena = state.tables["sp2_combat_arenas"].row(0, named=True)
    assert arena["defender_country_id"] == 2 and arena["defender_countries"] == [2, 3]
    assert arena["defender_participants"] == [2, 3]
    assert control(state) == 2 and not reports(state)


def test_interrupted_departure_cannot_leave_an_active_route_after_contact():
    state = world((100, 1, 10), (200, 2, 20))
    assert order_group_movement(state, 2, 200, 30, travel_days=2)[0]
    enter(state, (1, 100, 20))
    defender = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 200)
    assert defender.select("region_id", "move_region_id", "path_waypoints", "move_days_remaining").row(0) == (
        20, 20, [], 0.0,
    )
    assert state.tables["sp2_combat_arenas"]["is_active"].item()
    assert not reports(state)


def test_empty_side_before_next_round_releases_winners_and_reports_once():
    state = world((100, 1, 10), (200, 2, 20))
    enter(state, (1, 100, 20))
    state.tables["sp2_units"] = state.tables["sp2_units"].filter(pl.col("owner_id") == 1)
    assert resolve_combat_rounds(state) == 0
    assert resolve_combat_rounds(state) == 0
    assert control(state) == 1 and reports(state) == [(20, 2, 1)]
    assert state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 100)["status"].item() == 1
    message, = state.globals["sp2_combat_news"]
    assert message["winner_country_id"] == 1


def test_zero_quantity_and_undeployed_reserves_do_not_reverse_occupation():
    state = world((100, 1, 20), (200, 2, 20), (300, 2, 20), holder=1)
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(pl.Series("qty", [10, 0, 5]))
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(pl.Series("status", [1, 1, 10]))
    enter(state, (1, 100, 10))
    assert control(state) == 1 and not reports(state)
