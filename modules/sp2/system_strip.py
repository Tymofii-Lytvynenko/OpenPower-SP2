"""Authored system bar, including shortcuts without visible buttons."""

from collections.abc import Callable
from dataclasses import replace
from functools import lru_cache

from sp2.map_text import translate

from src.shared.shortcut_strip import ShortcutSlot, ShortcutStrip
from src.shared.ui_sdk import Frame


def _slot(number: int, action: str, title: str, tooltip: str) -> ShortcutSlot:
    semantic = f"hud.system.{action}"
    return ShortcutSlot(
        number,
        f"btnF{number}",
        f"txtF{number}",
        title,
        tooltip,
        "menu.return" if number == 10 else semantic,
        f"{semantic}.label",
    )


SYSTEM_STRIP = ShortcutStrip(
    template="System_Bar_Window",
    window="System_Bar",
    test_id="hud.system_bar",
    toggle_slot="togMain",
    toggle_id="hud.system.toggle",
    collapsed_width=36.0,
    slots=(
        _slot(1, "help", "Help", "Open help"),
        _slot(2, "chat", "Chat", "Chat requires a multiplayer session"),
        _slot(3, "save", "Save", "Choose a save slot. Press F3 for quick save."),
        _slot(4, "load", "Load", "Load saved game"),
        _slot(5, "objectives", "Objectives", "Scenario objectives"),
        _slot(10, "menu", "Menu", "Main menu"),
    ),
)
_PANELS = {1: "TOOLTIP_HELP", 5: "OBJECTIVES", 6: "HISTORY", 9: "CONSOLE"}


@lru_cache(maxsize=8)
def _translated_strip(code: str) -> ShortcutStrip:
    if code == "en":
        return SYSTEM_STRIP
    return replace(SYSTEM_STRIP, slots=tuple(
        replace(slot, caption=translate(code, slot.caption), tooltip=translate(code, slot.tooltip))
        for slot in SYSTEM_STRIP.slots
    ))


def render_system_strip(
    frame: Frame, *, save: Callable[[str], None], saving: bool
) -> None:
    disabled = {2}
    if saving or frame.toggle_checkpoint_load is None:
        disabled.add(4)
    if saving:
        disabled.add(3)
    if frame.return_to_menu is None:
        disabled.add(10)
    clicked = frame.ui.shortcut_strip(_translated_strip(frame.preferences.language_code), disabled=frozenset(disabled))
    # Keyboard actions remain accessible even when the dock is collapsed.
    for key in (10, 3, 4, *_PANELS):
        if key in disabled or not (clicked == key or frame.ui.function_key(key)):
            continue
        if key == 10:
            if frame.return_to_menu is not None:
                frame.return_to_menu()
        elif key == 3:
            # Preserve the Free Play keyboard shortcut. The authored button
            # opens Save_Game_Window as in SDK sp2_client.cpp:351–361.
            if clicked == key and frame.toggle_checkpoint_save is not None:
                frame.toggle_checkpoint_save(save)
            else:
                save("quick")
        elif key == 4:
            if frame.toggle_checkpoint_load is not None:
                frame.toggle_checkpoint_load()
        else:
            frame.open_panel(_PANELS[key])
        return
