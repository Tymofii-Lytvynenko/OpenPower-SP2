"""Build a real inbound mission and a player's ready order in an isolated profile."""

import os
from pathlib import Path

from sp2.interactive import start
from sp2.systems.sp2_covert import SP2CovertAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def prepare(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Cell mail requires an unused test profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "131"), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 121):
        game.advance(0.6)
        if day == 56:
            receipt = game.execute(SP2CovertAction(
                PLAYER, "prepare_mission", 131, 12094, target_country_id=131, specific_target=0,
            ))
            assert receipt.accepted, receipt
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    letter, = game.state.globals["sp2_cell_mail"]
    assert letter["recipient"] == 131 and letter["country"] == 81 and not letter["succeeded"]
    assert game.execute(ActionSaveGame(PLAYER, "incidents")).accepted


if __name__ == "__main__":
    os.environ.pop("OPENPOWER_SP2_SAVE", None)
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
