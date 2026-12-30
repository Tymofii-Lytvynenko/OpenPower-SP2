"""Session-local HUD bindings without opening the graphical runtime."""

from contextlib import nullcontext
from unittest.mock import Mock

import polars as pl
from sp2.client_presentation import StrategicHUD
from src.shared.actions import ActionSaveGame
from src.shared.state import GameState


def test_snapshot_identity_selection_and_server_feedback():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "available_money": [300.0, 20.0],
                    "personal_income_tax": [0.1, 0.4],
                }
            ),
            "sp2_territories": pl.DataFrame({"id": [27], "country_id": [2]}),
        }
    )
    state.globals.update(
        sp2_player_country_id=1, sp2_country_labels={"1": "Player", "2": "Other"}
    )
    state.time.is_paused = True
    bar = Mock()
    bar.button.return_value = False
    bar.toggle.return_value = (False, True)
    frame = Mock(selected_region_id=27, selected_unit_ids=frozenset())
    frame.panel_visible.return_value = False
    frame.ui.dock.return_value = nullcontext(bar)
    frame.ui.function_key.side_effect = lambda n: n == 3
    frame.net_client.player_id = "owner"
    frame.net_client.send_action.return_value = "save"
    hud = StrategicHUD()
    hud(state, frame)
    hud(state, frame)
    frame.net_client.send_action.assert_called_once_with(
        ActionSaveGame("owner", "quick")
    )
    text = {c.kwargs["test_id"]: c.args[1] for c in bar.text_at.call_args_list}
    assert text["hud.country"] == "Player"
    assert "#27 | Other" in text["hud.ticker"]
    assert "$300" in text["hud.ticker"] and "Income --" in text["hud.ticker"]
    assert hud.feedback == "Saving..."
    frame.ui.function_key.side_effect = lambda n: n == 10
    state.journal.append_command_result({"command_id": "other", "status": "executed"})
    hud(state, frame)
    assert hud.pending == "save"
    frame.return_to_menu.assert_called_once()
    state.journal.append_command_result({"command_id": "save", "status": "rejected"})
    hud(state, frame)
    assert hud.feedback == "Save failed" and hud.pending is None
    assert StrategicHUD().feedback == ""


def test_named_save_waits_for_dialog_and_surfaces_server_rejection():
    state = GameState(tables={"sp2_countries": pl.DataFrame({"id": [1]})})
    state.globals["sp2_player_country_id"] = 1
    frame, bar = Mock(selected_region_id=None, selected_unit_ids=frozenset()), Mock()
    frame.panel_visible.return_value = False
    bar.button.return_value = False
    bar.toggle.return_value = (False, False)
    frame.ui.dock.return_value = nullcontext(bar)
    frame.ui.function_key.return_value = False
    frame.ui.shortcut_strip.return_value = 3
    frame.net_client.player_id = "owner"
    frame.net_client.send_action.return_value = "named"
    hud = StrategicHUD()
    hud(state, frame)
    frame.net_client.send_action.assert_not_called()
    submit = frame.toggle_checkpoint_save.call_args.args[0]
    submit("Київ 01")
    submit("different")
    frame.net_client.send_action.assert_called_once_with(ActionSaveGame("owner", "Київ 01"))
    frame.ui.shortcut_strip.return_value = None
    state.journal.append_command_result(
        {"command_id": "named", "status": "rejected", "message": "Disk full"}
    )
    hud(state, frame)
    frame.show_message.assert_called_once_with("Save game", "Disk full")
    assert hud.pending is None


def test_central_bar_starts_at_flag_and_routes_meters_to_launchers():
    state = GameState(tables={"sp2_countries": pl.DataFrame({"id": [1]})})
    state.globals["sp2_player_country_id"] = 1
    frame, bar = Mock(selected_region_id=None, selected_unit_ids=frozenset()), Mock()
    frame.panel_visible.return_value = False
    bar.button.return_value = False
    bar.toggle.return_value = (False, False)
    frame.ui.dock.return_value = nullcontext(bar)
    frame.ui.function_key.return_value = False
    StrategicHUD()(state, frame)
    frame.ui.dock.assert_called_once_with("Main_Bar", "hud.central_bar", content_origin=("btnFlag", 12, 10))
    assert [c.args[:2] for c in frame.ui.panel_meter.call_args_list] == [
        ("POL", "Main_Bar/frmMeterPolitic"),
        ("MIL", "Main_Bar/frmMeterMilitary"),
        ("ECO", "Main_Bar/frmMeterEconomic"),
    ]
    bar.segmented_meter.assert_not_called()
    assert not any(c.args[2].startswith("hud.central.") for c in bar.button.call_args_list)
