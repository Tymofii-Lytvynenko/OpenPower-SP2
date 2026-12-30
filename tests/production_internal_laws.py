"""Exercise the installed world's law vectors and persisted political reports."""

from pathlib import Path

import polars as pl
from sp2.domestic import DomesticAction
from sp2.interactive import start
from sp2.internal_laws import LAW_FIELDS, InternalLawsAction, execute_laws, group_status
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config


def test_installed_policies_and_continuation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    tables = live.state.tables
    countries = tables["sp2_countries"].filter("activated")
    pairs = tables["sp2_relations"]
    groups = 0
    for row in countries.iter_rows(named=True):
        actor = row["id"]
        game = GameState(tables=dict(tables), globals={
            "sp2_player_country_id": actor, "sp2_controller_countries": {"p": actor},
        })
        flags = [not row.get(field, row["internal_laws"][i]) for i, field in enumerate(LAW_FIELDS)]
        edits = [(field, 0, enabled) for field, enabled in zip(LAW_FIELDS, flags, strict=True)]
        for kind in ("language", "religion"):
            ids = row[kind + "_ids"]
            if ids and sum(row[kind + "_populations"]):
                old = group_status(row, kind, ids[0])
                edits.append((kind, ids[0], "legal" if old == "official" else "official"))
                groups += 1
        order = InternalLawsAction("p", actor, tuple(edits))
        outcome = execute_laws(game, order)
        assert outcome.accepted, (actor, outcome.reason)
        after = game.tables["sp2_countries"].filter(pl.col("id") == actor).row(0, named=True)
        assert after["internal_laws"] == flags
        events = game.globals["sp2_political_events"]
        assert len(events) == len(edits)
        assert {(e["field"], e["key"], e["new"]) for e in events} == set(edits)
        assert all(e["country"] == actor for e in events)
        unrelated = (pl.col("country_a") != actor) & (pl.col("country_b") != actor)
        changed = game.tables["sp2_relations"]
        assert changed.filter(unrelated).equals(pairs.filter(unrelated))
        assert changed["relation"].is_between(-100, 100).all()
        assert execute_laws(game, order).reason == "Unchanged"
        assert game.globals["sp2_political_events"] == events
    print("Countries", countries.height, "laws", countries.height * len(LAW_FIELDS), "groups", groups)

    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.1)
    assert live.execute(ActionSetPaused(PLAYER, True)).accepted
    enabled = countries.filter(pl.col("id") == 1)["freedom_of_speech"].item()
    assert live.execute(DomesticAction(PLAYER, 1, "freedom_of_speech", not enabled)).accepted
    assert live.execute(InternalLawsAction(PLAYER, 1, (("language", 2, "official"),))).accepted
    assert live.execute(ActionSaveGame(PLAYER, "laws")).accepted
    restored = start(SessionRequest(tmp_path, "laws", PLAYER, None), services)
    for branch in live, restored:
        assert branch.state.time.is_paused
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(3.0)
    for _ in range(30):
        restored.advance(0.1)
    for branch in live, restored:
        assert branch.execute(InternalLawsAction(PLAYER, 1, (("freedom_of_speech", 0, enabled),))).accepted
        events = branch.state.globals["sp2_political_events"]
        assert [event["field"] for event in events] == ["freedom_of_speech", "language", "freedom_of_speech"]
        assert events[-1]["minute"] - events[0]["minute"] == 5 * 1440
    assert live.state.time == restored.state.time
    assert live.state.globals["sp2_political_events"] == restored.state.globals["sp2_political_events"]
    assert live.state.tables.keys() == restored.state.tables.keys()
    for key, table in live.state.tables.items():
        assert restored.state.tables[key].equals(table), key
    print("Continuation", len(live.state.tables), "tables")
