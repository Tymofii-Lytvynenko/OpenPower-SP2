import polars as pl
import pytest
from sp2.systems.sp2_combat import (
    create_combat_arena,
    join_combat_arena,
    resolve_combat_rounds,
    training_and_status_modifier,
)
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_DEPLOYING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    STATUS_READY_TO_DEPLOY,
)
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from test_sp2_combat_and_movement import _make_contested_war_state


def test_sdk_status_values_and_combat_modifiers():
    assert (
        STATUS_PARKED,
        STATUS_READY,
        STATUS_FORTIFIED,
        STATUS_MOVING,
        STATUS_DEPLOYING,
        STATUS_ATTACKING,
        STATUS_READY_TO_DEPLOY,
    ) == (0, 1, 2, 3, 4, 5, 10)
    assert training_and_status_modifier(1, 1) == 1.0
    assert training_and_status_modifier(1, 2) == 1.5


@pytest.mark.parametrize("status", [4, 6, 7, 8, 9, 10])
def test_noncombatant_does_not_trigger_arena_or_join(status):
    state = _make_contested_war_state()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 200)
        .then(status)
        .otherwise(pl.col("status"))
        .alias("status")
    )
    assert order_group_movement(state, 1, 100, 20)[0]
    assert advance_group_movements(state, 1) == 1
    assert state.tables.get("sp2_combat_arenas") is None
    arena = create_combat_arena(state, 20, 1, 2)
    assert not join_combat_arena(state, arena, 200, 2)[0]


@pytest.mark.parametrize("status", [4, 6, 7, 8, 9, 10])
def test_noncombatant_never_takes_or_deals_damage(status):
    state = _make_contested_war_state()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 100)
        .then(20)
        .otherwise(pl.col("region_id"))
        .alias("region_id"),
        pl.when(pl.col("group_id") == 200)
        .then(status)
        .otherwise(pl.col("status"))
        .alias("status"),
    )
    create_combat_arena(state, 20, 1, 2)
    before = state.tables["sp2_units"]
    assert resolve_combat_rounds(state) == 0
    assert state.tables["sp2_units"].equals(before)


def test_deployment_with_deadline_cannot_join_despite_combat_status():
    state = _make_contested_war_state()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.when(pl.col("group_id") == 100)
        .then(20)
        .otherwise(pl.col("region_id"))
        .alias("region_id"),
        pl.when(pl.col("group_id") == 100)
        .then(5.0)
        .otherwise(0.0)
        .alias("deploy_due_day"),
    )
    arena = create_combat_arena(state, 20, 1, 2)
    assert not join_combat_arena(state, arena, 100, 1)[0]


def test_fighting_arrival_uses_sdk_attacking_status():
    state = _make_contested_war_state()
    assert order_group_movement(state, 1, 100, 20)[0]
    assert advance_group_movements(state, 1) == 1
    group = (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 100)
        .row(0, named=True)
    )
    assert group["status"] == 5
    assert state.tables["sp2_combat_arenas"]["is_active"].item()


def test_attacking_unit_cannot_be_trained_or_listed():
    from sp2.systems.sp2_production_and_market import (
        order_unit_training,
        toggle_sell_unit,
    )
    from test_sp2_production_research_market import _base_military_state

    state = _base_military_state()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {"group_id": [100], "owner_id": [1], "region_id": [10], "status": [5]}
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [50],
            "owner_id": [1],
            "group_id": [100],
            "design_id": [2],
            "qty": [10],
            "training": [1],
        }
    )
    assert not order_unit_training(state, 1, 50)[0]
    assert not toggle_sell_unit(state, 1, 50)[0]
