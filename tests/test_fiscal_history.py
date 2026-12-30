import polars as pl
import pytest
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from src.shared.state import GameState


def test_actual_cycles_are_bounded_and_skip_inactive():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, False],
                    "available_money": [100.0, 50.0],
                    "budget_revenue_tax": [365.0, 365.0],
                }
            )
        }
    )
    state.globals["sp2_global_cycles_elapsed_days"] = [1.0] * 10
    SP2BudgetSystem().update(state, 0)
    rows = state.tables["sp2_fiscal_history"].to_dicts()
    assert len(rows) == 8
    assert all(row["country_id"] == 1 and row["elapsed_days"] == 1 for row in rows)
    assert [(row["before"], row["after"]) for row in rows] == [
        (float(i), float(i + 1)) for i in range(102, 110)
    ]
    assert state.tables["sp2_countries"]["available_money"].to_list() == pytest.approx(
        [110, 50]
    )


def test_no_cycle_or_unknown_balance_produces_no_invented_record():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {"id": [1], "available_money": [None]},
                schema_overrides={"available_money": pl.Float64},
            )
        }
    )
    system = SP2BudgetSystem()
    system.update(state, 0)
    assert "sp2_fiscal_history" not in state.tables
    state.globals["sp2_global_cycles_elapsed_days"] = [1.0]
    system.update(state, 0)
    assert state.tables["sp2_fiscal_history"].is_empty()


def test_history_survives_save_and_preserves_country_balances(tmp_path):
    from pathlib import Path

    from src.server.io.data_load_manager import DataLoader
    from src.server.io.save_writer import SaveWriter
    from src.shared.config import GameConfig

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "available_money": [10.0, 20.0],
                    "budget_revenue_tax": [365.0, -365.0],
                }
            )
        }
    )
    state.globals["sp2_global_cycles_elapsed_days"] = [1.0]
    SP2BudgetSystem().update(state, 0)
    state.time.total_minutes = 2 * 1440
    SP2BudgetSystem().update(state, 0)
    root = Path(__file__).resolve().parents[1]
    config = GameConfig(
        tmp_path,
        module_dirs=[root / "modules"],
        requested_mods=["sp2"],
        profile="fiscal",
        user_data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
    )
    assert SaveWriter(config).save_game(state, "fiscal")
    loaded = DataLoader(config).load_save("fiscal")
    assert loaded.tables["sp2_fiscal_history"].equals(
        state.tables["sp2_fiscal_history"]
    )

    records = loaded.tables["sp2_fiscal_history"]
    assert records.filter(pl.col("country_id") == 2)["after"].to_list() == [19.0, 18.0]
    assert records.filter(pl.col("country_id") == 1)["after"].to_list() == [11.0, 12.0]
    assert records["commit_minute"].to_list() == [0, 2880, 0, 2880]
