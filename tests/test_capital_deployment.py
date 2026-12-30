"""Reserve deployment through the same military command as the native UI."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military import (
    STATUS_READY,
    SP2MilitaryAction,
    execute_military_action,
)
from test_military_programs import world
from test_sp2_pillars import military_windows, ui_frame


def reserve_world():
    state = world()
    # Design 2 in the commerce fixture is a ship, unsuitable for a land merge.
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.when(pl.col("group_id") == 2).then(1).otherwise(pl.col("design_id")).alias("design_id")
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("capital_id", [22, 24])
    )
    state.tables["sp2_cities"] = pl.DataFrame(
        {"id": [22], "region_id": [2], "longitude": [16.25], "latitude": [18.0]}
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.col("country_id").alias("military_owner_id")
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [10, 0, 0]),
        pl.Series("region_id", [0, 2, 3]),
        pl.Series("longitude", [0.0, 16.25, 8.0]),
        pl.Series("latitude", [0.0, 18.0, 6.0]),
    )
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [1, 3]})
    state.time.total_minutes = 360
    return state


def test_deployment_from_reserve_and_merge():
    state = reserve_world()
    frame = ui_frame(click="unit_reserves.deploy_capital", unit_click="unit_reserves.row.1")
    military_windows()["UNIT_RESERVES"].render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert order.action_type == "deploy_capital" and order.unit_id == 1
    assert order_blocker(state.tables, order) is None
    assert execute_military_action(state, order).accepted
    assert not execute_military_action(state, order).accepted
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [3]
    assert state.tables["sp2_unit_groups"].select(
        "group_id", "status", "region_id", "deploy_due_day"
    ).row(-1) == (4, 4, 2, 1.25)
    assert state.tables["sp2_unit_groups"]["unit_count"][0] == 0
    assert state.tables["sp2_units"]["group_id"][0] == 4
    assert not execute_military_action(
        state, replace(order, action_type="cancel_move", group_id=4)
    ).accepted
    finish_deployments(state, 1.24, STATUS_READY)
    assert state.tables["sp2_units"]["group_id"][0] == 4
    finish_deployments(state, 1.25, STATUS_READY)
    assert state.tables["sp2_units"]["group_id"][0] == 2
    assert state.tables["sp2_unit_groups"]["unit_count"].to_list() == [0, 2, 1]


@pytest.mark.parametrize("lost", [False, True])
def test_deployment_without_matching_group_or_after_loss(lost):
    state = reserve_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(5.0).alias("longitude")
    )
    order = SP2MilitaryAction(
        player_id="me", actor_country_id=1, action_type="deploy_capital", unit_id=1
    )
    assert execute_military_action(state, order).accepted
    if lost:
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.lit(2).alias("military_owner_id")
        )
    finish_deployments(state, 2.0, STATUS_READY)
    assert state.tables["sp2_units"]["group_id"][0] == (1 if lost else 4)
    if not lost:
        assert state.tables["sp2_unit_groups"]["status"][-1] == STATUS_READY


def test_invalid_deployments_are_atomic():
    state = reserve_world()
    order = SP2MilitaryAction(
        player_id="me", actor_country_id=1, action_type="deploy_capital", unit_id=1
    )
    before = dict(state.tables)
    for bad in [
        replace(order, actor_country_id=2),
        replace(order, target_region_id=2),
        replace(order, unit_id=3),
        replace(order, unit_id=2),
    ]:
        assert not execute_military_action(state, bad).accepted
    state.tables["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    assert not execute_military_action(state, order).accepted
    assert all(frame.equals(state.tables[name]) for name, frame in before.items())


@pytest.mark.parametrize(
    "invalid",
    ["occupied", "naval", "strategic", "foreign_group", "missing_coordinates"],
)
def test_capital_rechecks_control_type_and_group_ownership(invalid):
    state = reserve_world()
    tables = state.tables
    if invalid == "occupied":
        tables["sp2_territories"] = tables["sp2_territories"].with_columns(
            pl.lit(2).alias("military_owner_id")
        )
    elif invalid == "foreign_group":
        tables["sp2_unit_groups"] = tables["sp2_unit_groups"].with_columns(
            pl.lit(2).alias("owner_id")
        )
    elif invalid == "missing_coordinates":
        tables["sp2_cities"] = tables["sp2_cities"].drop("latitude")
    else:
        tables["sp2_unit_type_defs"] = tables["sp2_unit_type_defs"].with_columns(
            pl.lit(3 if invalid == "naval" else 4).alias("category")
        )
    order = SP2MilitaryAction(
        player_id="me", actor_country_id=1, action_type="deploy_capital", unit_id=1
    )
    assert order_blocker(tables, order)
    assert not execute_military_action(state, order).accepted
    assert state.tables["sp2_units"]["group_id"][0] == 1
