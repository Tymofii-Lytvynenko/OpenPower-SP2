"""Opt-in native world check for regional events across real checkpoints."""

from pathlib import Path

import polars as pl
from sp2.economic_events import EVENT_COLUMNS, economic_partners
from sp2.interactive import start
from sp2.systems.sp2_random_events import ECONOMIC_EVENT_CATALOG
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_first_economic_event_survives_restore_on_both_sides(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    regions = game.state.tables["sp2_territories"]
    for field in EVENT_COLUMNS.values():
        assert regions[field].dtype == pl.Float32
        assert regions[field].null_count() == 0
        assert 0 <= regions[field].min() <= regions[field].max() < 1
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    # Locate a real event with the installed rates. No test trigger or
    # predetermined country is injected into the server.
    assert game.execute(ActionSaveGame(PLAYER, "opening")).accepted
    for day in range(1, 181):
        game.advance(0.6)
        if game.state.globals.get("sp2_economic_events"):
            break
    observed = game.state.globals["sp2_economic_events"]
    assert observed
    game = start(SessionRequest(tmp_path, "opening", PLAYER, None), services)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(day - 1):
        game.advance(0.6)
    assert not game.state.globals.get("sp2_economic_events")
    game.advance(0.2)

    for slot in ("before-event", "after-event"):
        assert game.execute(ActionSaveGame(PLAYER, slot)).accepted
        restored = start(SessionRequest(tmp_path, slot, PLAYER, None), services)
        assert restored.state.time.is_paused
        assert restored.state.globals.get(
            "sp2_economic_events"
        ) == game.state.globals.get("sp2_economic_events")
        assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        assert game.state.time == restored.state.time
        assert game.state.tables.keys() == restored.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.equals(restored.state.tables[name]), name
        events = game.state.globals["sp2_economic_events"]
        assert restored.state.globals["sp2_economic_events"] == events
        assert restored.state.globals["sp2_player_country_id"] == 2
        assert events[: len(observed)] == observed
        if slot == "before-event":
            assert events == observed
        event = events[0]
        assert event["event"] in EVENT_COLUMNS.values()
        assert (day - 1) * 24 < event["hour"] <= day * 24 + 24
        owner = regions.filter(pl.col("id") == event["region"])["country_id"].item()
        assert owner == event["country"]
        spec = ECONOMIC_EVENT_CATALOG[event["event"]]
        partners = economic_partners(game.state.tables["sp2_treaties"], owner)
        assert event["partners"] == (len(partners) if spec.friend_resource_pct else 0)
        print(slot, event, len(game.state.tables), "tables")
