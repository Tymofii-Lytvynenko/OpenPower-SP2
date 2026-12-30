"""Regression tests for SDK-verified SP2 covert operations, cell decoding, security, and persistence."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_covert import (
    CELL_CREATION_COST,
    CELL_STATE_ACTIVE,
    CELL_STATE_DORMANT,
    CELL_STATE_IN_CREATION,
    CELL_STATE_READY_TO_EXECUTE,
    COMPLEXITY_HIGH,
    COMPLEXITY_LOW,
    COMPLEXITY_MEDIUM,
    MISSION_COUP_ETAT,
    MISSION_ESPIONAGE,
    MISSION_RELATION_LOSS,
    MISSION_SABOTAGE,
    MISSION_SOCIAL_UPHEAVAL,
    MISSION_STABILITY_CHANGE,
    TRAINING_ELITE,
    TRAINING_RECRUIT,
    TRAINING_REGULAR,
    SP2CovertAction,
    SP2CovertSystem,
    cell_upkeep_fee,
    compute_chance_of_knowing_attacker,
    compute_mission_success_rate,
    compute_national_security,
)
from src.shared.state import GameState

from sp2_importer.country_save_decoder import parse_countries
from sp2_importer.save_importer import (
    parse_cities,
    parse_regions,
    parse_unit_designs,
    parse_unit_groups,
)


def _covert_state() -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "monetary_supply_amount": [10_000_000_000.0, 10_000_000_000.0, 10_000_000_000.0],
                    "gvt_stability": [0.8, 0.8, 0.8],
                    "gvt_approval": [0.8, 0.8, 0.8],
                    "population_level": [2, 2, 2],
                    "budget_expense_security": [0.0, 0.0, 0.0],
                    "national_security": [0.0, 0.0, 0.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "res_0_prod": [1000.0, 1000.0],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [50.0, 50.0, 50.0],
                }
            ),
        },
        globals={"sp2_game_time_days": 0.0},
    )


def test_sdk_covert_upkeep_national_security_and_success_formulas() -> None:
    """Verify exact SDK UpkeepFee, FindNationalSecurity, FindCovertOpsSuccessRate, and knowing chance."""
    # Exact SDK UpkeepFee ($10M base * training_mod * dormant_mod)
    assert cell_upkeep_fee(TRAINING_RECRUIT, CELL_STATE_ACTIVE) == pytest.approx(7_500_000.0)
    assert cell_upkeep_fee(TRAINING_RECRUIT, CELL_STATE_DORMANT) == pytest.approx(3_750_000.0)
    assert cell_upkeep_fee(TRAINING_ELITE, CELL_STATE_ACTIVE) == pytest.approx(100_000_000.0)

    # Exact SDK FindNationalSecurity (sp2_data_control_layer.cpp L6871-6890)
    assert compute_national_security(0, 2, 1.0) == 0.0
    s1 = (0.95 * 1.0) / 3.0
    s2 = s1 + (1.0 * (0.95 - s1)) / 3.0
    assert compute_national_security(1, 2, 1.0) == pytest.approx(s1)
    assert compute_national_security(2, 2, 1.0) == pytest.approx(s2)

    # Exact SDK FindCovertOpsSuccessRate & 0.80 cap
    assert compute_mission_success_rate(COMPLEXITY_LOW, TRAINING_ELITE, MISSION_ESPIONAGE, 0.0) == pytest.approx(0.80)
    # Framing penalty (0.25x) & CoupEtat stability resistance
    coup_rate = compute_mission_success_rate(COMPLEXITY_MEDIUM, TRAINING_REGULAR, MISSION_COUP_ETAT, 0.2, 0.5, is_framing=True)
    assert coup_rate == pytest.approx(1.0 * 0.25 * 1.0 * 0.5 * 0.8 * 0.5)
    # Self-target special cases (0.80 normal, 0.40 framing)
    assert compute_mission_success_rate(COMPLEXITY_HIGH, TRAINING_RECRUIT, MISSION_SABOTAGE, 0.9, is_self_target=True) == pytest.approx(0.80)
    assert compute_mission_success_rate(COMPLEXITY_HIGH, TRAINING_RECRUIT, MISSION_SABOTAGE, 0.9, is_self_target=True, is_framing=True) == pytest.approx(0.40)

    # Knowing attacker probability (clamped >= 0)
    assert compute_chance_of_knowing_attacker(MISSION_SABOTAGE, 0.8, TRAINING_RECRUIT) == pytest.approx(1.0 * (0.8 * 0.75 - 0.5 * 0.2))


def test_covert_cell_lifecycle_training_deployment_mission_and_checkpoint() -> None:
    """Verify full cell creation -> active -> train -> deploy -> prepare -> checkpoint -> execute lifecycle."""
    state = _covert_state()
    sys = SP2CovertSystem(covert_seed=42)

    # A recruit incurs only the base setup charge.
    state.current_actions = [SP2CovertAction(action_type="create_cell", actor_country_id=1, cell_name="Alpha")]
    sys.update(state, 1.0)
    res = state.globals["sp2_covert_action_results"][0]
    assert res["accepted"] is True
    cid = int(res["cell_id"])
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["monetary_supply_amount"][0]) == pytest.approx(
        10_000_000_000.0 - CELL_CREATION_COST
    )
    assert int(state.tables["sp2_covert_cells"]["actual_status"][0]) == CELL_STATE_IN_CREATION

    # The first settlement spans the recruit's entire creation period.
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 60.0
    sys.update(state, 1.0)
    assert int(state.tables["sp2_covert_cells"]["actual_status"][0]) == CELL_STATE_ACTIVE
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["national_security"][0]) > 0.0
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["budget_expense_security"][0]) == pytest.approx(7_500_000.0)

    # 2. Train Recruit -> Regular (120d)
    state.current_actions = [SP2CovertAction(action_type="train_cell", actor_country_id=1, cell_id=cid)]
    sys.update(state, 1.0)
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 180.0
    sys.update(state, 1.0)
    assert int(state.tables["sp2_covert_cells"]["training"][0]) == TRAINING_REGULAR
    assert int(state.tables["sp2_covert_cells"]["actual_status"][0]) == CELL_STATE_ACTIVE

    # 3. Deploy to country 2 (40d InTransit) -> Active in country 2
    state.current_actions = [SP2CovertAction(action_type="deploy_cell", actor_country_id=1, cell_id=cid, target_country_id=2)]
    sys.update(state, 1.0)
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 220.0
    sys.update(state, 1.0)
    assert int(state.tables["sp2_covert_cells"]["assigned_country"][0]) == 2
    assert int(state.tables["sp2_covert_cells"]["actual_status"][0]) == CELL_STATE_ACTIVE

    # 4. Prepare SocialUpheaval mission (Low complexity, $50M, 60d) -> checkpoint mid-prep -> ReadyToExecute
    state.current_actions = [
        SP2CovertAction(
            action_type="prepare_mission",
            actor_country_id=1,
            cell_id=cid,
            mission_type=MISSION_SOCIAL_UPHEAVAL,
            mission_complexity=COMPLEXITY_LOW,
            country_to_frame=3,
        )
    ]
    sys.update(state, 1.0)
    ckpt = sys.export_persistent_state()
    sys_restored = SP2CovertSystem(covert_seed=999)
    sys_restored.import_persistent_state(ckpt)

    state.current_actions = []
    state.globals["sp2_game_time_days"] = 280.0
    sys_restored.update(state, 1.0)
    assert int(state.tables["sp2_covert_cells"]["actual_status"][0]) == CELL_STATE_READY_TO_EXECUTE

    # 5. Execute mission -> verify news & state effects (either stability drop or relation loss)
    state.current_actions = [SP2CovertAction(action_type="execute_mission", actor_country_id=1, cell_id=cid)]
    sys_restored.update(state, 1.0)
    exec_res = state.globals["sp2_covert_action_results"][0]
    assert exec_res["accepted"] is True
    assert len(state.globals["sp2_covert_news"]) == 1
    if exec_res["mission_succeeded"]:
        new_stab = float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["gvt_stability"][0])
        assert new_stab == pytest.approx(0.8 + MISSION_STABILITY_CHANGE[MISSION_SOCIAL_UPHEAVAL] * 0.25)
    else:
        rel12 = float(state.tables["sp2_relations"].filter((pl.col("country_a") == 1) & (pl.col("country_b") == 2))["relation"][0])
        assert rel12 == pytest.approx(50.0 - MISSION_RELATION_LOSS[MISSION_SOCIAL_UPHEAVAL])


def test_real_save_covert_cells_decoding_846_cells() -> None:
    """Verify all 846 GCovertActionCell records decode cleanly from local SP2 saves if present."""
    day0_path = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save\usa_day0.gss")
    if not day0_path.is_file():
        pytest.skip("Local usa_day0.gss not present")
    raw = day0_path.read_bytes()
    _, e1, gc = parse_unit_designs(raw, 181, 1022)
    ug = parse_unit_groups(raw, e1 + 4, gc)
    _, ce, nr = parse_cities(raw, ug.end_offset + 4, ug.next_city_count)
    _, re, nc = parse_regions(raw, ce + 4, nr)
    countries, _ = parse_countries(raw, re + 4, nc)
    cells = [cell for c in countries for cell in c.covert_cells]
    assert len(cells) == 846
    assert cells[0].cell_id == 11559
    assert cells[0].owner_id == 1
    assert cells[0].actual_state == CELL_STATE_ACTIVE
