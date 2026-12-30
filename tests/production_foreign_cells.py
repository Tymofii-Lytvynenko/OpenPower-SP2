"""Opt-in BYOD replay with the unmodified day-zero roster."""

from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.interactive import start
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_IN_TRANSIT,
    CELL_STATE_PREPARING_MISSION,
    CELL_STATE_READY_TO_EXECUTE,
)
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_foreign_research_continuation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)

    def roster():
        return live.state.tables["sp2_covert_cells"]

    def status(cell):
        return roster().filter(pl.col("cell_id") == cell)["actual_status"].to_list()

    player = roster().filter(pl.col("owner_id") == 184)
    assert roster().height == 846 and player.height > 0
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 117):
        live.advance(0.6)
        if day == 12:
            assert status(11884) == status(12094) == [CELL_STATE_IN_TRANSIT]
        if day == 61:
            assert status(11884) == status(12094) == [CELL_STATE_PREPARING_MISSION]
    assert status(11884) == [CELL_STATE_READY_TO_EXECUTE]
    assert status(12094) == [CELL_STATE_PREPARING_MISSION]
    assert live.execute(ActionSaveGame(PLAYER, "cells")).accepted
    replay = start(SessionRequest(tmp_path, "cells", PLAYER, None), services)
    assert replay.state.time.is_paused
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(10):
        live.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(live.state, replay.state)
    assert status(11884) == [CELL_STATE_ACTIVE]
    assert status(12094) == []
    assert roster().filter(pl.col("owner_id") == 184).select(player.columns).equals(player)
    assert not live.state.globals.get("sp2_covert_news")
    assert "sp2_cell_order_rng" not in live.state.globals
    print("FOREIGN CELLS", len(live.state.tables), "tables, 10 matched continuations", roster().height, "cells")
