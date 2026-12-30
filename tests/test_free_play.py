"""Free play uses the same player envelope and checkpoint path as the client."""

from pathlib import Path
from unittest.mock import Mock

import pytest
from sp2.client_presentation import StrategicHUD, contribute_client_presentation
from sp2.country_management import ManageForeignCountries
from sp2.interactive import start
from src.core.saves import list_profile_saves
from src.server.session import ModuleSession, headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.commands import CommandEnvelope
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config, _seed


@pytest.fixture
def session(tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    _seed(config)
    return start(
        SessionRequest(tmp_path, "seed", PLAYER, None), headless_services(config)
    )


@pytest.mark.parametrize("minutes", [328, 495720, 1_440_001])
def test_legacy_paused_checkpoint_seeds_day_without_settling_pending_minutes(session, tmp_path, minutes):
    session.state.time.total_minutes = minutes
    session.state.globals.pop("sp2_game_time_days", None)
    session.state.globals["sp2_pending_minutes"] = 1439
    assert session.execute(ActionSaveGame(PLAYER, "before_tick")).accepted
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    loaded = start(SessionRequest(tmp_path, "before_tick", PLAYER, None), headless_services(config))
    assert loaded.state.time.is_paused
    assert loaded.state.globals["sp2_game_time_days"] == minutes / 1440
    assert loaded.state.globals["sp2_pending_minutes"] == 1439
    assert loaded.state.time.total_minutes == minutes


def test_named_checkpoint_validates_before_writing_and_restores(session, tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    assert session.execute(ActionSaveGame(PLAYER, "quick")).accepted
    root = tmp_path / "sp2" / "saves"
    quick = (root / "quick" / "meta.json").read_bytes()
    unrelated = root / "Notes"
    unrelated.mkdir()
    marker = unrelated / "draft.txt"
    marker.write_bytes(b"keep")
    before = set(root.iterdir())
    assert not session.execute(ActionSaveGame(PLAYER, "Notes")).accepted
    assert marker.read_bytes() == b"keep"
    for name in ("", " quick", "quick ", "../quick", "a\\b", "C:/bad", "nul", "Com1",
                 "LPT²", "CON", "a" * 65):
        assert not session.execute(ActionSaveGame(PLAYER, name)).accepted
    assert not session.execute(ActionSaveGame("foreign", "quick")).accepted
    assert set(root.iterdir()) == before
    assert session.execute(ActionSetGameSpeed(PLAYER, 4)).accepted
    name = "Київ 01"
    assert session.execute(ActionSaveGame(PLAYER, name)).accepted
    assert (root / "quick" / "meta.json").read_bytes() == quick
    restored = start(SessionRequest(tmp_path, name, PLAYER, None), headless_services(config))
    assert restored.state.time.is_paused and restored.state.time.speed_level == 4


def test_load_list_uses_player_and_accepted_time_without_mutating_clock(session, tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    session.state.globals["sp2_country_labels"] = {"1": "Country One", "2": "Country Two"}
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    session.advance(2.5)
    assert session.execute(ActionSaveGame(PLAYER, "shown")).accepted
    row = next(r for r in list_profile_saves(config, "sp2") if r["name"] == "shown")
    assert row["country_tag"] == "Country One"
    assert row["game_time"] == "2001-01-01 01:15"
    assert "checkpoint_display" not in session.state.globals
    loaded = start(SessionRequest(tmp_path, "shown", PLAYER, None), headless_services(config))
    assert loaded.state.time.total_minutes == 0
    assert loaded.state.globals["sp2_pending_minutes"] == 75
    assert "checkpoint_display" not in loaded.state.globals


@pytest.mark.parametrize("level,minutes", tuple(enumerate((3, 6, 12, 60, 240), 1)))
def test_free_play_speed_and_pause(session, level, minutes):
    state = session.state
    assert state.globals["sp2_mode"] == "free_play"
    assert state.time.is_paused
    assert session.execute(ActionSetGameSpeed(PLAYER, level)).accepted
    session.advance(0.1)
    assert state.globals.get("sp2_pending_minutes", 0) == 0
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    session.advance(0.1)
    assert state.globals["sp2_pending_minutes"] == minutes
    assert session.execute(ActionSetPaused(PLAYER, True)).accepted
    session.advance(10)
    assert state.globals["sp2_pending_minutes"] == minutes


def test_partial_day_resume(session, tmp_path):
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    session.advance(0.05)
    assert session.execute(ActionSetGameSpeed(PLAYER, 2)).accepted
    assert session.execute(ActionSaveGame(PLAYER, "running")).accepted
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    restored = start(
        SessionRequest(tmp_path, "running", PLAYER, None), headless_services(config)
    )
    assert restored.state.time.is_paused
    assert restored.state.time.speed_level == 2
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for game in (session, restored):
        game.advance(0.025)
        assert game.state.globals["sp2_pending_minutes"] == 3
        assert game.state.globals["sp2_minute_millionths"] == 0
    session.advance(24.0)
    for _ in range(240):
        restored.advance(0.1)
    assert session.state.time == restored.state.time
    assert restored.state.time.total_minutes == 1440
    assert restored.state.globals["sp2_pending_minutes"] == 3
    assert session.state.tables.keys() == restored.state.tables.keys()
    for name, table in session.state.tables.items():
        assert table.equals(restored.state.tables[name]), name


@pytest.mark.parametrize(
    "key,value",
    (
        ("sp2_mode", "campaign"),
        ("sp2_controllers", {"ai": {"pilot": {}}}),
        ("sp2_pending_minutes", 1440),
        ("sp2_pending_minutes", True),
        ("sp2_minute_millionths", -1),
        ("sp2_minute_millionths", 1_000_000),
    ),
)
def test_incompatible_checkpoint_cannot_start_free_play(session, tmp_path, key, value):
    session.state.globals[key] = value
    assert session.execute(ActionSaveGame(PLAYER, "invalid")).accepted
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    with pytest.raises(ValueError, match="Free play|free play"):
        start(SessionRequest(tmp_path, "invalid", PLAYER, None), services)


@pytest.mark.parametrize("grants", [None, {}, {PLAYER: 2}, {PLAYER: True}])
def test_restore_does_not_recreate_a_missing_player_grant(session, tmp_path, grants):
    session.state.globals["sp2_controller_countries"] = grants
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    assert services.save(tmp_path / "sp2", "bad_grant", session.state)
    with pytest.raises(ValueError, match="player grant"):
        start(SessionRequest(tmp_path, "bad_grant", PLAYER, None), services)


def test_denied_clock_orders_and_stale_replays(session):
    state = session.state
    state.globals["sp2_controller_countries"]["ai"] = 1
    for action in (
        ActionSetPaused("ai", False),
        ActionSetGameSpeed("other", 2),
        ActionSetPaused(PLAYER, 1),
        ActionSetPaused(PLAYER, "false"),
        *(ActionSetGameSpeed(PLAYER, value) for value in (False, 0, -1, 6, 2.5, "3")),
    ):
        assert not session.execute(action).accepted
    assert state.time.is_paused and state.time.speed_level == 1
    host = ModuleSession(session)
    for key, seq, speed in (("first", 1, 3), ("first", 2, 2), ("old", 1, 4)):
        host.receive_command(
            CommandEnvelope(key, PLAYER, seq, ActionSetGameSpeed(PLAYER, speed))
        )
        host.tick(0.1)
    assert state.time.speed_level == 3
    assert [r["status"] for r in state.journal.command_results] == [
        "executed",
        "rejected",
        "rejected",
    ]
    state.globals["sp2_controller_countries"].pop(PLAYER)
    assert not session.execute(ActionSetPaused(PLAYER, False)).accepted


def test_save_waits_for_matching_final_result_and_reports_failure_once(session):
    hud, frame = StrategicHUD(), Mock()
    hud.pending = "save"
    for ticket, status in (("other", "executed"), ("save", "processed")):
        session.state.journal.append_command_result({"command_id": ticket, "status": status})
        hud._poll_save_result(session.state, frame)
        assert hud.pending == "save"
    frame.show_message.assert_not_called()
    session.state.journal.append_command_result(
        {"command_id": "save", "status": "rejected", "code": "invalid_slot"}
    )
    hud._poll_save_result(session.state, frame)
    hud._poll_save_result(session.state, frame)
    assert hud.pending is None and hud.feedback == "Save failed"
    frame.show_message.assert_called_once_with("Save game", "invalid_slot")


def test_clock_menu_waits_for_receipt_and_keeps_local_identity(session):
    hud, frame, bar = StrategicHUD(), Mock(), Mock()
    frame.net_client.player_id = PLAYER
    frame.net_client.send_action.return_value = "intent"
    frame.ui.popup_menu.return_value = "clock.toggle"
    frame.selected_country_id = 2
    for _ in range(2):
        hud._clock(session.state, frame, bar)
    frame.net_client.send_action.assert_called_once_with(ActionSetPaused(PLAYER, False))
    assert session.state.time.is_paused
    session.state.journal.append_command_result(
        {"command_id": "intent", "status": "processed"}
    )
    hud._clock(session.state, frame, bar)
    assert hud.clock_pending == "intent"
    frame.net_client.send_action.assert_called_once()
    session.state.journal.append_command_result(
        {"command_id": "intent", "status": "rejected", "message": "Clock is locked"}
    )
    frame.ui.popup_menu.return_value = None
    hud._clock(session.state, frame, bar)
    hud._clock(session.state, frame, bar)
    frame.show_message.assert_called_once_with("Clock", "Clock is locked")
    assert hud.clock_pending is None and hud.feedback == "Clock change rejected"
    assert contribute_client_presentation().ui.setup.start_label == "Start Free Play"


def test_foreign_ai_is_a_paused_player_action_and_waits_for_receipt(session):
    hud, frame, bar = StrategicHUD(), Mock(), Mock()
    frame.net_client.player_id = PLAYER
    frame.net_client.send_action.return_value = "manage"
    frame.ui.popup_menu.return_value = "clock.management"
    state = session.state
    state.time.is_paused = False
    hud._clock(state, frame, bar)
    assert "clock.management" not in dict(frame.ui.popup_menu.call_args.args[2])
    frame.net_client.send_action.assert_not_called()
    state.time.is_paused = True
    frame.net_client.player_id = "visitor"
    hud._clock(state, frame, bar)
    frame.net_client.send_action.assert_not_called()
    frame.net_client.player_id = PLAYER
    hud._clock(state, frame, bar)
    assert "Enable AI" in dict(frame.ui.popup_menu.call_args.args[2])["clock.management"]
    hud._clock(state, frame, bar)
    frame.net_client.send_action.assert_called_once_with(ManageForeignCountries(PLAYER, True))
    assert not state.globals.get("sp2_foreign_management")
    state.journal.append_command_result({"command_id": "manage", "status": "rejected",
                                         "message": "No available foreign administrations"})
    frame.ui.popup_menu.return_value = None
    hud._clock(state, frame, bar)
    frame.show_message.assert_called_once_with("Foreign AI", "No available foreign administrations")
    assert hud.clock_pending is None
    state.globals["sp2_foreign_management"] = True
    frame.ui.popup_menu.return_value = "clock.management"
    hud._clock(state, frame, bar)
    frame.net_client.send_action.assert_called_with(ManageForeignCountries(PLAYER, False))
