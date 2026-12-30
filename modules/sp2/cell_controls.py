"""Bindings for the installed lstCovertActionsItem and Covert_Actions_New_Mission."""

from dataclasses import dataclass
from typing import Any

from sp2.cell_effects import CIVILIAN, MILITARY
from sp2.cell_orders import cell_blocker
from sp2.country_labels import country_label
from sp2.systems.sp2_covert import (
    CELL_CREATION_DAYS,
    CELL_GETTING_READY_DAYS,
    CELL_IN_TRANSIT_DAYS,
    CELL_PREPARING_MISSION_DAYS,
    CELL_STATE_ACTIVE,
    CELL_STATE_DORMANT,
    CELL_STATE_GETTING_READY,
    CELL_STATE_IN_CREATION,
    CELL_STATE_IN_TRANSIT,
    CELL_STATE_PREPARING_MISSION,
    CELL_STATE_READY_TO_EXECUTE,
    CELL_STATE_TRAINING,
    CELL_TRAINING_DAYS,
    COMPLEXITY_MEDIUM,
    MISSION_ASSASSINATION,
    MISSION_COSTS,
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
    MISSION_TERRORISM,
    TRAINING_LADDER,
    SP2CovertAction,
    cell_upkeep_fee,
    normalize_training_tier,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot

# SDK sp2_covert_actions_window.cpp:735–760. The inherited progress
# buttons exceed the instance width, so draw the meter in its parent.
CELL_ROW = "lstCovertActionsItem"
_STATES = {
    CELL_STATE_IN_CREATION: ("Creating", CELL_CREATION_DAYS),
    CELL_STATE_GETTING_READY: ("Activating", CELL_GETTING_READY_DAYS),
    CELL_STATE_IN_TRANSIT: ("In transit", CELL_IN_TRANSIT_DAYS),
    CELL_STATE_TRAINING: ("Training", CELL_TRAINING_DAYS),
    CELL_STATE_PREPARING_MISSION: ("Preparing", CELL_PREPARING_MISSION_DAYS),
    CELL_STATE_READY_TO_EXECUTE: ("Ready", 0.0),
    CELL_STATE_ACTIVE: ("Active", 0.0),
    CELL_STATE_DORMANT: ("Dormant", 0.0),
}
_MISSIONS = {
    MISSION_ESPIONAGE: "Espionage",
    MISSION_SABOTAGE: "Sabotage",
    MISSION_ASSASSINATION: "Assassination",
    MISSION_TERRORISM: "Terrorism",
}
_COMPLEXITY = ("Low", "Medium", "High")
_SECTORS = {MILITARY: "Military", CIVILIAN: "Civilian"}
_DIALOG = "Covert_Actions_New_Mission"


def mission_label(record: dict[str, Any]) -> str:
    kind = record["mission_type"]
    label = _MISSIONS.get(kind, "Covert operation")
    if kind in (MISSION_ESPIONAGE, MISSION_SABOTAGE):
        return f"{_SECTORS[record['target_sector']]} {label.lower()}"
    return label


def received_outcome(state: Snapshot, frame: Frame, letter: dict[str, Any]) -> bool:
    """SDK sp2_covert_actions_mission_outcome_attacked.cpp:91–205."""
    dialog = "Covert_Actions_Mission_Outcome_Attacked"
    framed, success = letter["framed"], letter["succeeded"]
    height = 88 if framed else 105
    title = "Attempt to blame your country" if framed else "Covert action against your country"
    ui = frame.ui
    with ui.window(
        title, closable=False, frameless=True,
        x=max(0, int((ui.viewport_width() - 401) / 2)),
        y=max(0, int((ui.viewport_height() - height) / 2)),
        w=401, h=height, test_id="covert.received.dialog", layout_template=dialog,
    ) as shown:
        if not shown:
            return False
        slots = ui.slots(dialog)
        slots.text("lblTitle", title, max_width=369)
        if slots.button("btnExit", "×", "covert.received.dialog.close"):
            return False
        slots.text("lblMission", "Mission")
        slots.text("txtMission", mission_label(letter), test_id="covert.received.mission")
        slots.text("lblCountry", "Target" if framed else "Attacker")
        country = letter["country"]
        if country:
            ui.image_at(dialog + "/picFlag", str(country))
        label = country_label(state, country) if country else "Unknown"
        slots.text_at("txtCountry", label, offset=(27 if country else 0, 0),
                      max_width=240, tooltip=label, test_id="covert.received.country")
        if not framed:
            result = "Succeeded" if success else ("Failed, cell captured" if letter["captured"] else "Failed")
            slots.text("lblOutcome", "Outcome")
            slots.text("txtOutcome", result, test_id="covert.received.outcome")
        effect = "No mission effect"
        if framed:
            effect = "Blame assigned to us" if success else "Attempt to blame us failed"
        elif success and letter["effect_changed"] is not False:
            if letter["mission_type"] in (MISSION_ESPIONAGE, MISSION_SABOTAGE):
                effect = _targets(state, letter["target_sector"]).get(letter["specific_target"], "Unknown")
            else:
                effect = "Political stability affected"
        offset = (0, -16 if framed else 0)
        slots.text_at("lblEffect", "Effect", offset=offset)
        slots.text_at("txtEffect", effect, offset=offset, test_id="covert.received.effect")
    return True


def country_options(state: Snapshot) -> dict[int, str]:
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"activated", "id"} <= set(countries.columns):
        return {}
    ids = countries["id"].filter(countries["activated"]).to_list()
    return dict(
        sorted(
            ((cid, country_label(state, cid)) for cid in ids), key=lambda item: item[1]
        )
    )


def choose(
    ui: LayoutSlots,
    slot: str,
    key: str,
    current: int,
    options: dict[int, str],
    enabled: bool = True,
) -> int:
    ids = tuple(options)
    index = ids.index(current) if current in options else 0
    changed, selected = ui.combo_at(
        slot,
        "##" + key,
        index,
        tuple(options.values()) or ("–",),
        key,
        enabled=enabled and bool(ids),
    )
    return (
        ids[selected] if enabled and changed and 0 <= selected < len(ids) else current
    )


def roster(
    frame: Frame,
    rows: list[dict[str, Any]],
    selected: tuple[int, ...],
    countries: dict[int, str],
    locked: bool,
) -> tuple[tuple[int, ...], SP2CovertAction | None]:
    keys = tuple(f"covert_ops.cell.{r['cell_id']}" for r in rows)
    command = None

    def draw(index: int, ui: LayoutSlots) -> None:
        nonlocal command, selected
        row, key = rows[index], keys[index]
        cid, current = row["cell_id"], row["assigned_country"]
        status = row["actual_status"]
        label, duration = _STATES.get(status, ("Unknown", 0.0))
        if status == CELL_STATE_IN_CREATION:
            duration = row.get("creation_days") or duration
        tier = normalize_training_tier(row["training"])
        if (
            ui.button_at("txtName", "##" + key, key, offset=(0, 0), size=(137, 16))
            and not locked
        ):
            chosen_ids = set(selected) ^ {cid} if frame.ctrl_down else {cid}
            selected = tuple(r["cell_id"] for r in rows if r["cell_id"] in chosen_ids)
        color = (0.50, 0.91, 1.0, 1.0) if cid in selected else None
        ui.text_at(
            "txtName",
            row["name"] or str(cid),
            offset=(13, 0),
            max_width=120,
            color=color,
            test_id="covert_ops.selected_cell" if selected and cid == selected[0] else None,
        )
        ui.text_at("picGrade", str(TRAINING_LADDER.index(tier) + 1), font_size=11)
        idle = status in (CELL_STATE_ACTIVE, CELL_STATE_DORMANT)
        editable = idle and not locked and command is None
        assigned = choose(
            ui,
            "cboCountry",
            key + ".country",
            current,
            countries if current in countries else {current: f"Country {current}"},
            editable,
        )
        chosen = choose(
            ui,
            "cboStatus",
            key + ".status",
            status,
            {CELL_STATE_ACTIVE: "Active", CELL_STATE_DORMANT: "Dormant"}
            if idle
            else {status: label},
            editable,
        )
        if editable and (assigned != current or chosen != status):
            if cid not in selected:
                selected = (cid,)
            op = "activate_cell" if chosen == CELL_STATE_ACTIVE else "set_dormant"
            command = SP2CovertAction(
                frame.net_client.player_id,
                "deploy_cell" if assigned != current else op,
                row["owner_id"],
                selected[0],
                additional_cell_ids=selected[1:],
                target_country_id=assigned if assigned != current else 0,
            )
        remaining = float(row.get("state_days_remaining") or 0.0)
        if duration:
            ui.meter(
                "frmProgress",
                min(1.0, max(0.0, 1.0 - remaining / duration)),
                (0.2, 0.62, 0.36, 1.0),
            )
            ui.text_at(
                "frmProgress", f"{remaining:.0f} days", offset=(5, 0), font_size=12
            )
        ui.text_at("txtUpkeep", f"${cell_upkeep_fee(tier, status):,.0f}", font_size=12)

    frame.ui.row_list(
        "Covert_Actions_Window/frmInner/frmCell/lstCell", CELL_ROW, keys, draw
    )
    return selected, command


def _targets(state: Snapshot, sector: int) -> dict[int, str]:
    if sector == MILITARY:
        return {1: "Ground", 2: "Air", 3: "Naval", 4: "Strategic"}
    labels = state.globals.get("sp2_resource_labels", {})
    return {
        i: labels.get(k, k.replace("_", " ").title())
        for i, k in enumerate(SP2_RESOURCE_PREFIXES)
    }


def details(state: Snapshot, slots: LayoutSlots, row: dict[str, Any] | None) -> None:
    path = "frmInner/frmMission/"
    slots.text(path + "lblTitle", "MISSION")
    values = ("–",) * 5
    if row and row["actual_status"] in (
        CELL_STATE_PREPARING_MISSION,
        CELL_STATE_READY_TO_EXECUTE,
    ):
        kind, sector = row.get("mission_type"), row.get("target_sector")
        specific = kind in (MISSION_SABOTAGE, MISSION_ESPIONAGE)
        framed = row.get("country_frame")
        values = (
            _MISSIONS.get(kind, "Unknown"),
            _SECTORS.get(sector, "–") if specific else "–",
            dict(enumerate(_COMPLEXITY)).get(row.get("mission_complexity"), "–"),
            _targets(state, sector).get(row.get("specific_target"), "–")
            if specific
            else "–",
            country_label(state, framed) if framed else "None",
        )
    for suffix, title, value in zip(
        ("Mission", "Sector", "Complexity", "ResourceUnit", "FramedCountry"),
        ("Type", "Sector", "Complexity", "Resource / unit", "Country to frame"),
        values,
        strict=True,
    ):
        slots.text(path + "lbl" + ("Type" if suffix == "Mission" else suffix), title)
        slots.text(path + "txt" + suffix, value, test_id="covert_ops.mission." + suffix)


@dataclass
class MissionDraft:
    cell: int
    target: int
    kind: int = MISSION_ESPIONAGE
    sector: int = MILITARY
    specific: int = 1
    complexity: int = COMPLEXITY_MEDIUM
    framed: int = 0
    additional: tuple[int, ...] = ()

    def render(
        self, state: Snapshot, frame: Frame, owner: int, countries: dict[int, str]
    ) -> tuple[bool, str | None]:
        ui = frame.ui
        key = "covert.mission."
        with ui.window(
            "New Mission",
            x=max(0, int((ui.viewport_width() - 451) / 2)),
            y=max(0, int((ui.viewport_height() - 198) / 2)),
            w=451,
            h=198,
            test_id=key + "dialog",
            layout_template=_DIALOG,
        ) as shown:
            if not shown:
                return False, None
            slots = ui.slots(_DIALOG + "/frmInner")
            slots.frame("frmMission")
            inner = ui.slots(_DIALOG + "/frmInner/frmMission")
            for field, title in (
                ("MissionType", "Mission type"),
                ("TargetSector", "Target sector"),
                ("ResourceUnit", "Resource / unit"),
                ("Complexity", "Complexity"),
                ("TargetCountry", "Target country"),
                ("FramedCountry", "Country to frame"),
            ):
                inner.text("lbl" + field, title)
            self.kind = choose(
                inner, "cboMissionType", key + "type", self.kind, _MISSIONS
            )
            targeted = self.kind in (MISSION_ESPIONAGE, MISSION_SABOTAGE)
            sector = choose(
                inner,
                "cboSector",
                key + "sector",
                self.sector,
                _SECTORS if targeted else {},
                targeted,
            )
            options = _targets(state, sector) if targeted else {}
            if sector != self.sector:
                self.sector, self.specific = sector, next(iter(options))
            self.specific = choose(
                inner,
                "cboResourceUnit",
                key + "resource",
                self.specific,
                options,
                targeted,
            )
            levels = dict(enumerate(_COMPLEXITY))
            if self.kind == MISSION_SABOTAGE and self.sector == MILITARY:
                del levels[0]
                self.complexity = max(COMPLEXITY_MEDIUM, self.complexity)
            self.complexity = choose(
                inner, "cboComplexity", key + "complexity", self.complexity, levels
            )
            inner.text(
                "txtCountry", country_label(state, self.target), test_id=key + "target"
            )
            choices = {
                0: "None",
                **{
                    c: label
                    for c, label in countries.items()
                    if c not in (owner, self.target)
                },
            }
            self.framed = choose(
                inner, "cboCountry", key + "frame", self.framed, choices
            )
            action = SP2CovertAction(
                frame.net_client.player_id,
                "prepare_mission",
                owner,
                self.cell,
                additional_cell_ids=self.additional,
                target_country_id=self.target,
                country_to_frame=self.framed,
                mission_type=self.kind,
                mission_complexity=self.complexity,
                target_sector=self.sector if targeted else 0,
                specific_target=self.specific if targeted else -1,
            )
            reason = cell_blocker(state.tables, action)
            cost = MISSION_COSTS[self.kind] * (1 + len(self.additional))
            tip = reason or f"Preparation costs ${cost:,.0f}"
            if (
                slots.button(
                    "btnConfirm",
                    "Confirm",
                    key + "submit",
                    enabled=not reason,
                    tooltip=tip,
                )
                and not reason
            ):
                return False, frame.net_client.send_action(action)
            if slots.button("btnCancel", "Cancel", key + "cancel"):
                return False, None
        return True, None


def outcome(state: Snapshot, frame: Frame, result: dict[str, Any]) -> bool:
    """SDK sp2_covert_actions_mission_outcome.cpp:36–52, including lost cells."""
    dialog = "Covert_Actions_Mission_Outcome"
    ui = frame.ui
    with ui.window(
        "Mission outcome",
        x=max(0, int((ui.viewport_width() - 451) / 2)),
        y=max(0, int((ui.viewport_height() - 252) / 2)),
        w=451,
        h=252,
        test_id="covert.outcome.dialog",
        layout_template=dialog,
    ) as shown:
        if not shown:
            return False
        ui.slots(dialog + "/frmInner").frame("frmMission")
        slots = ui.slots(dialog + "/frmInner/frmMission")
        kind, sector = result["mission_type"], result["target_sector"]
        targeted = kind in (MISSION_ESPIONAGE, MISSION_SABOTAGE)
        framed = result["country_frame"]
        message = "Succeeded" if result["succeeded"] else "Failed"
        if result.get("effect_changed") is False:
            message += " · No change"
        if result["captured"]:
            message += " · Cell captured"
        elif result["attacker_identified"]:
            message += " · Identified"
        for suffix, label, value in (
            ("CellName", "Cell", result["cell_name"] or str(result["cell_id"])),
            ("MissionType", "Mission type", _MISSIONS.get(kind, "Unknown")),
            ("Sector", "Target sector", _SECTORS.get(sector, "–") if targeted else "–"),
            ("Complexity", "Complexity", _COMPLEXITY[result["mission_complexity"]]),
            (
                "ResourceUnit",
                "Resource / unit",
                _targets(state, sector).get(result["specific_target"], "–")
                if targeted
                else "–",
            ),
            (
                "TargetCountry",
                "Target country",
                country_label(state, result["target_country_id"]),
            ),
            (
                "FramedCountry",
                "Country to frame",
                country_label(state, framed) if framed else "None",
            ),
            ("Result", "Result", message),
        ):
            slots.text(
                "lbl" + ("TargetSector" if suffix == "Sector" else suffix), label
            )
            slots.text("txt" + suffix, value, test_id="covert.outcome." + suffix)
    return True
