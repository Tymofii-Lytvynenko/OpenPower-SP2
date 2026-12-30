"""Inventory and design inspection from SP2's published military tables."""

from dataclasses import dataclass, field
from time import monotonic
from typing import cast

import polars as pl
from sp2.country_labels import country_label
from sp2.design_editor import DesignEditor
from sp2.design_rules import design_types
from sp2.military_orders import order_blocker
from sp2.military_ui_group_controls import GroupControls
from sp2.pillars import _BRANCH, country_row, owned, target_id
from sp2.production_queue import draw_queue
from sp2.reserve_rows import draw_reserves
from sp2.systems.battle_orders import fighting
from sp2.systems.sp2_deployment import nearest_site
from sp2.systems.sp2_manpower import MANPOWER
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_military_status import STATUS_ATTACKING, STATUS_DEPLOYING
from sp2.systems.sp2_production_and_market import (
    USED_UNITS_REBATE,
    blocked_weapon_sellers,
    export_types,
    foreign_builders,
    production_days,
    production_speed_cost_modifier,
    remaining_capacity,
    selling_ratio,
)
from sp2.training_question import TrainingQuestion
from sp2.unit_list import Unit as _Unit
from sp2.unit_list import UnitListRows
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot, SurfaceDrop


def _inventory(state: Snapshot, country: int | None, *, market=False, group_id: int | None = None):
    units = state.tables.get("sp2_units")
    if units is None:
        return []
    if market:
        # Group status does not authorize a sale. The server checks this list.
        listings = state.tables.get("sp2_selling_units")
        if country is None or listings is None or listings.is_empty():
            return []
        units = units.join(listings.select("unit_id"), on="unit_id", how="semi")
        blocked = blocked_weapon_sellers(state.tables, country)
        if blocked:
            units = units.filter(~pl.col("owner_id").is_in(list(blocked)))
    else:
        units = units.filter(pl.col("owner_id") == country)
        if group_id is not None:
            units = units.filter(pl.col("group_id") == group_id)
    groups = state.tables.get("sp2_unit_groups")
    if groups is not None and not groups.is_empty():
        info = [key for key in ("readiness_target", "readiness_days", "longitude", "latitude") if key in groups]
        units = units.join(
            groups.select("group_id", "owner_id", "status", "region_id", *info),
            on=["group_id", "owner_id"],
            how="left",
        )
    designs = state.tables.get("sp2_unit_designs")
    if designs is not None and not designs.is_empty():
        kind = next((key for key in ("display_type_id", "unit_type_id", "type_id") if key in designs), None)
        fields = [pl.col("design_id"), pl.col("name")]
        if kind:
            fields.append(pl.col(kind).alias("type_id"))
        if "cost" in designs:
            fields.append(pl.col("cost"))
        units = units.join(designs.select(fields), on="design_id", how="left")
    rows = units.sort("unit_id").to_dicts()
    for row in rows:
        row.setdefault("status", None)
        row.setdefault("region_id", None)
        row["name"] = row.get("name") or f"Design #{row['design_id']}"
    return cast(list[_Unit], rows)


def _catalog(state: Snapshot, country: int | None, *, include_held: bool = True):
    designs = state.tables.get("sp2_unit_designs")
    if designs is None or designs.is_empty():
        return {}
    own = designs.filter(pl.col("designer_id").is_in([0, country]))
    units = state.tables.get("sp2_units")
    if include_held and units is not None and not units.is_empty():
        held = units.filter(pl.col("owner_id") == country).select("design_id")
        own = pl.concat([own, designs.join(held, on="design_id", how="semi")]).unique(
            "design_id"
        )
    return {
        d["design_id"]: d for d in own.sort("name", "design_id").iter_rows(named=True)
    }


@dataclass
class DesignSelection:
    """The list, design editor and factory share one session's catalogue selection."""

    design_id: int | None = None
    commissioned: int | None = None


@dataclass
class Inventory:
    selection: DesignSelection
    selected: int | None = None
    category: str = "GROUND"
    last_click: float = 0
    pending: dict[str, int] = field(default_factory=dict)
    replies: list[tuple[int, bool, str]] = field(default_factory=list)
    selected_ids: tuple[int, ...] = ()
    feedback: str = ""
    group_id: int | None = None
    roster: UnitListRows = field(default_factory=UnitListRows)
    markers: frozenset[str] = frozenset()
    training_question: TrainingQuestion | None = None
    group_controls: GroupControls = field(default_factory=GroupControls)

    def follow_selection(self, frame: Frame) -> None:
        # SDK sp2_background_earth.cpp:4227–4238, 4531–4542. A new map
        # selection refreshes an open list. A previous selection must
        # not narrow the country list when L opens it again.
        changed = self.markers != frame.selected_unit_ids
        self.markers = frame.selected_unit_ids
        if not frame.panel_visible("UNIT_LIST") or not frame.is_own_country:
            self.training_question = None
            self.group_controls.opened = False
            self.set_group()
        elif changed and self.markers and frame.is_own_country:
            ids = [int(marker) for marker in self.markers if marker.isdecimal()]
            if len(ids) == len(self.markers):
                self.set_group(min(ids))

    def set_group(self, group_id: int | None = None) -> None:
        # A unit selected in the previous list must never become an order
        # target in a different group. Outstanding receipts still belong here.
        if group_id != self.group_id:
            self.group_id = group_id
            self.training_question = None
            self.selected = None
            self.selected_ids = ()
            self.roster.kind = None
            self.last_click = 0
            if not self.pending:
                self.feedback = ""

    def receive(self, state: Snapshot) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            ticket = result.get("command_id")
            status = result.get("status")
            if not isinstance(ticket, str) or ticket not in self.pending:
                continue
            if status not in ("executed", "rejected"):
                continue
            unit = self.pending.pop(ticket)
            message = str(result.get("message") or status)
            self.replies.append((unit, status == "executed", message))
            if not self.pending:
                break
        total = len(self.pending) + len(self.replies)
        if self.pending:
            self.feedback = f"Pending: {len(self.pending)}/{total}"
        elif total == 1:
            self.feedback = self.replies[0][2]
        else:
            rejected = [f"#{uid} {message}" for uid, ok, message in self.replies if not ok]
            self.feedback = f"Executed {total - len(rejected)}/{total}"
            if rejected:
                self.feedback += " · " + " · ".join(rejected)

    def order(
        self,
        state: Snapshot,
        frame: Frame,
        slots: LayoutSlots,
        path: str,
        label: str,
        test_id: str,
        action: str,
        rows: tuple[_Unit, ...],
        blocker: str | None = None,
    ) -> None:
        country = target_id(state, frame)
        ready = bool(rows and country and not self.pending and not self.training_question and not blocker)
        requests = []
        if ready and country:
            for row in rows:
                if row["owner_id"] != country:
                    blocker = "Select your own units"
                    break
                if fighting(state.tables, country, row.get("region_id"), row.get("status"), row.get("group_id")):
                    blocker = "Unit is engaged in battle"
                    break
                request = SP2MilitaryAction(
                    player_id=frame.net_client.player_id,
                    actor_country_id=country,
                    action_type=action,
                    unit_id=row["unit_id"],
                )
                if action in ("disband_unit", "deploy_capital"):
                    blocker = order_blocker(state.tables, request, nuclear=state.globals.get("sp2_nuclear_allowed", True))
                    if blocker:
                        break
                requests.append(request)
        enabled = bool(requests) and not blocker
        if len(rows) > 1 or (rows and len(self.selected_ids) > 1):
            label += f" ({len(rows)})"
        if slots.button(path, label, test_id, enabled=enabled, tooltip=blocker) and enabled:
            self._dispatch(frame, requests, label)

    def _dispatch(self, frame: Frame, requests: list[SP2MilitaryAction], label: str) -> None:
        # Orders have independent receipts, including partial success.
        self.replies.clear()
        for request in requests:
            ticket = frame.net_client.send_action(request)
            self.pending[ticket] = request.unit_id
        self.feedback = f"Pending: {label}"

    def _deploy_drop(
        self, state: Snapshot, frame: Frame, units: tuple[_Unit, ...], target: SurfaceDrop,
    ) -> None:
        actor = target_id(state, frame)
        if not actor or not frame.is_own_country or self.pending or self.training_question:
            return
        if not units:
            self.feedback = "Select units outside training"
            return
        node = nearest_site(state.tables, target.region_id, target.geo)
        if node is None:
            self.feedback = "No map waypoint available"
            return
        requests = []
        for unit in units:
            request = SP2MilitaryAction(
                frame.net_client.player_id, "deploy_at", actor, unit_id=unit["unit_id"],
                target_region_id=target.region_id, deployment_node=node,
            )
            if reason := order_blocker(state.tables, request, nuclear=state.globals.get("sp2_nuclear_allowed", True)):
                self.feedback = reason
                return
            requests.append(request)
        self._dispatch(frame, requests, "Deploy")

    def inspect(
        self, frame: Frame, rows: list[_Unit], index: int | None, *, allow_design: bool = True
    ):
        if index is None:
            return
        now = monotonic()
        unit_id = rows[index]["unit_id"]
        double = self.selected == unit_id and now - self.last_click < 0.4
        self.selected = unit_id
        self.last_click = now
        self.feedback = "" if not self.pending else self.feedback
        if double and allow_design and frame.has_panel("UNIT_DESIGN"):
            self.selection.design_id = rows[index]["design_id"]
            frame.open_panel("UNIT_DESIGN")

    def select_rows(
        self, frame: Frame, rows: list[_Unit], clicked: int | None
    ) -> tuple[_Unit, ...]:
        # SDK sp2_unit_list_window_new.cpp:265–319. Selection follows
        # unit IDs through sorting. Hidden rows lose their order targets.
        visible = {row["unit_id"]: row for row in rows}
        ids = [uid for uid in self.selected_ids if uid in visible]
        if clicked is not None:
            row = rows[clicked]
            uid = row["unit_id"]
            if frame.ctrl_down and uid in ids:
                ids.remove(uid)
                self.last_click = 0
            else:
                ids = [*ids, uid] if frame.ctrl_down else [uid]
                self.inspect(frame, rows, clicked, allow_design=not frame.ctrl_down and row.get("type_id") != 1)
                if frame.ctrl_down:
                    self.last_click = 0
        if self.selected not in ids:
            self.last_click = 0
            self.selected = ids[-1] if ids else None
        self.selected_ids = tuple(ids)
        return tuple(visible[uid] for uid in ids)

    def train(
        self, state: Snapshot, frame: Frame, slots: LayoutSlots, path: str, rows: tuple[_Unit, ...],
        unavailable: set[int], source: str,
    ) -> None:
        country = target_id(state, frame)
        player = frame.net_client.player_id
        eligible = bool(country and rows and not self.pending and frame.is_own_country)
        reason = None
        for row in rows:
            if (
                row["owner_id"] != country or row["training"] not in (0, 1, 2)
                or row["unit_id"] in unavailable or row.get("type_id") == 20 or row["qty"] <= 0
            ):
                reason = "Remove ineligible, listed or training units from the selection"
                break
            if row["status"] in (STATUS_ATTACKING, STATUS_DEPLOYING) or fighting(
                state.tables, country, row["region_id"], row["status"], row["group_id"],
            ):
                reason = "Cannot train during combat or deployment"
                break
        selection = tuple((row["unit_id"], row["group_id"], row["qty"], row["training"]) for row in rows)
        order = None
        if eligible and country and not reason:
            order = SP2MilitaryAction(
                player, "train_unit", country, unit_id=selection[0][0], training_units=selection,
            )
        if self.training_question and self.training_question.order != order:
            self.training_question = None
            self.feedback = "Selection changed. Review training again"
        enabled = order is not None and self.training_question is None
        label = f"TRAIN ({len(rows)})" if len(rows) > 1 else "TRAIN"
        if slots.button(path, label, source + ".train", enabled=enabled, tooltip=reason) and enabled and order:
            self.training_question = TrainingQuestion(order, source)

    def unit_list(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        self.receive(state)
        root = "frmInner/frmList/"
        slots.frame("frmInner")
        slots.frame("frmInner/frmList")
        rows = _inventory(state, target_id(state, frame), group_id=self.group_id)
        listings = state.tables.get("sp2_selling_units")
        sold = (
            set()
            if listings is None or listings.is_empty()
            else set(listings["unit_id"])
        )
        queue = state.tables.get("sp2_training_queue")
        training = set() if queue is None or queue.is_empty() else set(queue["unit_id"])
        rows, clicked = self.roster.render(state, frame, slots, rows, sold, training, self.selected_ids)
        active = self.select_rows(frame, rows, clicked)
        # SDK sp2_unit_list_window_new.cpp:331–386. List eligible equipment
        # only. Always allow removal of an existing legacy listing.
        sale = tuple(
            row for row in active
            if row["unit_id"] in sold or (row.get("type_id") != 1 and row["unit_id"] not in training)
        )
        listed = sum(row["unit_id"] in sold for row in sale)
        label = "SELL" if not listed else "UNLIST" if listed == len(sale) else "TOGGLE SALE"
        self.order(
            state, frame, slots, root + "btnSell", label,
            "unit_list.sell", "sell_unit", sale,
            "Select eligible equipment" if active and not sale else None,
        )
        self.train(state, frame, slots, root + "btnTrain", active, sold | training, "unit_list")
        self.order(
            state, frame, slots, root + "btnDisband", "DISBAND",
            "unit_list.disband", "disband_unit", active,
        )
        selected_label = "Double-click equipment"
        if len(active) == 1:
            selected_label = f"#{active[0]['unit_id']} {active[0]['name']}"
        elif active:
            selected_label = f"{len(active)} selected"
        slots.text(root + "lblAccuracy", selected_label, test_id="unit_list.selected")
        slots.text_at(
            root + "frmAccuracy",
            self.feedback,
            tooltip=self.feedback,
            test_id="unit_list.feedback",
        )

        if slots.button_at(
            root + "btnDisband", "ORDERS", "unit_list.orders.open",
            offset=(-151, 0), size=(147, 18), enabled=not self.training_question,
        ) and not self.training_question:
            self.group_controls.opened = True
        self.group_controls.render(state, frame, self, active)
        self.answer_training(frame)

    def answer_training(self, frame: Frame) -> None:
        if self.training_question:
            decision = self.training_question.answer(frame)
            if decision is not None:
                order = self.training_question.order
                self.training_question = None
                if decision:
                    self.replies.clear()
                    self.pending[frame.net_client.send_action(order)] = order.unit_id
                    self.feedback = "Pending: training"

    def reserves(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        rows = [
            r
            for r in _inventory(state, target_id(state, frame))
            if r.get("status") == 10
        ]
        slots.frame("frmInner")
        self.receive(state)
        slots.text(
            "frmInner/lblHelp",
            self.feedback or (
                "Drag ships to water near a controlled coast." if self.category == "NAVAL"
                else "Ctrl-click to select. Drag to the map or double-click to inspect."
            ),
            test_id="unit_reserves.help",
        )
        catalog = _catalog(state, target_id(state, frame))
        branches = ("GROUND", "AIR", "NAVAL", "STRATEGIC")
        nuclear = state.globals.get("sp2_nuclear_allowed", True) is True
        if not nuclear and self.category == "STRATEGIC":
            self.category = "GROUND"
            self.selected = None
            self.selected_ids = ()
            self.training_question = None

        def bucket(row):
            domain = _branch(catalog.get(row["design_id"], {}))
            return "GROUND" if domain == "UNKNOWN" else domain

        for index, branch in enumerate(branches):
            if slots.button_at(
                "frmInner/tabGroups",
                branch,
                "unit_reserves.category." + branch.lower(),
                offset=(index * 100, 270),
                size=(100, 16),
                enabled=branch != "STRATEGIC" or nuclear,
            ):
                self.category = branch
                self.selected = None
                self.selected_ids = ()
                self.training_question = None
                self.last_click = 0
            suffix = str(index) if index else ""
            slots.text(
                "frmInner/txtQty" + suffix,
                sum(r["qty"] for r in rows if bucket(r) == branch),
                test_id="unit_reserves.count." + branch.lower(),
            )
        rows = [r for r in rows if bucket(r) == self.category]
        page = (4, 1, 3, 2)[branches.index(self.category)]
        path = f"frmInner/tabGroups/Tab{page}/lstDeploy"
        clicked = None
        training: set[int] = set()
        dropped = None
        if rows:
            clicked, training, dropped = draw_reserves(state, frame, path, rows, self.selected_ids, self.category)
        else:
            slots.text_at(
                path, "No undeployed units available", offset=(10, 10), test_id="unit_reserves.empty",
            )
        if dropped:
            source = dropped[0]
            if source not in self.selected_ids:
                self.selected_ids = (source,)
                self.selected = source
                self.last_click = 0
        active = self.select_rows(frame, rows, None if dropped else clicked)
        # SDK sp2_unit_ground_deployment_window.cpp:369–391,524–537.
        # Skip current courses for both buttons without clearing the selection.
        ready = tuple(row for row in active if row["unit_id"] not in training)
        if dropped:
            self._deploy_drop(state, frame, ready, dropped[1])
        listings = state.tables.get("sp2_selling_units")
        sold = set() if listings is None or listings.is_empty() else set(listings["unit_id"])
        trainees = tuple(row for row in ready if row["training"] < 3 and row.get("type_id") != 20)
        self.train(state, frame, slots, "frmInner/btnTrain", trainees, sold, "unit_reserves")
        self.order(
            state, frame, slots, "frmInner/btnDeploy", "DEPLOY TO CAPITAL",
            "unit_reserves.deploy_capital", "deploy_capital", ready,
            "Select units outside training" if active and not ready else None,
        )
        if owned(state, frame) and len(active) == 1 and ready and not self.pending and not self.training_question:
            stack = ready[0]
            count = stack["qty"] // 2
            split = SP2MilitaryAction(
                frame.net_client.player_id, "split_units", target_id(state, frame) or 0,
                unit_id=stack["unit_id"], qty=count,
            )
            reason = order_blocker(state.tables, split)
            if slots.button_at(
                "frmInner/btnTrain", f"SPLIT OFF {count:,}" if count else "SPLIT",
                "unit_reserves.split", offset=(-138, 0), size=(135, 18),
                enabled=not reason, tooltip=reason or "Move half into a new reserve stack",
            ) and not reason:
                self._dispatch(frame, [split], "Split reserve")
        self.answer_training(frame)


@dataclass
class Quantity:
    entry: str = "1"

    def edit(
        self, frame: Frame, slots: LayoutSlots, window: str, path: str, key: str, limit: int,
    ) -> int | None:
        # Preserve incomplete edits. Clamping to the available stock could
        # send a different order when the snapshot changes under the cursor.
        edited, entry = frame.ui.input_text(
            "##" + key, self.entry, test_id=key, anchor=window + "/" + path + "edtText",
        )
        if edited:
            self.entry = entry
        text = self.entry.strip()
        value = int(text) if len(text) <= 10 and text.isascii() and text.isdecimal() else None
        for button, label, delta in (("Down", "-", -1), ("Up", "+", 1)):
            enabled = value is not None and 1 <= value + delta <= limit
            clicked = slots.button(path + "btn" + button, label, key + "." + button.lower(), enabled=enabled)
            if clicked and enabled and value is not None:
                value += delta
                self.entry = str(value)
        return value if value is not None and 1 <= value <= limit else None


def _branch(row: dict[str, object]) -> str:
    kind = row.get("display_type_id", row.get("unit_type_id", row.get("type_id")))
    if not isinstance(kind, int):
        return "UNKNOWN"
    return _BRANCH.get(kind, "UNKNOWN").replace("LAND", "GROUND")


@dataclass
class Order:
    pending: str | None = None
    message: str = ""

    def receive(self, state: Snapshot):
        if self.pending:
            for result in reversed(state.journal.command_results):
                if result["command_id"] == self.pending:
                    self.pending = None
                    self.message = str(result.get("message") or result["status"])
                    break

    def button(
        self,
        state: Snapshot,
        frame: Frame,
        slots: LayoutSlots,
        path: str,
        label: str,
        key: str,
        action: SP2MilitaryAction | None,
        invalid: str | None = None,
    ):
        blocker = (
            order_blocker(state.tables, action, nuclear=state.globals.get("sp2_nuclear_allowed", True))
            if action
            else invalid or "Select a design or listing"
        )
        ready = not blocker and not self.pending
        tooltip = blocker or self.message or label
        clicked = slots.button(path, label, key, enabled=ready, tooltip=tooltip)
        if clicked and ready and action:
            self.pending = frame.net_client.send_action(action)
            self.message = "Pending: " + label


@dataclass
class Market:
    inventory: Inventory
    purchase: Order = field(default_factory=Order)
    quantity: Quantity = field(default_factory=Quantity)
    selected: int | None = None
    kind: int | None = None

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        path = "frmBorder/frmInner/frmDesignList/"
        slots.frame("frmBorder/frmInner")
        slots.frame("frmBorder/frmInner/frmDesignList")
        slots.frame("frmDesignView")
        slots.frame("frmDesignView/frm3dModel")
        slots.text(path + "lblUnitType", "UNIT TYPE", font_size=14)
        country = target_id(state, frame)
        rows = _inventory(state, country, market=True)
        # SDK sp2_used_unit_window.cpp:172–289 groups offers by type and
        # keeps the seller in the separate read-only field below the list.
        labels = state.globals.get("sp2_unit_type_labels", {})
        kinds = sorted({row["type_id"] for row in rows if row.get("type_id")})
        if kinds:
            current = kinds.index(self.kind) if self.kind in kinds else 0
            changed, index = slots.combo_at(
                path + "cboUnitType", "##unit_market.type", current,
                tuple(labels.get(str(k), f"Type {k}") for k in kinds), "unit_market.type",
            )
            self.kind = kinds[index if changed else current]
            rows = [row for row in rows if row.get("type_id") == self.kind]
        else:
            self.kind = None
        if rows:
            clicked = frame.ui.table(
                "unit_market.list",
                ("Qty   Design",),
                tuple((f"{r['qty']:,}  {r['name']}",) for r in rows),
                anchor="Unit_Buy_Used_Window/" + path + "lstUnits",
                row_ids=tuple(f"unit_market.listing.{r['unit_id']}" for r in rows),
            )
            if clicked is not None:
                selected = rows[clicked]["unit_id"]
                if selected != self.selected:
                    self.quantity.entry = "1"
                self.selected = selected
        else:
            slots.text_at(
                path + "lstUnits",
                "No listings available",
                offset=(10, 10),
                test_id="unit_market.list",
            )
        active = next((r for r in rows if r["unit_id"] == self.selected), None)
        slots.text(
            "frmDesignView/frmUnitName/lblUnitName",
            active["name"] if active else "Select a listing",
            test_id="unit_market.design_name",
        )
        slots.text_at(
            "frmDesignView/frm3dModel/Model",
            "3D preview unavailable",
            offset=(20, 20),
            test_id="unit_market.preview_unavailable",
        )
        slots.text_at(
            path + "edtUnitName",
            country_label(state, active["owner_id"]) if active else "",
            offset=(3, 1), font_size=14,
            test_id="unit_market.seller",
        )
        self.purchase.receive(state)
        item = None
        if active is None:
            self.selected = None
        if active:
            designs = state.tables.get("sp2_unit_designs")
            if designs is not None:
                item = next(
                    iter(
                        designs.filter(
                            pl.col("design_id") == active["design_id"]
                        ).to_dicts()
                    ),
                    None,
                )
        unit_price = (
            item["cost"] * USED_UNITS_REBATE if item and item.get("cost") else None
        )
        limit = active["qty"] if active else 0
        quantity = self.quantity.edit(
            frame, slots, "Unit_Buy_Used_Window", path + "frmUpdatableValue1/",
            "unit_market.quantity", limit,
        )
        slots.text(path + "lblUnitCost", "UNIT COST", font_size=14)
        slots.text_at(
            path + "edtUnitName1",
            f"{unit_price:,.2f}" if unit_price else "N/A",
            offset=(3, 1), font_size=14, test_id="unit_market.unit_price",
        )
        slots.text(path + "lblUnitName2", "TOTAL", font_size=14)
        slots.text_at(
            path + "edtUnitName2",
            f"{unit_price * quantity:,.2f}" if unit_price and quantity else "N/A",
            offset=(3, 1), font_size=14, test_id="unit_market.total_price",
        )
        slots.text(path + "lblProvider", "SELLER", font_size=14)
        slots.text(path + "lblQty", "QTY", font_size=14)
        self.inventory.receive(state)
        if active and active["owner_id"] == country:
            self.inventory.order(
                state,
                frame,
                slots,
                path + "btnBuy",
                "UNLIST",
                "unit_market.unlist",
                "sell_unit",
                (active,),
            )
        else:
            action = (
                SP2MilitaryAction(
                    player_id=frame.net_client.player_id,
                    actor_country_id=country,
                    action_type="buy_used_unit",
                    unit_id=active["unit_id"],
                    qty=quantity,
                )
                if active and country and quantity
                else None
            )
            self.purchase.button(
                state, frame, slots, path + "btnBuy", "BUY", "unit_market.buy", action,
                invalid=f"Enter a whole quantity from 1 to {limit:,}" if active else None,
            )
        feedback = self.purchase.message or self.inventory.feedback
        slots.text_at(
            "frmDesignView/frm3dModel/Model",
            feedback,
            offset=(20, 44),
            test_id="unit_market.request_status",
        )


@dataclass
class Design:
    selection: DesignSelection
    statistics: bool = False
    role: str = "All"
    editor: DesignEditor | None = None
    _previous: int | None = None

    def _available_designs(self, state, country):
        catalog = _catalog(state, country)
        selected = self.selection.design_id
        if country and selected is not None and selected not in catalog:
            # A buyer can inspect a supplier's offer before owning any of its units.
            designs = state.tables.get("sp2_unit_designs")
            if designs is not None:
                match = designs.filter(pl.col("design_id") == selected)
                if match.height == 1:
                    item = match.row(0, named=True)
                    if (
                        item.get("designer_id") in foreign_builders(state.tables, country)
                        and item.get("unit_type_id") in export_types(state.tables)
                    ):
                        catalog[selected] = item
        return catalog

    def _filter_catalog(self, slots, root, catalog):
        roles = ("All", *sorted({_branch(item) for item in catalog.values()}))
        index = roles.index(self.role) if self.role in roles else 0
        changed, index_new = slots.combo_at(
            root + "cboUnitType", "##role", index, roles, "unit_design.preview.role"
        )
        if changed:
            self.role = roles[index_new]
            self.selection.design_id = None
            self._previous = None
        elif self.selection.design_id in catalog and self.role not in (
            "All",
            _branch(catalog[self.selection.design_id]),
        ):
            self.role = "All"
        if self.role != "All":
            catalog = {k: v for k, v in catalog.items() if _branch(v) == self.role}
        return catalog

    def _catalog_tabs(self, state, frame, slots, catalog):
        for i, (name, key) in enumerate(
            (("UNIT VIEW", "unit_view"), ("STATISTICS", "statistics"))
        ):
            if slots.button_at(
                "frmInner/tabGroups",
                name,
                "unit_design.tab." + key,
                offset=(i * 100, 179),
                size=(101, 16),
            ):
                self.statistics = bool(i)
        path = "frmInner/tabGroups/Tab1/Container1"
        if self.statistics:
            item = catalog.get(self.selection.design_id, {})
            if item:
                frame.ui.table(
                    "unit_design.statistics.list",
                    ("Attribute", "Value"),
                    tuple(
                        (key.replace("_", " ").title(), str(value))
                        for key, value in item.items()
                        if key not in ("unit_type", "name")
                    ),
                    anchor="Unit_Design_New/frmInner/tabGroups/Tab2/frmList",
                )
            else:
                slots.text_at("frmInner/tabGroups/Tab2/frmList", "Select a design")
        elif catalog:
            clicked = frame.ui.table(
                "unit_design.catalog",
                ("Design", "Designer"),
                tuple(
                    (r["name"], country_label(state, r["designer_id"]))
                    for r in catalog.values()
                ),
                anchor="Unit_Design_New/" + path,
                row_ids=tuple(f"unit_design.catalog.{key}" for key in catalog),
            )
            if clicked is not None:
                if self.selection.design_id != tuple(catalog)[clicked]:
                    self._previous = self.selection.design_id
                self.selection.design_id = tuple(catalog)[clicked]
        else:
            slots.text_at(
                path, "No designs available", test_id="unit_design.catalog.heading"
            )

    def _preview(self, state, slots, catalog, country):
        item = catalog.get(self.selection.design_id)
        if not item:
            return
        kind = item.get("unit_type_id")
        labels = state.globals.get("sp2_unit_type_labels", {})
        lines = [str(labels.get(str(kind)) or _branch(item))]
        units = state.tables.get("sp2_units")
        if units is not None and {"owner_id", "design_id", "qty"} <= set(units.columns):
            held = units.filter(owner_id=country, design_id=self.selection.design_id)
            if not held["qty"].null_count():
                lines.append(f"In inventory   {held['qty'].sum():,}")
        previous = catalog.get(self._previous)
        if previous and previous["design_id"] != item["design_id"]:
            cost, base = item.get("cost"), previous.get("cost")
            if isinstance(cost, (float, int)) and isinstance(base, (float, int)):
                lines.append(f"Cost vs {previous['name']}   {cost - base:+,.0f}")
        for i, line in enumerate(lines):
            slots.text_at(
                "frmInner/frmUnitInfo/frmDescription/txtText", line,
                offset=(4, 18 + 15 * i), font_size=12, max_width=252,
                tooltip=line, test_id=f"unit_design.preview.line.{i}",
            )

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        if self.editor:
            created = self.editor.receive(state)
            if created is not None:
                self.selection.design_id = self.selection.commissioned = created
                self.statistics = False
                self.role = "All"
            if self.editor.closed:
                self.editor = None
        root = "frmInner/frmUnitInfo/"
        slots.frame("frmInner")
        slots.frame("frmInner/frmUnitInfo")
        country = target_id(state, frame)
        catalog = self._available_designs(state, country)
        catalog = self._filter_catalog(slots, root, catalog)
        self._catalog_tabs(state, frame, slots, catalog)
        item = catalog.get(self.selection.design_id)
        slots.text(root + "lblUnitName", "NAME")
        slots.text_at(
            root + "cboUnitName",
            item["name"] if item else "Select a design",
            test_id="unit_design.detail.selected",
        )
        slots.text(root + "lblUnitType", "CATEGORY")
        slots.text_at(
            root + "frmDescription/txtText",
            country_label(state, item["designer_id"]) if item else "Design catalog",
            offset=(4, 4),
            test_id="unit_design.preview.name",
        )
        self._preview(state, slots, catalog, country)
        slots.text("frmInner/frmUnitInfo1/lblUnitCost", "UNIT COST")
        slots.text(
            "frmInner/frmUnitInfo1/txtCost",
            str(item.get("cost", "N/A")) if item else "-",
        )
        types = design_types(state.tables, state.globals.get("sp2_nuclear_allowed", True))
        ready = bool(owned(state, frame) and types and "sp2_unit_designs" in state.tables and not self.editor)
        if slots.button(
            "frmInner/btnNewDesign", "NEW DESIGN", "unit_design.create.open", enabled=ready,
        ) and ready and country:
            kind = item.get("unit_type_id") if item else None
            self.editor = DesignEditor(country, kind if kind in types else next(iter(types)))
        if self.editor:
            self.editor.render(state, frame)
            if self.editor.closed:
                self.editor = None


@dataclass
class Production:
    selection: DesignSelection
    builder: int | None = None
    selected: int | None = None
    category: str = "GROUND"
    quantity: Quantity = field(default_factory=Quantity)
    priority: int = 1
    speed: int = 0
    order: Order = field(default_factory=Order)

    def choose_builder(self, state: Snapshot, frame: Frame, slots: LayoutSlots, country: int) -> None:
        root = "frmDesignList/frmDesignList/"
        partners = sorted(
            foreign_builders(state.tables, country),
            key=lambda cid: (country_label(state, cid), cid),
        )
        options = (country, *partners)
        index = options.index(self.builder) if self.builder in options else 0
        slots.text(root + "lblProducer", "BUILDER")
        changed, choice = slots.combo_at(
            root + "cboCountry", "##builder", index,
            tuple(country_label(state, cid) for cid in options),
            "unit_production.builder", enabled=bool(partners) and not self.order.pending,
        )
        builder = options[choice if changed else index]
        if self.builder != builder:
            self.builder = builder
            self.selected = None

    def policy(self, state: Snapshot, frame: Frame, slots: LayoutSlots, country: int) -> None:
        accepting = country_row(state, frame).get("accept_foreign_order")
        if type(accepting) is not bool:
            return
        path = "frmRight/frmProduction/"
        action = SP2MilitaryAction(
            frame.net_client.player_id,
            "refuse_foreign_orders" if accepting else "accept_foreign_orders",
            country,
        )
        ready = not self.order.pending and not order_blocker(state.tables, action)
        slots.text(path + "txtAcceptForeign", "ACCEPT FOREIGN")
        clicked, _ = slots.toggle(
            path + "togAcceptForeign", accepting, "unit_production.accept_foreign",
            icon="", color=(0.29, 0.72, 0.38, 1.0), enabled=ready,
            tooltip="Accept production orders from eligible countries",
        )
        if clicked and ready:
            self.order.pending = frame.net_client.send_action(action)
            self.order.message = "Pending: foreign production policy"

    def controls(self, state, frame, slots, item):
        country = target_id(state, frame)
        foreign = self.builder != country
        root = "frmDesignList/"
        for section in ("frmInfo", "frmCost", "frmEta"):
            slots.frame(root + section)
        for key, title, values in (
            ("priority", "Priority", ("HIGH", "MEDIUM", "LOW")),
            ("speed", "Speed", ("NORMAL", "FAST", "FASTER", "FASTEST")),
        ):
            path = root + "frmInfo/"
            slots.text(path + "lbl" + title, title.upper())
            changed, value = slots.combo_at(
                path + "cbo" + title,
                "##" + key,
                0 if foreign else getattr(self, key),
                values,
                "unit_production." + ("build_priority" if key == "priority" else key),
                enabled=not foreign,
            )
            if changed and not foreign:
                setattr(self, key, value)
        speed = 0 if foreign else self.speed
        priority = 0 if foreign else self.priority
        cost = root + "frmCost/"
        infantry = item.get("unit_type_id", item.get("type_id")) == 1
        price = item.get("cost")
        limit = 1_000_000 if item else 0
        invalid = f"Enter a whole quantity from 1 to {limit:,}" if item else None
        if infantry:
            # Unit_Production_Window, SDK lines 587–607. Our server already
            # debits the unshipped queue at acceptance. Do not subtract it twice.
            saved = country_row(state, frame).get(MANPOWER)
            known = type(saved) is int and saved >= 0
            limit = min(saved, 2**31 - 1) if known else 0
            slots.text(cost + "lblTotalUnits", "AVAILABLE")
            slots.text(cost + "txtUnitCost", f"{saved:,}" if known else "N/A", test_id="unit_production.available")
            invalid = f"Enter a whole quantity from 1 to {limit:,}" if limit else "No available recruits"
        else:
            slots.text(cost + "lblUnitCost", "UNIT COST")
            slots.text(cost + "txtUnitCost", f"{price:,.2f}" if price else "N/A")
        quantity = self.quantity.edit(
            frame, slots, "Unit_Production_Window", cost + "frmQty/", "unit_production.quantity", limit,
        )
        slots.text(cost + "lblQty", "QTY")
        ratio = selling_ratio(state.tables) if foreign else 1.0
        total = (
            price * quantity * production_speed_cost_modifier(speed) * ratio
            if price and quantity and ratio is not None else None
        )
        slots.text(cost + "lblTotalCost", "TOTAL")
        slots.text(cost + "txtTotalCost", f"{total:,.2f}" if total else "N/A", test_id="unit_production.total")
        slots.text(root + "frmEta/lblEta", "ETA")
        days = production_days(
            state.tables, self.builder, item, quantity, speed, buyer=country, priority=3 - priority,
        ) if quantity else None
        slots.text_at(
            root + "frmEta/txtEta", f"~{days} days" if days else "N/A",
            test_id="unit_production.eta",
            tooltip="Estimated delivery at current capacity, including competing orders",
        )
        action = (
            SP2MilitaryAction(
                player_id=frame.net_client.player_id,
                actor_country_id=country,
                action_type="build_units",
                design_id=self.selected,
                qty=quantity,
                target_country_id=self.builder if foreign else 0,
                priority=3 - priority,
                production_speed=speed,
            )
            if item and self.selected and country and quantity
            else None
        )
        self.order.button(
            state,
            frame,
            slots,
            root + "btnBuild",
            "ENROLL" if infantry else "BUILD",
            "unit_production.build",
            action,
            invalid=invalid,
        )

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        country = target_id(state, frame)
        if not country:
            return
        root = "frmDesignList/frmDesignList/"
        slots.frame("frmDesignList")
        slots.frame("frmDesignList/frmDesignList")
        slots.frame("frmRight")
        slots.frame("frmRight/frmProduction")
        self.order.receive(state)
        commissioned = self.selection.commissioned
        if commissioned is not None and not self.order.pending:
            model = state.tables["sp2_unit_designs"].filter(pl.col("design_id") == commissioned)
            if model.height == 1 and model["designer_id"].item() == country:
                self.builder = country
                self.selected = commissioned
                self.category = _branch(model.row(0, named=True))
            self.selection.commissioned = None
        self.choose_builder(state, frame, slots, country)
        self.policy(state, frame, slots, country)
        catalog = _catalog(state, self.builder, include_held=False)
        allowed = export_types(state.tables) if self.builder != country else None
        slots.frame("frmDesignList/frmFilter")
        for branch in ("GROUND", "AIR", "NAVAL", "STRATEGIC"):
            clicked, _ = slots.toggle(
                "frmDesignList/frmFilter/tog" + branch.title(),
                self.category == branch,
                "unit_production.category." + branch.lower(),
                icon=branch,
                color=(0.29, 0.52, 0.73, 1.0),
            )
            if clicked:
                self.category = branch
                self.selected = None
        catalog = {
            k: v
            for k, v in catalog.items()
            if (allowed is None or v.get("unit_type_id") in allowed)
            and _branch(v) in (self.category, "UNKNOWN")
        }
        slots.frame("frmDesignList/frmUnitName")
        slots.text("frmDesignList/frmUnitName/lblUnitName", "DESIGN")
        if self.selected not in catalog:
            self.selected = None
        if catalog:
            clicked = frame.ui.table(
                "unit_production.designs",
                ("Design catalog",),
                tuple((r["name"],) for r in catalog.values()),
                anchor="Unit_Production_Window/" + root + "frmList",
                row_ids=tuple(f"unit_production.design_group.{key}" for key in catalog),
            )
            if clicked is not None:
                selected = tuple(catalog)[clicked]
                if selected == self.selected and frame.has_panel("UNIT_DESIGN"):
                    self.selection.design_id = selected
                    frame.open_panel("UNIT_DESIGN")
                self.selected = selected
        else:
            slots.text_at(
                root + "frmList",
                "No designs available",
                test_id="unit_production.designs.empty",
            )
        slots.text_at(
            "frmDesignList/frmUnitName/txtUnitName",
            catalog.get(self.selected, {}).get("name", "Select a design"),
            offset=(2, 1),
            max_width=150,
            test_id="unit_production.design_name",
        )
        self.controls(state, frame, slots, catalog.get(self.selected, {}))
        change = draw_queue(state, frame, slots, country, bool(self.order.pending))
        if change:
            blocker = order_blocker(state.tables, change)
            if blocker:
                self.order.message = blocker
            else:
                self.order.pending = frame.net_client.send_action(change)
                self.order.message = "Pending: production queue"
        # The layout meter belongs to the inspected country, even when ordering abroad.
        root = "frmRight/frmProduction/"
        capacity = remaining_capacity(country_row(state, frame), state.globals.get("sp2_production_remaining", {}))
        slots.text(root + "lblUnitName", "PRODUCTION CAPACITY")
        slots.text(
            root + "txtValue", "--" if capacity is None else f"{capacity:.0%}",
            right=True, test_id="unit_production.capacity",
            tooltip="Unused production capacity at the last military update",
        )
        if capacity is not None:
            slots.meter(root + "frmCapacity", capacity, (0.20, 0.78, 0.44, 1.0))
