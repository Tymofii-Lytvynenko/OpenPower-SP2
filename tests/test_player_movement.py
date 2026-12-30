"""Player movement uses the same validated command path as the military UI."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import ORDER_TYPES, order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from test_military_programs import world


def order(**changes):
    return replace(
        SP2MilitaryAction(
            player_id="me",
            actor_country_id=1,
            action_type="move_unit_group",
            group_id=1,
            target_region_id=2,
        ),
        **changes,
    )


def test_player_move_and_stop_are_routed_and_advance_authoritatively():
    state = world()
    move = order()
    assert {"move_unit_group", "cancel_move"}.issubset(ORDER_TYPES)
    assert order_blocker(state.tables, move) is None
    assert execute_military_action(state, move).accepted
    group = (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 1)
        .row(0, named=True)
    )
    assert group["region_id"] == 1 and group["status"] == 3
    stop = order(action_type="cancel_move", target_region_id=0)
    assert order_blocker(state.tables, stop) is None
    assert execute_military_action(state, stop).accepted
    assert order_blocker(state.tables, stop)
    assert execute_military_action(state, move).accepted
    assert advance_group_movements(state, 1.0) == 1
    group = (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 1)
        .row(0, named=True)
    )
    assert group["region_id"] == 2 and group["status"] == 1


def test_move_preserves_roster_order_and_unrelated_columns():
    state = world()
    before = state.tables["sp2_unit_groups"][[1, 0, 2]].with_columns(
        pl.Series("legacy_marker", [12, None, -1], dtype=pl.Int16),
    )
    state.tables["sp2_unit_groups"] = before
    assert execute_military_action(state, order()).accepted
    after = state.tables["sp2_unit_groups"]
    assert after["group_id"].equals(before["group_id"])
    assert after["legacy_marker"].equals(before["legacy_marker"])
    other = pl.col("group_id") != 1
    assert after.select(before.columns).filter(other).equals(before.filter(other))
    assert after["path_waypoints"][1].to_list() == [2]


@pytest.mark.parametrize(
    "change",
    [
        {"group_id": 3},
        {"target_region_id": 3},
        {"target_region_id": 999},
        {"target_region_id": 1},
        {"travel_days": 0.01},
    ],
)
def test_denied_orders_leave_world_unchanged(change):
    state = world()
    before = state.tables["sp2_unit_groups"].clone()
    assert order_blocker(state.tables, order(**change))
    assert state.tables["sp2_unit_groups"].equals(before)


@pytest.mark.parametrize("status", [4, 5, 10])
def test_non_deployed_or_fighting_group_cannot_move(status):
    state = world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(status).alias("status")
    )
    assert order_blocker(state.tables, order())
    assert not execute_military_action(state, order()).accepted


def positioned_world():
    state = world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(179.0, dtype=pl.Float32).alias("longitude"),
        pl.lit(0.0, dtype=pl.Float32).alias("latitude"),
        pl.lit(0, dtype=pl.Int32).alias("waypoint_count"),
    )
    state.tables["sp2_cities"] = pl.DataFrame(
        {
            "id": [10, 11],
            "region_id": [2, 2],
            "longitude": [-179.0, 160.0],
            "latitude": [0.0, 0.0],
        }
    )
    state.tables["sp2_regions"] = pl.DataFrame(
        {
            "id": [2, 2],
            "node_index": [9, 3],
            "longitude": [22.0, 21.0],
            "latitude": [4.0, 5.0],
        }
    )
    return state


def test_arrival_uses_nearest_city_and_keeps_dtype_and_waypoint_count():
    state = positioned_world()
    schema = state.tables["sp2_unit_groups"].schema
    assert execute_military_action(state, order()).accepted
    before = state.tables["sp2_unit_groups"]
    assert before["waypoint_count"][0] == 1 and before["longitude"][0] == 179
    assert advance_group_movements(state, 0.5) == 0
    assert state.tables["sp2_unit_groups"]["longitude"][0] == 179
    assert advance_group_movements(state, 0.5) == 1
    result = state.tables["sp2_unit_groups"]
    assert result["longitude"][0] == -179 and result["latitude"][0] == 0
    assert result["waypoint_count"][0] == 0
    assert all(result.schema[k] == dtype for k, dtype in schema.items())
    assert result.select(schema.names()).row(1) == before.select(schema.names()).row(1)


def test_cityless_region_uses_first_graph_node():
    state = positioned_world()
    state.tables["sp2_cities"] = state.tables["sp2_cities"].head(0)
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 1) == 1
    group = state.tables["sp2_unit_groups"].row(0, named=True)
    assert (group["longitude"], group["latitude"]) == (21, 5)


@pytest.mark.parametrize(
    "missing",
    ["regions", "cities", "duplicate_node", "invalid_city", "duplicate_territory"],
)
def test_invalid_destination_cancels_without_moving(missing):
    state = positioned_world()
    assert execute_military_action(state, order()).accepted
    if missing == "regions":
        state.tables["sp2_cities"] = state.tables["sp2_cities"].head(0)
        state.tables.pop("sp2_regions")
    if missing == "cities":
        state.tables.pop("sp2_cities")
    if missing == "duplicate_node":
        state.tables["sp2_cities"] = state.tables["sp2_cities"].head(0)
        state.tables["sp2_regions"] = pl.concat(
            [state.tables["sp2_regions"], state.tables["sp2_regions"].tail(1)]
        )
    if missing == "invalid_city":
        state.tables["sp2_cities"] = state.tables["sp2_cities"].with_columns(
            pl.lit(float("nan")).alias("longitude")
        )
    if missing == "duplicate_territory":
        territories = state.tables["sp2_territories"]
        state.tables["sp2_territories"] = pl.concat(
            [territories, territories.filter(pl.col("id") == 2)]
        )
    assert advance_group_movements(state, 1) == 0
    group = state.tables["sp2_unit_groups"].row(0, named=True)
    assert (group["region_id"], group["longitude"], group["latitude"]) == (1, 179, 0)
    assert (group["status"], group["waypoint_count"], group["move_region_id"]) == (
        1,
        0,
        1,
    )


def test_direct_order_rejects_duplicate_group_and_cancel_clears_count():
    from sp2.systems.sp2_movement import cancel_group_movement, order_group_movement

    state = positioned_world()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = pl.concat([groups, groups.head(1)])
    assert not order_group_movement(state, 1, 1, 2)[0]
    state.tables["sp2_unit_groups"] = groups
    assert order_group_movement(state, 1, 1, 2)[0]
    assert cancel_group_movement(state, 1, 1)[0]
    assert state.tables["sp2_unit_groups"]["waypoint_count"][0] == 0


def test_custom_access_check_runs_for_each_waypoint_in_order():
    from sp2.systems.sp2_movement import order_group_movement

    state = world()
    before = state.tables["sp2_unit_groups"]
    checked = []

    def check(actor, owner, treaties, wars):
        checked.append((actor, owner))
        return len(checked) == 1, False

    result = order_group_movement(state, 1, 1, 2, route_waypoints=(2, 2), can_enter_fn=check)
    assert checked == [(1, 1), (1, 1)]
    assert result == (False, "Military access denied for region 2")
    assert state.tables["sp2_unit_groups"].equals(before)


def test_access_revoked_before_arrival_preserves_position():
    state = positioned_world()
    assert execute_military_action(state, order()).accepted
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("id") == 2)
        .then(2)
        .otherwise(pl.col("country_id"))
        .alias("country_id")
    )
    assert advance_group_movements(state, 1) == 0
    group = state.tables["sp2_unit_groups"].row(0, named=True)
    assert (
        group["region_id"],
        group["longitude"],
        group["waypoint_count"],
        group["status"],
    ) == (1, 179, 0, 1)


def test_missing_one_coordinate_revokes_instead_of_teleporting():
    state = positioned_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].drop("latitude")
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 1) == 0
    assert state.tables["sp2_unit_groups"]["region_id"][0] == 1


def test_direct_foreign_actor_and_invalid_duration_rejected():
    from sp2.systems.sp2_movement import order_group_movement

    state = positioned_world()
    before = state.tables["sp2_unit_groups"]
    assert not order_group_movement(state, 2, 1, 2)[0]
    assert not order_group_movement(state, 1, 1, 2, travel_days=float("nan"))[0]
    assert state.tables["sp2_unit_groups"].equals(before)


def test_idle_movement_preserves_snapshot_after_schema_upgrade():
    state = world()
    assert advance_group_movements(state, 1) == 0
    groups = state.tables["sp2_unit_groups"]
    assert "path_waypoints" in groups
    assert advance_group_movements(state, 1) == 0
    assert state.tables["sp2_unit_groups"] is groups


def test_reinforcement_uses_arriving_group_when_owner_already_fighting(monkeypatch):
    from unittest.mock import Mock

    from sp2.systems import sp2_movement
    from sp2.systems.sp2_combat import create_combat_arena

    state = world()
    state.tables["sp2_wars"] = pl.DataFrame(
        {"attacking_side": [[1]], "defending_side": [[2]], "is_active": [True]}
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("region_id", [3, 1, 3])
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {"group_id": [1, 2, 3], "owner_id": [1, 1, 2], "qty": [1, 2, 3], "design_id": [1, 1, 1]}
    )
    arena = create_combat_arena(state, 3, 1, 2)
    join = Mock(wraps=sp2_movement.join_combat_arena)
    monkeypatch.setattr(sp2_movement, "join_combat_arena", join)
    assert execute_military_action(state, order(group_id=2, target_region_id=3)).accepted
    assert advance_group_movements(state, 1) == 1
    join.assert_called_once_with(state, arena, 2, 1, is_naval_group=False)
