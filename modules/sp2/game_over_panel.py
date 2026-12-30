"""Modal Game_Over_Window displaying end-state events (bankruptcy / conquest)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

from sp2.country_labels import country_label
from src.shared.ui_sdk import Frame, Snapshot

TEMPLATE = "Game_Over_Window"


def _describe_end_state(
    state: Snapshot, event: Mapping[str, object]
) -> tuple[str, str]:
    reason = str(event.get("reason") or "game_over")
    cid = event.get("country_id")
    nation = country_label(state, cid) if type(cid) is int else "Your country"
    if reason == "economic_failure":
        headline = f"{nation} has declared sovereign bankruptcy."
        detail = (
            "Debt interest exceeded sustainable national revenues. Public programs "
            "were slashed, heavy equipment and covert cells were disbanded, and "
            "debt was restructured to zero."
        )
        return headline, detail
    if reason == "conquered":
        conqueror = event.get("conqueror_id")
        victor = (
            country_label(state, conqueror)
            if type(conqueror) is int
            else "hostile forces"
        )
        headline = f"{nation} has been completely conquered by {victor}."
        detail = (
            "All armed forces have been eliminated and over 80% of the population "
            "fell under hostile military occupation."
        )
        return headline, detail
    return (
        f"{nation}: campaign ended.",
        "You may return to the main menu or continue observing.",
    )


class GameOverModal:
    """Render SP2's Game_Over_Window when a terminal player event occurs."""

    def __init__(self) -> None:
        self._dismissed_key: tuple[str, float] | None = None

    def render(self, state: Snapshot, frame: Frame) -> None:
        raw = state.globals.get("sp2_game_over")
        if not isinstance(raw, Mapping):
            self._dismissed_key = None
            return
        event = cast(Mapping[str, object], raw)
        reason = str(event.get("reason") or "")
        raw_day = event.get("day")
        day = float(raw_day) if isinstance(raw_day, (int, float)) else 0.0
        key = (reason, day)
        if self._dismissed_key == key:
            return

        ui = frame.ui
        x = int((ui.viewport_width() - 503) / 2)
        y = int((ui.viewport_height() - 273) / 2)
        with ui.window(
            "GAME OVER",
            x=x,
            y=y,
            w=503,
            h=273,
            closable=True,
            layout_template=TEMPLATE,
            test_id="game_over.panel",
        ) as opened:
            if not opened:
                self._dismissed_key = key
                return
            slots = ui.slots(TEMPLATE)
            for name in ("frmInner", "frmInner/frmText", "frmInner/frmObjectives"):
                slots.frame(name)
            slots.text("frmTitle/lblTitle", "GAME OVER", test_id="game_over.title")
            headline, detail = _describe_end_state(state, event)
            slots.text(
                "frmInner/frmText/txtText",
                f"{headline}\n\n{detail}",
                test_id="game_over.message",
            )
            slots.text(
                "frmInner/frmObjectives/lblTitle",
                "CAMPAIGN STATUS",
                test_id="game_over.status_title",
            )
            slots.text(
                "frmInner/frmObjectives/lstObjectives",
                f"Event: {reason.replace('_', ' ').title()}   (Day {int(day)})",
                test_id="game_over.status_list",
            )
            if (
                slots.button("frmInner/btnMainMenu", "MAIN MENU", "game_over.main_menu")
                and frame.return_to_menu is not None
            ):
                frame.return_to_menu()
            if slots.button("frmTitle/btnExit", "X", "game_over.dismiss"):
                self._dismissed_key = key
