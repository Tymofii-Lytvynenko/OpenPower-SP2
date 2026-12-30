"""Verify bilateral passage and revocation in the licensed opening world."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _group(session):
    return (
        session.state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 1294)
        .row(0, named=True)
    )


def test_bilateral_passage_and_withdrawal_at_the_border(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "181"), services)
    tables = game.state.tables
    for a, b in ((79, 156), (156, 79)):
        assert can_enter_territory(
            a, b, tables["sp2_treaties"], tables.get("sp2_wars")
        ) == (True, False)
    move = SP2MilitaryAction(
        PLAYER, "move_unit_group", 181, group_id=1294, target_region_id=1854
    )
    assert not game.execute(move).accepted
    request = SP2DiplomaticAction(
        PLAYER,
        "create_treaty",
        181,
        treaty_type=2,
        side="B",
        side_a_invitees=(142,),
        is_private=True,
    )
    assert game.execute(request).accepted
    (ident,) = game.state.globals["sp2_player_proposals"]
    assert not game.execute(move).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    assert tables["sp2_response_history"].select(
        "proposal_id", "responder_country", "outcome"
    ).rows() == [(ident, 142, "accept")]
    for a, b in ((181, 142), (142, 181)):
        assert can_enter_territory(
            a, b, tables["sp2_treaties"], tables.get("sp2_wars")
        ) == (True, False)
    assert game.execute(move).accepted
    for _ in range(4):
        game.advance(0.6)
    assert _group(game)["region_id"] == 2354 and _group(game)["path_waypoints"] == [
        1854
    ]
    assert game.execute(ActionSaveGame(PLAYER, "at-border")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "at-border", PLAYER, None), services)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    for _ in range(6):
        restored.advance(0.1)
    assert _group(game)["region_id"] == 1854
    assert tables["sp2_territories"].filter(pl.col("id") == 1854).select(
        "country_id", "military_owner_id"
    ).rows() == [(142, 142)]
    assert game.state.time == restored.state.time
    assert tables.keys() == restored.state.tables.keys()
    for name, frame in tables.items():
        assert frame.equals(restored.state.tables[name]), name
    revoked = start(SessionRequest(tmp_path, "at-border", PLAYER, None), services)
    assert revoked.execute(
        SP2DiplomaticAction(PLAYER, "leave_treaty", 181, treaty_id=ident)
    ).accepted
    assert revoked.execute(ActionSetPaused(PLAYER, False)).accepted
    revoked.advance(0.6)
    stopped = _group(revoked)
    assert stopped["region_id"] == 2354 and not stopped["path_waypoints"]
    assert not revoked.execute(move).accepted
    print("passage restored", len(tables), "equal tables, revoked route cancelled")
