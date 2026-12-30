"""SDK group split draft and its subordinate Unit_Split_Window."""

from dataclasses import dataclass, field

from sp2.military_ui_units import _inventory
from sp2.systems.sp2_group_split import split_blocker
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.unit_list import Unit
from src.shared.ui_sdk import Frame, LayoutSlots, RowLayout, RowSlot, Snapshot

# Checked against the installed dialog layouts by tests/audit_ui_layouts.py.
SPLIT_ROW = RowLayout(
    "lstUnitSplitItem",
    255,
    16,
    (
        RowSlot("txtQty", 176, 0, 79, 16),
        RowSlot("txtName", 0, 0, 177, 16),
        RowSlot("picTraining", 1, 2, 7, 11),
    ),
)
_GROUP = "Split_Group_Window"
_QUANTITY = "Unit_Split_Window"


@dataclass
class Transfer:
    uid: int
    to_new: bool
    total: int
    right: int = field(init=False)

    def __post_init__(self) -> None:
        # sp2_unit_split_window.cpp:125–135 truncates B, leaving the remainder on A.
        self.right = self.total // 2

    def render(self, frame: Frame) -> bool:
        ui = frame.ui
        with ui.window(
            "Split unit",
            x=int((ui.viewport_width() - 289) / 2),
            y=int((ui.viewport_height() - 66) / 2),
            w=289,
            h=66,
            closable=False,
            frameless=True,
            layout_template=_QUANTITY,
            test_id="split.quantity",
        ) as opened:
            if not opened:
                return False
            slots = ui.slots(_QUANTITY)
            slots.frame("frmTitle")
            slots.frame("frmSplit")
            slots.text_at("frmTitle/txtTransparentLabel1", "SPLIT UNIT", font_size=12)
            body = ui.slots(_QUANTITY + "/frmSplit")
            body.text_at("txtTransparentLabel1", "Group A", offset=(3, 0), font_size=12)
            body.text_at("txtTransparentLabel2", "Group B", offset=(3, 0), font_size=12)
            changed, ratio = body.meter_slider(
                "frmSplit", self.right / self.total, "split.ratio", (0.2, 0.7, 0.9, 1.0)
            )
            if changed:
                self.right = max(0, min(self.total, int(ratio * self.total)))
            if body.button(
                "frmDown/btnDown", "-", "split.less", enabled=self.right > 0
            ):
                self.right -= 1
            if body.button(
                "frmDown1/btnUp", "+", "split.more", enabled=self.right < self.total
            ):
                self.right += 1
            body.text_at(
                "edtGroupA", str(self.total - self.right), offset=(3, 0), font_size=12
            )
            body.text_at("edtGroupB", str(self.right), offset=(3, 0), font_size=12)
            return slots.button("frmTitle/btnClose", "x", "split.quantity.close")


@dataclass
class Draft:
    actor: int
    group: int
    rows: list[Unit]
    moved: dict[int, int] = field(default_factory=dict)
    selection: tuple[int, bool] | None = None
    transfer: Transfer | None = None

    def equal(self) -> None:
        # SDK sp2_group_split_window.cpp:404–467 resets both lists from the source.
        self.moved = {r["unit_id"]: (r["qty"] + 1) // 2 for r in self.rows}
        self.selection = None

    def accept_transfer(self, transfer: Transfer) -> None:
        # Closing the child commits only to the local draft (SDK lines 384–396).
        delta = transfer.right if transfer.to_new else transfer.right - transfer.total
        uid = transfer.uid
        self.moved[uid] = self.moved.get(uid, 0) + delta
        if not self.moved[uid]:
            del self.moved[uid]
        self.transfer = None
        self.selection = None

    def roster(self, frame: Frame, original: bool, editable: bool) -> None:
        side = "Original" if original else "New"
        root = f"{_GROUP}/frmInner/frm{side}"
        frame.ui.slots(root).text("lblTitle", side.upper() + " GROUP")
        rows = []
        for unit in self.rows:
            count = self.moved.get(unit["unit_id"], 0)
            quantity = unit["qty"] - count if original else count
            if quantity:
                rows.append((unit, quantity))
        keys = tuple(f"split.{side.lower()}.{row['unit_id']}" for row, _ in rows)

        def draw(index: int, slots: LayoutSlots) -> None:
            unit, qty = rows[index]
            uid = unit["unit_id"]
            if slots.button_at(
                "txtName",
                f"##{keys[index]}",
                keys[index],
                offset=(0, 0),
                size=(SPLIT_ROW.width, SPLIT_ROW.height),
                enabled=editable,
                tooltip=unit["name"],
            ):
                self.selection = uid, original
            color = (
                (0.50, 0.91, 1.0, 1.0) if self.selection == (uid, original) else None
            )
            slots.text_at(
                "txtName", unit["name"], offset=(11, 0), max_width=162, color=color
            )
            slots.text_at(
                "txtQty", f"{qty:,}", offset=(3, 0), max_width=74, color=color
            )
            slots.text_at("picTraining", str(unit.get("training", "?")), font_size=11)

        frame.ui.row_list(root + "/lstGroup", SPLIT_ROW, keys, draw)

    def controls(self, frame: Frame, editable: bool) -> None:
        body = frame.ui.slots(_GROUP + "/frmInner")
        body.frame("frmOriginal")
        body.frame("frmNew")
        self.roster(frame, True, editable)
        self.roster(frame, False, editable)
        for to_new, label, key in ((True, ">", "Right"), (False, "<", "Left")):
            selected = self.selection
            enabled = editable and selected is not None and selected[1] == to_new
            if (
                body.button("btn" + key, label, "split." + key.lower(), enabled=enabled)
                and selected
                and enabled
            ):
                uid = selected[0]
                total = next(r["qty"] for r in self.rows if r["unit_id"] == uid)
                moved = self.moved.get(uid, 0)
                self.transfer = Transfer(
                    uid, to_new, total - moved if to_new else moved
                )
        if (
            body.button(
                "btnSplitEqually", "Split equally", "split.equal", enabled=editable
            )
            and editable
        ):
            self.equal()


class GroupSplit:
    def __init__(self) -> None:
        self.draft: Draft | None = None
        self.pending: str | None = None

    def menu(self, state: Snapshot, frame: Frame, actor: int, group: int) -> None:
        if self.draft or self.pending or split_blocker(state.tables, actor, group):
            return
        if frame.ui.menu_item("Split", test_id="map.split"):
            self.draft = Draft(actor, group, _inventory(state, actor, group_id=group))

    def render(self, state: Snapshot, frame: Frame) -> None:
        draft = self.draft
        if draft is None:
            return
        if self.pending:
            for result in reversed(state.journal.command_results):
                if result["command_id"] == self.pending:
                    self.pending = None
                    self.draft = None
                    if result["status"] != "executed" and frame.show_message:
                        frame.show_message("Split group", str(result["message"]))
                    return
        elif (
            draft.actor != state.globals.get("sp2_player_country_id")
            or frame.net_client.player_id != state.globals.get("sp2_player_id")
            or split_blocker(state.tables, draft.actor, draft.group)
            or _inventory(state, draft.actor, group_id=draft.group) != draft.rows
        ):
            self.draft = None
            if frame.show_message:
                frame.show_message(
                    "Split group", "Group changed. Reopen the split window."
                )
            return
        editable = self.pending is None and draft.transfer is None
        ui = frame.ui
        with ui.window(
            "SPLIT GROUP",
            x=int((ui.viewport_width() - 631) / 2),
            y=int((ui.viewport_height() - 347) / 2),
            w=631,
            h=347,
            closable=editable,
            test_id="split.group",
            layout_template=_GROUP,
        ) as opened:
            if not opened:
                if editable:
                    self.draft = None
                return
            title = ui.slots(_GROUP + "/frmTitle")
            draft.controls(frame, editable)
            parts = tuple(sorted(draft.moved.items()))
            reason = split_blocker(state.tables, draft.actor, draft.group, parts)
            ready = editable and not reason and draft.transfer is None
            if (
                title.button(
                    "btnApply",
                    "A",
                    "split.apply",
                    enabled=ready,
                    tooltip=reason or "Apply",
                )
                and ready
            ):
                self.pending = frame.net_client.send_action(
                    SP2MilitaryAction(
                        player_id=frame.net_client.player_id,
                        action_type="split_group",
                        actor_country_id=draft.actor,
                        group_id=draft.group,
                        split_units=parts,
                        split_source_qty=sum(row["qty"] for row in draft.rows),
                    )
                )
        if draft.transfer and draft.transfer.render(frame):
            draft.accept_transfer(draft.transfer)
