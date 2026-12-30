"""Foreign decisions use the same cell orders as the interactive session."""

import polars as pl
import pytest
from sp2.cell_effects import MILITARY, MISSION_ESPIONAGE
from sp2.cell_review import rivals
from sp2.research_orders import BRANCHES, METRICS, allocation_keys
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_DORMANT,
    CELL_STATE_GETTING_READY,
    CELL_STATE_IN_TRANSIT,
    CELL_STATE_PREPARING_MISSION,
    CELL_STATE_READY_TO_EXECUTE,
    MISSION_COSTS,
    SP2CovertSystem,
)
from test_sp2_covert_operations import _covert_state


def _world():
    state = _covert_state()
    principal = "ai_fiscal_2"
    state.globals.update(
        sp2_foreign_management=True,
        sp2_player_id="local",
        sp2_player_country_id=1,
        sp2_controller_countries={"local": 1, principal: 2},
        sp2_controllers={principal: {"config": {
            "country_id": 2, "player_id": principal, "objective": "pilot",
        }}},
        sp2_scheduled_countries=[(1, 1.0), (2, 1.0), (3, 1.0)],
        sp2_covert_news=[{"owner_id": 1}],
    )
    tables = state.tables
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(True).alias("activated"))
    tables["sp2_relations"] = tables["sp2_relations"].with_columns(
        pl.Series("relation", [-95.0, 0.0, -61.0])
    )
    tables["sp2_country_research"] = pl.DataFrame({
        "id": [1, 2, 3],
        **{f"max_{branch}_{metric.lower()}": [2.0, 0.0, 1.0] for branch in BRANCHES for metric in METRICS},
    })
    tables["sp2_covert_cells"] = pl.DataFrame({
        "cell_id": [10, 20, 21, 30], "owner_id": [1, 2, 2, 3],
        "actual_status": [CELL_STATE_DORMANT, CELL_STATE_ACTIVE, CELL_STATE_ACTIVE, CELL_STATE_DORMANT],
        "assigned_country": [1, 2, 2, 3], "training": [0, 1000, 0, 0],
    })
    return state


def _advance(system, state, day):
    state.time.total_minutes = 1440 * day
    state.globals["sp2_game_time_days"] = day
    system.update(state, 1.0)
    return state.tables["sp2_covert_cells"]["actual_status"].to_list()


def test_foreign_orders_charge_once_and_keep_the_players_receipts():
    state = _world()
    system = SP2CovertSystem(covert_seed=1)
    assert _advance(system, state, 1) == [2, CELL_STATE_IN_TRANSIT, 4, 2]
    assert state.tables["sp2_covert_cells"]["assigned_country"].to_list() == [1, 3, 2, 3]
    assert _advance(system, state, 40)[1:3] == [CELL_STATE_IN_TRANSIT, 4]
    assert _advance(system, state, 41)[1] == CELL_STATE_PREPARING_MISSION
    assert _advance(system, state, 100)[1] == CELL_STATE_PREPARING_MISSION
    assert _advance(system, state, 101) == [2, CELL_STATE_ACTIVE, 4, 2]
    assert system.total_covert_actions == 3
    assert state.tables["sp2_countries"]["monetary_supply_amount"][1] == 1e10 - MISSION_COSTS[MISSION_ESPIONAGE]
    research = state.tables["sp2_country_research"]
    assert any(research[key.replace("expense_", "max_")][1] == 1 for b in BRANCHES for key in allocation_keys(b))
    assert state.globals["sp2_covert_news"] == [{"owner_id": 1}]
    assert not state.globals["sp2_covert_action_results"]
    assert "sp2_cell_order_rng" not in state.globals


def test_sdk_scan_uses_strict_boundary_and_ascending_ids_even_for_reversed_pairs():
    state = _world()
    pairs = state.tables["sp2_relations"]
    for frame in (pairs, pairs.reverse().rename({"country_a": "country_b", "country_b": "country_a"})):
        state.tables["sp2_relations"] = frame
        assert rivals(state, {1, 2, 3}) == {1: 2, 2: 3, 3: 2}
    state.tables["sp2_relations"] = pairs.with_columns(pl.Series("relation", [-60.0, -100.0, float("nan")]))
    assert rivals(state, {2}) == {}


@pytest.mark.parametrize("reason", [
    "disabled", "no grant", "no player", "wrong objective", "paused", "future", "inactive",
    "invalid pair", "no research", "incomplete", "no advantage", "high defense", "no treasury",
])
def test_no_foreign_initiative_without_eligibility(reason):
    state = _world()
    data, tables = state.globals, state.tables
    match reason:
        case "disabled":
            data["sp2_foreign_management"] = False
        case "no grant":
            del data["sp2_controller_countries"]["ai_fiscal_2"]
        case "no player":
            del data["sp2_player_country_id"]
        case "wrong objective":
            data["sp2_controllers"]["ai_fiscal_2"]["config"]["objective"] = "manual"
        case "paused":
            state.time.is_paused = True
        case "future":
            data["sp2_scheduled_countries"] = [(2, 2.0)]
        case "inactive":
            tables["sp2_countries"] = tables["sp2_countries"].with_columns((pl.col("id") != 2).alias("activated"))
        case "invalid pair":
            pairs = tables["sp2_relations"]
            tables["sp2_relations"] = pl.concat([pairs, pairs.tail(1)])
        case "no research":
            del tables["sp2_country_research"]
        case "incomplete":
            tables["sp2_country_research"] = tables["sp2_country_research"].drop("max_nuclear_sensors")
        case "no advantage":
            tables["sp2_country_research"] = tables["sp2_country_research"].with_columns(pl.exclude("id") * 0.0)
        case "high defense":
            tables["sp2_covert_cells"] = tables["sp2_covert_cells"].with_columns(
                pl.lit(CELL_STATE_ACTIVE).alias("actual_status"), pl.lit(10000).alias("training"),
            )
            tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(1).alias("population_level"))
        case "no treasury":
            tables["sp2_countries"] = tables["sp2_countries"].drop("monetary_supply_amount")
    system = SP2CovertSystem()
    _advance(system, state, 1)
    assert system.total_covert_actions == 0
    assert state.tables["sp2_covert_cells"]["assigned_country"].to_list() == [1, 2, 2, 3]


def test_only_sleeping_home_cells_wake():
    state = _world()
    cells = state.tables["sp2_covert_cells"]
    state.tables["sp2_covert_cells"] = cells.with_columns(
        pl.Series("actual_status", [2, 2, 2, 2]), pl.Series("assigned_country", [1, 2, 3, 3]),
    )
    system = SP2CovertSystem()
    assert _advance(system, state, 1) == [2, CELL_STATE_GETTING_READY, 2, 2]
    assert _advance(system, state, 29) == [2, CELL_STATE_IN_TRANSIT, 2, 2]


@pytest.mark.parametrize("missing", ["mission", "effect"])
def test_rejected_ready_order_preserves_rng_and_player_news(missing):
    state = _world()
    system = SP2CovertSystem(covert_seed=1)
    _advance(system, state, 1)
    _advance(system, state, 41)
    cells = state.tables["sp2_covert_cells"]
    assert cells["target_sector"][1] == MILITARY
    if missing == "mission":
        state.tables["sp2_covert_cells"] = cells.drop("country_frame")
    else:
        del state.tables["sp2_country_research"]
    before = system.covert_rng.export_state()
    assert _advance(system, state, 101)[1] == CELL_STATE_READY_TO_EXECUTE
    assert system.covert_rng.export_state() == before
    assert system.total_covert_actions == 2
    assert state.globals["sp2_covert_news"] == [{"owner_id": 1}]
