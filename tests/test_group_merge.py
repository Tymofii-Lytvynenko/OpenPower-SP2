"""SDK Earth Merge uses the clicked position, then the live arrival rosters."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.map_groups import move_selected
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from test_land_routes import graph_world, group
from test_map_groups import deployed_world
from test_player_movement import order
from test_sp2_pillars import ui_frame


def meeting(*, same_region=False):
    state = graph_world()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.Series("region_id", [1, 1 if same_region else 2, 3]),
        pl.Series(
            "longitude",
            [179.0, 179.25 if same_region else -178.75, 177.0],
            dtype=pl.Float32,
        ),
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [101, 102, 103],
            "group_id": [1, 2, 3],
            "owner_id": [1, 1, 2],
            "qty": [4, 7, 10],
            "training": [1, 2, 3],
            "design_id": [1, 1, 1],
            "hp": [19, 30, 50],
        }
    )
    return state


def merge(**changes):
    return replace(order(merge_with_group_id=2, target_region_id=0), **changes)


@pytest.mark.parametrize("region", [None, 3])
def test_clicked_marker_not_surface_or_inspected_country_supplies_target(region):
    state = deployed_world()
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="2",
        selected_unit_ids=frozenset(("2", "1")),
        context_unit_id="2",
        selected_region_id=region,
    )
    frame.ui.menu_item.return_value = True
    move_selected(state, frame)
    frame.ui.menu_item.assert_called_once_with("Merge", test_id="map.merge_selected")
    frame.net_client.send_action.assert_called_once_with(merge())
    frame.ui.close_popup.assert_not_called()


@pytest.mark.parametrize("marker", ["1", "3", "999", None])
def test_no_merge_into_self_foreign_or_stale_marker(marker):
    state = deployed_world()
    frame = replace(
        ui_frame(),
        selected_unit_id="1",
        context_unit_id=marker,
        selected_region_id=None,
    )
    move_selected(state, frame)
    frame.ui.menu_item.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_reassign_only_on_last_leg_preserving_individual_records():
    state = meeting()
    units = state.tables["sp2_units"]
    assert order_blocker(state.tables, merge()) is None
    assert execute_military_action(state, merge()).accepted
    assert group(state)["path_waypoints"] == [3, 2]
    assert group(state)["move_city_id"] is None
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 3 and group(state)["action_at_dest"] == 2
    assert state.tables["sp2_units"].equals(units)
    assert advance_group_movements(state, 1) == 1
    groups = state.tables["sp2_unit_groups"]
    assert groups["group_id"].to_list() == [2, 3]
    assert groups["unit_count"].to_list() == [2, 1]
    assert state.tables["sp2_units"].equals(
        units.with_columns(pl.Series("group_id", [2, 2, 3]))
    )


@pytest.mark.parametrize(
    "action",
    [
        merge(merge_with_group_id=3),
        merge(merge_with_group_id=1),
        merge(merge_with_group_id=999),
        merge(merge_with_group_id=True),
        merge(target_region_id=2),
        merge(action_type="cancel_move"),
        merge(travel_days=0.2),
    ],
)
def test_bad_reorder_cannot_damage_pending_merge(action):
    state = meeting()
    assert execute_military_action(state, merge()).accepted
    before = dict(state.tables)
    assert order_blocker(state.tables, action)
    assert not execute_military_action(state, action).accepted
    assert all(table.equals(state.tables[key]) for key, table in before.items())


@pytest.mark.parametrize("cancel", [False, True])
def test_replacement_clears_merge(cancel):
    state = meeting()
    assert execute_military_action(state, merge()).accepted
    action = order(action_type="cancel_move", target_region_id=0) if cancel else order()
    assert execute_military_action(state, action).accepted
    assert group(state)["action_at_dest"] == 0
    assert group(state)["merge_longitude"] is group(state)["merge_latitude"] is None
    advance_group_movements(state, 3)
    assert group(state)["longitude"] == (179 if cancel else -179)


@pytest.mark.parametrize(
    "change", ["position", "owner", "moving", "units", "foreign", "naval"]
)
def test_recheck_live_destination_on_arrival(change):
    state = meeting()
    assert execute_military_action(state, merge()).accepted
    advance_group_movements(state, 1)
    groups = state.tables["sp2_unit_groups"]
    units = state.tables["sp2_units"]
    if change == "position":
        groups = groups.with_columns(pl.Series("longitude", [177.0, -175.0, 177.0]))
    elif change == "owner":
        groups = groups.with_columns(pl.Series("owner_id", [1, 2, 2]))
    elif change == "moving":
        groups = groups.with_columns(
            pl.Series("status", [3, 3, 1]),
            pl.Series("move_days_remaining", [1.0, 4.0, 0.0]),
            pl.Series("path_waypoints", [[2], [3], []]),
        )
    elif change == "foreign":
        units = units.with_columns(pl.Series("owner_id", [1, 2, 2]))
    elif change == "naval":
        state.tables["sp2_unit_type_defs"] = state.tables[
            "sp2_unit_type_defs"
        ].with_columns(pl.lit(3).alias("category"))
    else:
        units = units.filter(pl.col("group_id") != 2)
    state.tables["sp2_unit_groups"] = groups
    state.tables["sp2_units"] = units
    advance_group_movements(state, 1)
    assert group(state)["longitude"] == -178.75
    assert group(state)["status"] == 1 and group(state)["action_at_dest"] == 0
    assert state.tables["sp2_units"].equals(units)


@pytest.mark.parametrize("reverse", [False, True])
def test_simultaneous_arrivals_keep_all_records_in_one_group(reverse):
    state = meeting()
    groups = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("owner_id", [1, 1, 1]),
        pl.Series("region_id", [1, 2, 1]),
        pl.Series("longitude", [179.0, -178.75, 179.0]),
    )
    state.tables["sp2_unit_groups"] = groups.reverse() if reverse else groups
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.lit(1).alias("owner_id")
    )
    for source in (3, 1):
        assert execute_military_action(state, merge(group_id=source)).accepted
    assert advance_group_movements(state, 2) == 4
    assert state.tables["sp2_unit_groups"].select("group_id", "unit_count").rows() == [
        (2, 3)
    ]
    assert state.tables["sp2_units"]["group_id"].to_list() == [2, 2, 2]


def test_local_merge_still_requires_connected_graph():
    state = meeting(same_region=True)
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.Series("longitude", [179.0, 100.0, 177.0])
    )
    assert not execute_military_action(state, merge()).accepted
    state.tables["sp2_unit_groups"] = groups
    assert execute_military_action(state, merge()).accepted
    assert group(state)["path_waypoints"] == [1]
    advance_group_movements(state, 1)
    assert state.tables["sp2_units"]["group_id"].to_list() == [2, 2, 3]
