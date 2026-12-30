"""In-session option drafts, automatic checkpoint ownership and recovery."""

import json
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from sp2 import ai_options
from sp2.checkpoints import AutoCheckpoint
from sp2.client_presentation import contribute_client_presentation
from sp2.interactive import start
from sp2.service_panels import SettingsPanel
from src.core.saves import list_profile_saves, save_backup_path
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config, _seed
from test_sp2_pillars import ui_frame


@pytest.fixture
def game(tmp_path):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    _seed(config)
    return start(
        SessionRequest(tmp_path, "seed", PLAYER, None), headless_services(config)
    )


@pytest.mark.parametrize(
    "button,opened,valid,expected",
    [
        ("settings.cancel", True, True, False),
        ("settings.apply", True, True, False),
        ("settings.apply", True, False, True),
        ("", False, True, False),
        ("", True, True, True),
    ],
)
def test_source_window_drafts(button, opened, valid, expected):
    editor = Mock()
    editor.apply.return_value = valid
    frame = replace(ui_frame(click=button), settings_editor=editor)
    frame.ui.window.side_effect = lambda *a, **kw: nullcontext(opened)
    assert SettingsPanel().render(Mock(globals={}), frame) is expected
    layout = frame.ui.window.call_args.kwargs
    assert (layout["layout_template"], layout["w"], layout["h"]) == (
        "Options_Window",
        462,
        329,
    )
    assert editor.discard.called == (button == "settings.cancel" or not opened)
    assert editor.apply.called == (button == "settings.apply")
    assert editor.render.called == opened
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize(
    "name",
    ["", "Quick", "QUICK", "quick", "../outside", " leading", "Cost ", "nul", "A" * 65],
)
def test_manual_and_nonportable_names_rejected_by_factory_and_server(
    game, tmp_path, name
):
    setup = contribute_client_presentation().ui.setup
    with pytest.raises(ValueError):
        setup.autosave_action(PLAYER, name)
    request = AutoCheckpoint(PLAYER, "Valid")
    request.save_name = name
    assert not game.execute(request).accepted
    assert {p.name for p in (tmp_path / "sp2" / "saves").iterdir()} == {"seed"}


def test_automatic_save_ownership_and_round_trip(game, tmp_path):
    root = tmp_path / "sp2" / "saves"
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    assert not game.execute(AutoCheckpoint("other", "Auto")).accepted
    assert game.execute(ActionSaveGame(PLAYER, "quick")).accepted
    quick = (root / "quick" / "meta.json").read_bytes()
    name = "Сесія 0000"
    request = AutoCheckpoint(PLAYER, name)
    assert game.execute(request).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.1)
    assert game.execute(request).accepted
    assert "checkpoint_display" not in game.state.globals
    assert name in {row["name"] for row in list_profile_saves(config, "sp2")}
    loaded = start(
        SessionRequest(tmp_path, name, PLAYER, None), headless_services(config)
    )
    assert loaded.state.time.is_paused
    assert loaded.state.globals["sp2_pending_minutes"] == 240
    assert loaded.state.globals["sp2_player_country_id"] == 1
    assert "checkpoint_display" not in loaded.state.globals
    assert loaded.execute(ActionSaveGame(PLAYER, name)).accepted
    path = root / name / "meta.json"
    manual = path.read_bytes()
    assert not json.loads(manual)["globals"]["checkpoint_display"].get("automatic")
    assert not loaded.execute(request).accepted
    assert (
        path.read_bytes() == manual
        and (root / "quick" / "meta.json").read_bytes() == quick
    )


@pytest.mark.parametrize(
    "content",
    [b"not JSON", b"[]", b"{}", b'{"globals":{"checkpoint_display":{"automatic":1}}}'],
)
def test_no_automatic_overwrite_of_unrecognized_slot(game, tmp_path, content):
    target = tmp_path / "sp2" / "saves" / "Elsewhere"
    target.mkdir()
    marker = target / "meta.json"
    marker.write_bytes(content)
    assert not game.execute(AutoCheckpoint(PLAYER, target.name)).accepted
    assert marker.read_bytes() == content


@pytest.mark.parametrize("primary", [False, True])
def test_autosave_preserves_interrupted_manual_generation(game, tmp_path, primary):
    root = tmp_path / "sp2" / "saves"
    name = "Recovery"
    assert game.execute(ActionSaveGame(PLAYER, name)).accepted
    backup = save_backup_path(root, name)
    (root / name).rename(backup)
    previous = (backup / "meta.json").read_bytes()
    if primary:
        # A failed cleanup can leave both generations in the slot.
        assert game.execute(AutoCheckpoint(PLAYER, "Generated")).accepted
        (root / "Generated").rename(root / name)
    assert not game.execute(AutoCheckpoint(PLAYER, name)).accepted
    assert (root / name).exists() == primary
    assert (backup / "meta.json").read_bytes() == previous


@pytest.mark.parametrize(
    "level", [-0.01, 1.01, True, None, "0.25", float("nan"), float("inf")]
)
def test_invalid_level_cannot_mutate_session_or_profile(game, tmp_path, level):
    assert game.state.globals[ai_options.KEY] == 0.5
    assert not game.execute(ai_options.ChangeAIAggressiveness(PLAYER, level)).accepted
    assert game.state.globals[ai_options.KEY] == 0.5
    assert not (tmp_path / "sp2" / "ai_options.json").exists()


def test_profile_is_for_new_worlds_only_and_separate_from_grants(
    game, tmp_path, monkeypatch
):
    config = _config(Path(__file__).resolve().parents[1], tmp_path)
    grants = dict(game.state.globals["sp2_controller_countries"])
    assert not game.execute(ai_options.ChangeAIAggressiveness("other", 1.0)).accepted
    assert game.execute(ai_options.ChangeAIAggressiveness(PLAYER, 0.0)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "Prior")).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    assert game.execute(ai_options.ChangeAIAggressiveness(PLAYER, 1.0)).accepted
    assert not game.execute(ai_options.ChangeAIAggressiveness(PLAYER, 1.0)).accepted
    assert not game.state.time.is_paused
    assert game.state.globals["sp2_controller_countries"] == grants
    assert not game.state.globals.get("sp2_controllers")
    saved = start(
        SessionRequest(tmp_path, "Prior", PLAYER, None), headless_services(config)
    )
    assert saved.state.globals[ai_options.KEY] == 0.0
    monkeypatch.setattr("sp2.interactive._create", lambda *args: saved)
    fresh = start(
        SessionRequest(tmp_path, None, PLAYER, "1:manual"), headless_services(config)
    )
    assert fresh.state.globals[ai_options.KEY] == 1.0
    assert fresh.state.globals["sp2_controller_countries"] == grants


def test_ai_preference_write_failure_keeps_both_previous_values(
    game, tmp_path, monkeypatch
):
    assert game.execute(ai_options.ChangeAIAggressiveness(PLAYER, 0.75)).accepted
    monkeypatch.setattr(Path, "replace", Mock(side_effect=OSError("read only")))
    outcome = game.execute(ai_options.ChangeAIAggressiveness(PLAYER, 0.2))
    assert not outcome.accepted and "read only" in outcome.message
    assert game.state.globals[ai_options.KEY] == 0.75
    assert ai_options.initial_level(tmp_path / "sp2", 0.5) == 0.75


@pytest.mark.parametrize("level,defenders", [(0.0, [2]), (1.0, [2, 3])])
def test_owner_preference_drives_existing_defense_decision(tmp_path, level, defenders):
    from test_war_reactions import _declare, _world

    state = _world()
    state.globals["sp2_player_id"] = "player"
    change = ai_options.ChangeAIAggressiveness
    assert not ai_options.change_level(
        state, tmp_path, change("ai_fiscal_3", level)
    ).accepted
    assert ai_options.change_level(state, tmp_path, change("player", level)).accepted
    assert _declare(state) == defenders


def test_settings_rejection_stays_open_and_retries_only_on_apply():
    panel = SettingsPanel()
    editor = Mock()
    editor.render.side_effect = lambda profile_controls: profile_controls(False)
    frame = replace(
        ui_frame(click="settings.apply"), settings_editor=editor, show_message=Mock()
    )
    slots = frame.ui.slots.return_value
    slots.meter_slider.return_value = True, 0.75
    state = Mock(globals={ai_options.KEY: 0.5})
    state.journal.command_results = []
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once_with(
        ai_options.ChangeAIAggressiveness("me", 0.75)
    )
    slots.button.side_effect = lambda *args, **kwargs: False
    state.journal.command_results = [{"command_id": "other", "status": "executed"}]
    assert panel.render(state, frame)
    state.journal.command_results.append(
        {"command_id": "ticket", "status": "rejected", "message": "read only"}
    )
    assert panel.render(state, frame)
    frame.show_message.assert_called_once_with("Settings", "read only")
    assert state.globals[ai_options.KEY] == 0.5
    assert frame.net_client.send_action.call_count == 1


@pytest.mark.parametrize("ticket", ["", "lost"])
def test_settings_queue_failure_or_missing_receipt_leaves_manual_retry(
    monkeypatch, ticket
):
    clock = Mock(return_value=0.0)
    monkeypatch.setattr("sp2.service_panels.monotonic", clock)
    editor = Mock()
    editor.render.side_effect = lambda profile_controls: profile_controls(False)
    frame = replace(
        ui_frame(click="settings.apply"), settings_editor=editor, show_message=Mock()
    )
    frame.net_client.send_action.return_value = ticket
    slots = frame.ui.slots.return_value
    slots.meter_slider.return_value = True, 0.2
    state = Mock(globals={ai_options.KEY: 0.5})
    state.journal.command_results = []
    panel = SettingsPanel()
    assert panel.render(state, frame)
    if ticket:
        assert panel.render(state, frame)
    slots.button.side_effect = lambda *args, **kwargs: False
    clock.return_value = 121
    assert panel.render(state, frame)
    assert panel.render(state, frame)
    frame.show_message.assert_called_once()
    assert frame.net_client.send_action.call_count == 1
    slots.button.side_effect = lambda slot, *args, **kwargs: (
        slot == "btnConfirm" and kwargs["enabled"]
    )
    frame.net_client.send_action.return_value = "retry"
    assert panel.render(state, frame)
    assert frame.net_client.send_action.call_count == 2
    state.journal.command_results = [{"command_id": "retry", "status": "executed"}]
    assert not panel.render(state, frame)
