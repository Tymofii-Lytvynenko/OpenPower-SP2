from pathlib import Path

import polars as pl
import pytest
from sp2 import sovereign_bankruptcy
from sp2.interactive import start
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


@pytest.mark.parametrize("country", [2, 161])
def test_installed_bankruptcy_pause_and_reload(tmp_path, monkeypatch, country):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    state = game.state
    countries = state.tables["sp2_countries"]
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(pl.col("id") == country)
            .then(-1e20)
            .otherwise(pl.col("available_money"))
            .alias("available_money")
        ),
    )
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert sovereign_bankruptcy.review_economic_failure(state) == []
    assert (
        state.tables["sp2_countries"]
        .filter(pl.col("id") == country)["available_money"]
        .item()
        == -1e20
    )
    assert game.execute(ActionSaveGame(PLAYER, "before")).accepted
    restored = start(SessionRequest(tmp_path, "before", PLAYER, None), services)
    settlements = []
    original = sovereign_bankruptcy.bankrupt_country

    def observe(state, actor):
        committed = original(state, actor)
        if committed and actor == country:
            assert actor in dict(state.globals["sp2_scheduled_countries"])
            settlements.append(state.time.total_minutes)
        return committed

    monkeypatch.setattr(sovereign_bankruptcy, "bankrupt_country", observe)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    # One full rotation takes just over sixteen days in this installation.
    for _ in range(17):
        restored.advance(0.6)
        if settlements:
            break
    assert len(settlements) == 1
    assert restored.execute(ActionSetPaused(PLAYER, True)).accepted
    row = (
        restored.state.tables["sp2_countries"]
        .filter(pl.col("id") == country)
        .row(0, named=True)
    )
    assert row["available_money"] == 0
    assert (
        row["budget_expense_ratio_environ"] == row["budget_expense_ratio_infra"] == 0.25
    )
    assert bool(restored.state.globals.get("sp2_game_over")) == (country == 2)
    assert restored.execute(ActionSaveGame(PLAYER, "after")).accepted
    replay = start(SessionRequest(tmp_path, "after", PLAYER, None), services)
    assert replay.state.globals.get("sp2_game_over") == restored.state.globals.get(
        "sp2_game_over"
    )
    assert replay.state.tables.keys() == restored.state.tables.keys()
    for name, table in restored.state.tables.items():
        assert table.equals(replay.state.tables[name]), name
