"""Installed, unscripted foreign declarations and player control of a defensive position."""

import os
from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.conflict_review import review_conflicts
from sp2.country_management import CONFLICT_CLOCK, PARTNERSHIP_INTERVAL
from sp2.interactive import start
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_allies
from sp2.war_positions import commitment_score, forces
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_player_notices import notices
from test_session_lifecycle import _config


def _new(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "131"), services)
    assert len(game.state.globals[CONFLICT_CLOCK]) == 193
    assert "131" not in game.state.globals[CONFLICT_CLOCK]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    return game, services


def prepare(profile):
    game, _ = _new(profile)
    for _ in range(200):
        game.advance(0.6)
    game.advance(0.5)
    assert not game.state.tables["sp2_wars"]["is_active"].any()
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "peace")).accepted


def _player_war(game):
    table = game.state.tables["sp2_wars"]
    (row,) = table.filter(pl.col("master_defending") == 131).iter_rows(named=True)
    return row


def test_ordinary_start_to_unscripted_declaration_survives_partial_day_checkpoint(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    live, services = _new(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    for _ in range(95):
        live.advance(0.6)
    live.advance(0.5)
    assert "sp2_wars" not in live.state.tables
    assert live.execute(ActionSaveGame(PLAYER, "before-conflict")).accepted
    restored = start(
        SessionRequest(tmp_path, "before-conflict", PLAYER, None), services
    )
    legacy = start(SessionRequest(tmp_path, "before-conflict", PLAYER, None), services)
    del legacy.state.globals[CONFLICT_CLOCK]
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    assert legacy.execute(ActionSetPaused(PLAYER, False)).accepted
    for branch in (live, restored, legacy):
        branch.advance(0.1)
    _matched(live.state, restored.state)
    assert live.state.tables["sp2_wars"].select(
        "master_attacking", "master_defending"
    ).rows() == [(184, 84)]
    for _ in range(8):
        live.advance(0.6)
        legacy.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        _matched(live.state, restored.state)
    assert "sp2_wars" not in legacy.state.tables
    assert "sp2_war_events" not in legacy.state.globals
    # The previous day-104 launches no longer pass the joint commitment test.
    assert live.state.tables["sp2_wars"].height == 1
    for _ in range(96):
        live.advance(0.6)
    assert live.execute(ActionSaveGame(PLAYER, "before-player-war")).accepted
    restored = start(
        SessionRequest(tmp_path, "before-player-war", PLAYER, None), services
    )
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.6)
    for _ in range(6):
        restored.advance(0.1)
    _matched(live.state, restored.state)
    wars = live.state.tables["sp2_wars"]
    assert (81, 131) in wars.select("master_attacking", "master_defending").rows()
    assert wars["declared_minute"].n_unique() >= 2
    reports = [
        e for e in live.state.globals["sp2_war_events"] if e["kind"] == "declared"
    ]
    assert [
        (e["war_id"], e["country"], e["other"], e["minute"]) for e in reports
    ] == wars.select(
        "war_id", "master_attacking", "master_defending", "declared_minute"
    ).rows()
    assert all(e["kind"] == "declared" and e["position"] for e in reports)
    war = _player_war(live)
    assert (
        war["is_active"]
        and war["defender_wants_peace"]
        and not war["attacker_wants_peace"]
    )
    assert war["declared_minute"] == live.state.time.total_minutes
    assert any(
        n.subject == "War declared against us" for n in notices(live.state, PLAYER)
    )
    for branch in (live, restored):
        assert branch.state.globals["sp2_player_country_id"] == 131
        assert "ai_fiscal_131" not in branch.state.globals["sp2_controllers"]
        assert not branch.execute(
            SP2MilitaryAction("ai_fiscal_81", "offer_peace", 81, war_id=war["war_id"])
        ).accepted
        assert branch.execute(
            SP2MilitaryAction(PLAYER, "withdraw_peace", 131, war_id=war["war_id"])
        ).accepted
        assert not _player_war(branch)["defender_wants_peace"]
    for _ in range(5):
        live.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        _matched(live.state, restored.state)
    print(
        "FOREIGN DECLARATIONS",
        wars.select(
            "war_id", "master_attacking", "master_defending", "declared_minute"
        ).rows(),
    )
    print(
        "CONFIRMED",
        len(live.state.tables),
        "tables",
        len(live.state.globals[CONFLICT_CLOCK]),
        "foreign cursors",
    )


def test_every_foreign_grant_at_the_declaration_boundary(tmp_path, monkeypatch):
    """Isolate one hostile tie and one scheduled country per restored world."""
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    source = game.state
    countries = source.tables["sp2_countries"].filter("activated")
    assert countries.filter(pl.col("id") == 2)["nuclear_ready"].item() < 1
    foreign = sorted(set(countries["id"]) - {2})
    assert len(foreign) == 193
    allies = active_allies(source.tables["sp2_treaties"], 2)
    anarchy = set(countries.filter(pl.col("gvt_type") == 1)["id"])
    values = forces(source.tables)
    assert values is not None
    factor = real32(0.25 + real32(1 - real32(source.globals["sp2_ai_aggressiveness"])))
    threshold = real32(factor * values.total.get(2, 0.0))
    expected = {
        cid
        for cid in foreign
        if cid not in allies | anarchy
        and values.total.get(cid, 0.0) > threshold
        and (
            commitment_score(
                countries, cid, values.total[cid], values.total.get(2, 0.0)
            )
            or 0.0
        )
        >= 0.5
    }
    assert expected and expected != set(foreign)
    declared = set()
    for cid in foreign:
        for score in (-60.0, -60.01):
            state = GameState()
            state.restore_checkpoint(source.create_checkpoint())
            due = state.globals[CONFLICT_CLOCK][str(cid)]
            state.time.total_minutes = due
            state.globals["sp2_scheduled_countries"] = [(cid, due / 1440)]
            state.tables["sp2_relations"] = pl.DataFrame(
                {
                    "country_a": [2],
                    "country_b": [cid],
                    "relation": [score],
                    "expected_relation": [0.0],
                }
            )
            review_conflicts(state)
            assert state.globals[CONFLICT_CLOCK][str(cid)] == due + PARTNERSHIP_INTERVAL
            assert state.globals["sp2_controller_countries"][PLAYER] == 2
            assert "ai_fiscal_2" not in state.globals["sp2_controllers"]
            if score == -60.0 or cid not in expected:
                assert "sp2_wars" not in state.tables, (cid, score)
                assert "sp2_war_events" not in state.globals
                assert "sp2_response_history" not in state.tables
                continue
            (war,) = state.tables["sp2_wars"].iter_rows(named=True)
            assert war["attacking_side"] == [cid] and war["master_defending"] == 2
            assert war["declared_minute"] == due and war["defender_wants_peace"]
            assert state.tables["sp2_response_history"][
                "responder_country"
            ].to_list() == [cid]
            (event,) = state.globals["sp2_war_events"]
            assert (event["country"], event["other"], event["minute"]) == (cid, 2, due)
            declared.add(cid)
    assert declared == expected
    print("CONFLICT MATRIX", len(foreign) * 2, "cases", len(declared), "declarations")


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
