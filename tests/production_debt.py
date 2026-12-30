"""Opt-in installed-world debt settlement through the native session provider."""

from pathlib import Path

import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.treaty_responses import review_treaty_invitations
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def balances(state):
    return dict(state.tables["sp2_countries"].select("id", "available_money").iter_rows())


def test_assume_debt_at_consent_and_continue(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    before = balances(game.state)
    assert before[161] < 0
    request = SP2DiplomaticAction(
        PLAYER, "create_treaty", 2, treaty_type=9, side="B", side_a_invitees=(161,), is_private=True
    )
    assert game.execute(request).accepted
    offer = SP2DiplomaticAction(
        PLAYER, "create_treaty", 2, treaty_type=9, target_country_id=161, is_private=True
    )
    assert game.execute(offer).accepted
    assert balances(game.state) == before
    request_id, ident = game.state.globals["sp2_player_proposals"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "offered")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "offered", PLAYER, None), services)
    # Isolate the receipt from fiscal postings that can also change both balances.
    review_treaty_invitations(restored.state)
    after = balances(restored.state)
    assert after[161] == 0.0
    assert after[2] == pytest.approx(before[2] + before[161], abs=0.01, rel=0)
    assert all(after[cid] == amount for cid, amount in before.items() if cid not in (2, 161))
    assert restored.execute(ActionSaveGame(PLAYER, "paid")).accepted
    paid = start(SessionRequest(tmp_path, "paid", PLAYER, None), services)
    assert balances(paid.state) == after
    for session in (game, paid):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(16):
        game.advance(0.6)
        for _ in range(6):
            paid.advance(0.1)
    for session in (game, paid):
        state = session.state
        assert state.globals["sp2_player_country_id"] == 2
        assert state.globals["sp2_last_debt_offer"] == ident
        assert ident not in state.tables["sp2_treaties"]["treaty_id"]
        assert state.tables["sp2_response_history"].select(
            "proposal_id", "responder_country", "outcome"
        ).rows() == [(request_id, 161, "reject"), (ident, 161, "accept")]
    assert game.state.time == paid.state.time
    assert game.state.tables.keys() == paid.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(paid.state.tables[name]), name
    print("Paid", -before[161], "day 16", len(game.state.tables), "matching tables")
