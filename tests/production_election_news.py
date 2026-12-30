"""First observed election in a fresh, unmanaged installed world."""

import os
from pathlib import Path

from sp2.interactive import start
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def prepare(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Election news requires an unused test profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "2"), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(366):
        game.advance(0.6)
        if "sp2_election_history" in game.state.tables:
            break
    result = game.state.tables["sp2_election_history"]
    assert result.height and result["country_id"][0] != 2
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "elections")).accepted


if __name__ == "__main__":
    os.environ.pop("OPENPOWER_SP2_FOREIGN_MANAGEMENT", None)
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
