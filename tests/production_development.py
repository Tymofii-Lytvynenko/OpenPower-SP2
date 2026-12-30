"""Real foreign initiative from an unmodified day-zero map and fresh controller grants."""

import os
from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def prepare(profile: Path):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    before = game.state.tables["sp2_treaties"]["treaty_id"].to_list()
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.5)
    assert game.state.tables["sp2_treaties"]["treaty_id"].to_list() == before
    assert game.execute(ActionSaveGame(PLAYER, "before-review")).accepted
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    issued = game.state.tables["sp2_treaties"].filter(~pl.col("treaty_id").is_in(before))
    assert issued.height == 1 and issued["treaty_type"].item() == 13
    pending = issued.filter(pl.col("side_a_pending").list.contains(184)).row(0, named=True)
    assert pending["side_a_active"] == [94] and not pending["is_active"]
    assert not game.state.globals.get("sp2_player_proposals")
    assert game.execute(ActionSaveGame(PLAYER, "invitation")).accepted
    return services, game, pending["treaty_id"]


def test_managed_invitation_consent_and_effect(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, original, ident = prepare(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")

    def load(name):
        return start(SessionRequest(tmp_path, name, PLAYER, None), services)

    replay = load("before-review")
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    replay.advance(0.1)
    assert replay.execute(ActionSetPaused(PLAYER, True)).accepted
    assert original.state.tables["sp2_treaties"].equals(replay.state.tables["sp2_treaties"])
    refused = load("invitation")
    for game in (original, replay, refused):
        assert game.state.globals["sp2_player_country_id"] == 184
        assert "ai_fiscal_184" not in game.state.globals["sp2_controllers"]
        action = "leave_treaty" if game is refused else "join_treaty"
        assert game.execute(SP2DiplomaticAction(PLAYER, action, 184, treaty_id=ident)).accepted
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted

    def indicators(game):
        return game.state.tables["sp2_countries"].filter(pl.col("id") == 94).select(
            "human_development_bonus", "human_development"
        ).row(0)

    for day in range(1, 20):
        original.advance(0.6)
        refused.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        if indicators(original)[1] > indicators(refused)[1]:
            break
    assert original.state.time == replay.state.time
    assert original.state.tables.keys() == replay.state.tables.keys()
    for name, table in original.state.tables.items():
        assert table.equals(replay.state.tables[name]), name
    for key in ("sp2_controllers", "sp2_next_development_review"):
        assert original.state.globals[key] == replay.state.globals[key]
    assert all(a > b for a, b in zip(indicators(original), indicators(refused), strict=True))
    print(day + 1, ident, indicators(original), indicators(refused), len(original.state.tables), "matching tables")


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
