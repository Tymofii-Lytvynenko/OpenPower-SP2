"""Interactive portion of the installed Unit_New_Design window."""

from dataclasses import dataclass, field

import polars as pl
from sp2.design_pricing import DESIGN_FIELDS, design_price
from sp2.design_rules import design_blocker, design_limits, design_types
from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot

_LAYOUT = "Unit_New_Design"
_INFO = "frmDesignSpecs/frmUnitInfo/"
_SPECS = "frmDesignSpecs/frm1stLvlInner1/"
_KEY = "unit_design.create."
_METER = (0.27, 0.59, 0.86, 1.0)
_MUTED = (0.51, 0.54, 0.58, 1.0)


def _blank() -> dict[str, int]:
    return dict.fromkeys(DESIGN_FIELDS, 0)


@dataclass
class DesignEditor:
    actor: int
    kind: int
    name: str = ""
    specs: dict[str, int] = field(default_factory=_blank)
    pending: str | None = None
    previous_id: int = 0
    message: str = ""
    closed: bool = False

    def receive(self, state: Snapshot) -> int | None:
        if not self.pending:
            return None
        result = next(
            (r for r in reversed(state.journal.command_results) if r["command_id"] == self.pending), None
        )
        if not result:
            return None
        if result["status"] != "executed":
            self.message = str(result.get("message") or "Design rejected")
            self.pending = None
            return None
        # Receipts and table deltas can arrive separately. A name alone
        # cannot identify the committed model when names are reused.
        matches = state.tables["sp2_unit_designs"].filter(
            pl.col("design_id") > self.previous_id,
            designer_id=self.actor, unit_type_id=self.kind, name=self.name.strip(), **self.specs,
        )
        if matches.is_empty():
            return None
        self.closed = True
        return int(matches["design_id"].min())

    def _identity(self, state: Snapshot, frame: Frame, slots: LayoutSlots, kinds: tuple[int, ...]) -> None:
        labels = state.globals.get("sp2_unit_type_labels", {})
        slots.text_at(_INFO + "lblUnitType", "TYPE", font_size=13)
        slots.text_at(_INFO + "lblUnitName", "NAME", font_size=13)
        changed, index = slots.combo_at(
            _INFO + "cboUnitType", "##design_type", kinds.index(self.kind),
            tuple(labels.get(str(k), f"Type {k}") for k in kinds),
            _KEY + "type", enabled=not self.pending,
        )
        if changed and not self.pending and kinds[index] != self.kind:
            self.kind = kinds[index]
            self.specs = _blank()
            self.message = ""
        if self.pending:
            slots.text_at(_INFO + "edtName", self.name)
        else:
            edited, name = frame.ui.input_text(
                "##design_name", self.name, test_id=_KEY + "name", anchor=_LAYOUT + "/" + _INFO + "edtName",
            )
            if edited:
                self.name = name[:30]
                self.message = ""

    def _meters(self, slots: LayoutSlots, limits: dict[str, int]) -> None:
        root = _SPECS + "frmInner/"
        for field_name, current in self.specs.items():
            label = "Speed" if field_name == "speed_and_maneuverability" else field_name.replace("_", " ").title()
            suffix = label.replace(" ", "")
            short = {"Countermeasures": "Countermeas.", "Missile Precision": "Missile Prec."}.get(label, label)
            cap = limits.get(field_name, 0)
            enabled = cap > 0 and not self.pending
            changed, fraction = slots.meter_slider(
                root + "frm" + suffix, current / 10, _KEY + field_name, _METER if enabled else _MUTED,
                enabled=enabled, show_cursor=bool(cap), tooltip=f"{label}   {current} / {cap}",
            )
            if changed and enabled:
                self.specs[field_name] = min(cap, max(0, int(fraction * 10 + 0.5)))
                self.message = ""
            slots.text_at(
                root + "lbl" + suffix, short, offset=(0, -2), font_size=13, color=None if cap else _MUTED,
                tooltip=label if label != short else None,
            )
            slots.text_at(
                root + "lbl" + suffix, f"{self.specs[field_name]}/{cap}" if cap else "–",
                offset=(112, -2), font_size=13, test_id=_KEY + field_name + ".level",
            )

    def _confirm(self, state: Snapshot, frame: Frame, slots: LayoutSlots, limits: dict[str, int]) -> None:
        blocker = design_blocker(self.kind, self.name, self.specs, limits)
        cost = design_price(self.kind, tuple(self.specs[k] for k in DESIGN_FIELDS), 0.0)
        slots.text_at(_SPECS + "frmUnitInfo1/lblUnitCost", "UNIT COST", font_size=13)
        slots.text_at(_SPECS + "frmUnitInfo1/txtCost", f"${cost:,.0f}", font_size=14, test_id=_KEY + "cost")
        status = "Waiting for server" if self.pending else self.message or blocker or "Ready to create"
        slots.text_at(
            _INFO + "frmDescription/txtText", status, offset=(4, 6), font_size=13, max_width=248,
            test_id=_KEY + "status", tooltip=status,
        )
        supported = [key for key, limit in limits.items() if limit > 0]
        configured = sum(self.specs.get(key, 0) > 0 for key in supported)
        slots.text_at(
            _INFO + "frmDescription/txtText",
            f"Attributes in use   {configured} of {len(supported)}",
            offset=(4, 25), font_size=12, max_width=248, test_id=_KEY + "attributes",
        )
        ready = not blocker and not self.pending
        if slots.button_at(
            "frmAction/btnConfirm", "CONFIRM", _KEY + "confirm",
            offset=(-352, 0), size=(84, 18), enabled=ready, tooltip=status,
        ) and ready:
            action = SP2MilitaryAction(
                frame.net_client.player_id, "create_design", self.actor,
                unit_type_id=self.kind, design_name=self.name, design_specs=self.specs.copy(),
            )
            self.previous_id = int(state.tables["sp2_unit_designs"]["design_id"].max() or 0)
            self.pending = frame.net_client.send_action(action)

    def render(self, state: Snapshot, frame: Frame) -> None:
        types = design_types(state.tables, state.globals.get("sp2_nuclear_allowed", True))
        if self.kind not in types or self.actor != state.globals.get("sp2_player_country_id"):
            self.closed = True
            return
        ui = frame.ui
        # Keep the source specs column at its original scale. Both action
        # buttons shift by the width of the omitted cosmetic model editor.
        with ui.window(
            "NEW DESIGN", x=max(0, int(ui.viewport_width() - 314) // 2),
            y=max(0, int(ui.viewport_height() - 481) // 2), w=314, h=481,
            size_override=(314, 481), layout_template=_LAYOUT, test_id=_KEY + "window", closable=not self.pending,
        ) as visible:
            if not visible:
                self.closed = not self.pending
                return
            slots = ui.slots(_LAYOUT)
            for path in ("frmDesignSpecs", _INFO[:-1], _SPECS[:-1], "frmAction"):
                slots.frame(path)
            if slots.button_at(
                "frmAction/btnCancel", "CANCEL", _KEY + "cancel",
                offset=(-352, 0), size=(84, 18), enabled=not self.pending,
            ) and not self.pending:
                self.closed = True
                return
            self._identity(state, frame, slots, tuple(types))
            limits = design_limits(state.tables, self.actor, self.kind, types[self.kind])
            self._meters(slots, limits)
            self._confirm(state, frame, slots, limits)
