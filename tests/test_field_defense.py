"""Synthetic home and coalition defense on an explicit directed graph."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.defense_access import review_defense_access
from sp2.field_defense import DefenseMove, _contacts, dispatch_defense
from sp2.service_records import _regional_reports
from sp2.systems.region_control import change_control
from sp2.systems.sp2_combat import create_combat_arena
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.sp2_military import _defense_order
from sp2.systems.sp2_movement import advance_group_movements
from sp2.war_positions import review_positions
from src.shared.state import GameState
from test_treaty_responses import world

AI = "ai_fiscal_2"


def conflict(*, enemy=0, groups=(40, 50, 80), home=2):
    state = GameState()
    state.time.total_minutes = 1440
    state.time.is_paused = False
    state.globals.update(
        sp2_foreign_management=True, sp2_player_country_id=1, sp2_player_id="player",
        sp2_controller_countries={"player": 1, AI: 2},
        sp2_controllers={AI: {"config": {"country_id": 2, "player_id": AI, "objective": "pilot"}}},
        sp2_scheduled_countries=[(1, 0.25), (2, 0.75)],
    )
    sizes = [*groups, enemy]
    n = len(groups)
    ids = list(range(1, n + 2))
    owners = [2] * n + [1]
    state.tables.update({
        "sp2_countries": pl.DataFrame({
            "id": [1, 2, 3], "activated": [True] * 3, "military_rank": [1, 2, 3], "gvt_type": [9] * 3,
        }),
        "sp2_wars": pl.DataFrame({
            "war_id": [1], "declared_minute": [0], "is_active": [True],
            "attacking_side": [[1]], "defending_side": [[2]], "master_attacking": [1],
            "master_defending": [2], "attacker_wants_peace": [False], "defender_wants_peace": [True],
        }),
        "sp2_territories": pl.DataFrame({
            "id": [1, 2, 3, 4], "country_id": [1, 2, home, 3], "military_owner_id": [1, 2, 1, 3],
            "population_15_65": [700, 10, 300, 50],
        }),
        "sp2_regions": pl.DataFrame({
            "id": [1, 2, 3, 4], "node_index": [1, 2, 3, 4],
            "longitude": [85.0, 0.0, 1.0, 4.0], "latitude": [0.0] * 4,
        }),
        "sp2_region_adjacency": pl.DataFrame({
            "source_id": [2, 3, 4], "target_id": [3, 2, 3], "distance": [1.0, 1.0, 2.0],
        }),
        "sp2_cities": pl.DataFrame(schema={
            "id": pl.Int64, "region_id": pl.Int64, "longitude": pl.Float64, "latitude": pl.Float64,
        }),
        "sp2_unit_groups": pl.DataFrame({
            "group_id": ids, "owner_id": owners, "region_id": [2] * n + [3], "status": [1] * (n + 1),
            "longitude": [0.0] * n + [1.25], "latitude": [0.0] * (n + 1),
        }),
        "sp2_units": pl.DataFrame({
            "group_id": ids, "owner_id": owners, "design_id": [1] * (n + 1), "qty": sizes,
        }),
        "sp2_unit_designs": pl.DataFrame({"design_id": [1], "unit_type_id": [2], "cost": [1.0]}),
        "sp2_unit_type_defs": pl.DataFrame({"id": [2], "category": [1]}),
    })
    return state


def orders(state):
    captured = []
    assert dispatch_defense(state, lambda move: captured.append(move) is None) == len(captured)
    return captured


def test_no_ineffective_reinforcement_and_no_guard_against_an_empty_occupation():
    state = conflict(enemy=60)
    tables = state.tables
    tables["sp2_combat_efficiency"] = pl.DataFrame({
        "attacker_type_id": [2], "target_type_id": [2], "gun_efficiency": [0.0], "missile_efficiency": [0.0],
    })
    assert not orders(state)
    tables["sp2_units"] = tables["sp2_units"].filter(pl.col("owner_id") == 2)
    assert orders(state) == [DefenseMove(AI, 2, 1, 3, 1)]


def test_empty_occupation_uses_one_route_and_no_double_assignment():
    state = conflict()
    groups = state.tables["sp2_unit_groups"]
    assert orders(state) == [DefenseMove(AI, 2, 1, 3, 1)]
    assert state.tables["sp2_unit_groups"].equals(groups)
    assert dispatch_defense(state, lambda move: _defense_order(state, move)) == 1
    assert not orders(state)
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 1
    assert advance_group_movements(state, 1) == 1
    assert state.tables["sp2_territories"]["military_owner_id"][2] == 2
    assert state.tables["sp2_territories"]["country_id"][2] == 2
    assert not orders(state)
    event, = _regional_reports(state)
    assert (event.region, event.country, event.subject) == (3, 2, "Control restored")


def test_first_reachable_candidate_wins_and_occupied_marker_is_bound():
    state = conflict(enemy=60)
    attempts = []

    def submit(move):
        attempts.append(move)
        return move.group != 3

    assert dispatch_defense(state, submit) == 2
    assert [move.group for move in attempts] == [3, 2, 1]
    assert {move.marker for move in attempts} == {4}
    assert _defense_order(state, attempts[0])
    rows = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 3)
    assert rows.select("attack_country_id", "attack_longitude").row(0) == (1, 1.25)


@pytest.mark.parametrize("strength,expected", [(100, [1, 2]), (99, [1, 2, 3])])
def test_committed_force_must_exceed_one_and_a_half_times_enemy(strength, expected):
    state = conflict(enemy=100, groups=(strength, 51, 20))
    assert [move.group for move in orders(state)] == expected


@pytest.mark.parametrize("case", ["agreed", "declined", "revoked"])
def test_coalition_relief_crosses_only_the_permitted_corridor(case):
    state = conflict(home=3)
    principal = "ai_fiscal_3"
    state.globals["sp2_controllers"][principal] = {
        "config": {"country_id": 3, "player_id": principal, "objective": "pilot"},
    }
    state.globals["sp2_controller_countries"][principal] = 3
    state.globals["sp2_scheduled_countries"] = [(3, 0.5), (2, 0.75)]
    t = state.tables
    t["sp2_wars"] = t["sp2_wars"].with_columns(
        pl.Series("defending_side", [[3, 2]]), pl.lit(3).alias("master_defending"),
    )
    t["sp2_treaties"] = world().tables["sp2_treaties"].clear()
    t["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 1, 2], "country_b": [2, 3, 3],
        "relation": [-100., -100., 20. if case == "declined" else 45.],
    })
    # The occupied province can only be reached via the host's other province.
    t["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [2, 4], "target_id": [4, 3], "distance": [1.0, 1.0],
    })
    assert not dispatch_defense(state, lambda move: _defense_order(state, move))
    review_defense_access(state)
    assert state.globals["sp2_defense_access_offers"] == {"1": [2]}
    sent = dispatch_defense(state, lambda move: _defense_order(state, move))
    assert sent == int(case != "declined")
    if case == "revoked":
        ident = state.tables["sp2_treaties"]["treaty_id"].item()
        assert execute_diplomatic_action(
            state, SP2DiplomaticAction(principal, "leave_treaty", 3, treaty_id=ident)
        ).accepted
    opened = case == "agreed"
    for expected in (4, 3):
        advance_group_movements(state, 1)
        group = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 2)
        assert group["region_id"].item() == (expected if opened else 2)
    territory = state.tables["sp2_territories"].filter(pl.col("id") == 3)
    assert territory["country_id"].item() == 3
    assert territory["military_owner_id"].item() == (3 if opened else 1)
    assert state.tables["sp2_wars"].height == 1


def test_inbound_coalition_support_prevents_repeated_mobilization():
    state = conflict(enemy=10)
    state.tables["sp2_wars"] = state.tables["sp2_wars"].with_columns(pl.Series("defending_side", [[2, 3]]))
    for table in ("sp2_units", "sp2_unit_groups"):
        state.tables[table] = state.tables[table].with_columns(pl.Series("owner_id", [3, 2, 2, 1]))
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [3, 1, 1, 1]), pl.Series("move_region_id", [3, 0, 0, 0])
    )
    assert not orders(state)


def test_coalition_relief_requires_an_existing_common_enemy_or_alliance():
    state = conflict(home=3)
    assert not orders(state)
    state.tables["sp2_wars"] = state.tables["sp2_wars"].with_columns(pl.Series("defending_side", [[2, 3]]))
    assert orders(state) == [DefenseMove(AI, 2, 2, 3, 1)]


@pytest.mark.parametrize("reason", [
    "manual", "player", "grant", "paused", "turn", "peace", "battle", "transition", "mobilizing",
    "moving", "withdrawal", "training", "naval", "reserve", "price", "owner", "nodes", "deploying",
])
def test_guarded_groups_and_invalid_inputs_are_never_rerouted(reason):
    state = conflict(groups=(5,))
    data, t = state.globals, state.tables
    if reason == "manual":
        data["sp2_foreign_management"] = False
    elif reason == "player":
        data["sp2_player_country_id"] = 2
    elif reason == "grant":
        data["sp2_controller_countries"][AI] = 1
    elif reason == "paused":
        state.time.is_paused = True
    elif reason == "turn":
        data["sp2_scheduled_countries"] = [(1, 1)]
    elif reason == "peace":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    elif reason == "battle":
        t["sp2_combat_arenas"] = pl.DataFrame({
            "region_id": [2], "is_active": [True], "attacker_country_id": [1], "defender_country_id": [2],
        })
    elif reason == "naval":
        t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].with_columns(pl.lit(3).alias("category"))
    elif reason == "price":
        t["sp2_unit_designs"] = t["sp2_unit_designs"].drop("cost")
    elif reason == "owner":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(1).alias("owner_id"))
    elif reason == "nodes":
        del t["sp2_regions"]
    else:
        fields = {
            "transition": {"readiness_target": 2}, "mobilizing": {"status": 0, "path_node_ids": [3]},
            "moving": {"status": 3}, "training": {"status": 6}, "reserve": {"status": 10},
            "withdrawal": {"withdraw_from": 3}, "deploying": {"deploy_due_day": 4.0},
        }
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(
            pl.lit(value).alias(key) for key, value in fields[reason].items()
        )
    assert not orders(state)


def test_stale_controller_or_peace_must_not_trigger_a_new_declaration():
    state = conflict()
    move, = orders(state)
    initial = dict(state.tables)
    assert not _defense_order(state, replace(move, principal="player"))
    assert not _defense_order(state, replace(move, opponent=0))
    state.time.is_paused = True
    assert not _defense_order(state, move)
    state.time.is_paused = False
    assert not _defense_order(state, replace(move, region=4, opponent=3))
    assert all(state.tables[key].equals(value) for key, value in initial.items())
    state.tables["sp2_wars"] = state.tables["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    assert not _defense_order(state, move)
    assert state.tables["sp2_wars"].height == 1


def test_ambiguous_reinforcement_stops_before_entry_and_is_not_redispatched():
    state = conflict(groups=(80,), enemy=50)
    move, = orders(state)
    assert _defense_order(state, move)
    create_combat_arena(state, 3, 3, 1)
    state.tables["sp2_wars"] = state.tables["sp2_wars"].with_columns(pl.Series("attacking_side", [[1, 3]]))
    arena = state.tables["sp2_combat_arenas"]
    assert advance_group_movements(state, 1) == 0
    groups = state.tables["sp2_unit_groups"]
    assert groups.select("region_id", "status", "path_waypoints", "longitude").row(0) == (2, 1, [], 0.0)
    assert state.tables["sp2_combat_arenas"].equals(arena)
    assert not orders(state)


def test_duplicate_plan_cannot_overwrite_an_accepted_route():
    state = conflict()
    move, = orders(state)
    assert _defense_order(state, move)
    assert not _defense_order(state, move)


def test_new_capture_revokes_only_the_managed_principals_consent_without_waiting_for_turn():
    state = conflict()
    state.globals["sp2_scheduled_countries"] = []
    original = state.tables["sp2_territories"]
    change_control(state, [(2, 1)])
    assert not review_positions(state)
    order, = review_positions(state, original)
    assert (order.principal, order.country, order.peace) == (AI, 2, False)
    state.globals["sp2_player_country_id"] = 2
    assert not review_positions(state, original)


def test_control_news_is_bounded_and_only_for_loss_or_recovery_of_home_control():
    state = conflict()
    change_control(state, [(3, 3)])
    assert not _regional_reports(state)
    for _ in range(51):
        change_control(state, [(3, 2), (3, 1)])
    events = _regional_reports(state)
    assert len(events) == 100 and (events[0].key, events[-1].key) == ("control.102", "control.3")
    assert (events[0].subject, events[1].subject) == ("Control taken", "Control restored")


def test_neighbors_ignore_water_and_preserve_directed_political_ownership():
    state = conflict()
    state.tables["sp2_regions"] = pl.DataFrame({
        "node_index": [1, 2, 3, 4, 5, 6],
        "id": [1, 2, 3, 4, 0, 3],
    })
    state.tables["sp2_region_adjacency"] = pl.DataFrame({
        "source_id": [1, 1, 1, 1, 2, 3, 5, 6, 7],
        "target_id": [3, 6, 4, 5, 1, 6, 2, 7, 3],
    })
    # Region 3 is held by country 1 but still belongs to country 2.
    assert _contacts(state) == {1: {2, 3}, 2: {1}}
