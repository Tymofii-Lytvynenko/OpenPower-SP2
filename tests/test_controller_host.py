"""Controller save and dispatch against a small closed synthetic economy."""

from pathlib import Path

import polars as pl
from sp2.registration import contribute
from src.engine.simulator import Engine
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from src.shared.state import GameState


def engine():
    runtime = Engine(dev_mode=True)
    runtime.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    return runtime


def scenario():
    return GameState(
        tables={
            "sp2_world_meta": pl.DataFrame(
                {"id": ["sp2_world"], "starting_year": [2001]}
            ),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "available_money": [10000.0, 10000.0],
                    "birth_rate": [0.02, 0.015],
                    "death_rate": [0.01, 0.012],
                    "budget_revenue_tax": [365.0, 365.0],
                    "budget_expense_security": [365.0, 365.0],
                    "personal_income_tax": [0.1, 0.2],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [1, 2],
                    "country_id": [1, 2],
                    "population_15": [200000, 150000],
                    "population_15_65": [700000, 650000],
                    "population_65": [100000, 200000],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    "meat_export_desired": [10.0, 0.0],
                    "meat_import_desired": [0.0, 10.0],
                }
            ),
        }
    )


def resume(runtime, state, folder):
    root = Path(__file__).resolve().parents[1]
    config = GameConfig(
        folder,
        module_dirs=[root / "modules"],
        requested_mods=["sp2"],
        profile="soak",
        user_data_dir=folder / "data",
        cache_dir=folder / "cache",
    )
    runtime.snapshot_system_state(state)
    assert SaveWriter(config).save_game(state, "checkpoint")
    loaded = DataLoader(config).load_save("checkpoint")
    restored = engine()
    restored.restore_system_state(loaded)
    return restored, loaded


def test_controller_host_resume(tmp_path):
    from sp2.controllers import Controller, queue_command, register_controller
    from sp2.domestic import DomesticAction

    runtime, state = engine(), scenario()
    state.globals["sp2_controller_countries"] = {"manager": 1}
    register_controller(state, Controller("manager", 1, "fiscal", 1440, 1440))
    queue_command(state, DomesticAction("manager", 1, "personal_income_tax", 0.45))
    assert runtime.step(state, [], 12.0).success
    runtime, state = resume(runtime, state, tmp_path / "pending")
    assert runtime.step(state, [], 12.0).success
    assert state.tables["sp2_countries"]["personal_income_tax"][0] == 0.45
    assert [r["accepted"] for r in state.globals["sp2_domestic_action_results"]] == [
        True
    ]
    runtime, state = resume(runtime, state, tmp_path / "applied")
    assert runtime.step(state, [], 24.0).success
    assert state.globals["sp2_domestic_action_results"] == []
    assert state.globals["sp2_controllers"]["manager"]["config"]["decisions"] == 2


def test_controller_rejection_and_revocation():
    import pytest
    from sp2.controllers import Controller, queue_command, register_controller
    from sp2.domestic import DomesticAction

    runtime, state = engine(), scenario()
    state.globals["sp2_controller_countries"] = {"m": 1}
    register_controller(state, Controller("m", 1, "fiscal", 60))
    for action in (
        DomesticAction("m", 2, "personal_income_tax", 0.4),
        DomesticAction("m", 1, "freedom_of_speech", True),
        DomesticAction("m", 1, "personal_income_tax", float("nan")),
    ):
        with pytest.raises((ValueError, PermissionError)):
            queue_command(state, action)
    queue_command(state, DomesticAction("m", 1, "budget_expense_ratio_healthcare", 0.2))
    state.globals["sp2_controller_countries"] = {}
    assert runtime.step(state, [], 1.0).success
    assert state.globals["sp2_domestic_action_results"] == []
    state.globals["sp2_controller_countries"] = {"m": 1}
    assert runtime.step(state, [], 1.0).success
    results = state.globals["sp2_domestic_action_results"]
    assert len(results) == 1 and not results[0]["accepted"]
    assert results[0]["reason"] == "Policy unavailable"
    assert state.globals["sp2_controllers"]["m"]["pending"] == []
