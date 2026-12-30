"""Regression & persistence tests for SP2 temporal movement and GArena combat simulation."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.systems.sp2_combat import compute_unit_combat_power
from sp2.systems.sp2_military import (
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    SP2MilitaryAction,
    SP2MilitarySystem,
)
from src.shared.state import GameState


def _make_contested_war_state() -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {"id": [1, 2], "is_at_war": [True, True], "gvt_stability": [0.80, 0.80]}
            ),
            "sp2_territories": pl.DataFrame(
                {"id": [10, 20, 30], "country_id": [1, 2, 2], "military_owner_id": [1, 2, 2]}
            ),
            "sp2_wars": pl.DataFrame(
                {
                    "war_id": [1],
                    "master_attacking": [1],
                    "master_defending": [2],
                    "attacking_side": [[1]],
                    "defending_side": [[2]],
                    "is_active": [True],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 200],
                    "owner_id": [1, 2],
                    "region_id": [10, 20],
                    "move_region_id": [10, 20],
                    "status": [STATUS_READY, STATUS_FORTIFIED],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [501, 502],
                    "group_id": [100, 200],
                    "owner_id": [1, 2],
                    "qty": [80, 10],  # Strong Elite attacker vs small Recruit defender
                    "training": [3, 0],  # Elite (2.0x) vs Recruit (0.5x)
                    "design_id": [1, 1],
                }
            ),
        }
    )


def test_sdk_combat_power_modifiers() -> None:
    # SDK c_TrainingModifiers: 0.5, 1.0, 1.25, 2.0; c_GroupMilitaryStatusModifiers: Parked=0.25, Ready=1.0, Fortified=1.5
    p_rec_parked = compute_unit_combat_power(10, training=0, group_status=STATUS_PARKED, base_attack=10.0)
    p_reg_ready = compute_unit_combat_power(10, training=1, group_status=STATUS_READY, base_attack=10.0)
    p_elite_fort = compute_unit_combat_power(10, training=3, group_status=STATUS_FORTIFIED, base_attack=10.0)
    assert p_rec_parked == pytest.approx(12.5)
    assert p_reg_ready == pytest.approx(100.0)
    assert p_elite_fort == pytest.approx(300.0)


def test_temporal_movement_cancellation_contested_combat_and_capture() -> None:
    state = _make_contested_war_state()
    mil = SP2MilitarySystem(combat_seed=77)

    # 1. Order move (2.0 days travel) -> verify non-teleportation and partial progress
    state.current_actions = [
        SP2MilitaryAction(action_type="move_unit_group", actor_country_id=1, group_id=100, target_region_id=20, travel_days=2.0)
    ]
    mil.update(state, 1.0)
    g100 = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 100)
    assert int(g100["region_id"][0]) == 10
    assert int(g100["status"][0]) == STATUS_MOVING

    # Advance 1.0 day (halfway) -> still at region 10, 1.0 day remaining; region 20 NOT captured
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 1.0
    mil.update(state, 1.0)
    g100 = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 100)
    assert int(g100["region_id"][0]) == 10
    assert float(g100["move_days_remaining"][0]) == pytest.approx(1.0)
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 20)["military_owner_id"][0]) == 2

    # Test route cancellation restores READY cleanly
    state.current_actions = [SP2MilitaryAction(action_type="cancel_move", actor_country_id=1, group_id=100)]
    mil.update(state, 1.0)
    assert int(state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 100)["status"][0]) == STATUS_READY

    # 2. Re-order move (1.0 day) -> arrives at contested region 20 -> spawns GArena, resolves combat,
    #    eliminates defender, records casualties & combat news, applies -0.01 stability hit, captures region 20!
    state.current_actions = [
        SP2MilitaryAction(action_type="move_unit_group", actor_country_id=1, group_id=100, target_region_id=20, travel_days=1.0)
    ]
    mil.update(state, 1.0)
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 2.0
    mil.update(state, 1.0)

    arenas = state.tables["sp2_combat_arenas"]
    assert arenas.height == 1
    assert bool(arenas["is_active"][0]) is False
    assert int(arenas["winner_country_id"][0]) == 1
    assert int(arenas["casualties_defender"][0]) == 10
    # Stability hit (-0.01) applied to both belligerents when combat started
    assert float(state.tables["sp2_countries"]["gvt_stability"][0]) == pytest.approx(0.79)
    assert float(state.tables["sp2_countries"]["gvt_stability"][1]) == pytest.approx(0.79)
    # Defender unit 502 destroyed; region 20 now militarily owned by country 1
    assert state.tables["sp2_units"].filter(pl.col("unit_id") == 502).is_empty()
    assert 200 not in state.tables["sp2_unit_groups"]["group_id"]
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 20)["military_owner_id"][0]) == 1
    assert len(state.globals["sp2_combat_news"]) == 1


def test_retreat_and_save_load_checkpoint_during_movement_and_combat() -> None:
    # Retreat: defender withdraws from active arena -> arena terminates -> attacker captures territory
    state = _make_contested_war_state()
    # Make defender strong enough to survive round 1 so arena stays active
    state.update_table(
        "sp2_units",
        pl.DataFrame(
            {
                "unit_id": [501, 502],
                "group_id": [100, 200],
                "owner_id": [1, 2],
                "qty": [20, 20],
                "training": [1, 1],
                "design_id": [1, 1],
            }
        ),
    )
    mil = SP2MilitarySystem(combat_seed=123)
    state.current_actions = [
        SP2MilitaryAction(action_type="move_unit_group", actor_country_id=1, group_id=100, target_region_id=20, travel_days=1.0)
    ]
    mil.update(state, 1.0)
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 1.0
    mil.update(state, 1.0)
    assert bool(state.tables["sp2_combat_arenas"]["is_active"][0]) is True

    # Checkpoint mid-combat and restore into a fresh SP2MilitarySystem
    ckpt = mil.export_persistent_state()
    mil_restored = SP2MilitarySystem(combat_seed=999)
    mil_restored.import_persistent_state(ckpt)
    assert mil_restored.last_military_day == pytest.approx(1.0)

    # Defender retreats to region 30 -> arena ends and country 1 captures region 20
    state.current_actions = [
        SP2MilitaryAction(action_type="retreat_group", actor_country_id=2, group_id=200, target_region_id=30)
    ]
    mil_restored.update(state, 1.0)
    assert bool(state.tables["sp2_combat_arenas"]["is_active"][0]) is False
    assert int(state.tables["sp2_combat_arenas"]["winner_country_id"][0]) == 1
    assert int(state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 200)["region_id"][0]) == 30
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 20)["military_owner_id"][0]) == 1
