"""Opt-in matched continuations of a local five-year managed Free Play slot."""

import os
from pathlib import Path
from shutil import copytree

import polars as pl
import pytest
from sp2 import pilot
from sp2.budget_review import BASIC_SERVICES
from sp2.country_management import validate_management
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.interactive import start
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _services(countries: pl.DataFrame) -> pl.DataFrame:
    return (
        countries.filter(pl.col("activated"), pl.col("id") != 1)
        .select("id", *sorted(BASIC_SERVICES))
        .unpivot(index="id", variable_name="service", value_name="ratio")
    )


def _run(root: Path, source: Path) -> pl.DataFrame:
    copytree(source, root / "sp2" / "saves" / "managed")
    services = headless_services(_config(Path(__file__).resolve().parents[1], root))
    game = start(SessionRequest(root, "managed", PLAYER, None), services)
    data = game.state.globals
    assert data["sp2_player_country_id"] == 1 and data["sp2_foreign_management"]
    assert len(data["sp2_controllers"]) == 193
    assert game.state.time.is_paused
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    fields = ["personal_income_tax", *RATIO_EXPENSE_COLUMNS]
    manual = game.state.tables["sp2_countries"].filter(pl.col("id") == 1).select(fields)
    opening = data["sp2_fiscal_review_diagnostics"].get("program_reopen", 0)
    previous = observations = 0
    for day in range(5, 366, 30):
        for _ in range(day - previous):
            game.advance(0.6)
        previous = day
        validate_management(game.state)
        countries = game.state.tables["sp2_countries"]
        assert countries.filter(pl.col("id") == 1).select(fields).equals(manual)
        stats = game.state.globals["sp2_fiscal_review_diagnostics"]
        assert stats["rejected"] == 0
        ratios = _services(countries)
        missing = ratios.filter(pl.col("ratio") == 0)
        observations += missing.height
        if day == 185:
            assert game.execute(ActionSaveGame(PLAYER, "branch")).accepted
            restored = start(SessionRequest(root, "branch", PLAYER, None), services)
            assert restored.state.time.is_paused
            assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
            for _ in range(30):
                game.advance(0.6)
                for _ in range(6):
                    restored.advance(0.1)
            previous += 30
            assert game.state.time == restored.state.time
            assert game.state.tables.keys() == restored.state.tables.keys()
            for key, table in game.state.tables.items():
                assert table.equals(restored.state.tables[key]), key
            for key in ("sp2_controllers", "sp2_fiscal_review_diagnostics"):
                assert game.state.globals[key] == restored.state.globals[key]
            print(root.name, "branch tables", len(game.state.tables), flush=True)
    cash = countries.filter(pl.col("activated"))["available_money"]
    reopened = stats.get("program_reopen", 0) - opening
    print(
        root.name, "observations", observations, "countries", missing["id"].n_unique(),
        "unfunded", missing.height, "at most 5%", (ratios["ratio"] <= 0.05).sum(),
        "debt", -cash.filter(cash < 0).sum(), "reopening orders", reopened, flush=True,
    )
    if root.name == "control":
        assert reopened == 0
    else:
        assert reopened > 0
    return ratios


@pytest.mark.parametrize("baseline", ["annual", "debt_only"])
def test_matched_service_recovery(tmp_path, monkeypatch, baseline):
    source = Path(os.environ["OPENPOWER_MANAGED_SLOT"])
    assert (source / "meta.json").is_file() and (source / "tables").is_dir()
    current = pilot._program_review

    def earlier_policy(row, *args, **kwargs):
        if not kwargs["annual"] and (baseline == "annual" or row["available_money"] >= 0):
            return None
        return current(row, *args, **kwargs)

    # Both branches run the same settlement systems and annual decisions.
    # Change only the eligibility of idle months in the reference branch.
    with monkeypatch.context() as control:
        control.setattr(pilot, "_program_review", earlier_policy)
        before = _run(tmp_path / ("control" if baseline == "annual" else baseline), source)
    after = _run(tmp_path / "trial", source)
    pairs = before.join(after, on=["id", "service"], validate="1:1")
    assert pairs.height == before.height == after.height == 193 * 4
    reopened = pairs.filter(pl.col("ratio") == 0, pl.col("ratio_right") > 0)
    lost = pairs.filter(pl.col("ratio") > 0, pl.col("ratio_right") == 0)
    print("restored", reopened.height, "median", reopened["ratio_right"].median(), "lost", lost.height)
    if baseline == "debt_only":
        print("additional services", reopened.sort("id", "service").rows()[:12])
