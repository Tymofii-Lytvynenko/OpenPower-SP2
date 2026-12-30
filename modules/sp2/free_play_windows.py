"""Missing SP2 Free Play HUD & alert windows bound to BYOD compiled templates.

Covers:
- Small_Unit_Info_Window (86x51): compact I/G/A/N breakdown for selected unit group
- Region_Control_Change_Window (358x248): territory handover notifications
- Strategic_Alert_Window (128x142): incoming nuclear strike alert + Retaliate shortcut
- Strategic_News_Window (499x46): strategic news ticker with Go-To camera focus
- Save_Confirmation_Window (221x95): reusable confirmation prompt with Remember toggle
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import cast

import polars as pl
from sp2.country_labels import country_label
from sp2.map_groups import deployed_groups
from sp2.map_navigation import focus_location
from src.shared.ui_sdk import Frame, Snapshot

SMALL_UNIT_INFO_TEMPLATE = "Small_Unit_Info_Window"
REGION_CONTROL_TEMPLATE = "Region_Control_Change_Window"
STRATEGIC_ALERT_TEMPLATE = "Strategic_Alert_Window"
STRATEGIC_NEWS_TEMPLATE = "Strategic_News_Window"
SAVE_CONFIRMATION_TEMPLATE = "Save_Confirmation_Window"

_CATEGORY_ROWS: tuple[
    tuple[str, str, str, str, tuple[float, float, float, float]], ...
] = (
    (
        "infantry_count",
        "lblI",
        "txtI",
        "frmI/frmInfantry/frmValue",
        (0.36, 0.78, 0.42, 1.0),
    ),
    (
        "ground_count",
        "lblG",
        "txtG",
        "frmG/frmGround/frmValue",
        (0.86, 0.64, 0.28, 1.0),
    ),
    ("air_count", "lblA", "txtA", "frmA/frmAir/frmValue", (0.34, 0.66, 0.94, 1.0)),
    ("naval_count", "lblN", "txtN", "frmN/frmNaval/frmValue", (0.28, 0.46, 0.84, 1.0)),
)


def _player_country_id(state: Snapshot) -> int:
    raw: object = state.globals.get("sp2_player_country_id")
    return raw if isinstance(raw, int) and not isinstance(raw, bool) else 0


def _compact_count(value: int) -> str:
    if value >= 1_000_000:
        return f"{value / 1_000_000:.1f}M"
    if value >= 1_000:
        return f"{value / 1_000:.1f}K"
    return str(value)


def selected_group_breakdown(
    state: Snapshot, selected_unit_id: str | None
) -> dict[str, int] | None:
    """Return I/G/A/N counts for the currently selected unit group, or None."""
    if not selected_unit_id:
        return None
    groups = deployed_groups(state)
    if groups.is_empty():
        return None
    matched = groups.filter(pl.col("id") == selected_unit_id)
    if matched.height != 1:
        return None
    row = matched.row(0, named=True)
    return {
        col: int(cast(int, row.get(col) or 0))
        for col in ("infantry_count", "ground_count", "air_count", "naval_count")
    }


class SmallUnitInfoOverlay:
    """Compact SP2 Small_Unit_Info_Window showing I/G/A/N composition of selected units."""

    def render(self, state: Snapshot, frame: Frame) -> None:
        counts = selected_group_breakdown(state, frame.selected_unit_id)
        if counts is None:
            return
        total = max(1, sum(counts.values()))
        ui = frame.ui
        x = max(8, int(ui.viewport_width()) - 230)
        y = max(60, int(ui.viewport_height()) - 140)
        with ui.window(
            "Unit Info",
            x=x,
            y=y,
            w=86,
            h=51,
            closable=False,
            layout_template=SMALL_UNIT_INFO_TEMPLATE,
            test_id="small_unit_info.panel",
        ) as opened:
            if not opened:
                return
            slots = ui.slots(SMALL_UNIT_INFO_TEMPLATE)
            for col, lbl_slot, txt_slot, meter_slot, color in _CATEGORY_ROWS:
                qty = counts[col]
                letter = lbl_slot.removeprefix("lbl")
                slots.text(
                    lbl_slot, letter, test_id=f"small_unit_info.{letter.lower()}.label"
                )
                slots.text(
                    txt_slot,
                    _compact_count(qty),
                    right=True,
                    test_id=f"small_unit_info.{letter.lower()}.count",
                )
                slots.meter(meter_slot, min(1.0, qty / total), color)


class RegionControlChangePopup:
    """Modal Region_Control_Change_Window alerting on player-relevant territorial transfers."""

    def __init__(self) -> None:
        self._initialized: bool = False
        self._last_seq: int = 0
        self._queue: list[tuple[int, str]] = []

    def _ingest(self, state: Snapshot) -> None:
        raw = state.globals.get("sp2_political_events")
        if not isinstance(raw, list):
            return
        player = _player_country_id(state)
        if not self._initialized:
            self._last_seq = max(
                (
                    int(cast(int, ev["sequence"]))
                    for ev in raw
                    if isinstance(ev, Mapping)
                    and isinstance(ev.get("sequence"), int)
                    and not isinstance(ev.get("sequence"), bool)
                ),
                default=0,
            )
            self._initialized = True
            return
        for ev in raw:
            if not isinstance(ev, Mapping) or ev.get("kind") != "territory":
                continue
            seq_raw: object = ev.get("sequence")
            if not isinstance(seq_raw, int) or isinstance(seq_raw, bool):
                continue
            if seq_raw <= self._last_seq:
                continue
            self._last_seq = seq_raw
            new_owner: object = ev.get("country")
            old_owner: object = ev.get("previous")
            region: object = ev.get("region")
            if player not in (new_owner, old_owner):
                continue
            new_name = (
                country_label(state, new_owner)
                if isinstance(new_owner, int) and not isinstance(new_owner, bool)
                else "Unknown"
            )
            old_name = (
                country_label(state, old_owner)
                if isinstance(old_owner, int) and not isinstance(old_owner, bool)
                else "Unknown"
            )
            msg = (
                f"Region #{region} political control changed.\n\n"
                f"Previous owner: {old_name}\nNew owner: {new_name}"
            )
            self._queue.append((seq_raw, msg))

    def render(self, state: Snapshot, frame: Frame) -> None:
        self._ingest(state)
        if not self._queue:
            return
        _seq, message = self._queue[0]
        ui = frame.ui
        x = int((ui.viewport_width() - 358) / 2)
        y = int((ui.viewport_height() - 248) / 2)
        with ui.window(
            "Region Control Changed",
            x=x,
            y=y,
            w=358,
            h=248,
            closable=True,
            layout_template=REGION_CONTROL_TEMPLATE,
            test_id="region_control_change.panel",
        ) as opened:
            if not opened:
                self._queue.pop(0)
                return
            slots = ui.slots(REGION_CONTROL_TEMPLATE)
            slots.frame("frmClip")
            slots.text(
                "frmClip/lblMessage",
                message,
                test_id="region_control_change.message",
            )
            if slots.button("btnOk", "OK", "region_control_change.ok"):
                self._queue.pop(0)


class StrategicAlertModal:
    """SP2 Strategic_Alert_Window for incoming nuclear missiles targeting the player."""

    def __init__(self) -> None:
        self._dismissed_ids: set[int] = set()

    def _active_alert(self, state: Snapshot) -> tuple[int, int, int, int] | None:
        player = _player_country_id(state)
        nukes = state.tables.get("sp2_launched_nukes")
        if (
            player <= 0
            or nukes is None
            or nukes.is_empty()
            or not {
                "missile_id",
                "attacker_country_id",
                "target_country_id",
                "target_region_id",
            }
            <= set(nukes.columns)
        ):
            return None
        incoming = nukes.filter(pl.col("target_country_id") == player).sort(
            "missile_id"
        )
        for mid, attacker, region, qty in cast(
            list[tuple[int, int, int, int]],
            incoming.select(
                "missile_id",
                "attacker_country_id",
                "target_region_id",
                pl.col("qty") if "qty" in incoming.columns else pl.lit(1),
            ).iter_rows(),
        ):
            if mid not in self._dismissed_ids:
                return mid, attacker, region, qty
        return None

    def render(self, state: Snapshot, frame: Frame) -> None:
        alert = self._active_alert(state)
        if alert is None:
            return
        mid, attacker, region, qty = alert
        ui = frame.ui
        x = max(12, int(ui.viewport_width()) - 148)
        y = 72
        with ui.window(
            "Strategic Alert",
            x=x,
            y=y,
            w=128,
            h=142,
            closable=True,
            layout_template=STRATEGIC_ALERT_TEMPLATE,
            test_id="strategic_alert.panel",
        ) as opened:
            if not opened:
                self._dismissed_ids.add(mid)
                return
            slots = ui.slots(STRATEGIC_ALERT_TEMPLATE)
            slots.frame("frmMessage")
            slots.frame("frmFlag")
            slots.text(
                "frmMessage/txtCountry",
                country_label(state, attacker),
                test_id="strategic_alert.country",
            )
            slots.text(
                "frmMessage/txtMessage",
                f"Incoming nuclear launch ({qty}x) -> Region #{region}!",
                test_id="strategic_alert.message",
            )
            if slots.button("frmMessage/btnOk", "OK", "strategic_alert.ok"):
                self._dismissed_ids.add(mid)
            if slots.button(
                "frmMessage/btnRetaliate", "RETALIATE", "strategic_alert.retaliate"
            ):
                self._dismissed_ids.add(mid)
                frame.select_target(str(attacker), False)
                frame.open_panel("MILITARY")


@dataclass(frozen=True, slots=True)
class StrategicHeadline:
    key: str
    text: str
    country_id: int | None = None
    region_id: int | None = None


def latest_strategic_headline(state: Snapshot) -> StrategicHeadline | None:
    """Return the highest-priority recent strategic/political news item."""
    nukes = state.tables.get("sp2_launched_nukes")
    if (
        nukes is not None
        and not nukes.is_empty()
        and {
            "missile_id",
            "attacker_country_id",
            "target_country_id",
            "target_region_id",
        }
        <= set(nukes.columns)
    ):
        row = nukes.sort("missile_id", descending=True).row(0, named=True)
        mid = int(cast(int, row["missile_id"]))
        attacker = int(cast(int, row["attacker_country_id"]))
        target = int(cast(int, row["target_country_id"]))
        region = int(cast(int, row["target_region_id"]))
        return StrategicHeadline(
            key=f"nuke:{mid}",
            text=(
                f"NUCLEAR LAUNCH: {country_label(state, attacker)} "
                f"targets {country_label(state, target)} (Region #{region})"
            ),
            country_id=target,
            region_id=region,
        )

    pol = state.globals.get("sp2_political_events")
    if isinstance(pol, list) and pol:
        for ev in reversed(pol):
            if not isinstance(ev, Mapping):
                continue
            seq = ev.get("sequence")
            cid = ev.get("country")
            kind = str(ev.get("kind") or "")
            if not isinstance(seq, int) or isinstance(seq, bool):
                continue
            nation = (
                country_label(state, cid)
                if isinstance(cid, int) and not isinstance(cid, bool)
                else "World"
            )
            region_val = ev.get("region")
            region_id = (
                region_val
                if isinstance(region_val, int) and not isinstance(region_val, bool)
                else None
            )
            return StrategicHeadline(
                key=f"pol:{seq}",
                text=f"{nation}: {kind.replace('_', ' ').title()}",
                country_id=cid
                if isinstance(cid, int) and not isinstance(cid, bool)
                else None,
                region_id=region_id,
            )
    return None


class StrategicNewsBar:
    """Compact SP2 Strategic_News_Window ticker with Go-To camera focus."""

    def __init__(self) -> None:
        self._dismissed_key: str = ""

    def render(self, state: Snapshot, frame: Frame) -> None:
        headline = latest_strategic_headline(state)
        if headline is None or headline.key == self._dismissed_key:
            return
        ui = frame.ui
        x = int((ui.viewport_width() - 499) / 2)
        y = 8
        with ui.window(
            "Strategic News",
            x=x,
            y=y,
            w=499,
            h=46,
            closable=False,
            layout_template=STRATEGIC_NEWS_TEMPLATE,
            test_id="strategic_news.panel",
        ) as opened:
            if not opened:
                return
            slots = ui.slots(STRATEGIC_NEWS_TEMPLATE)
            slots.text("txtNews", headline.text, test_id="strategic_news.text")
            if slots.button("btnGoto", "GOTO", "strategic_news.goto"):
                focus_location(
                    state,
                    frame,
                    region=headline.region_id,
                    country=headline.country_id,
                )
            if slots.button("btnAlert", "X", "strategic_news.dismiss"):
                self._dismissed_key = headline.key


class SaveConfirmationPrompt:
    """SP2 Save_Confirmation_Window prompt with Remember-choice preference."""

    def __init__(self) -> None:
        self._pending: bool = False
        self._line1: str = "Apply changes before"
        self._line2: str = "continuing?"
        self._remember: bool = False
        self._remembered: bool | None = None
        self._on_apply: Callable[[], None] | None = None
        self._on_discard: Callable[[], None] | None = None

    @property
    def pending(self) -> bool:
        return self._pending

    def request(
        self,
        *,
        on_apply: Callable[[], None],
        on_discard: Callable[[], None] | None = None,
        line1: str = "Apply changes before",
        line2: str = "continuing?",
    ) -> None:
        if self._remembered is True:
            on_apply()
            return
        if self._remembered is False:
            if on_discard is not None:
                on_discard()
            return
        self._line1 = line1
        self._line2 = line2
        self._on_apply = on_apply
        self._on_discard = on_discard
        self._pending = True

    def render(self, frame: Frame) -> None:
        if not self._pending:
            return
        ui = frame.ui
        x = int((ui.viewport_width() - 221) / 2)
        y = int((ui.viewport_height() - 95) / 2)
        with ui.window(
            "Confirm Changes",
            x=x,
            y=y,
            w=221,
            h=95,
            closable=True,
            layout_template=SAVE_CONFIRMATION_TEMPLATE,
            test_id="save_confirmation.panel",
        ) as opened:
            if not opened:
                self._pending = False
                return
            slots = ui.slots(SAVE_CONFIRMATION_TEMPLATE)
            slots.text("picExclamation", "!")
            slots.text("lblText1", self._line1, test_id="save_confirmation.line1")
            slots.text("lblText2", self._line2, test_id="save_confirmation.line2")
            slots.text("lblText3", "Remember this choice")
            changed, val = slots.toggle(
                "togRemember",
                self._remember,
                "save_confirmation.remember",
                icon="X" if self._remember else "",
                color=(0.3, 0.8, 0.4, 1.0),
            )
            if changed:
                self._remember = val
            if slots.button("btnApply", "Apply", "save_confirmation.apply"):
                if self._remember:
                    self._remembered = True
                self._pending = False
                if self._on_apply is not None:
                    self._on_apply()
            elif slots.button("btnDont", "Don't", "save_confirmation.dont"):
                if self._remember:
                    self._remembered = False
                self._pending = False
                if self._on_discard is not None:
                    self._on_discard()
