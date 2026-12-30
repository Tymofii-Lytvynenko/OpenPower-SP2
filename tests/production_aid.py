"""Exercise both directions of voluntary aid on the installed opening world."""

from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_request_and_offer_across_checkpoint_and_first_settlement(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    request = SP2DiplomaticAction(
        PLAYER, "create_treaty", 2, treaty_type=8, side="B", side_a_invitees=(161,)
    )
    offer = SP2DiplomaticAction(
        PLAYER, "create_treaty", 2, treaty_type=8, target_country_id=161
    )
    assert game.execute(request).accepted
    assert game.execute(offer).accepted
    proposals = game.state.globals["sp2_player_proposals"].copy()
    assert len(proposals) == 2
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "pending-aid")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "pending-aid", PLAYER, None), services)
    for session in (game, restored):
        assert session.state.globals["sp2_player_proposals"] == proposals
        assert session.state.globals["sp2_player_country_id"] == 2
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 19):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        if "budget_expense_foreign_aid" in game.state.tables["sp2_countries"]:
            break
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    history = game.state.tables["sp2_response_history"]
    assert history.select("proposal_id", "responder_country", "outcome").rows() == [
        (proposals[0], 161, "reject"), (proposals[1], 161, "accept")
    ]
    assert game.state.globals["sp2_player_proposals"] == []
    ledger = game.state.tables["sp2_countries"]
    paid = ledger.filter(pl.col("id") == 2)["budget_expense_foreign_aid"].item()
    received = ledger.filter(pl.col("id") == 161)["budget_revenue_foreign_aid"].item()
    assert paid > 0
    assert received == pytest.approx(paid, abs=0.01, rel=0)
    print(day, paid, received, len(game.state.tables), "matching tables")
