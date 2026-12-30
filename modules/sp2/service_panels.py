"""Module-owned variants of OpenPower's service windows, bound via UI SDK v1."""

from collections.abc import Callable
from datetime import timedelta
from math import isfinite
from textwrap import wrap
from time import monotonic
from typing import cast

from sp2 import ai_options
from sp2.advisors import (
    AdvisorPlanDecisionAction,
    AdvisorSettingsAction,
    current_advisor_settings,
    pending_advisor_plans,
)
from sp2.budget_panel import compact_amount
from sp2.country_labels import country_label
from sp2.guided_tours import GUIDES
from sp2.player_history import TABLE as PLAYER_HISTORY
from sp2.service_records import HistoryPanel, MailPanel, NewsPanel, command_title
from sp2.map_text import tr
from src.shared.state import GAME_EPOCH
from src.shared.ui_sdk import (
    Frame,
    LayoutSlots,
    PanelContribution,
    SettingsEditor,
    Snapshot,
)


def _observation(key: str, value: float, previous: float | None) -> str:
    if key == "population":
        amount = f"{value:,.0f}"
    elif key == "budget":
        amount = compact_amount(value)
    else:
        amount = f"{value:.1%}"
    if previous is None or not isfinite(previous):
        return amount
    change = value - previous
    if key == "population":
        return f"{amount}  ({change:+,.0f})"
    if key == "budget":
        return f"{amount}  ({'+' if change >= 0 else '-'}{compact_amount(abs(change))})"
    return f"{amount}  ({change * 100:+.1f} pp)"


def _progress_lines(state: Snapshot, context: Frame) -> list[str]:
    player = state.globals.get("sp2_player_country_id")
    table = state.tables.get(PLAYER_HISTORY)
    if type(player) is not int or table is None or not {"country_id", "day"} <= set(table.columns):
        return []
    today = state.time.total_minutes // 1440
    rows = table.filter(
        (table["country_id"] == player) & table["day"].is_between(today - 30, today)
    ).sort("day")
    if rows.is_empty():
        return []
    first = cast(dict[str, float | None], rows.row(0, named=True))
    last = cast(dict[str, float | None], rows.row(-1, named=True))
    days = cast(int, last["day"]) - cast(int, first["day"])
    lines = []
    for key, label in (
        ("population", "Population"), ("gvt_approval", "Approval"),
        ("gvt_stability", "Stability"), ("economic_health", "Economic health"),
        ("budget", "Annual balance"),
    ):
        value, previous = last.get(key), first.get(key)
        if value is None or not isfinite(value):
            continue
        amount = _observation(key, value, previous if days else None)
        lines.append(f"{tr(context, label)}  {amount}")
    if not lines:
        return []
    heading = f"{tr(context, 'Day')} {last['day']}"
    if days:
        heading += "   " + tr(context, "Change over {days} days").format(days=days)
    return [heading, *lines]


class ObjectivesPanel:
    _INFO: str = "frmInner/frmInner/frmInfo"
    _TABS: str = "frmInner/frmInner/tabInfo"

    def __init__(self) -> None:
        self._active_tab: int = 0

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            tr(context, "OBJECTIVES"),
            x=int(min(980, max(0, ui.viewport_width() - 364))),
            y=int(min(120, max(0, ui.viewport_height() - 448))),
            w=354,
            h=336,
            test_id="objectives.panel",
            layout_template="Objectives_Window",
        ) as opened:
            if not opened:
                return False
            slots = ui.slots("Objectives_Window")
            for slot in ("frmInner", "frmInner/frmInner", self._INFO, self._TABS):
                slots.frame(slot)
            player = str(state.globals.get("sp2_player_country_id") or "")
            slots.text_at(f"{self._INFO}/lblTitle", tr(context, "MODE"))
            slots.text_at(
                f"{self._INFO}/txtTitle",
                tr(context, "Free play"),
                test_id="objectives.header.scenario",
            )
            slots.text_at(f"{self._INFO}/lblCountry", tr(context, "COUNTRY"))
            slots.text_at(
                f"{self._INFO}/txtCountry",
                country_label(state, player),
                test_id="objectives.header.country",
                max_width=230,
            )
            tabs = (
                ("DESCRIPTION", "description"),
                ("OBJECTIVES", "goals"),
                ("TIPS", "tips"),
            )
            for index, (label, key) in enumerate(tabs):
                if slots.button_at(
                    self._TABS,
                    tr(context, label),
                    f"objectives.tab.{key}",
                    offset=(index * 104, 0),
                    size=(103, 17),
                ):
                    self._active_tab = index
            self._content(state, slots, context)
            return True

    def _content(self, state: Snapshot, slots: LayoutSlots, context: Frame) -> None:
        if self._active_tab == 0:
            description = tr(context, "Free play has no preset victory conditions.")
            lines = wrap(description, width=32)
            for index, text in enumerate(lines):
                slots.text_at(
                    f"{self._TABS}/Tab1/frmInner/txtDescription",
                    text,
                    offset=(0, 17 + 18 * index),
                    test_id="objectives.description.text" + (f".{index}" if index else ""),
                    max_width=290, font_size=13, tooltip=description,
                )
            for i, line in enumerate(_progress_lines(state, context)):
                slots.text_at(
                    f"{self._TABS}/Tab1/frmInner/txtDescription",
                    line, offset=(0, 27 + 18 * len(lines) + 19 * i), max_width=290, font_size=13,
                    tooltip=line, test_id=f"objectives.progress.{i}",
                )
        elif self._active_tab == 1:
            root = f"{self._TABS}/Tab2/frmObjectives"
            slots.text_at(
                f"{root}/lblGoals",
                tr(context, "GOALS"),
                offset=(0, 17),
                test_id="objectives.goals.label",
            )
            slots.text_at(
                f"{root}/lblTimeLimit",
                tr(context, "NO LIMIT"),
                offset=(0, 17),
                test_id="objectives.goals.time_limit_label",
            )
            slots.text_at(
                f"{root}/lstGoals",
                tr(context, "No objectives are configured."),
                offset=(0, 17),
                test_id="objectives.goals.empty",
            )
        else:
            for index, tip in enumerate(
                (
                    "F1 opens the controls guide.",
                    "F3 saves a checkpoint.",
                    "Use the hourglass to resume or pause.",
                )
            ):
                slots.text_at(
                    f"{self._TABS}/Tab3/frmInner/txtTips",
                    tr(context, tip),
                    offset=(0, 17 + index * 20),
                    test_id=f"objectives.tips.{index}",
                )


class AdvisorSettingsPanel:
    _MODES: tuple[tuple[str, str], ...] = (
        ("Manual", "manual"),
        ("Automatic", "automatic"),
        ("Confirmations", "confirmation"),
    )
    _DOMAINS: tuple[tuple[str, str], ...] = (
        ("politics", "Poli"),
        ("military", "Mili"),
        ("economy", "Econ"),
    )

    def __init__(self) -> None:
        self._draft: dict[str, str] | None = None
        self._principal: tuple[str, int] | None = None
        self._drafts: dict[tuple[str, int], dict[str, str] | None] = {}
        self._settings_pending: dict[tuple[str, int], str] = {}
        self._plan_pending: dict[tuple[str, int, int], str] = {}
        self._messages: list[str] = []
        self._page = 0

    def _receive(self, state: Snapshot, principal: tuple[str, int]) -> None:
        pending = self._settings_pending.get(principal)
        if not pending and not self._plan_pending:
            return
        messages = []
        results = state.journal.command_results
        if pending:
            result = next((r for r in reversed(results) if r["command_id"] == pending), None)
            if result and result["status"] in ("executed", "rejected"):
                del self._settings_pending[principal]
                if result["status"] == "executed":
                    self._draft = None
                    messages.append("Advisor settings applied.")
                else:
                    messages.append(str(result.get("message") or result.get("code") or "Advisor settings rejected."))
        for key, command_id in list(self._plan_pending.items()):
            if key[:2] != principal:
                continue
            result = next((r for r in reversed(results) if r["command_id"] == command_id), None)
            if result and result["status"] in ("executed", "rejected"):
                del self._plan_pending[key]
                messages.append(
                    f"Decision recorded for recommendation #{key[2]}."
                    if result["status"] == "executed"
                    else str(result.get("message") or result.get("code") or "Recommendation decision rejected.")
                )
        if messages:
            self._messages = messages

    def _toggles(self, context: Frame, draft: dict[str, str], can_edit: bool) -> None:
        slots = context.ui.slots("Advisor_Settings_Window/frmInner/frmSettings")
        for _, code in self._DOMAINS:
            slots.text_at(f"pic{code}", code[0], offset=(5, 2))
        for label, mode_key in self._MODES:
            slots.text(f"txt{label}", tr(context, label))
            for domain, code in self._DOMAINS:
                is_selected = draft[domain] == mode_key
                changed, active = slots.toggle(
                    f"tog{code}{label}",
                    is_selected,
                    f"advisor.settings.{domain}.{label.lower()}",
                    icon="•",
                    color=(0.26, 0.59, 0.85, 1.0),
                    enabled=can_edit and not is_selected,
                    tooltip=f"Set {domain} advisor to {label.lower()} mode.",
                )
                if changed and active and can_edit:
                    draft[domain] = mode_key
                    self._draft = draft

    def _decide(self, context: Frame, actor: int, pid: int) -> None:
        ui = context.ui
        key = (context.net_client.player_id, actor, pid)
        for label, accept in (("Accept", True), ("Reject", False)):
            if not accept:
                ui.same_line()
            if ui.button(
                tr(context, label), size=(76, 22), test_id=f"advisor.plan.{pid}.{label.lower()}",
                enabled=key not in self._plan_pending,
            ) and key not in self._plan_pending:
                ticket = context.net_client.send_action(
                    AdvisorPlanDecisionAction(context.net_client.player_id, actor, pid, accept)
                )
                if ticket:
                    self._plan_pending[key] = ticket
                else:
                    self._messages = ["Could not send the decision."]

    def _render_pending_plans(
        self, plans: list[dict[str, object]], context: Frame, actor: int
    ) -> None:
        if not plans:
            self._page = 0
            return
        ui = context.ui
        self._page = min(self._page, (len(plans) - 1) // 3)
        ui.separator()
        ui.text(f"Pending recommendations ({len(plans)})")
        for plan in plans[self._page * 3 : self._page * 3 + 3]:
            pid = plan.get("plan_id")
            if type(pid) is not int:
                continue
            key = (context.net_client.player_id, actor, pid)
            summary = str(plan.get("summary", "Advisor recommendation"))
            ui.text_wrapped(f"[{str(plan.get('domain', '')).upper()}] {summary}")
            if key in self._plan_pending:
                ui.text(tr(context, "Waiting for decision."))
            self._decide(context, actor, pid)
        if len(plans) > 3:
            if ui.button(tr(context, "Previous"), test_id="advisor.plans.previous", enabled=self._page > 0) and self._page > 0:
                self._page -= 1
            ui.same_line()
            has_next = (self._page + 1) * 3 < len(plans)
            if ui.button(tr(context, "Next"), test_id="advisor.plans.next", enabled=has_next) and has_next:
                self._page += 1

    @staticmethod
    def _plans(state: Snapshot, principal: tuple[str, int]) -> list[dict[str, object]]:
        player, actor = principal
        if not player or not actor or state.globals.get("sp2_player_id", player) != player:
            return []
        return [
            plan for plan in pending_advisor_plans(state.globals)
            if plan.get("country_id") == actor and type(plan.get("plan_id")) is int
        ]

    def render(self, state: Snapshot, context: Frame) -> bool:
        raw_actor = state.globals.get("sp2_player_country_id")
        actor = raw_actor if type(raw_actor) is int and raw_actor > 0 else 0
        principal = (context.net_client.player_id, actor)
        if principal != self._principal:
            if self._principal is not None:
                self._drafts[self._principal] = self._draft
            self._principal = principal
            self._draft = self._drafts.get(principal)
            self._messages = []
            self._page = 0
        self._receive(state, principal)
        plans = self._plans(state, principal)
        extra_h = min(3, len(plans)) * 83 + (68 if plans else 0) + 44 * len(self._messages)
        width = 360 if plans else 268
        height = min(132 + extra_h, int(context.ui.viewport_height()))
        with context.ui.window(
            tr(context, "Advisor settings"),
            x=max(0, min(500, int(context.ui.viewport_width()) - width)),
            y=max(0, min(100, int(context.ui.viewport_height()) - height)),
            w=width,
            h=height,
            size_override=(width, height),
            test_id="advisor.settings.panel",
            layout_template="Advisor_Settings_Window",
        ) as opened:
            if not opened:
                return False
            current = current_advisor_settings(state.globals)
            draft = dict(current) if self._draft is None else self._draft
            can_edit = (
                actor > 0 and bool(principal[0])
                and state.globals.get("sp2_player_id", principal[0]) == principal[0]
                and principal not in self._settings_pending
            )
            self._toggles(context, draft, can_edit)
            if context.ui.slots("Advisor_Settings_Window/frmTitle").button(
                "btnApply", "✓", "advisor.settings.apply", enabled=can_edit
            ) and can_edit:
                self._draft = dict(draft)
                ticket = context.net_client.send_action(
                    AdvisorSettingsAction(
                        context.net_client.player_id,
                        actor,
                        politics=draft["politics"],
                        military=draft["military"],
                        economy=draft["economy"],
                    )
                )
                if ticket:
                    self._settings_pending[principal] = ticket
                    self._messages = ["Waiting for advisor settings."]
                else:
                    self._messages = ["Could not send advisor settings."]
            if self._messages or plans:
                context.ui.layout_cursor("Advisor_Settings_Window/frmInner/frmSettings", y=79)
            for message in self._messages:
                context.ui.text_wrapped(message)
            if actor > 0:
                self._render_pending_plans(plans, context, actor)
            return True


class ConsolePanel:
    def __init__(self) -> None:
        self._mode = "Recent"

    def _commands(self, state: Snapshot, context: Frame) -> None:
        ui = context.ui
        player = context.net_client.player_id
        rows = []
        for result in reversed(state.journal.command_results):
            if not player or result.get("actor_id") != player:
                continue
            status = str(result.get("status") or "Unknown")
            if self._mode == "Rejected" and status != "rejected":
                continue
            rows.append((
                str(result.get("sequence", "—")), command_title(str(result.get("action_type", ""))),
                status, str(result.get("message") or result.get("code") or "—"),
            ))
        if not rows:
            ui.text_disabled("No rejected commands." if self._mode == "Rejected" else "No commands yet.")
            return
        selected = ui.table(
            "console.commands", ("#", "ACTION", "STATUS", "RESULT"), tuple(rows),
            height=155,
        )
        if selected is not None and context.show_message:
            number, action, status, reason = rows[selected]
            context.show_message(f"{action} #{number} ({status})", reason)

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            tr(context, "CONSOLE"),
            x=80,
            y=int(min(520, max(0, ui.viewport_height() - 320))),
            w=720,
            h=320,
            test_id="console.panel",
        ) as opened:
            if not opened:
                return False
            date = GAME_EPOCH + timedelta(minutes=state.time.total_minutes)
            ui.text(f"DATE   {date:%Y-%m-%d}")
            actor = state.globals.get("sp2_player_country_id")
            ui.text(f"PLAYER   {country_label(state, str(actor or ''))}")
            for index, mode in enumerate(("Recent", "Rejected", "Tables")):
                if index:
                    ui.same_line()
                if ui.button(tr(context, mode), test_id=f"console.{mode.lower()}", enabled=mode != self._mode):
                    self._mode = mode
            ui.separator()
            if self._mode != "Tables":
                self._commands(state, context)
                return True
            tables = sorted(
                state.tables.items(), key=lambda item: (-item[1].height, item[0])
            )
            _ = ui.table(
                "console_tables",
                ("TABLE", "ROWS", "COLUMNS"),
                tuple(
                    (key, str(table.height), str(table.width)) for key, table in tables
                ),
            )
            return True


class TooltipHelpPanel:
    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "TOOLTIP HELP",
            x=int(min(840, max(0, ui.viewport_width() - 420))),
            y=120,
            w=420,
            h=360,
            test_id="help.panel",
        ) as opened:
            if not opened:
                return False
            ui.text_wrapped("Use these shortcuts on the strategic map.")
            ui.separator()
            for key, label in (
                ("F1", "Open controls and tooltip help"),
                ("F3 / F4", "Quick save / load game"),
                ("F5 / F6", "Objectives / history"),
                ("F9 / F10", "Console / main menu"),
                ("Left Click", "Select a territory or group"),
                ("Left Drag", "Box-select groups or move a flag"),
                ("Shift / Ctrl", "Add to selection / toggle"),
                ("Right Click / Drag", "Context menu / rotate globe"),
                ("Wheel / Alt + Left Drag", "Zoom / frame an area"),
            ):
                ui.text(key)
                ui.same_line()
                ui.right_align_text(label)
            ui.separator()
            ui.text("Guided tours")
            for key in ("interface", "military"):
                if key == "military":
                    ui.same_line()
                if ui.button(
                    key.upper(), size=(176, 26), test_id="help.tutorial." + key
                ):
                    title, steps = GUIDES[key]
                    ui.open_guide(key, title, steps)
            return True


class SettingsPanel:
    def __init__(self) -> None:
        self._draft: float | None = None
        self._pending: str | None = None
        self._deadline = 0.0

    def _profile(self, context: Frame, current: float, opening: bool) -> None:
        if opening:
            self._draft = None
        value = current if self._draft is None else self._draft
        slots = context.ui.slots("Options_Window/frmInner/tabOptions/Tab1")
        slots.text(
            "lblAutosaveName1",
            tr(context, "AI aggressiveness"),
            test_id="options.source.profile.ai.label",
        )
        changed, level = slots.meter_slider(
            "frmAIAggressivenessMtr",
            value,
            "options.source.profile.ai",
            (0.29, 0.61, 0.84, 1.0),
            enabled=self._pending is None,
            tooltip=f"{value:.1%} — affects foreign decisions when administrations are enabled.",
        )
        if changed:
            self._draft = level

    def _confirmed(self, state: Snapshot, context: Frame) -> bool:
        if not self._pending:
            return False
        result = next(
            (
                item
                for item in reversed(state.journal.command_results)
                if item["command_id"] == self._pending
            ),
            None,
        )
        if result is None and monotonic() < self._deadline:
            return False
        self._pending = None
        if result is not None and result["status"] == "executed":
            self._draft = None
            return True
        if context.show_message:
            reason = (
                "No server confirmation."
                if result is None
                else result.get("message") or "Change rejected"
            )
            context.show_message("Settings", str(reason))
        return False

    def _apply_settings(
        self, context: Frame, editor: SettingsEditor, current: float
    ) -> bool:
        if self._pending:
            return True
        if editor.apply() is False:
            return True
        if self._draft is None or self._draft == current:
            return False
        client = context.net_client
        action = ai_options.ChangeAIAggressiveness(client.player_id, self._draft)
        self._pending = client.send_action(action) or None
        self._deadline = monotonic() + 120
        if not self._pending and context.show_message:
            context.show_message(
                "Settings", "Could not queue AI aggressiveness change."
            )
        return True

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        editor = context.settings_editor
        if self._confirmed(state, context):
            return False
        with ui.window(
            tr(context, "SETTINGS"),
            x=max(0, int((ui.viewport_width() - 462) / 2)),
            y=max(0, int((ui.viewport_height() - 329) / 2)),
            w=462,
            h=329,
            test_id="settings.panel",
            layout_template="Options_Window",
        ) as opened:
            if not opened:
                self._draft = None
                self._pending = None
                if editor:
                    editor.discard()
                return False
            if editor is None:
                ui.settings()
                return True
            current = ai_options.checked_level(
                state.globals.get(ai_options.KEY, ai_options.DEFAULT_LEVEL)
            )
            editor.render(
                profile_controls=lambda opening: self._profile(
                    context, current, opening
                )
            )
            controls = ui.slots("Options_Window/frmInner")
            if controls.button(
                "btnConfirm", tr(context, "APPLY"), "settings.apply", enabled=self._pending is None
            ):
                return self._apply_settings(context, editor, current)
            if controls.button(
                "btnCancel", tr(context, "CANCEL"), "settings.cancel", enabled=self._pending is None
            ):
                self._draft = None
                editor.discard()
                return False
            return True


def panels(
    inspect_invitation: Callable[[int], None] | None = None,
    inspect_trade: Callable[[int], None] | None = None,
    inspect_ready: Callable[[int], None] | None = None,
) -> tuple[PanelContribution, ...]:
    return tuple(
        PanelContribution(
            key,
            factory,
            title,
            category="service",
            show_in_toggle_bar=False,
            icon="\uf201" if key == "HISTORY" else "",
        )
        for key, factory, title in (
            (
                "MAIL",
                lambda: MailPanel(inspect_invitation, inspect_trade, inspect_ready),
                "Mail",
            ),
            ("NEWS_LOG", NewsPanel, "Event Feed"),
            ("HISTORY", HistoryPanel, "History & Analytics"),
            ("OBJECTIVES", ObjectivesPanel, "Objectives"),
            ("ADVISOR_SETTINGS", AdvisorSettingsPanel, "Advisor Settings"),
            ("CONSOLE", ConsolePanel, "Console"),
            ("TOOLTIP_HELP", TooltipHelpPanel, "Tooltip Help"),
            ("SETTINGS", SettingsPanel, "Settings"),
        )
    )
