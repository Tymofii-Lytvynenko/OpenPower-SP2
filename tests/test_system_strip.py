"""Exercise the authored command bindings without a native window."""

from unittest.mock import Mock

import pytest
from sp2.system_strip import SYSTEM_STRIP, render_system_strip


@pytest.mark.parametrize(
    "key,panel",
    [(1, "TOOLTIP_HELP"), (5, "OBJECTIVES"), (6, "HISTORY"), (9, "CONSOLE")],
)
def test_keyboard_routes_remain_available_with_no_visible_click(key, panel):
    frame = Mock()
    frame.ui.shortcut_strip.return_value = None
    frame.ui.function_key.side_effect = lambda number: number == key
    render_system_strip(frame, save=Mock(), saving=False)
    frame.open_panel.assert_called_once_with(panel)


def test_save_and_menu_preserve_ids_and_dispatch_once():
    by_key = {slot.key: slot for slot in SYSTEM_STRIP.slots}
    assert by_key[3].test_id == "hud.system.save"
    assert by_key[10].test_id == "menu.return"
    frame = Mock()
    frame.toggle_checkpoint_save = None
    save = Mock()
    frame.ui.shortcut_strip.return_value = 3
    frame.ui.function_key.side_effect = lambda number: number == 3
    render_system_strip(frame, save=save, saving=False)
    render_system_strip(frame, save=save, saving=True)
    save.assert_called_once_with("quick")
    frame.ui.shortcut_strip.assert_called_with(
        SYSTEM_STRIP, disabled=frozenset({2, 3, 4})
    )
    frame.ui.shortcut_strip.return_value = 10
    render_system_strip(frame, save=save, saving=False)
    frame.return_to_menu.assert_called_once_with()
    save.assert_called_once_with("quick")


def test_save_button_opens_slot_selection_but_keyboard_still_saves_quick():
    frame = Mock()
    frame.ui.function_key.side_effect = lambda number: number == 3
    frame.ui.shortcut_strip.return_value = 3
    save = Mock()
    render_system_strip(frame, save=save, saving=False)
    frame.toggle_checkpoint_save.assert_called_once_with(save)
    save.assert_not_called()
    render_system_strip(frame, save=save, saving=True)
    frame.toggle_checkpoint_save.assert_called_once_with(save)
    frame.ui.shortcut_strip.return_value = None
    render_system_strip(frame, save=save, saving=False)
    save.assert_called_once_with("quick")


@pytest.mark.parametrize("key", [2, 4])
def test_unavailable_actions_do_not_dispatch(key):
    frame = Mock()
    frame.toggle_checkpoint_load = None
    save = Mock()
    frame.ui.function_key.side_effect = lambda number: number == key
    frame.ui.shortcut_strip.return_value = key
    render_system_strip(frame, save=save, saving=False)
    save.assert_not_called()
    frame.return_to_menu.assert_not_called()
    frame.open_panel.assert_not_called()


@pytest.mark.parametrize("click", [True, False])
def test_sdk_load_shortcut_respects_pending_save(click):
    frame = Mock()
    frame.ui.shortcut_strip.return_value = 4 if click else None
    frame.ui.function_key.side_effect = lambda key: key == 4
    save = Mock()
    render_system_strip(frame, save=save, saving=True)
    frame.toggle_checkpoint_load.assert_not_called()
    render_system_strip(frame, save=save, saving=False)
    frame.toggle_checkpoint_load.assert_called_once_with()
    frame.open_panel.assert_not_called()
    frame.return_to_menu.assert_not_called()
    save.assert_not_called()
