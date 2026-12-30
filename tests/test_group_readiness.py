"""Status requests from a selected marker through authoritative elapsed days."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.client_presentation import _context_actions
from sp2.military_orders import order_blocker
from sp2.military_ui_units import _inventory
from sp2.systems.sp2_military import SP2MilitarySystem, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from sp2.unit_list import status_label as _status
from test_land_routes import graph_world, group
from test_map_groups import deployed_world
from test_player_movement import order
from test_sp2_pillars import ui_frame


def parked(government=9):
    state = graph_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("status")
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(government).alias("gvt_type")
    )
    return state


def status(name):
    return order(action_type=name + "_group", target_region_id=0)


def submit(state, name):
    action = status(name)
    assert order_blocker(state.tables, action) is None
    result = execute_military_action(state, action)
    assert result.accepted, result


@pytest.mark.parametrize("government,delay", [(9, 4), (5, 2)])
def test_parked_fortification_in_two_stages_and_one_batch(government, delay):
    state, other = parked(government), parked(government)
    for branch in (state, other):
        submit(branch, "fortify")
        assert group(branch)["readiness_days"] == delay + 2
    assert not execute_military_action(state, status("fortify")).accepted
    advance_group_movements(state, delay - 0.25)
    assert group(state)["status"] == 0
    advance_group_movements(state, 0.25)
    assert group(state)["status"] == 1 and group(state)["readiness_days"] == 2
    advance_group_movements(state, 2)
    advance_group_movements(other, delay + 2)
    assert group(state) == group(other)
    assert group(state)["status"] == 2 and group(state)["readiness_target"] is None
    submit(state, "ready")
    assert group(state)["status"] == 1
    submit(state, "park")
    advance_group_movements(state, 1)
    assert group(state)["status"] == 1
    advance_group_movements(state, 1)
    assert group(state)["status"] == 0


def test_pending_status_can_be_cancelled_or_redirected_without_restarting():
    state = parked()
    assert _status(_inventory(state, 1)[0]) == "Parked"
    submit(state, "ready")
    advance_group_movements(state, 1)
    assert _status(_inventory(state, 1)[0]) == "→Ready 3d"
    submit(state, "fortify")
    assert group(state)["readiness_days"] == 5
    submit(state, "ready")
    assert group(state)["readiness_days"] == 3
    submit(state, "park")
    advance_group_movements(state, 8)
    assert group(state)["status"] == 0 and group(state)["readiness_days"] is None
    assert _status(_inventory(state, 1)[0]) == "Parked"


def test_route_and_standing_orders_share_preparation_but_never_a_destination():
    state = parked()
    submit(state, "fortify")
    advance_group_movements(state, 1.25)
    assert execute_military_action(state, order()).accepted
    assert group(state)["move_days_remaining"] == 2.75
    assert group(state)["readiness_target"] is None
    advance_group_movements(state, 1)
    submit(state, "fortify")
    assert group(state)["readiness_days"] == 3.75
    assert not group(state)["path_waypoints"] and not group(state)["path_node_ids"]
    advance_group_movements(state, 5)
    assert group(state)["status"] == 2 and group(state)["region_id"] == 1
    assert execute_military_action(state, order()).accepted
    submit(state, "ready")
    assert group(state)["status"] == 1 and not group(state)["path_waypoints"]


@pytest.mark.parametrize("legacy", [False, True])
def test_status_cost_changes_on_readiness_preserving_foreign_and_unattributed_charges(
    legacy,
):
    state = parked()
    state.tables["sp2_world_meta"] = pl.DataFrame({"id": ["sp2_world"]})
    if not legacy:
        state.globals["sp2_unit_quantity_basis"] = "aggregate_hp_v7"
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.75).alias("human_development"),
        pl.Series("budget_expense_unit_upkeep", [50000.0, 60000.0]),
    )
    state.time.is_paused = False
    military = SP2MilitarySystem()
    military.last_military_day = 1.0
    submit(state, "fortify")
    # 400 regulars at 500 each. Only the changed group's 15-point
    # increase belongs in the annual charge. Cash settles separately.
    for day, charge in ((4, 50000.0), (5, 80000.0), (7, 80000.0), (9, 50000.0)):
        state.globals["sp2_game_time_days"] = day
        military.update(state, 0.0)
        countries = state.tables["sp2_countries"]
        assert countries["budget_expense_unit_upkeep"].to_list() == [
            50000.0 if legacy else charge,
            60000.0,
        ]
        assert countries["available_money"].to_list() == [10000.0, 10000.0]
        if day == 7:
            submit(state, "park")


@pytest.mark.parametrize(
    "params",
    [
        {"group_id": 3},
        {"group_id": 0},
        {"group_id": True},
        {"target_region_id": 2},
        {"travel_days": 0.01},
        {"merge_with_group_id": 2},
        {"attack_country_id": 2},
    ],
)
def test_bad_order_never_leaves_a_timer(params):
    state = parked()
    action = replace(status("ready"), **params)
    before = state.tables["sp2_unit_groups"]
    assert order_blocker(state.tables, action)
    assert not execute_military_action(state, action).accepted
    assert state.tables["sp2_unit_groups"].equals(before)


@pytest.mark.parametrize(
    "unavailable", ["deploy", "arena", "empty", "foreign", "government"]
)
def test_blocked_group_cannot_prepare(unavailable):
    state = parked()
    if unavailable == "deploy":
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
            pl.lit(1.5).alias("deploy_due_day")
        )
    elif unavailable == "arena":
        state.tables["sp2_combat_arenas"] = pl.DataFrame(
            {
                "attacker_country_id": [1],
                "defender_country_id": [2],
                "region_id": [1],
                "is_active": [True],
            }
        )
    elif unavailable == "empty":
        state.tables["sp2_units"] = state.tables["sp2_units"].clear()
    elif unavailable == "foreign":
        state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
            pl.lit(2).alias("owner_id")
        )
    else:
        state.tables["sp2_countries"] = state.tables["sp2_countries"].drop("gvt_type")
    assert order_blocker(state.tables, status("ready"))
    assert not execute_military_action(state, status("ready")).accepted


def test_marker_orders_use_selected_player_groups_and_the_server_owns_the_clock():
    state = deployed_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(9).alias("gvt_type")
    )
    frame = replace(
        ui_frame(target="2"),
        selected_region_id=999,
        selected_unit_id="1",
        context_unit_id="1",
        selected_unit_ids=frozenset(("2", "1")),
    )
    frame.ui.menu_item.return_value = False
    frame.ui.submenu.return_value = "map.status.fortify_group"
    maps = Mock()
    maps.inspected_country.return_value = None
    _context_actions(state, frame, maps, Mock(), Mock())
    frame.ui.text_disabled.assert_called_once_with("Group 1")
    assert all(
        call.kwargs["test_id"] == "map.merge_selected"
        for call in frame.ui.menu_item.call_args_list
    )
    maps.menu.assert_not_called()
    assert frame.ui.submenu.call_args.args[0] == "Change status"
    orders = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert [a.group_id for a in orders] == [1, 2]
    assert all(
        a.actor_country_id == 1 and a.action_type == "fortify_group" for a in orders
    )
    assert "readiness_days" not in state.tables["sp2_unit_groups"]
    for action in orders:
        assert execute_military_action(state, action).accepted
    assert state.tables["sp2_unit_groups"]["readiness_days"].to_list() == [6, 6, None]
