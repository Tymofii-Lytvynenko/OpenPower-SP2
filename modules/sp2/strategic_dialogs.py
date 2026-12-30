"""Interactive strategic targeting and launch confirmation dialogs.

Binds SP2's BYOD Strategic_Target_Country_Window, Strategic_Select_Target_Window,
Strategic_Target_Multiple_Countries_Window, Strategic_Missile_List_Window, and
Strategic_Launch_Window to authoritative `launch_nuke` commands.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import cast

import polars as pl
from sp2.country_labels import country_label
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_nuclear import ABSTRACT_POP_IMPACT_PER_MISSILE
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot

_WINDOWS: dict[str, tuple[str, str, str, int, int]] = {
    "country": (
        "Strategic_Target_Country_Window",
        "Strategic target",
        "strategic.target.country",
        294,
        335,
    ),
    "multiple": (
        "Strategic_Target_Multiple_Countries_Window",
        "Multiple targets",
        "strategic.target.multiple",
        782,
        267,
    ),
    "missiles": (
        "Strategic_Missile_List_Window",
        "Missile list",
        "strategic.missiles.dialog",
        580,
        272,
    ),
    "select": (
        "Strategic_Select_Target_Window",
        "Select target",
        "strategic.target.select",
        197,
        54,
    ),
    "launch": (
        "Strategic_Launch_Window",
        "Strategic Launch",
        "strategic.launch.panel",
        265,
        226,
    ),
}

_MISSILE_FILTERS: tuple[str, ...] = ("All", "Ground (ICBM)", "Submarine (SLBM)")


def _player_id(state: Snapshot) -> int:
    raw = cast(object, state.globals.get("sp2_player_country_id"))
    return raw if type(raw) is int else 0


def nuclear_ready_status(state: Snapshot, country_id: int) -> tuple[bool, str]:
    if state.globals.get("sp2_nuclear_allowed", True) is False:
        return False, "Disabled"
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "nuclear_ready"} <= set(countries.columns):
        return False, "Unavailable"
    matched = countries.filter(pl.col("id") == country_id)
    if matched.height != 1:
        return False, "Unavailable"
    raw = cast(object, matched["nuclear_ready"].item())
    if not isinstance(raw, (int, float)):
        return False, "Not researched"
    level = float(raw)
    if level >= 1.0:
        return True, "Ready"
    if level >= 0.0:
        return False, f"Research {level * 100.0:.0f}%"
    return False, "Not researched"


def _player_missiles(
    state: Snapshot, country_id: int, filter_mode: int = 0
) -> list[tuple[int, int, bool, int]]:
    """Return owned missiles as `(missile_id, quantity, from_sub, sub_id)`."""
    missiles = state.tables.get("sp2_missiles")
    if missiles is None or missiles.is_empty():
        return []
    if not {"missile_id", "country_id", "quantity"} <= set(missiles.columns):
        return []
    owned = missiles.filter(
        (pl.col("country_id") == country_id) & (pl.col("quantity") > 0)
    ).sort("missile_id")
    if owned.is_empty():
        return []
    mids = cast(list[int], owned["missile_id"].to_list())
    qtys = cast(list[int], owned["quantity"].to_list())
    subs_flag = (
        [bool(v) for v in cast(list[bool | int | None], owned["from_sub"].to_list())]
        if "from_sub" in owned.columns
        else [False] * len(mids)
    )
    sub_ids = (
        cast(list[int], owned["sub_id"].fill_null(0).to_list())
        if "sub_id" in owned.columns
        else [0] * len(mids)
    )
    rows: list[tuple[int, int, bool, int]] = []
    for mid, qty, from_sub, sid in zip(mids, qtys, subs_flag, sub_ids, strict=True):
        if filter_mode == 1 and from_sub:
            continue
        if filter_mode == 2 and not from_sub:
            continue
        rows.append((mid, qty, from_sub, sid))
    return rows


def _foreign_regions(state: Snapshot) -> dict[int, int]:
    player = _player_id(state)
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"id", "country_id"} <= set(territories.columns):
        return {}
    rids = cast(list[int], territories["id"].to_list())
    cids = cast(list[int | None], territories["country_id"].to_list())
    return {
        rid: cid
        for rid, cid in zip(rids, cids, strict=True)
        if type(cid) is int and cid > 0 and cid != player
    }


def _estimate_impact(
    state: Snapshot, region_id: int | None, count: int
) -> tuple[str, str]:
    if region_id is None or count <= 0:
        return "0", "0%"
    pct = min(95, int(round(ABSTRACT_POP_IMPACT_PER_MISSILE * count * 100)))
    territories = state.tables.get("sp2_territories")
    if territories is None or not {
        "id",
        "population_15",
        "population_15_65",
        "population_65",
    } <= set(territories.columns):
        return f"~{pct}%", f"{pct}%"
    row_df = territories.filter(pl.col("id") == region_id)
    if row_df.height != 1:
        return f"~{pct}%", f"{pct}%"
    pop = sum(
        int(cast(list[int | None], row_df[col].to_list())[0] or 0)
        for col in ("population_15", "population_15_65", "population_65")
    )
    est = int(pop * min(0.95, ABSTRACT_POP_IMPACT_PER_MISSILE * count))
    if est >= 1_000_000:
        return f"~{est / 1_000_000:.1f}M", f"{pct}%"
    if est >= 1_000:
        return f"~{est / 1_000:.0f}K", f"{pct}%"
    return f"~{est}", f"{pct}%"


@dataclass
class TargetPlanner:
    phase: str = ""
    country: int | None = None
    region: int | None = None
    origin: int | None = None
    mode: int = 0
    missile_filter: int = 0
    missile_count: int = 0
    selected_ids: list[int] = field(default_factory=list)
    return_phase: str = "country"
    pending: str = ""
    status_message: str = ""

    def _poll_pending(self, state: Snapshot) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] == self.pending:
                self.pending = ""
                self.status_message = str(result.get("message") or result["status"])
                break

    def _sync_selection(self, available: list[tuple[int, int, bool, int]]) -> list[int]:
        avail_ids = [row[0] for row in available]
        avail_set = set(avail_ids)
        self.selected_ids = [mid for mid in self.selected_ids if mid in avail_set]
        self.missile_count = max(0, min(self.missile_count, len(avail_ids)))
        if len(self.selected_ids) != self.missile_count:
            if len(self.selected_ids) < self.missile_count:
                chosen = set(self.selected_ids)
                for mid in avail_ids:
                    if mid not in chosen:
                        self.selected_ids.append(mid)
                        chosen.add(mid)
                        if len(self.selected_ids) == self.missile_count:
                            break
            else:
                self.selected_ids = self.selected_ids[: self.missile_count]
        return self.selected_ids

    def render(self, state: Snapshot, frame: Frame) -> None:
        self._poll_pending(state)
        template, title, key, w, h = _WINDOWS[self.phase]
        ui = frame.ui
        if self.phase in ("select", "launch"):
            x = 0.0
            y = ui.viewport_height() - h
        else:
            x = (ui.viewport_width() - w) / 2.0
            y = (ui.viewport_height() - h) / 2.0
        with ui.window(
            title,
            x=max(0, int(x)),
            y=max(0, int(y)),
            w=w,
            h=h,
            test_id=key,
            layout_template=template,
        ) as opened:
            if not opened:
                self.phase = {
                    "country": "",
                    "missiles": "multiple",
                    "launch": self.return_phase,
                }.get(self.phase, "country")
                return
            if self.phase == "country":
                self._country(state, frame, ui.slots(template))
            elif self.phase == "select":
                self._select(state, frame, ui.slots(template))
            elif self.phase == "multiple":
                self._multiple(state, ui.slots(template + "/frmInner/frmList"))
            elif self.phase == "missiles":
                self._missiles(state, frame, ui.slots(template + "/frmInner"))
            else:
                self._launch(state, frame, ui.slots(template))

    def _country(self, state: Snapshot, frame: Frame, ui: LayoutSlots) -> None:
        regions = _foreign_regions(state)
        tags = sorted(set(regions.values()))
        if self.country not in tags:
            sel = frame.selected_region_id
            picked = regions.get(sel) if sel is not None else None
            self.country = picked if picked is not None else (tags[0] if tags else None)
        if self.country is None:
            frame.ui.text_disabled("No foreign territories")
            return
        labels = tuple(country_label(state, c) for c in tags) + (
            "Specific location",
            "Multiple countries",
        )
        ui.text("frmCountry/lblTitle", "TARGET COUNTRY")
        changed, idx = ui.combo_at(
            "frmCountry/cboCountry",
            "##strategic_country",
            tags.index(self.country),
            labels,
            "strategic.target.country_choice",
        )
        if changed:
            if idx >= len(tags):
                self.origin = frame.selected_region_id
                self.phase = "select" if idx == len(tags) else "multiple"
                return
            self.country = tags[idx]
        ui.text("frmAttackType/lblTitle", "TARGET TYPE")
        _, self.mode = ui.combo_at(
            "frmAttackType/cboAttackType",
            "##strategic_attack",
            self.mode,
            ("Military", "Civilian"),
            "strategic.target.mode",
        )
        self._country_strength(state, regions, ui)

    def _country_strength(
        self, state: Snapshot, regions: dict[int, int], ui: LayoutSlots
    ) -> None:
        player = _player_id(state)
        ready, ready_label = nuclear_ready_status(state, player)
        _, self.missile_filter = ui.combo_at(
            "frmAttackStrength/cboMissileType",
            "##strategic_missile_type",
            self.missile_filter,
            _MISSILE_FILTERS,
            "strategic.target.missile_type",
        )
        available = _player_missiles(state, player, self.missile_filter)
        first = next(r for r, c in regions.items() if c == self.country)
        if self.region is None or regions.get(self.region) != self.country:
            self.region = first
        if ui.button(
            "frmAttackStrength/btnSuggested",
            "Suggest",
            "strategic.target.suggested",
        ):
            self.region = first
            self.missile_count = (
                min(len(available), max(1, len(available) // 4)) if available else 0
            )
        if ui.button(
            "frmAttackStrength/btnArrowDecrease1",
            "-",
            "strategic.target.decrease",
            enabled=self.missile_count > 0,
        ):
            self.missile_count = max(0, self.missile_count - 1)
        if ui.button(
            "frmAttackStrength/btnArrowIncrease1",
            "+",
            "strategic.target.increase",
            enabled=self.missile_count < len(available),
        ):
            self.missile_count = min(len(available), self.missile_count + 1)
        selected = self._sync_selection(available)
        strength_pct = (
            int(round((len(selected) / len(available)) * 100)) if available else 0
        )
        ui.text("frmAttackStrength/lblTitle", "ATTACK STRENGTH")
        ui.text("frmAttackStrength/frmAttackStrengthValue/lblValue", f"{strength_pct}%")
        for field_name, value in (
            ("lblAvailMissiles", "READY"),
            ("txtAvailMissiles", str(len(available))),
            ("lblMissileUsed", "SELECTED"),
            ("txtMissilesUsed", str(len(selected))),
            ("lblProjectedCasualities", "TARGET REGION"),
            ("txtNbTargets", str(self.region)),
        ):
            ui.text("frmAttackStrength/" + field_name, value)
        can_prepare = ready and bool(selected) and not self.pending
        tip = (
            None
            if can_prepare
            else (ready_label if not ready else "Select at least one missile")
        )
        if (
            ui.button(
                "btnPrepare",
                "Prepare launch",
                "strategic.target.prepare",
                enabled=can_prepare,
                tooltip=tip,
            )
            and can_prepare
        ):
            self.return_phase = "country"
            self.phase = "launch"
        if ui.button("btnReturn", "Return", "strategic.target.return"):
            self.phase = ""

    def _select(self, state: Snapshot, frame: Frame, ui: LayoutSlots) -> None:
        ui.text("frmMessage/txtMessage", "Select target on map")
        if ui.button("frmMessage/btnCancel", "Cancel", "strategic.target.cancel"):
            self.phase = "country"
            return
        rid = frame.selected_region_id
        targets = _foreign_regions(state)
        if rid is not None and rid != self.origin and rid in targets:
            self.country = targets[rid]
            self.region = rid
            self.phase = "country"

    def _multiple(self, state: Snapshot, ui: LayoutSlots) -> None:
        player = _player_id(state)
        ready, ready_label = nuclear_ready_status(state, player)
        available = _player_missiles(state, player, 0)
        selected = self._sync_selection(available)
        cas, dmg = _estimate_impact(state, self.region, len(selected))
        for slot, label in (
            (
                "lblCountry",
                country_label(state, self.country) if self.country else "TARGET",
            ),
            ("lblAttackType", "Military" if self.mode == 0 else "Civilian"),
            (
                "lblPotentialTargets",
                f"Region #{self.region}" if self.region else "REGION",
            ),
            ("lblAvailMissiles", f"AVAIL: {len(available)}"),
            ("lblMissileUsed", f"USED: {len(selected)}"),
            ("lblNbTargets", "1" if self.region else "0"),
            ("lblProjCasualities", "CASUALTIES"),
            ("txtCasualities", cas),
            ("lblProjDamage", "DAMAGE"),
            ("txtDamage", dmg),
        ):
            ui.text(slot, label)
        if ui.button("btnMissileList", "Missile list", "strategic.multiple.missiles"):
            self.phase = "missiles"
        can_prepare = ready and bool(selected) and not self.pending
        if (
            ui.button(
                "btnPrepareLaunch",
                "Prepare launch",
                "strategic.multiple.prepare",
                enabled=can_prepare,
                tooltip=None if can_prepare else ready_label,
            )
            and can_prepare
        ):
            self.return_phase = "multiple"
            self.phase = "launch"

    def _missiles(self, state: Snapshot, frame: Frame, ui: LayoutSlots) -> None:
        player = _player_id(state)
        available = _player_missiles(state, player, 0)
        self._sync_selection(available)
        for slot, label in (
            ("lblMissiles", "MISSILES"),
            ("lblYield", "QTY"),
            ("lblLocation", "CARRIER"),
            ("lblTarget", "STATUS"),
        ):
            ui.text("frmList/" + slot, label)
        chosen = set(self.selected_ids)
        rows = tuple(
            (
                f"#{mid}",
                str(qty),
                f"SSBN #{sid}" if from_sub else "Land Silo",
                "Selected" if mid in chosen else "Standby",
            )
            for mid, qty, from_sub, sid in available[:50]
        )
        if rows:
            clicked = frame.ui.table(
                "strategic.missiles.list",
                ("Missile", "Qty", "Carrier", "Status"),
                rows,
                anchor="Strategic_Missile_List_Window/frmInner/frmList/lstMissileList",
                row_ids=tuple(f"strategic.missiles.row.{m[0]}" for m in available[:50]),
            )
            if clicked is not None:
                mid = available[clicked][0]
                if mid in chosen:
                    self.selected_ids.remove(mid)
                else:
                    self.selected_ids.append(mid)
                self.missile_count = len(self.selected_ids)
        if ui.button(
            "btnSelectAll",
            "Select all",
            "strategic.missiles.all",
            enabled=len(self.selected_ids) < len(available),
        ):
            self.selected_ids = [m[0] for m in available]
            self.missile_count = len(self.selected_ids)
        if ui.button(
            "btnSelectNone",
            "Select none",
            "strategic.missiles.none",
            enabled=bool(self.selected_ids),
        ):
            self.selected_ids = []
            self.missile_count = 0
        if ui.button("btnConfirm", "Confirm", "strategic.missiles.confirm"):
            self.phase = "multiple"

    def _launch(self, state: Snapshot, frame: Frame, ui: LayoutSlots) -> None:
        player = _player_id(state)
        ready, ready_label = nuclear_ready_status(state, player)
        available = _player_missiles(state, player, self.missile_filter)
        selected = self._sync_selection(available)
        ui.frame("frmButton")
        target_name = country_label(state, self.country) if self.country else "Target"
        can_fire = (
            ready
            and bool(selected)
            and self.country is not None
            and self.region is not None
            and not self.pending
        )
        label = f"LAUNCH ({len(selected)}) -> {target_name}"
        if (
            ui.button(
                "frmButton/frmLaunch",
                label,
                "strategic.launch.confirm",
                enabled=can_fire,
                tooltip=None if can_fire else ready_label,
            )
            and can_fire
            and self.country is not None
            and self.region is not None
        ):
            last_cmd = ""
            for mid in selected:
                last_cmd = frame.net_client.send_action(
                    SP2MilitaryAction(
                        frame.net_client.player_id,
                        "launch_nuke",
                        player,
                        target_country_id=self.country,
                        target_region_id=self.region,
                        missile_id=mid,
                    )
                )
            self.pending = last_cmd
            self.selected_ids = []
            self.missile_count = 0
            self.phase = ""
        if ui.button("btnAbort", "Abort", "strategic.launch.abort"):
            self.phase = self.return_phase
