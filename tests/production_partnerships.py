"""Managed replies to the player's offers across a real partial-day checkpoint."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_CULTURAL_EXCHANGES,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_NOBLE_CAUSE,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_WEAPON_TRADE,
    SP2DiplomaticAction,
)
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_player_partnerships_after_loading(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    proposals = {}
    partners = (1, 2, 4, 10, 32, 94, 169)
    for kind in (
        TREATY_COMMON_MARKET,
        TREATY_CULTURAL_EXCHANGES,
        TREATY_RESEARCH_PARTNERSHIP,
        TREATY_WEAPON_TRADE,
        TREATY_NOBLE_CAUSE,
        TREATY_ECONOMIC_PARTNERSHIP,
        TREATY_HUMAN_DEV_COLLAB,
    ):
        for country in partners:
            receipt = game.execute(
                SP2DiplomaticAction(
                    PLAYER,
                    "create_treaty",
                    184,
                    treaty_type=kind,
                    side_a_invitees=(country,),
                    is_private=True,
                )
            )
            assert receipt.accepted, receipt
            proposals[game.state.globals["sp2_player_proposals"][-1]] = (country, kind)
    assert len(proposals) == 49
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.5)
    assert game.state.globals["sp2_pending_minutes"] == 1200
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "offers")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    replay = start(SessionRequest(tmp_path, "offers", PLAYER, None), services)
    for session in (game, replay):
        assert session.state.time.is_paused
        assert set(session.state.globals["sp2_player_proposals"]) == proposals.keys()
        assert "ai_fiscal_184" not in session.state.globals["sp2_controllers"]
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        session.advance(0.1)
        assert session.state.globals["sp2_player_proposals"] == list(proposals)[32:]
        assert session.state.tables["sp2_response_history"].height == 32
    assert replay.execute(ActionSetPaused(PLAYER, True)).accepted
    assert replay.execute(ActionSaveGame(PLAYER, "remaining")).accepted
    replay = start(SessionRequest(tmp_path, "remaining", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    for _ in range(6):
        replay.advance(0.1)
    history = game.state.tables["sp2_response_history"].filter(
        pl.col("kind") == "treaty"
    )
    accepted = history.filter(pl.col("outcome") == "accept")
    assert (accepted.height, history.height) == (22, 49)
    assert accepted["refusal"].null_count() == accepted.height
    assert history.filter(pl.col("outcome") == "reject")["refusal"].null_count() == 0
    assert history["proposal_name"].null_count() == 0
    outcomes = {}
    for ident, actor, answer in history.select(
        "proposal_id", "responder_country", "outcome"
    ).iter_rows():
        partner, kind = proposals[ident]
        assert actor == partner
        assert (actor, kind) not in outcomes
        outcomes[actor, kind] = answer
    print("Responses", outcomes, "pending", game.state.globals["sp2_player_proposals"])
    assert len(outcomes) == len(proposals)
    # Canada and Kuwait begin above the separate pilot's 24-treaty limit.
    for kind in (
        TREATY_COMMON_MARKET,
        TREATY_CULTURAL_EXCHANGES,
        TREATY_RESEARCH_PARTNERSHIP,
    ):
        assert outcomes[94, kind] == "accept"
        assert outcomes[32, kind] == "reject"
        assert outcomes[1, kind] == "reject"
    for country in partners:
        assert outcomes[country, TREATY_ECONOMIC_PARTNERSHIP] == "accept"
        assert outcomes[country, TREATY_HUMAN_DEV_COLLAB] == "accept"
    print("Accepted", accepted.height, "rejected", history.height - accepted.height)
    assert outcomes[32, TREATY_NOBLE_CAUSE] == "reject"
    assert outcomes[94, TREATY_NOBLE_CAUSE] == "accept"
    # The pre-FG-1 linear projection understated the cost of highly funded
    # programs. Keep the reason checks tied to the actual offer and responder.
    refused = {
        proposals[ident]: reason
        for ident, reason in history.select("proposal_id", "refusal").iter_rows()
        if reason is not None
    }
    for kind in (TREATY_COMMON_MARKET, TREATY_RESEARCH_PARTNERSHIP,
                 TREATY_WEAPON_TRADE, TREATY_NOBLE_CAUSE):
        assert refused[32, kind] == "upkeep"
    assert refused[32, TREATY_CULTURAL_EXCHANGES] == "surplus"
    assert refused[169, TREATY_RESEARCH_PARTNERSHIP] == "upkeep"
    assert outcomes[94, TREATY_WEAPON_TRADE] == "reject"
    for ident, (country, kind) in proposals.items():
        if kind != TREATY_WEAPON_TRADE:
            continue
        answer = history.filter(pl.col("proposal_id") == ident).row(0, named=True)
        treaty = game.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)
        print("Weapon trade", country, answer["outcome"], answer["refusal"])
        assert answer["outcome"] == "reject"
        assert answer["refusal"] == ("relations" if country in (4, 94) else "upkeep")
        assert treaty.is_empty() or not treaty["is_active"].item()
    assert outcomes[4, TREATY_COMMON_MARKET] == "reject"
    assert outcomes[4, TREATY_CULTURAL_EXCHANGES] == "accept"
    assert outcomes[169, TREATY_CULTURAL_EXCHANGES] == "reject"
    assert not game.state.globals["sp2_player_proposals"]
    assert not replay.state.globals["sp2_player_proposals"]
    game.advance(0.6)
    for _ in range(6):
        replay.advance(0.1)
    assert replay.state.time == game.state.time
    assert replay.state.tables["sp2_response_history"].equals(history)
    assert replay.state.tables.keys() == game.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(replay.state.tables[name]), name
    print(len(game.state.tables), "matching tables")
