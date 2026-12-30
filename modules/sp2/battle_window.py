"""Battle_Window, anchored to the installed scene positions and tactical coordinates."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from time import monotonic

import polars as pl
from sp2.battle_map import active_arena, formations
from sp2.battle_motion import FormationMotion
from sp2.battle_observer import render_observer
from sp2.country_labels import country_label
from sp2.map_text import tr
from sp2.systems.battle_orders import battle_options, side_members
from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot

_ROOT = "Battle_Window"
_SCENE = "frmBattle/frm3D"
_MAP = "frmBattle/frmMap"
_ALLY = (0.36, 0.85, 1.0, 1.0)
_ENEMY = (1.0, 0.46, 0.38, 1.0)


def _label(state: Snapshot, key: str, index: int, fallback: str) -> str:
    labels = state.globals.get(key)
    return (
        str(labels.get(str(index)) or fallback)
        if isinstance(labels, Mapping)
        else fallback
    )


def player_battles(state: Snapshot, actor: int) -> list[dict]:
    battles = state.tables.get("sp2_combat_arenas")
    if battles is None:
        return []
    return [
        row
        for row in battles.iter_rows(named=True)
        if row["is_active"]
        and actor in (side_members(row, "attacker") | side_members(row, "defender"))
    ]


def battle_for_region(active: list[dict], region: int | None) -> dict | None:
    """Sea battles share region zero. Only a marker can distinguish them."""
    if len(active) == 1:
        return active[0]
    matches = [arena for arena in active if arena["region_id"] == region]
    return matches[0] if len(matches) == 1 else None


def _scene(state: Snapshot, arena: dict) -> dict[tuple[bool, int], tuple[float, float]]:
    layout = state.tables.get("sp2_battle_layout")
    groups = state.tables.get("sp2_unit_groups")
    if layout is None or groups is None:
        return {}
    # SDK sp2_data_control_layer.cpp:709–735,800–803. The imported graph
    # lacks the coastal mask used by several climate-specific overrides.
    region = arena["region_id"]
    source = groups.filter(
        (pl.col("region_id") == region)
        & (pl.col("owner_id") == arena["attacker_country_id"])
    ).sort("group_id")
    if region == 0:
        source = source.filter(pl.col("group_id").is_in(arena.get("fleet_ids") or []))
    latitude = source["latitude"][0] if source.height and "latitude" in source else None
    if region == 0:
        theme = "Artic" if latitude is not None and abs(latitude) > 60 else "Ocean"
    elif latitude is not None and abs(latitude) > 60:
        theme = "Snow"
    else:
        theme = "Plains" if latitude is None or int(latitude) & 1 else "Forest"
    return {
        (row["ally"], row["unit_type_id"]): (row["x"], row["y"])
        for row in layout.filter(pl.col("theme") == theme).iter_rows(named=True)
    }


def _summary(state: Snapshot, frame: Frame, arena: dict) -> bool:
    # SDK sp2_battle_summary_window.cpp:106–185 always places defenders on side A.
    root = "Battle_Summary_Window"
    inner = "frmInner/frmInner/"
    with frame.ui.window(
        "BATTLE SUMMARY",
        x=max(0, (int(frame.ui.viewport_width()) - 283) // 2),
        y=max(0, (int(frame.ui.viewport_height()) - 306) // 2),
        w=283,
        h=306,
        layout_template=root,
        test_id="battle.summary",
    ) as opened:
        if not opened:
            return False
        slots = frame.ui.slots(root)
        region = arena["region_id"]
        title = _label(state, "sp2_region_labels", region, f"Region {region}")
        info = inner + "frmBattleInfo/"
        slots.text(info + "lblBattleName", "BATTLE NAME")
        slots.text(
            info + "txtBattleName", f"Battle of {title}" if region else "Oceanic Battle"
        )
        for side, role in (("A", "defender"), ("B", "attacker")):
            prefix = inner + "frmSide" + side + "/"
            participants = arena.get(role + "_participants") or sorted(
                side_members(arena, role)
            )
            slots.text(prefix + "lblSide", "Side " + side)
            labels = [country_label(state, cid) for cid in participants]
            frame.ui.table(
                "battle.summary." + role,
                ("Country",),
                tuple(
                    (label.rsplit("(", 1)[-1].removesuffix(")"),) for label in labels
                ),
                anchor=root + "/" + prefix + "lstCountries",
                height=76,
            )
            slots.text(prefix + "lblLosses", "LOSSES")
            losses = arena.get(role + "_losses")
            known = (
                losses is not None
                and len(losses) == 4
                and sum(losses) == arena["casualties_" + role]
            )
            for index, key in enumerate("IGAN"):
                slots.text(prefix + "lbl" + key, key)
                slots.text(
                    prefix + "txt" + key,
                    f"{losses[index]:,}" if known else "—",
                    right=True,
                    test_id=f"battle.losses.{role}.{key}",
                )
            winner = arena["winner_country_id"]
            result = (
                ("VICTORIOUS" if winner in participants else "DEFEATED")
                if winner
                else "—"
            )
            slots.text(prefix + "lblStatus", result, test_id="battle.result." + role)
        return True


@dataclass
class BattleOverview:
    selected: int | None = None
    ally: int | None = None
    enemy: int | None = None
    _sources: tuple = ()
    _rows: list[dict] = field(default_factory=list)
    _motion: FormationMotion = field(default_factory=FormationMotion)
    _positions: dict = field(default_factory=dict)

    observer: int | None = None
    _pending: dict[tuple[str, int, int], str] = field(default_factory=dict)
    _last_order: tuple[tuple[str, int, int], str] | None = None

    def _choose_battle(self, state: Snapshot, frame: Frame, slots: LayoutSlots, actor: int) -> None:
        choices = [
            row for row in player_battles(state, actor)
            if active_arena(state, str(row["arena_id"])) is not None
        ]
        slots.text("lblTitle", tr(frame, "Active battles"), test_id="battle.inactive")
        if not choices:
            slots.text_at(
                _SCENE, tr(frame, "Your country has no active battles."), offset=(16, 14),
                font_size=15, test_id="battle.empty",
            )
            slots.text_at(
                _SCENE, tr(frame, "Select a battle marker on the map to observe another country."),
                offset=(16, 42), font_size=13, test_id="battle.empty.hint",
            )
            return
        rows = tuple(
            (
                str(row["arena_id"]),
                _label(state, "sp2_region_labels", row["region_id"], f"Region {row['region_id']}")
                if row["region_id"] else "At sea",
                country_label(state, row["attacker_country_id"]),
                country_label(state, row["defender_country_id"]),
            )
            for row in choices
        )
        index = frame.ui.table(
            "battle.contacts", ("#", tr(frame, "Location"), tr(frame, "Attacker"), tr(frame, "Defender")), rows,
            row_ids=tuple(f"battle.contact.{row['arena_id']}" for row in choices),
            anchor=f"{_ROOT}/{_SCENE}",
        )
        if index is not None:
            self.selected, self.ally = choices[index]["arena_id"], actor
            self.enemy, self._sources = None, ()

    def _feedback(self, state: Snapshot, frame: Frame, actor: int, arena: int) -> str:
        key = (frame.net_client.player_id, actor, arena)
        ticket = self._pending.get(key)
        if not ticket:
            return self._last_order[1] if self._last_order and self._last_order[0] == key else ""
        for receipt in reversed(state.journal.command_results):
            if receipt.get("command_id") != ticket or receipt.get("status") not in ("executed", "rejected"):
                continue
            del self._pending[key]
            rejected = receipt["status"] == "rejected"
            self._last_order = (key, "Order rejected" if rejected else "Order confirmed")
            if rejected and frame.show_message:
                frame.show_message(
                    "Battle order", str(receipt.get("message") or receipt.get("code") or "Order rejected")
                )
            return self._last_order[1]
        return "Waiting for server"

    def activate(self, state: Snapshot, frame: Frame) -> None:
        actor = state.globals.get("sp2_player_country_id")
        arena = active_arena(state, frame.activated_battle_id)
        if type(actor) is not int or arena is None:
            return
        self.selected, self.observer, self._sources = None, None, ()
        self.ally, self.enemy = None, None
        if actor in side_members(arena, "attacker") | side_members(arena, "defender"):
            self.selected, self.ally = arena["arena_id"], actor
        else:
            self.observer = arena["arena_id"]
        frame.open_panel("BATTLE_OVERVIEW")

    def _select(self, state: Snapshot, frame: Frame, actor: int) -> dict | None:
        active = player_battles(state, actor)
        if self.selected is not None:
            return next(
                (row for row in active if row["arena_id"] == self.selected), None
            )
        arena = battle_for_region(active, frame.selected_region_id)
        if arena is not None:
            self.selected = arena["arena_id"]
            self.ally, self.enemy = actor, None
        return arena

    def _refresh(self, state: Snapshot, arena: dict) -> None:
        sources = tuple(
            state.tables.get(key)
            for key in (
                "sp2_combat_arenas",
                "sp2_arena_unit_positions",
                "sp2_unit_groups",
                "sp2_unit_designs",
                "sp2_units",
                "sp2_battle_layout",
            )
        )
        if not self._sources or any(
            a is not b for a, b in zip(self._sources, sources, strict=True)
        ):
            self._rows = formations(state, arena)
            self._positions = _scene(state, arena)
            self._sources = sources

    def _observe(self, state: Snapshot, context: Frame, actor: int) -> bool:
        observed = active_arena(state, str(self.observer))
        if observed is not None:
            members = side_members(observed, "attacker") | side_members(observed, "defender")
            if actor not in members and render_observer(state, context, observed):
                return True
        self.observer = None
        return False

    def _settled(self, state: Snapshot, context: Frame, actor: int) -> bool:
        self._last_order = None
        if self.selected is not None:
            self._pending.pop((context.net_client.player_id, actor, self.selected), None)
        battles = state.tables.get("sp2_combat_arenas")
        if battles is not None:
            settled = battles.filter(
                (pl.col("arena_id") == self.selected) & ~pl.col("is_active")
            )
            if settled.height == 1:
                result = settled.row(0, named=True)
                if any(
                    actor
                    in (
                        result.get(side + "_participants")
                        or side_members(result, side)
                    )
                    for side in ("attacker", "defender")
                ) and _summary(state, context, result):
                    return True
        self.selected, self._sources = None, ()
        return False

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        actor = state.globals.get("sp2_player_country_id")
        if type(actor) is not int:
            return False
        if self.observer is not None:
            return self._observe(state, context, actor)
        arena = self._select(state, context, actor)
        width, height = int(ui.viewport_width()), int(ui.viewport_height())
        if arena is None and self.selected is not None:
            return self._settled(state, context, actor)
        panel_width = min(1024 if arena is not None else 640, width)
        panel_height = min(768 if arena is not None else 320, height)
        scale_x = panel_width / 1024
        with ui.window(
            "BATTLE OVERVIEW",
            x=(width - panel_width) // 2,
            y=(height - panel_height) // 2,
            w=1024,
            h=768,
            size_override=(panel_width, panel_height),
            fit_layout_width=True,
            layout_template=_ROOT,
            test_id="battle_overview.panel",
            frameless=True,
            closable=False,
        ) as opened:
            slots = ui.slots(_ROOT)
            if not opened or slots.button("btnExit", "×", "battle.close"):
                self.selected, self._sources = None, ()
                self._last_order = None
                return False
            if arena is None:
                self._choose_battle(state, context, slots, actor)
                return True
            if not self._sources:
                self._motion = FormationMotion()
            self._refresh(state, arena)
            positions = self._motion.sample(
                arena["arena_id"], self._rows, monotonic(),
                not state.time.is_paused and not context.preferences.reduce_motion,
            )
            region = arena["region_id"]
            title = _label(state, "sp2_region_labels", region, f"Region {region}")
            feedback = self._feedback(state, context, actor, arena["arena_id"])
            heading = title if region else "Oceanic Battle"
            if feedback:
                heading = f"{heading}   ·   {tr(context, feedback)}"
            slots.text("lblTitle", heading, test_id="battle.title")
            if not self._rows:
                slots.text_at(_SCENE, "Formation details unavailable")
                return True
            # Preserve the full tactical strip and controls on 720p displays.
            shrink = max(0, min(350, 768 - height))
            if shrink:
                ui.adjust_layout(_ROOT + "/" + _SCENE, height=512 - shrink)
                for slot in (
                    "frmMap",
                    "picSep1",
                    "picSep",
                    "btnRetreat",
                    "cboStrategies",
                ):
                    ui.adjust_layout(_ROOT + "/frmBattle/" + slot, y=-shrink)
            slots.frame(_SCENE)
            slots.rule("frmBattle/picSep")
            slots.rule("frmBattle/picSep1")
            side = (
                "attacker" if actor in side_members(arena, "attacker") else "defender"
            )
            self.ally = self._flags(state, context, slots, side, True, self.ally)
            self.enemy = self._flags(state, context, slots, side, False, self.enemy)
            self._progress(slots, side, scale_x, positions)
            self._controls(state, context, slots, arena, actor, shrink, scale_x)
            return True

    def _flags(self, state, frame, slots, side, friendly, selected):
        countries = sorted(
            {r["country_id"] for r in self._rows if (r["side"] == side) == friendly}
        )
        if not countries:
            return None
        if selected not in countries:
            selected = countries[0]
        suffix = "You" if friendly else "Enemy"
        frame.ui.image_at(
            f"{_ROOT}/frmTrim{suffix}/frmFlag{suffix}/picFlag", str(selected)
        )
        name = "lstFlags" + suffix
        if len(countries) == 1:
            slots.text_at(
                name,
                country_label(state, selected),
                offset=(0, 7),
                max_width=180 * min(1, frame.ui.viewport_width() / 1024),
                tooltip=country_label(state, selected),
            )
        else:
            changed, index = slots.combo_at(
                name,
                "",
                countries.index(selected),
                tuple(country_label(state, c) for c in countries),
                "battle.country." + suffix,
            )
            if changed:
                return countries[index]
        return selected

    def _progress(
        self, slots: LayoutSlots, side: str, scale_x: float, positions: list[float]
    ) -> None:
        # SDK battle overview:273–349,1458–1493. Front line and surviving
        # roster value describe independent quantities.
        total = sum(row["value"] for row in self._rows)
        own = sum(row["value"] for row in self._rows if row["side"] == side)
        slots.meter(
            "frmOverviewMeter/btnUnfilled",
            own / total if total else 0,
            _ALLY,
            background_color=_ENEMY,
            marker_slot="frmOverviewMeter/btnSeparator1",
        )
        markers = [
            (
                r["side"] == side,
                100 - x if side == "attacker" else x,
                r,
            )
            for r, x in zip(self._rows, positions, strict=True)
        ]
        left = max((x for friendly, x, _ in markers if friendly), default=0)
        right = min((x for friendly, x, _ in markers if not friendly), default=100)
        slots.meter(
            _MAP,
            (left + right) / 200,
            (0.07, 0.17, 0.22, 1),
            background_color=(0.23, 0.10, 0.10, 1),
        )
        for friendly, x, row in markers:
            slots.text_at(
                _MAP,
                "■",
                offset=(4 + x * max(0, 1005 * scale_x - 16) / 100, row["unit_type_id"] * 7 - 5),
                color=_ALLY if friendly else _ENEMY,
                font_size=10,
            )

    def _controls(self, state, frame, slots, arena, actor, shrink, scale_x):
        options = battle_options(state.tables, arena["region_id"])
        key = (frame.net_client.player_id, actor, arena["arena_id"])
        orders = [r for r in self._rows if r["country_id"] == actor]
        editable = bool(
            orders
            and self.ally == actor
            and key not in self._pending
            and frame.net_client.player_id == state.globals.get("sp2_player_id")
        )
        manual = next(
            (s for s in options if not (s["attack"] or s["defend"] or s["retreat"])),
            None,
        )
        retreat = next((s for s in options if s["retreat"]), None)

        def send(strategy, kind=0, posture=""):
            if key in self._pending:
                return
            ticket = frame.net_client.send_action(
                SP2MilitaryAction(
                    frame.net_client.player_id,
                    "battle_strategy",
                    actor,
                    arena_id=arena["arena_id"],
                    strategy_id=strategy["strategy_id"],
                    unit_type_id=kind,
                    posture=posture,
                )
            )
            if ticket:
                self._pending[key] = ticket
            else:
                self._last_order = (key, "Order not sent")
                if frame.show_message:
                    frame.show_message("Battle order", "Could not send the order.")

        self._draw_formations(state, slots, editable, manual, send, shrink, scale_x)
        if options:
            selected = orders[0].get("strategy_id") if orders else None
            index = next(
                (i for i, s in enumerate(options) if s["strategy_id"] == selected), 0
            )
            changed, choice = slots.combo_at(
                "frmBattle/cboStrategies",
                "",
                index,
                tuple(s["name"] for s in options),
                "battle.strategy",
                enabled=editable,
            )
            if changed and editable:
                send(options[choice])
        can_retreat = bool(
            editable and retreat and not any(r["is_retreating"] for r in orders)
        )
        if (
            slots.button(
                "frmBattle/btnRetreat", tr(frame, "Retreat"), "battle.retreat", enabled=can_retreat
            )
            and can_retreat
        ):
            send(retreat)

    def _draw_formations(self, state, slots, editable, manual, send, shrink, scale_x):
        for row in self._rows:
            if row["country_id"] not in (self.ally, self.enemy):
                continue
            friendly = row["country_id"] == self.ally
            kind = row["unit_type_id"]
            if (friendly, kind) not in self._positions:
                continue
            x, y = self._positions[friendly, kind]
            # layout scales the scene bounds, but the posture button and the
            # three lines of text keep their logical size at every DPI.
            x = max(0, min(895, x)) * max(0, 1005 * scale_x - 110) / 895
            y = max(0, min(475, y)) * (475 - shrink) / 475
            name = _label(state, "sp2_unit_type_labels", kind, f"Type {kind}")
            attack = row["action"] == "attacking"
            posture = "defending" if attack else "attacking"
            if (
                slots.button_at(
                    _SCENE,
                    "▶" if attack == friendly else "◀",
                    f"battle.posture.{row['country_id']}.{kind}",
                    offset=(x if friendly else x + 90, y),
                    size=(19, 18),
                    enabled=bool(friendly and editable and manual),
                    tooltip=f"{name} · {row['action']}",
                )
                and friendly
                and editable
                and manual
            ):
                send(manual, kind, posture)
            label_x = x + 22 if friendly else x
            text = (
                name
                if len(name) <= 14
                else name.replace("helicopters", "helis")
                .replace("helicopter", "heli.")
                .replace("aircraft", "acft.")
                .replace("vehicles", "veh.")
                .replace("vehicle", "veh.")
            )
            slots.text_at(
                _SCENE,
                text,
                offset=(label_x, y),
                max_width=88,
                font_size=10,
                color=_ALLY if friendly else _ENEMY,
                tooltip=name,
            )
            slots.text_at(
                _SCENE, f"{row['qty']:,}", offset=(label_x, y + 13), max_width=88
            )
            if row["hp"] is not None:
                slots.text_at(
                    _SCENE,
                    f"{row['hp']:,} HP",
                    offset=(label_x, y + 26),
                    max_width=90,
                    color=(0.68, 0.73, 0.76, 1),
                    font_size=10,
                )
