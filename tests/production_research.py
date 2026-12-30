"""Compare a real research partnership with withdrawal and a domestic funding stop."""

from pathlib import Path

import polars as pl
from sp2.domestic import DomesticAction
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_research_funding_and_esa_continuation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    member = start(SessionRequest(tmp_path, None, PLAYER, "10"), services)
    agreements = member.state.tables["sp2_treaties"]
    esa = agreements.filter(
        pl.col("is_active") & (pl.col("treaty_type") == 15) & pl.col("side_a_active").list.contains(10)
    ).row(0, named=True)
    assert member.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert member.execute(ActionSaveGame(PLAYER, "member")).accepted

    def load():
        return start(SessionRequest(tmp_path, "member", PLAYER, None), services)

    def progress(game):
        research = game.state.tables["sp2_country_research"]
        return research.filter(pl.col("id") == 10)["max_ground_speed"].item()

    initial = progress(member)
    withdrawn, unfunded, replay = load(), load(), load()
    assert withdrawn.execute(
        SP2DiplomaticAction(PLAYER, "leave_treaty", 10, treaty_id=esa["treaty_id"])
    ).accepted
    field = "budget_expense_ratio_research"
    assert unfunded.execute(DomesticAction(PLAYER, 10, field, 0.0)).accepted
    for game in (member, withdrawn, unfunded, replay):
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        if game is replay:
            for _ in range(6):
                game.advance(0.1)
        else:
            game.advance(0.6)
    levels = [progress(game) for game in (member, withdrawn, unfunded)]
    print(esa["name"], initial, levels)
    assert levels[0] > levels[1] > levels[2] == initial
    assert member.state.time == replay.state.time
    assert member.state.tables.keys() == replay.state.tables.keys()
    for name, table in member.state.tables.items():
        assert table.equals(replay.state.tables[name]), name
    assert unfunded.execute(DomesticAction(PLAYER, 10, field, 0.5)).accepted
    unfunded.advance(0.6)
    assert progress(unfunded) > initial
    print("Restored funding", progress(unfunded), len(member.state.tables), "matching tables")
