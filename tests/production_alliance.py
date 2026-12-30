"""Managed alliance invitation and movement rights on the installed v7 world."""

import os
from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.interactive import start
from sp2.open_membership import review_membership
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_ECONOMIC_AID,
    SP2DiplomaticAction,
    active_allies,
    execute_diplomatic_action,
)
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_player_notices import notices
from test_session_lifecycle import _config


def test_managed_alliance_after_leaving_a_larger_agreement(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "32"), services)
    tables = game.state.tables
    assert 184 in active_allies(tables["sp2_treaties"], 32)
    assert game.execute(
        SP2DiplomaticAction(PLAYER, "leave_treaty", 32, treaty_id=1)
    ).accepted
    invite = SP2DiplomaticAction(
        PLAYER,
        "create_treaty",
        32,
        treaty_type=0,
        side_a_invitees=(184,),
        conditions=(0, 0, 0, 0, 0, 1),
        is_private=True,
    )
    assert game.execute(invite).accepted
    (ident,) = game.state.globals["sp2_player_proposals"]
    assert not active_allies(tables["sp2_treaties"], 32)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "alliance-invitation")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(
        SessionRequest(tmp_path, "alliance-invitation", PLAYER, None), services
    )
    level = game.state.globals["sp2_ai_aggressiveness"]
    assert 0 <= level <= 1 and restored.state.globals["sp2_ai_aggressiveness"] == level
    for session in (game, restored):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    for _ in range(6):
        restored.advance(0.1)
    assert restored.state.time == game.state.time
    assert tables.keys() == restored.state.tables.keys()
    for key, table in tables.items():
        assert table.equals(restored.state.tables[key]), key
    assert tables["sp2_response_history"].select(
        "proposal_id", "responder_country", "outcome"
    ).rows() == [(ident, 184, "accept")]
    assert active_allies(tables["sp2_treaties"], 32) == {184}
    for a, b in ((32, 184), (184, 32)):
        assert can_enter_territory(a, b, tables["sp2_treaties"], None) == (True, False)
    assert game.execute(
        SP2DiplomaticAction(PLAYER, "leave_treaty", 32, treaty_id=ident)
    ).accepted
    assert can_enter_territory(32, 184, tables["sp2_treaties"], None) == (False, False)
    print(
        "alliance restored",
        len(tables),
        "matching tables, membership and passage withdrawn",
    )


def _ties(game, allowed):
    tables = game.state.tables
    treaties = tables["sp2_treaties"]
    for a, b in ((184, 183), (183, 184)):
        assert (b in active_allies(treaties, a)) == allowed
        assert can_enter_territory(a, b, treaties, tables.get("sp2_wars")) == (allowed, False)


def _pending(game):
    return game.state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_ALLIANCE, pl.col("side_a_pending").list.contains(184),
    )


def prepare(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    _ties(game, True)
    assert game.execute(SP2DiplomaticAction(PLAYER, "leave_treaty", 184, treaty_id=1)).accepted
    _ties(game, False)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(90):
        game.advance(0.6)
    game.advance(0.5)
    assert game.state.time.total_minutes == game.state.globals["sp2_next_membership_review"]
    assert _pending(game).is_empty()
    assert game.execute(ActionSaveGame(PLAYER, "before-alliance")).accepted
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    row, = _pending(game).iter_rows(named=True)
    assert row["side_a_active"] == [183] and row["side_a_pending"] == [184]
    assert row["is_private"] and not row["is_active"] and row["conditions"] == [0, 0, 0, 0, 0, 1]
    ident = row["treaty_id"]
    assert any(n.key == f"treaty.{ident}" for n in notices(game.state, PLAYER))
    _ties(game, False)
    assert game.execute(ActionSaveGame(PLAYER, "invitation")).accepted
    return game, services, ident


def test_foreign_alliance_from_departure_until_consent(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    original, services, ident = prepare(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    replay = start(SessionRequest(tmp_path, "before-alliance", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    replay.advance(0.1)
    assert replay.execute(ActionSetPaused(PLAYER, True)).accepted
    _matched(original.state, replay.state)
    refused = start(SessionRequest(tmp_path, "invitation", PLAYER, None), services)
    for game in original, replay, refused:
        assert game.state.globals["sp2_player_country_id"] == 184
        assert "ai_fiscal_184" not in game.state.globals["sp2_controllers"]
        answer = "leave_treaty" if game is refused else "join_treaty"
        assert game.execute(SP2DiplomaticAction(PLAYER, answer, 184, treaty_id=ident)).accepted
        _ties(game, game is not refused)
        assert _pending(game).is_empty()
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(4):
        original.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(original.state, replay.state)
    print("ALLIANCE", ident, len(original.state.tables), "matching tables", original.state.time.total_minutes)


def test_every_foreign_country_considers_a_public_alliance(tmp_path, monkeypatch):
    """Stage public terms and two observations per applicant, retaining the imported roster."""
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    source = game.state
    countries = source.tables["sp2_countries"].filter("activated")
    foreign = sorted(set(countries["id"]) - {184})
    assert len(foreign) == 193
    anarchy = set(countries.filter(pl.col("gvt_type") == 1)["id"])
    root = GameState()
    root.restore_checkpoint(source.create_checkpoint())
    checked = set()
    for peer in (2, 3):
        source.restore_checkpoint(root.create_checkpoint())
        assert game.execute(SP2DiplomaticAction(
            PLAYER, "create_treaty", 184, treaty_type=TREATY_ALLIANCE, side_a_invitees=(peer,),
            conditions=(0, 0, 0, 0, 0, 1),
        )).accepted
        ident = source.globals["sp2_player_proposals"][-1]
        assert execute_diplomatic_action(source, SP2DiplomaticAction(
            f"ai_fiscal_{peer}", "join_treaty", peer, treaty_id=ident,
        )).accepted
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        source.globals["sp2_next_membership_review"] = source.time.total_minutes
        for cid in foreign:
            if cid == peer or cid in checked:
                continue
            for score in (59.99, 60.0):
                state = GameState()
                # Restoring transfers the mutable review cursor to the new state.
                state.restore_checkpoint(source.create_checkpoint())
                state.tables["sp2_relations"] = pl.DataFrame({
                    "country_a": [cid, peer], "country_b": [184, cid], "relation": [60.0, score],
                })
                review_membership(state)
                treaties = state.tables["sp2_treaties"]
                agreement = treaties.filter(pl.col("treaty_id") == ident).row(0, named=True)
                joined = score == 60.0 and cid not in anarchy
                assert agreement["side_a_active"] == ([184, peer, cid] if joined else [184, peer]), cid
                assert state.globals["sp2_player_country_id"] == 184
                assert "ai_fiscal_184" not in state.globals["sp2_controllers"]
                if joined:
                    assert {184, peer}.issubset(active_allies(treaties, cid))
            checked.add(cid)
    print("ALLIANCE PUBLIC", len(checked), "applicants", len(checked - anarchy), "eligible", len(anarchy), "anarchy")
    assert checked == set(foreign)


def prepare_departure(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "70"), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(90):
        game.advance(0.6)
    state = game.state
    assert state.time.total_minutes == state.globals["sp2_next_membership_review"]
    rel = state.tables["sp2_relations"].filter(pl.col("country_a") == 70, pl.col("country_b") == 177)
    assert rel["relation"].item() < -20
    assert 177 in active_allies(state.tables["sp2_treaties"], 70)
    assert can_enter_territory(70, 177, state.tables["sp2_treaties"], state.tables.get("sp2_wars")) == (True, False)
    assert game.execute(ActionSaveGame(PLAYER, "allied")).accepted
    return game, services


def test_natural_alliance_exit_and_movement_after_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    live, services = prepare_departure(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    replay = start(SessionRequest(tmp_path, "allied", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(2):
        live.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(live.state, replay.state)
        state = replay.state
        treaties = state.tables["sp2_treaties"]
        assert 184 in active_allies(treaties, 70) and 177 not in active_allies(treaties, 70)
        assert "ai_fiscal_70" not in state.globals["sp2_controllers"]
        for a, b in ((70, 177), (177, 70)):
            assert can_enter_territory(a, b, treaties, state.tables.get("sp2_wars")) == (False, False)
        history = state.tables["sp2_response_history"].filter(pl.col("outcome") == "withdraw")
        aid_ids = treaties.filter(pl.col("treaty_type") == TREATY_ECONOMIC_AID)["treaty_id"].to_list()
        history = history.filter(~pl.col("proposal_id").is_in(aid_ids))
        assert history.select("player_country", "responder_country", "proposal_id").rows() == [
            (70, 177, 1), (70, 84, 48), (70, 184, 65),
        ]
        for sequence, actor, ident in history.select("sequence", "responder_country", "proposal_id").iter_rows():
            row, = treaties.filter(pl.col("treaty_id") == ident).iter_rows(named=True)
            assert 70 in row["side_a_active"] and actor not in row["side_a_active"]
            mail, = [item for item in notices(state, PLAYER) if item.key == f"response.{sequence}"]
            assert state.globals["sp2_country_labels"][str(actor)] in mail.subject and row["name"] in mail.message
    assert replay.execute(ActionSaveGame(PLAYER, "departed")).accepted
    loaded = start(SessionRequest(tmp_path, "departed", PLAYER, None), services)
    assert loaded.state.time.is_paused
    assert loaded.state.tables["sp2_response_history"].equals(state.tables["sp2_response_history"])
    assert loaded.state.tables["sp2_treaties"].equals(treaties)
    print("ALLIANCE EXIT", len(state.tables), "tables, three non-aid notices and bilateral passage ended")


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    fixture = prepare_departure if os.getenv("OPENPOWER_NATIVE_INVITATION") == "departure" else prepare
    fixture(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
