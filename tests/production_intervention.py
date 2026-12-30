"""A second conflict changes a neutral country's assessment of the first war."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems import sp2_military
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_player_notices import notices
from test_session_lifecycle import _config


def _defenders(game, war_id=1):
    row = game.state.tables["sp2_wars"].filter(pl.col("war_id") == war_id).row(0, named=True)
    assert row["master_attacking"] == 2
    assert row["master_defending"] == (80 if war_id == 1 else 32)
    assert row["is_active"] == (war_id == 1)
    return row["defending_side"]


def _matched(original, restored):
    assert original.time == restored.time
    assert original.globals == restored.globals
    assert original.tables.keys() == restored.tables.keys()
    for name, table in original.tables.items():
        assert table.equals(restored.tables[name]), name


def _session(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    return live, services


def test_observers_can_join_at_declaration_before_a_second_order(tmp_path, monkeypatch):
    live, services = _session(tmp_path, monkeypatch)
    pairs = live.state.tables["sp2_relations"]
    pair = (pl.col("country_a") == 2) & (pl.col("country_b") == 32)
    assert pairs.filter(pair)["relation"].item() > 0
    assert live.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=184)).accepted
    row, = live.state.tables["sp2_wars"].iter_rows(named=True)
    assert row["master_attacking"] == 2 and row["master_defending"] == 184
    assert row["defending_side"] == [
        184, 9, 17, 32, 46, 48, 59, 63, 68, 70, 79, 86, 87, 89, 104, 123, 124, 129, 138, 139, 161, 183,
    ]
    assert live.state.tables["sp2_relations"].filter(pair)["relation"].item() == -100
    assert live.execute(ActionSaveGame(PLAYER, "immediate")).accepted
    replay = start(SessionRequest(tmp_path, "immediate", PLAYER, None), services)
    result = live.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=32))
    assert not result.accepted and "already at war" in result.message
    _matched(live.state, replay.state)


def test_intervention_after_separate_peace(tmp_path, monkeypatch):
    live, services = _session(tmp_path, monkeypatch)
    # Target 184 now provokes immediate allied intervention. Target 80
    # keeps the first war bilateral until a second declaration changes the evidence.
    assert live.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=80)).accepted
    assert _defenders(live) == [80]
    initial = live.state.globals["sp2_war_opposition"]["2"]
    assert live.execute(ActionSaveGame(PLAYER, "single")).accepted
    control = start(SessionRequest(tmp_path, "single", PLAYER, None), services)
    assert live.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=32)).accepted
    assert live.execute(SP2MilitaryAction(PLAYER, "offer_peace", 2, war_id=2)).accepted
    second = [32, 17, 46, 48, 63, 68, 70, 79, 80, 87, 104, 123, 129, 138, 139, 161, 177, 183, 184]
    assert _defenders(live, 2) == second
    assert _defenders(live) == [80]
    assert live.state.globals["sp2_war_opposition"]["2"] > initial
    assert live.execute(ActionSaveGame(PLAYER, "review")).accepted
    replay = start(SessionRequest(tmp_path, "review", PLAYER, None), services)
    assert replay.state.globals["sp2_war_opposition"] == live.state.globals["sp2_war_opposition"]
    forged = SP2MilitaryAction("ai_fiscal_32", "join_defenders", 32, war_id=1)
    for branch in live, replay, control:
        assert not branch.execute(forged).accepted
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    participants = {80}
    review = sp2_military.scheduled_interventions

    def observe_turns(state, values):
        # A country rotation can split a day. At day end the snapshot
        # retains only the final batch, which excludes country 184's turn.
        if state is live.state:
            turns = dict(state.globals["sp2_scheduled_countries"])
            participants.update(set(second).intersection(turns))
        return review(state, values)

    monkeypatch.setattr(sp2_military, "scheduled_interventions", observe_turns)
    for day in range(1, 21):
        live.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(live.state, replay.state)
        assert _defenders(live) == sorted(participants)
        assert (32 in participants) == (day >= 3)
        assert _defenders(live, 2) == second
        if day <= 3:
            control.advance(0.6)
            assert _defenders(control) == [80]
        if day == 3:
            assert 32 in dict(live.state.globals["sp2_scheduled_countries"])
            relations = live.state.tables["sp2_relations"]
            assert relations.filter(pl.col("country_a") == 2, pl.col("country_b") == 32)["relation"].item() == -100
            assert any(n.subject == "Joined the defense" for n in notices(live.state, PLAYER))
            assert not any(n.subject == "Joined the defense" for n in notices(live.state, "observer"))
    history = live.state.tables["sp2_response_history"].filter(pl.col("outcome") == "joined_defense")
    assert history.height == len(second) - 1
    assert set(history.select("player_country", "responder_country", "proposal_id").rows()) == {
        (2, cid, 1) for cid in second if cid != 80
    }
    assert live.state.globals["sp2_player_country_id"] == 2
    assert "ai_fiscal_2" not in live.state.globals["sp2_controller_countries"]
    entry = history.filter(pl.col("responder_country") == 32)["game_minute"].item()
    print("LATE DEFENSE", entry, day, len(live.state.tables), "matching tables")
