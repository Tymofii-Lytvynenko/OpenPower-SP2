"""SP2 military subwindows using authored layout coordinates and UI SDK controls."""

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from dataclasses import field as draft_field
from typing import TypedDict, cast

import polars as pl
from sp2.battle_window import BattleOverview
from sp2.cell_controls import (
    MissionDraft,
    choose,
    country_options,
    details,
    outcome,
    roster,
)
from sp2.cell_orders import cell_blocker
from sp2.country_labels import country_label
from sp2.military_ui_units import Design, DesignSelection, Inventory, Market, Production
from sp2.pillars import country_row, owned, target_id
from sp2.research_orders import (
    BRANCHES,
    METRICS,
    ResearchAction,
    adjusted,
    allocation_keys,
    funded_allocations,
    research_spending,
)
from sp2.strategic_dialogs import TargetPlanner, nuclear_ready_status
from sp2.systems.sp2_covert import (
    CELL_CREATION_DAYS_BY_TRAINING,
    CELL_CREATION_MONTHS,
    CELL_SETUP_COST_BY_TRAINING,
    CELL_STATE_ACTIVE,
    CELL_STATE_DORMANT,
    CELL_STATE_READY_TO_EXECUTE,
    CELL_TRAINING_COST_BY_TARGET,
    CELL_TRAINING_DAYS,
    TRAINING_LADDER,
    TRAINING_RECRUIT,
    SP2CovertAction,
    cell_upkeep_fee,
    normalize_training_tier,
    security_level,
)
from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.ui_sdk import Frame, LayoutSlots, PanelContribution, Snapshot


class _War(TypedDict):
    war_id: int
    is_active: bool
    master_attacking: int
    master_defending: int
    attacker_wants_peace: bool | None
    defender_wants_peace: bool | None
    attacking_side: list[int]
    defending_side: list[int]


def _rows(state: Snapshot, table: str) -> Iterable[Mapping[str, object]]:
    data = state.tables.get(table)
    return () if data is None else data.iter_rows(named=True)


@dataclass
class Research:
    branch: str = "ground"
    tab: int = 1
    actor: int | None = None
    edits: list[tuple[str, float]] = draft_field(default_factory=list)
    pending: str | None = None
    message: str = ""

    def _stage(self, key, value):
        # A single continuous drag should remain one edit on the wire.
        if self.edits and self.edits[-1][0] == key:
            self.edits.pop()
        self.edits.append((key, value))
        self.message = "Draft allocations"

    def _poll_pending(self, state: Snapshot) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] == self.pending:
                self.pending = None
                self.message = str(result.get("message") or result["status"])
                self.edits.clear()
                break

    def _render_branch_financing(
        self,
        slots: LayoutSlots,
        data: dict[str, float],
        total: float,
        available: bool,
        nuclear: bool,
    ) -> None:
        color = (0.28, 0.66, 0.35, 1.0)
        for branch in BRANCHES:
            title = "strategic" if branch == "nuclear" else branch
            root = f"frmMain/frm{title.title()}Financing/"
            field = "budget_" + branch
            ratio = data[field] / total if total else 0.0
            slots.text(
                root + "lblNextAdvancement",
                f"{ratio:.1%}",
                test_id="unit_research.funding_value." + title,
            )
            changed, value = slots.meter_slider(
                root + "frmFinancing",
                ratio,
                "unit_research.funding." + title,
                color,
                enabled=available and total > 0 and (branch != "nuclear" or nuclear),
                tooltip=f"{data[field]:,.0f}",
            )
            if changed:
                self._stage(field, value)

    def _render_metrics(
        self,
        slots: LayoutSlots,
        data: dict[str, float],
        category: str,
        budget: float,
        available: bool,
        nuclear: bool,
    ) -> None:
        path = "frmDetails/tabResearch"
        for i, tab in enumerate(("technology", "progress", "funding")):
            if slots.button_at(
                path,
                tab.upper(),
                "unit_research.tab." + tab,
                offset=(i * 100, 163),
                size=(101, 17),
            ):
                self.tab = i + 1
        root = path + f"/Tab{self.tab}/frmInner/"
        color = (0.28, 0.66, 0.35, 1.0)
        for metric in METRICS:
            suffix = category + "_" + metric.lower()
            field = "expense_" + suffix
            if field not in allocation_keys(category):
                continue
            slot = root + "frm" + metric
            level = data["max_" + suffix]
            key = "unit_research." + suffix
            slots.text(root + "lbl" + metric, re.sub(r"(?<!^)([A-Z])", r" \1", metric))
            if self.tab == 1:
                slots.segmented_meter(
                    slot, level / 10, color, key, tooltip=f"Level {level:.3f}"
                )
            elif self.tab == 2:
                progress = level % 1 if level < 10 else 1.0
                slots.meter(slot, progress, (0.88, 0.70, 0.22, 1.0), max_width=78)
                slots.text(slot + "/lblValue", f"{progress:.1%}")
            else:
                ratio = data[field] / budget if budget else 0.0
                changed, value = slots.meter_slider(
                    slot,
                    ratio,
                    key + ".funding",
                    color,
                    enabled=available
                    and budget > 0
                    and (category != "nuclear" or nuclear),
                    tooltip=f"{ratio:.1%} ({data[field]:,.0f})",
                )
                if changed:
                    self._stage(field, value)

    def _render_branch_tabs(self, slots: LayoutSlots) -> None:
        for part in ("frmMain", "frmView", "frmView/frmModel", "frmDetails"):
            slots.frame(part)
        for category in ("Ground", "Air", "Naval", "Strategic"):
            branch = category.lower()
            changed, _ = slots.toggle(
                "frmMain/tog" + category,
                self.branch == branch,
                f"unit_research.branch.{branch}",
                icon=category.upper(),
                color=(0.29, 0.52, 0.73, 1.0),
            )
            if changed:
                self.branch = branch
        slots.text_at(
            "frmView/frmModel", self.branch.upper() + " RESEARCH", offset=(14, 13)
        )

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        self._render_branch_tabs(slots)
        country = target_id(state, frame)
        table = state.tables.get("sp2_country_research")
        if (
            not country
            or table is None
            or "id" not in table
            or "budget_ground" not in table
        ):
            slots.text_at(
                "frmDetails/tabResearch", "Research levels unavailable", offset=(10, 10)
            )
            slots.button("frmTitle/btnApply", "A", "unit_research.apply", enabled=False)
            return
        current = table.filter(pl.col("id") == country)
        if current.height != 1:
            return
        if self.actor != country:
            self.actor = country
            self.edits.clear()
            self.pending = None
        self._poll_pending(state)
        owner = country_row(state, frame)
        nuclear = (owner.get("nuclear_ready") or 0) >= 1 and state.globals.get(
            "sp2_nuclear_allowed", True
        )
        data = funded_allocations(current.row(0, named=True), research_spending(owner))
        for key, fraction in self.edits:
            update = adjusted(data, key, fraction, nuclear)
            if update is None:
                self.edits.clear()
                self.message = "Funding changed. Review allocations."
                return
            data = update
        total = sum(data[k] for k in allocation_keys(""))
        slots.text_at(
            "frmView/frmModel", f"Research budget: {total:,.0f}", offset=(14, 37)
        )
        slots.text_at("frmView/frmModel", self.message, offset=(14, 140), max_width=270)
        category = "nuclear" if self.branch == "strategic" else self.branch
        available = not self.pending and len(self.edits) < 128
        self._render_branch_financing(slots, data, total, available, bool(nuclear))
        budget = data["budget_" + category]
        slots.text_at(
            "frmView/frmModel",
            f"{self.branch.title()} funding: {budget:,.0f}",
            offset=(14, 60),
        )
        self._render_metrics(slots, data, category, budget, available, bool(nuclear))
        if (
            self.edits
            and not self.pending
            and slots.button_at(
                "frmView/frmModel",
                "Discard",
                "unit_research.discard",
                offset=(14, 100),
                size=(100, 18),
            )
        ):
            self.edits.clear()
            self.message = ""
        ready = bool(self.edits) and not self.pending
        if (
            slots.button("frmTitle/btnApply", "A", "unit_research.apply", enabled=ready)
            and ready
        ):
            self.pending = frame.net_client.send_action(
                ResearchAction(frame.net_client.player_id, country, tuple(self.edits))
            )
            self.message = "Pending"


_CELL_GRADES: dict[int, str] = dict(
    zip(TRAINING_LADDER, ("Recruit", "Regular", "Veteran", "Elite"), strict=True)
)


@dataclass
class CovertOps:
    selected: tuple[int, ...] = ()
    dialog: str = ""
    name: str = ""
    initial_training: int = TRAINING_RECRUIT
    destination: int = 0
    mission: MissionDraft | None = None
    executing: tuple[int, ...] = ()
    reports: list[dict] = draft_field(default_factory=list)
    pending: str | None = None
    message: str = ""

    def inspect_ready(self, cell: int) -> None:
        self.selected = (cell,)
        self.mission = None
        self.dialog = ""

    def _detail(self, state, frame, selection, country):
        create = self.dialog == "create_cell"
        if not create and not selection:
            self.dialog = ""
            return
        layout = "Covert_Actions_Cell_" + ("Creation" if create else "Training")
        key = "covert.cell_creation." if create else "covert.cell_training."
        height = 205 if create else 159
        with frame.ui.window(
            "Create Covert Cell" if create else "Train Covert Cell",
            x=max(0, int((frame.ui.viewport_width() - 304) / 2)),
            y=max(0, int((frame.ui.viewport_height() - height) / 2)),
            w=304,
            h=height,
            test_id=key + "dialog",
            layout_template=layout,
        ) as shown:
            if not shown:
                self.dialog = ""
                return
            slots = frame.ui.slots(layout + "/frmInner")
            slots.frame("frmCell")
            for slot, label in (
                ("CellName", "Cell name"),
                ("Training", "Training"),
                ("SetupCost", "Cost"),
                ("Upkeep", "Upkeep"),
                ("Time", "Time"),
            ):
                slots.text("frmCell/lbl" + slot, label)
            if create:
                _, self.name = frame.ui.input_text(
                    "##cell_name",
                    self.name,
                    test_id=key + "name",
                    anchor=layout + "/frmInner/frmCell/edtName",
                )
                slots.text("frmCell/lblCountry", "Country")
                self.destination = choose(
                    slots,
                    "frmCell/cboCountry",
                    key + "target",
                    self.destination,
                    country_options(state),
                )
                self.initial_training = choose(
                    slots,
                    "frmCell/cboTraining",
                    key + "training_level",
                    self.initial_training,
                    _CELL_GRADES,
                )
                price = CELL_SETUP_COST_BY_TRAINING[self.initial_training]
                months = CELL_CREATION_MONTHS[self.initial_training]
                days = CELL_CREATION_DAYS_BY_TRAINING[self.initial_training]
                time_label = "1 month" if months == 1 else f"{months} months"
                upkeep = cell_upkeep_fee(self.initial_training, CELL_STATE_ACTIVE)
            else:
                positions = [
                    TRAINING_LADDER.index(normalize_training_tier(row["training"])) + 1
                    for row in selection
                ]
                if max(positions) >= len(TRAINING_LADDER):
                    self.dialog = ""
                    return
                tiers = [TRAINING_LADDER[i] for i in positions]
                price = sum(CELL_TRAINING_COST_BY_TARGET[tier] for tier in tiers)
                upkeep = sum(cell_upkeep_fee(tier, CELL_STATE_ACTIVE) for tier in tiers)
                # SDK sp2_covert_actions_cell_training.cpp:142–180 shows
                # aggregate costs but no individual grade or duration for a group.
                single = len(selection) == 1
                days = CELL_TRAINING_DAYS if single else None
                time_label = f"{days:g} days" if days is not None else "-"
                slots.text(
                    "frmCell/txtName",
                    selection[0]["name"] if single else "-",
                    test_id=key + "cell",
                )
                slots.text(
                    "frmCell/txtTraining",
                    _CELL_GRADES[tiers[0]] if single else "-",
                    test_id=key + "points",
                )
            slots.text("frmCell/txtCost", f"${price:,.0f}", test_id=key + "setup_cost")
            slots.text(
                "frmCell/txtTime",
                time_label,
                tooltip=f"{days:g} days" if create else None,
                test_id=key + "deployment_time",
            )
            slots.text(
                "frmCell/txtUpkeep",
                f"${upkeep:,.0f}",
                test_id=key + "upkeep",
            )
            order = SP2CovertAction(
                frame.net_client.player_id,
                self.dialog,
                country,
                0 if create else self.selected[0],
                additional_cell_ids=() if create else self.selected[1:],
                cell_name=self.name if create else "",
                target_country_id=self.destination if create else 0,
                initial_training=self.initial_training if create else TRAINING_RECRUIT,
            )
            reason = cell_blocker(state.tables, order)
            if (
                slots.button(
                    "btnConfirm",
                    "Confirm",
                    key + "submit",
                    enabled=not reason,
                    tooltip=reason,
                )
                and not reason
            ):
                self.pending = frame.net_client.send_action(order)
                self.dialog = ""
            if slots.button("btnCancel", "Cancel", key + "cancel"):
                self.dialog = ""

    def _poll_pending(self, state: Snapshot, country: int) -> None:
        if not self.pending:
            return
        self.message = "Pending"
        for receipt in reversed(state.journal.command_results):
            if receipt["command_id"] != self.pending:
                continue
            self.pending = None
            self.message = str(receipt.get("message") or receipt["status"])
            if self.executing and receipt["status"] == "executed":
                reports = cast(
                    list[dict[str, object]],
                    state.globals.get("sp2_covert_news", []),
                )
                self.reports = [
                    r
                    for r in reports[-len(self.executing) :]
                    if r["owner_id"] == country and r["cell_id"] in self.executing
                ]
            self.executing = ()
            break

    def _render_actions(
        self,
        state: Snapshot,
        frame: Frame,
        slots: LayoutSlots,
        country: int,
        selection: list[dict],
    ) -> None:
        path = "frmInner/frmCell/"
        ready = bool(selection) and all(
            r["actual_status"] == CELL_STATE_READY_TO_EXECUTE for r in selection
        )
        for button, label, action, op in (
            ("NewCell", "Create cell", "open_cell_creation", "create_cell"),
            ("TrainCell", "Train", "open_cell_training", "train_cell"),
            ("DisbandCell", "Disband", "retire", "disband_cell"),
            (
                "NewMission",
                "Execute mission" if ready else "New mission",
                "execute_mission" if ready else "open_new_mission",
                "execute_mission" if ready else "prepare_mission",
            ),
            ("CancelMission", "Cancel mission", "cancel_mission", "cancel_mission"),
        ):
            command = SP2CovertAction(
                frame.net_client.player_id,
                op,
                country,
                self.selected[0] if self.selected and op != "create_cell" else 0,
                additional_cell_ids=() if op == "create_cell" else self.selected[1:],
                cell_name="Cell" if op == "create_cell" else "",
            )
            reason = self._action_reason(state, command, selection, op)
            enabled = not (
                reason or self.pending or self.dialog or self.mission or self.reports
            )
            if (
                slots.button(
                    path + "btn" + button,
                    label,
                    "covert_ops." + action,
                    enabled=enabled,
                    tooltip=reason,
                )
                and enabled
            ):
                self._trigger_action(frame, command, country, selection, op)

    @staticmethod
    def _action_reason(
        state: Snapshot,
        command: SP2CovertAction,
        selection: list[dict],
        op: str,
    ) -> str | None:
        if op != "prepare_mission":
            return cell_blocker(state.tables, command)
        available = selection and all(
            row["actual_status"] in (CELL_STATE_ACTIVE, CELL_STATE_DORMANT)
            for row in selection
        )
        if not available:
            return "Select available cells"
        if len({r["assigned_country"] for r in selection}) != 1:
            return "Select cells assigned to one country"
        return None

    def _trigger_action(
        self,
        frame: Frame,
        command: SP2CovertAction,
        country: int,
        selection: list[dict],
        op: str,
    ) -> None:
        self.message = ""
        if op == "prepare_mission" and selection:
            self.mission = MissionDraft(
                self.selected[0],
                selection[0]["assigned_country"],
                additional=self.selected[1:],
            )
        elif op in ("create_cell", "train_cell"):
            self.destination = country
            self.initial_training = TRAINING_RECRUIT
            self.name = ""
            self.dialog = op
        else:
            self.executing = self.selected if op == "execute_mission" else ()
            self.pending = frame.net_client.send_action(command)

    def _render_headers(self, slots: LayoutSlots) -> None:
        for part in (
            "frmInner",
            "frmInner/frmCell",
            "frmInner/frmMission",
            "frmInner/frmUpkeep",
        ):
            slots.frame(part)
        path = "frmInner/frmCell/"
        for field, label in (
            ("Title", "COVERT CELLS"),
            ("Name", "Name"),
            ("Country", "Country"),
            ("Status", "Status"),
            ("Upkeep", "Upkeep"),
        ):
            slots.text(path + "lbl" + field, label)
        slots.text_at(path + "lblProgress", "Progress")

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        country = target_id(state, frame)
        if country is None:
            return
        table = state.tables.get("sp2_covert_cells")
        cells = (
            table.filter(pl.col("owner_id") == country).to_dicts()
            if table is not None
            else []
        )
        countries = country_options(state)
        self._render_headers(slots)
        path = "frmInner/frmCell/"
        if not set(self.selected).issubset(r["cell_id"] for r in cells):
            self.selected = ()
            self.mission = None
        if cells:
            self.selected, change = roster(
                frame,
                cells,
                self.selected,
                countries,
                bool(self.dialog or self.mission or self.pending or self.reports),
            )
            if change is not None:
                self.pending = frame.net_client.send_action(change)
        else:
            slots.text_at(
                path + "lstCell",
                "No cells available",
                offset=(10, 10),
                test_id="covert_ops.cells.empty",
            )
        selection = [r for r in cells if r["cell_id"] in self.selected]
        details(state, slots, selection[0] if len(selection) == 1 else None)
        self._poll_pending(state, country)
        info = country_row(state, frame)
        protection = security_level(info, table) if table is not None and info else None
        upkeep = info.get("budget_expense_security")
        footer = "frmInner/frmUpkeep/"
        slots.text(footer + "lblProtection", "Protection")
        slots.text(
            footer + "txtProtection", "–" if protection is None else f"{protection:.1%}"
        )
        if self.message:
            slots.text_at(
                footer + "lblUpkeep",
                self.message,
                max_width=205,
                test_id="covert_ops.result",
            )
        else:
            slots.text(footer + "lblUpkeep", "Upkeep")
            slots.text(
                footer + "txtUpkeep", f"${upkeep:,.0f}" if upkeep is not None else "–"
            )
        self._render_actions(state, frame, slots, country, selection)
        if self.reports and not outcome(state, frame, self.reports[0]):
            self.reports.pop(0)
        if self.dialog:
            self._detail(state, frame, selection, country)
        if self.mission:
            visible, self.pending = self.mission.render(
                state, frame, country, countries
            )
            if not visible:
                self.mission = None


@dataclass
class WarList:
    selected: int | None = None
    pending: str = ""

    def _opinion(
        self,
        state: Snapshot,
        frame: Frame,
        slots: LayoutSlots,
        war: _War,
        attacking: bool,
    ) -> None:
        actor = state.globals.get("sp2_player_country_id")
        principal = war["master_attacking"] if attacking else war["master_defending"]
        side, suffix = ("attacker", "") if attacking else ("defender", "1")
        opinion = (
            war.get("attacker_wants_peace")
            if attacking
            else war.get("defender_wants_peace")
        )
        root = "frmInner/frmWarDetails/"
        slots.text_at(
            root + "frmMaster" + side.title() + "/txtName" + suffix,
            country_label(state, principal),
            max_width=176,
        )
        writable = (
            type(actor) is int
            and owned(state, frame)
            and not self.pending
            and frame.net_client.player_id == state.globals.get("sp2_player_id")
        )
        if actor not in war["attacking_side"] and actor not in war["defending_side"]:
            if (
                slots.button(
                    root + "btnJoin" + suffix,
                    "JOIN",
                    "war_list.join." + side,
                    enabled=writable,
                    tooltip="Join the " + side + "s",
                )
                and writable
            ):
                self.pending = frame.net_client.send_action(
                    SP2MilitaryAction(
                        frame.net_client.player_id,
                        "join_attackers" if attacking else "join_defenders",
                        actor,
                        war_id=war["war_id"],
                    )
                )
            return
        for label, desired, color in (
            ("Peace", True, (0.29, 0.72, 0.41, 1.0)),
            ("War", False, (0.82, 0.34, 0.28, 1.0)),
        ):
            enabled = actor == principal and writable and opinion is not desired
            changed, _ = slots.toggle(
                root + "tog" + label + suffix,
                opinion is desired,
                "war_list." + side + "." + label.lower(),
                icon=label.upper(),
                color=color,
                enabled=enabled,
                tooltip="Seek peace" if desired else "Continue the war",
            )
            if changed and enabled:
                self.pending = frame.net_client.send_action(
                    SP2MilitaryAction(
                        frame.net_client.player_id,
                        "offer_peace" if desired else "withdraw_peace",
                        principal,
                        war_id=war["war_id"],
                    )
                )

    def _poll_pending(self, state: Snapshot, frame: Frame) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] == self.pending:
                self.pending = ""
                if result["status"] != "executed" and frame.show_message:
                    frame.show_message(
                        "War list", str(result.get("message") or "Order rejected")
                    )
                break

    def render(self, state: Snapshot, frame: Frame, slots: LayoutSlots):
        for path in ("frmInner", "frmInner/frmWarList", "frmInner/frmWarDetails"):
            slots.frame(path)
        wars = [
            r for r in cast(Iterable[_War], _rows(state, "sp2_wars")) if r["is_active"]
        ]
        root = "War_List_Window/frmInner/"
        self._poll_pending(state, frame)
        if not any(war["war_id"] == self.selected for war in wars):
            self.selected = wars[0]["war_id"] if wars else None
        if wars:
            clicked = frame.ui.table(
                "war_list.wars",
                ("Attacker", "Defender"),
                tuple(
                    (
                        country_label(state, r["master_attacking"]),
                        country_label(state, r["master_defending"]),
                    )
                    for r in wars
                ),
                anchor=root + "frmWarList/lstWar",
                row_ids=tuple(f"war_list.select.{r['war_id']}" for r in wars),
            )
            if clicked is not None:
                self.selected = wars[clicked]["war_id"]
        else:
            message = (
                "No active wars"
                if "sp2_wars" in state.tables
                else "War details unavailable"
            )
            slots.text_at(
                "frmInner/frmWarList/lstWar",
                message,
                offset=(10, 10),
                test_id="war_list.empty",
            )
        war = next((r for r in wars if r["war_id"] == self.selected), None)
        if war is None:
            return
        for side, field, suffix in (
            ("Attacker", "attacking_side", ""),
            ("Defender", "defending_side", "1"),
        ):
            members = (
                war["attacking_side"]
                if field == "attacking_side"
                else war["defending_side"]
            )
            labels = tuple((country_label(state, c),) for c in members)
            key = "war_list." + side.lower()
            # ImGui retains the first measured column width. Refit when the
            # longest name changes, keeping each country's input ID stable.
            width = max((len(label) for (label,) in labels), default=0)
            frame.ui.table(
                f"{key}.width.{width}",
                (side,),
                labels,
                anchor=root + "frmWarDetails/lstWar" + suffix,
                row_ids=tuple(f"{key}.country.{c}" for c in members),
            )
            self._opinion(state, frame, slots, war, field == "attacking_side")


def _strategic(state: Snapshot, frame: Frame, slots: LayoutSlots) -> bool:
    country = target_id(state, frame)
    for path in (
        "frmInner",
        "frmInner/frmButton",
        "frmInner/frmCountry",
        "frmInner/frmAttackType",
        "frmInner/frmAttackStrength",
    ):
        slots.frame(path)
    slots.text("frmInner/frmCountry/lblTitle", "COUNTRY")
    slots.text_at("frmInner/frmCountry/cboCountry", country_label(state, country))
    missiles = state.tables.get("sp2_missiles")
    count = "N/A"
    if missiles is not None and {"country_id", "quantity"} <= set(missiles.columns):
        quantities = missiles.filter(pl.col("country_id") == country)["quantity"]
        if not quantities.null_count() and (quantities > 0).all():
            count = str(quantities.sum())
    slots.text("frmInner/frmAttackType/lblTitle", "MISSILES")
    slots.text_at(
        "frmInner/frmAttackType/cboAttackType",
        count,
        test_id="strategic.inventory.quantity",
    )
    slots.text("frmInner/frmAttackStrength/lblTitle", "READINESS")
    _, readiness_label = (
        nuclear_ready_status(state, country)
        if type(country) is int
        else (False, "Unavailable")
    )
    slots.text_at(
        "frmInner/frmAttackStrength/frmAttackStrengthValue",
        readiness_label,
        test_id="strategic.inventory.readiness",
    )
    return slots.button(
        "frmInner/frmButton/btnLaunch", "Target planner", "strategic.planner.open"
    )


@dataclass(frozen=True)
class _Window:
    id: str
    title: str
    layout: str
    width: int
    height: int
    content: Callable[[Snapshot, Frame, LayoutSlots], None]
    position: tuple[int, int] | None = None

    def render(self, state: Snapshot, context: Frame) -> bool:
        dx = max(0, int(context.ui.viewport_width()) - self.width)
        dy = max(0, int(context.ui.viewport_height()) - self.height)
        x, y = self.position or (dx // 2, dy // 2)
        with context.ui.window(
            self.title.upper(),
            x=min(x, dx),
            y=min(y, dy),
            w=self.width,
            h=self.height,
            test_id=self.id.lower() + ".panel",
            layout_template=self.layout,
        ) as opened:
            if not opened:
                return False
            slots = context.ui.slots(self.layout)
            if self.id != "WAR_LIST" and not owned(state, context):
                if self.id == "UNIT_RESERVES":
                    slots.text(
                        "frmInner/lblHelp",
                        "Own troops only",
                        test_id="unit_reserves.restricted",
                    )
                else:
                    context.ui.text_disabled("Restricted to your own country")
            else:
                self.content(state, context, slots)
            return True


def _panel(
    panel_id: str,
    title: str,
    layout: str,
    width: int,
    height: int,
    factory: Callable[[], Callable[[Snapshot, Frame, LayoutSlots], None]],
    position: tuple[int, int] | None = None,
    *,
    hotkey: str = "",
) -> PanelContribution:
    def create() -> _Window:
        return _Window(panel_id, title, layout, width, height, factory(), position)

    return PanelContribution(
        panel_id, create, title, "military", show_in_toggle_bar=False, hotkey=hotkey
    )


class StrategicWarfare:
    def __init__(self):
        self.planner = TargetPlanner()

    def render(self, state: Snapshot, context: Frame) -> bool:
        width = context.ui.viewport_width()
        x = max(0, width - 284)
        if width >= 1473:
            x = min(x, max(840, width - 548))
        y = max(0, min(180, context.ui.viewport_height() - 474))
        with context.ui.window(
            "STRATEGIC WARFARE",
            x=int(x),
            y=int(y),
            w=274,
            h=362,
            test_id="strategic_warfare.panel",
            layout_template="Strategic_Warfare",
        ) as shown:
            if not shown:
                self.planner = TargetPlanner()
                return False
            if not owned(state, context):
                self.planner = TargetPlanner()
                context.ui.text_disabled("Restricted to your own country")
                return True
            if _strategic(state, context, context.ui.slots("Strategic_Warfare")):
                self.planner = TargetPlanner(phase="country")
        if self.planner.phase:
            self.planner.render(state, context)
        return True


def panels(
    unit_list: Inventory | None = None,
    battles: BattleOverview | None = None,
    reserves: Inventory | None = None,
    cells: CovertOps | None = None,
) -> tuple[PanelContribution, ...]:
    selection = unit_list.selection if unit_list else DesignSelection()
    return (
        _panel(
            "UNIT_LIST",
            "Unit List",
            "Unit_List_Window_New",
            835,
            427,
            lambda: (unit_list or Inventory(selection)).unit_list,
            hotkey="L",
        ),
        _panel(
            "UNIT_RESERVES",
            "Undeployed Troops",
            "Unit_Ground_Deployment_Window",
            507,
            390,
            lambda: (reserves or Inventory(selection)).reserves,
            (400, 150),
        ),
        _panel(
            "UNIT_PRODUCTION",
            "Unit Production",
            "Unit_Production_Window",
            842,
            462,
            lambda: Production(selection).render,
        ),
        _panel(
            "UNIT_RESEARCH",
            "Unit Research",
            "Unit_Research_Window",
            607,
            455,
            lambda: Research().render,
        ),
        _panel(
            "UNIT_DESIGN",
            "Unit Design",
            "Unit_Design_New",
            324,
            414,
            lambda: Design(selection).render,
            (300, 150),
        ),
        _panel(
            "UNIT_MARKET",
            "Unit Market",
            "Unit_Buy_Used_Window",
            712,
            472,
            lambda: Market(Inventory(selection)).render,
        ),
        _panel(
            "COVERT_OPS",
            "Covert Ops",
            "Covert_Actions_Window",
            746,
            344,
            lambda: (cells or CovertOps()).render,
            (260, 100),
        ),
        _panel(
            "WAR_LIST",
            "War List",
            "War_List_Window",
            543,
            296,
            lambda: WarList().render,
        ),
        PanelContribution(
            "STRATEGIC_WARFARE",
            StrategicWarfare,
            "Strategic Warfare",
            "military",
            show_in_toggle_bar=False,
        ),
        PanelContribution(
            "BATTLE_OVERVIEW",
            lambda: battles or BattleOverview(),
            "Battle Overview",
            "military",
            show_in_toggle_bar=False,
        ),
    )
