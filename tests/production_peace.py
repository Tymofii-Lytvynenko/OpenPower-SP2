"""Managed principals in an installed world. Only the reverse declaration is staged."""

import os
from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.region_control import occupied
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def create(root, *, reverse=False):
    services = headless_services(_config(Path(__file__).resolve().parents[1], root))
    game = start(SessionRequest(root, None, PLAYER, "177"), services)
    assert game.state.globals["sp2_foreign_management"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    if reverse:
        order = SP2MilitaryAction("ai_fiscal_45", "declare_war", 45, 177)
        assert not game.execute(order).accepted
        result = execute_military_action(game.state, order)
        assert result.accepted, result
    else:
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        game.advance(0.1)
        assert game.execute(ActionSetPaused(PLAYER, True)).accepted
        assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 177, 45)).accepted
        assert war(game)["declared_minute"] == game.state.time.total_minutes + 240
    return services, game


def war(game):
    wars = game.state.tables["sp2_wars"]
    assert wars.height == 1
    return wars.row(0, named=True)


def compare(root, services, game, days, slot, *, player=177):
    assert game.execute(ActionSaveGame(PLAYER, slot)).accepted
    restored = start(SessionRequest(root, slot, PLAYER, None), services)
    for branch in (game, restored):
        assert branch.state.time.is_paused
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(days):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        assert war(game) == war(restored)
    for branch in (game, restored):
        assert branch.execute(ActionSetPaused(PLAYER, True)).accepted
        assert branch.state.globals["sp2_player_country_id"] == player
        assert f"ai_fiscal_{player}" not in branch.state.globals["sp2_controller_countries"]
    for key in ("sp2_controllers", "sp2_pending_minutes", "sp2_control_events", "sp2_response_sequence"):
        assert game.state.globals.get(key) == restored.state.globals.get(key), key
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    print(slot, days, len(game.state.tables), "matching tables", war(game), flush=True)


def test_occupied_defender_reconsiders_after_liberation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game = create(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert occupied(game.state.tables, 177, 45) == [534, 535]
    assert war(game)["defender_wants_peace"]
    compare(tmp_path, services, game, 6, "occupied")
    assert not war(game)["defender_wants_peace"]
    result = game.execute(SP2MilitaryAction(PLAYER, "offer_peace", 177, war_id=1))
    assert result.accepted and war(game)["is_active"]
    assert war(game)["attacker_wants_peace"]
    result = game.execute(SP2DiplomaticAction(
        PLAYER, "create_treaty", 177, treaty_type=19, region_ids=(534, 535), target_country_id=45,
    ))
    assert result.accepted, result
    compare(tmp_path, services, game, 18, "proposed")
    assert not occupied(game.state.tables, 177, 45)
    assert not war(game)["is_active"]
    records = game.state.tables["sp2_response_history"]
    assert records.select("responder_country", "kind", "outcome").rows() == [
        (45, "war", "continue"), (45, "treaty", "accept"), (45, "war", "settled"),
    ]
    assert not game.state.tables["sp2_countries"].filter(pl.col("id").is_in([177, 45]))["is_at_war"].any()
    compare(tmp_path, services, game, 1, "settled")


def test_foreign_attacker_reviews_only_after_first_month(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game = create(tmp_path, reverse=True)
    compare(tmp_path, services, game, 30, "attacker")
    assert war(game)["is_active"] and not war(game)["attacker_wants_peace"]
    compare(tmp_path, services, game, 12, "month")
    assert not war(game)["is_active"]
    history = game.state.tables["sp2_response_history"]
    assert history.select("responder_country", "kind", "outcome").rows() == [(45, "war", "settled")]
    assert history["game_minute"].item() >= war(game)["declared_minute"] + 31 * 1440


if __name__ == "__main__":
    root = Path(os.environ["OPENPOWER_USER_DATA_DIR"])
    _, session = create(root, reverse=True)
    assert session.execute(ActionSaveGame(PLAYER, "peace")).accepted
