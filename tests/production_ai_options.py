"""Opt-in BYOD replay across an AI profile change and scheduled foreign reviews."""

from copy import deepcopy
from pathlib import Path

import polars as pl
from sp2.ai_options import KEY, ChangeAIAggressiveness
from sp2.client_presentation import contribute_client_presentation
from sp2.country_management import ManageForeignCountries, validate_management
from sp2.interactive import start
from sp2.world_provider import build_sp2_world, validate_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def test_every_active_player_keeps_exclusive_control(tmp_path, monkeypatch):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    installation = discover_sp2_installation()
    world = build_sp2_world(
        installation.mod_dir / "save" / "usa_day0.gss", installation.root
    )
    countries = (
        world.tables["sp2_countries"].filter(pl.col("activated"))["id"].to_list()
    )
    assert len(countries) > 100
    # Repeat selection and session construction without reimporting the same files.
    monkeypatch.setattr(
        "sp2.interactive.build_sp2_world", lambda path, root: deepcopy(world)
    )
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    setup = contribute_client_presentation().ui.setup
    assert setup.new_game_toggle.default is True
    choices = setup.choices(world)
    assert {int(value) for value, label in choices if label} == set(countries)
    for value, _ in choices:
        player = int(value)
        selected = setup.new_game_toggle.encode(value, True)
        game = start(SessionRequest(tmp_path, None, PLAYER, selected), services)
        foreign = {f"ai_fiscal_{c}": c for c in countries if c != player}
        for step, enabled in enumerate((True, False, True)):
            if step:
                assert game.execute(ManageForeignCountries(PLAYER, enabled)).accepted
            data = game.state.globals
            assert game.state.time.is_paused
            assert data["sp2_player_country_id"] == player
            assert data["sp2_foreign_management"] is enabled
            expected = foreign if enabled else {}
            assert data["sp2_controller_countries"] == {PLAYER: player, **expected}
            assert data["sp2_controllers"].keys() == expected.keys()
            validate_management(game.state)
    print(
        "Exclusive player control",
        len(countries),
        "selections",
        len(countries) - 1,
        "foreign",
    )


def test_managed_profile_replay(tmp_path, monkeypatch):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    new_game = SessionRequest(tmp_path, None, PLAYER, "1")
    original = start(new_game, services)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "0")
    data = original.state.globals
    level = 0.75 if data[KEY] != 0.75 else 0.25
    assert original.execute(ChangeAIAggressiveness(PLAYER, level)).accepted
    assert original.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert original.execute(ActionSetPaused(PLAYER, False)).accepted
    original.advance(0.1)
    assert data["sp2_pending_minutes"] == 240
    assert original.execute(ActionSaveGame(PLAYER, "before_reviews")).accepted

    # Another world changes the local default before the first world is restored.
    separate = start(new_game, services)
    assert separate.state.globals[KEY] == level
    assert not separate.state.globals.get("sp2_controllers")
    assert separate.execute(ChangeAIAggressiveness(PLAYER, 1 - level)).accepted
    restored = start(SessionRequest(tmp_path, "before_reviews", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.state.globals[KEY] == level == data[KEY]
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    initial = original.state.time.total_minutes
    for day in range(1, 92):
        for _ in range(6):
            original.advance(0.1)
        restored.advance(0.6)
        if day not in (1, 30, 60, 90, 91):
            continue
        left, right = original.state, restored.state
        assert (
            left.time == right.time and left.time.total_minutes == initial + 1440 * day
        )
        assert left.tables.keys() == right.tables.keys()
        for name, table in left.tables.items():
            assert table.equals(right.tables[name]), (day, name)
        for key in (
            KEY,
            "sp2_controllers",
            "sp2_controller_countries",
            "sp2_foreign_management",
            "sp2_next_development_review",
            "sp2_next_membership_review",
            "sp2_next_conflict_reviews",
            "sp2_war_events",
            "sp2_economic_events",
            "sp2_pending_minutes",
            "sp2_minute_millionths",
            "sp2_fiscal_review_diagnostics",
        ):
            assert left.globals.get(key) == right.globals.get(key), (day, key)
        for state in (left, right):
            validate_sp2_world(state)
            validate_management(state)
            assert state.globals[KEY] == level
            assert state.globals["sp2_pending_minutes"] == 240
            assert state.globals["sp2_controller_countries"][PLAYER] == 1
            roster = state.globals["sp2_controllers"]
            assert len(roster) > 100
            assert all(entry["config"]["country_id"] != 1 for entry in roster.values())
        print(
            "AI PROFILE",
            day,
            level,
            len(left.tables),
            "matching tables",
            len(roster),
            "foreign",
            flush=True,
        )
