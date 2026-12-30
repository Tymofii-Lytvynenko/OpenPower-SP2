"""Economic_Health_Window, Resources_Window and the original bilateral trade pages."""

from dataclasses import dataclass
from dataclasses import field as data_field
from time import monotonic

import polars as pl
from sp2.budget_panel import compact_amount
from sp2.country_labels import country_label
from sp2.domestic import BudgetAction, DomesticAction
from sp2.economy_orders import ResourcePolicyAction, TradeAction
from sp2.pillars import country_row, owned, target_id
from sp2.production_dialog import ProductionDialog
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.trade_items import (
    CASH_STEP,
    MAX_CASH,
    TradeRegions,
    cash_label,
    cash_value,
    item_rows,
)
from sp2.trade_technology import Technology, valid_technologies
from sp2.trade_technology_ui import TechnologyItem, TechnologyPicker
from src.core.value_repeat import ValueRepeatPair
from src.shared.ui_sdk import Frame, PanelContribution, Snapshot

_GREEN = (0.3, 0.95, 0.6, 1.0)
_RED = (1.0, 0.4, 0.4, 1.0)


def pct(value):
    return "--" if value is None else f"{value:.1%}"


@dataclass
class PolicyDraft:
    """Keep drafts across resource selection until the server acknowledges Apply."""

    target: int | None = None
    value: float | bool = 0.0
    pending: str | None = None
    error: str = ""
    closing: bool = False
    resources: bool = False
    changes: dict[str, float | bool] = data_field(default_factory=dict)

    def reset(self):
        self.error = ""
        self.changes.clear()

    def stage(self, field, source, value):
        self.value = value
        if value == source:
            self.changes.pop(field, None)
        else:
            self.changes[field] = value

    @property
    def dirty(self):
        return bool(self.changes)

    def update(self, state: Snapshot, frame: Frame):
        country = target_id(state, frame)
        if self.target != country:
            self.target = country
            self.reset()
            self.pending = None
        if self.pending:
            for result in reversed(state.journal.command_results):
                if result["command_id"] == self.pending:
                    self.pending = None
                    if result["status"] == "executed":
                        self.reset()
                    else:
                        self.error = str(result.get("message") or "Rejected")
                        self.closing = False
                    break

    def control(self, ui, anchor, field, source, key, editable):
        if source is None:
            ui.text(anchor, "--")
            return
        value = self.changes.get(field, source)
        enabled = editable and not self.pending
        health = key.startswith("economic_health.")
        changed, rate = ui.input_float(
            anchor,
            "##" + key,
            value * 100,
            key,
            format="%.1f%%",
            font_size=14.0 if health else 9.0,
            enabled=enabled,
        )
        for delta, side, ident in ((-1, "Down", "decrement"), (1, "Up", "increment")):
            step = 0.1 if health else 1.0
            semantic = (
                key.removesuffix(".value") + "." + (side.lower() if health else ident)
            )
            if (
                ui.button(
                    anchor.rsplit("/", 1)[0] + "/btn" + side,
                    "+" if delta > 0 else "-",
                    semantic,
                    enabled=enabled,
                    tooltip=f"{delta * step:+g} percentage points",
                )
                and enabled
            ):
                changed, rate = True, max(0, min(100, value * 100 + delta * step))
        if enabled and changed and 0 <= rate <= 100:
            self.stage(field, source, rate / 100)

    def apply(self, frame: Frame, template: str, key: str):
        active = bool(
            self.dirty and not self.pending and self.target and frame.is_own_country
        )
        ui = frame.ui.slots(template + "/frmTitle")
        if (
            ui.button(
                "btnApply",
                "\uf00c",
                key,
                enabled=active,
                tooltip=self.error or "Apply policy",
            )
            and active
        ):
            self.submit(frame)

    def submit(self, frame):
        client = frame.net_client
        changes = tuple(sorted(self.changes.items()))
        # The source Economic Health window applies tax and interest together.
        if self.resources:
            action = ResourcePolicyAction(client.player_id, self.target, changes)
        elif len(changes) == 1:
            action = DomesticAction(client.player_id, self.target, *changes[0])
        else:
            action = BudgetAction(client.player_id, self.target, changes)
        self.pending = client.send_action(action)

    def close(self, frame, key):
        if self.pending:
            return True
        if self.dirty:
            decision = frame.ui.confirm_close(key, "Apply changes before closing?")
            if decision is None:
                return True
            if decision and frame.is_own_country:
                self.submit(frame)
                return True
        self.reset()
        self.closing = False
        return False


class EconomicHealth:
    def request_close(self):
        self.policy.closing = True

    def __init__(self):
        self.policy = PolicyDraft()

    def render(self, state: Snapshot, frame: Frame) -> bool:
        self.policy.update(state, frame)
        key = "Economic_Health_Window"
        with frame.ui.window(
            "ECONOMIC HEALTH",
            x=max(0, min(930, int(frame.ui.viewport_width()) - 264)),
            y=86,
            w=264,
            h=333,
            test_id="economic_health.panel",
            layout_template=key,
        ) as opened:
            if not opened or self.policy.closing:
                self.request_close()
                return self.policy.close(frame, "economic_health.close")
            row = country_row(state, frame)
            ui = frame.ui.slots(key + "/frmInner")
            for name, label, ident in (
                ("frmGdp/lblTitle", "GDP", "gdp"),
                ("frmGdp/lblTotal", "TOTAL", "total"),
                ("frmGdp/lblCapita", "PER CAPITA", "per_capita"),
                ("frmGdp/lblTax", "PERSONAL INCOME TAX", "tax"),
                ("frmPopulation/lblTitle", "POPULATION", "population"),
                ("frmPopulation/lblUnemployment", "UNEMPLOYMENT RATE", "unemployment"),
                ("frmPopulation/lblPoverty", "POVERTY RATE", "poverty"),
                ("frmInflation/lblTitle", "INFLATION", "inflation"),
                ("frmInflation/lblInterest", "INTEREST RATE", "interest"),
            ):
                ui.text(
                    name, label, test_id="economic_health.label." + ident, font_size=9.0
                )
            gdp = row.get("gdp_value")
            pop = row.get("population")
            ui.text(
                "frmGdp/txtTotal",
                compact_amount(gdp) if gdp is not None else "--",
                right=True,
                test_id="economic_health.gdp",
            )
            ui.text(
                "frmGdp/txtCapita",
                compact_amount(gdp / pop) if pop and gdp is not None else "--",
                right=True,
                test_id="economic_health.gdp_per_capita",
            )
            for slot, field in (
                ("Unemployment", "pop_15_65_unemployed"),
                ("Poverty", "pop_in_poverty"),
            ):
                val = row.get(field)
                ui.text(
                    "frmPopulation/txt" + slot,
                    pct(val),
                    test_id="economic_health." + slot.lower(),
                    font_size=9.0,
                )
                if val is not None:
                    ui.meter("frmPopulation/frm" + slot, val, _RED)
            inflation = row.get("inflation_level")
            ui.text(
                "frmInflation/txtInflation",
                pct(inflation),
                test_id="economic_health.inflation",
                font_size=9.0,
            )
            for slot, label, ident in (
                ("3", "-12%", "low"),
                ("1", "3%", "mid"),
                ("2", "+18%", "high"),
            ):
                ui.text(
                    "frmInflation/txtTransparentLabel" + slot,
                    label,
                    test_id="economic_health.inflation." + ident,
                    font_size=8.5,
                )
            if inflation is not None:
                ui.meter(
                    "frmInflation/frmInflation",
                    min(1, max(0, (inflation + 0.12) / 0.30)),
                    _GREEN,
                    cursor=True,
                )
            ui.rule("frmGdp/picSep")
            ui.rule("frmInflation/picSep")
            self.policy.control(
                ui,
                "frmGdp/frmTax/edtText",
                "personal_income_tax",
                row.get("personal_income_tax"),
                "economic_health.tax.value",
                owned(state, frame),
            )
            self.policy.control(
                ui,
                "frmInflation/frmInterest/edtText",
                "interest_level",
                row.get("interest_level"),
                "economic_health.interest.value",
                owned(state, frame),
            )
            self.policy.apply(frame, key, "economic_health.apply")
            return True


# SDK GResourcesWindow::Update builds six trees in EResources order.
_RESOURCE_SECTORS = (
    ("Food and Agriculture", SP2_RESOURCE_PREFIXES[:6]),
    ("Energy", SP2_RESOURCE_PREFIXES[6:8]),
    ("Raw Materials", SP2_RESOURCE_PREFIXES[8:12]),
    ("Industrial Materials", SP2_RESOURCE_PREFIXES[12:16]),
    ("Finished Goods", SP2_RESOURCE_PREFIXES[16:21]),
    ("Services", SP2_RESOURCE_PREFIXES[21:]),
)


class ResourcesPanel:
    def request_close(self):
        self.policy.closing = True

    def __init__(self, market_images: dict[str, str] | None = None):
        self.market_images = {} if market_images is None else market_images
        self.resource = None
        self.policy = PolicyDraft(resources=True)
        self.investment = ProductionDialog()
        self.importing = {}
        self.collapsed = set()

    def render(self, state: Snapshot, frame: Frame) -> bool:
        key = "Resources_Window"
        root = key + "/frmInner/frmResources"
        with frame.ui.window(
            "RESOURCES MENU",
            x=max(0, min(400, int(frame.ui.viewport_width()) - 850)),
            y=100,
            w=850,
            h=710,
            test_id="resources.panel",
            layout_template=key,
        ) as opened:
            if self.policy.target != target_id(state, frame):
                self.resource = None
                self.importing.clear()
                self.collapsed.clear()
            self.investment.update(state)
            if self.resource is None or not owned(state, frame):
                self.investment.active = False
            self.policy.update(state, frame)
            if not opened or self.policy.closing:
                self.investment.active = False
                self.request_close()
                return self.policy.close(frame, "resources.close")
            table = state.tables.get("sp2_country_resources")
            if table is None:
                frame.ui.text_disabled("Resource data unavailable")
                return True
            match = table.filter(pl.col("id") == self.policy.target)
            if match.height != 1:
                return True
            data = match.row(0, named=True)
            available = [x for x in SP2_RESOURCE_PREFIXES if x + "_taxes" in data]
            if not available:
                frame.ui.text_disabled("No resource ledger")
                return True
            if self.resource not in available:
                self.investment.active = False
                self.resource = available[0]
            ui = frame.ui.slots(root)
            for name, title in (
                ("Gdp", "GDP"),
                ("MarketAvailability", "MARKET AVAILABILITY"),
                ("Management", "MANAGEMENT"),
                ("Status", "STATUS"),
                ("MarketShare", "MARKET SHARE"),
                ("GlobalTaxMod", "GLOBAL TAX MOD."),
                ("SectorTax", "SECTOR TAX"),
                ("Trade2", "TRADE"),
                ("Actual", "ACTUAL"),
                ("Desired", "DESIRED"),
                ("MeetConsumption", "MEET CONSUMPTION"),
            ):
                ui.text("lbl" + name, title, font_size=9.0)
            for sep in ("", "1", "2", "3", "4"):
                ui.rule("picSep" + sep)
            rows, keys, identifiers = [], [], []
            for label, members in _RESOURCE_SECTORS:
                current = [name for name in members if name in available]
                if not current:
                    continue
                totals = {}
                for suffix in (
                    "_export_desired",
                    "_import_desired",
                    "_export",
                    "_import",
                ):
                    amounts = [data.get(name + suffix) for name in current]
                    if None not in amounts:
                        totals["sector" + suffix] = sum(amounts)
                title = ("+ " if label in self.collapsed else "- ") + label
                rows.append((title, *self._flow("sector", totals)[1:]))
                keys.append(label)
                identifiers.append(
                    "resources.category." + label.lower().replace(" ", "_")
                )
                if label not in self.collapsed:
                    for name in current:
                        detail = self._flow(name, data)
                        rows.append(("   " + detail[0], *detail[1:]))
                        keys.append(name)
                        identifiers.append("resources.resource." + name)
            clicked = frame.ui.table(
                "resources.list",
                ("RESOURCE", "PRODUCTION", "CONSUMPTION", "MARKET FLOW", "BALANCE"),
                tuple(rows),
                anchor=root + "/frmResources/frmInner",
                row_ids=tuple(identifiers),
            )
            if clicked is not None and not self.investment.active:
                selected = keys[clicked]
                if selected in available:
                    self.resource = selected
                else:
                    self.collapsed.symmetric_difference_update({selected})
            self._policy(state, frame, ui, data)
            self.policy.apply(frame, key, "resources.apply")
        self.investment.render(
            frame, self.policy.target, self.resource, data.get(self.resource + "_export_desired")
        )
        return True

    @staticmethod
    def _flow(name, data):
        # SP2's save adapter calls gross output and need export_desired and
        # import_desired. Actual imports and exports are separate observations.
        prod, need, sold, bought = (
            data.get(name + "_" + suffix)
            for suffix in ("export_desired", "import_desired", "export", "import")
        )
        trade = sold - bought if sold is not None and bought is not None else None
        balance = prod - need - trade if None not in (prod, need, trade) else None
        return (
            name.replace("_", " ").title(),
            *(
                compact_amount(x) if x is not None else "--"
                for x in (prod, need, trade, balance)
            ),
        )

    def _orders(self, ui, data, prefix, controlled, editable):
        automatic = prefix + "meet_consumption"
        incoming, outgoing = prefix + "import_order", prefix + "export_order"
        if any(data.get(k) is None for k in (automatic, incoming, outgoing)):
            ui.text_at("cboTrade", "--")
            return
        draft = self.policy.changes
        meet = draft.get(automatic, data[automatic])
        active = editable and controlled is True
        changed, value = ui.toggle(
            "togMeetConsumption",
            bool(meet and controlled),
            "resources.policy.meet_consumption",
            icon="X",
            color=_GREEN,
            enabled=active,
        )
        if active and changed:
            meet = value
            self.policy.stage(automatic, data[automatic], meet)
            if meet:
                draft.pop(incoming, None)
                draft.pop(outgoing, None)
        manual = active and not meet
        desired = draft.get(outgoing, data[outgoing]) - draft.get(
            incoming, data[incoming]
        )
        importing = (
            self.importing.get(prefix, desired < 0) if desired == 0 else desired < 0
        )
        direction_changed, side = ui.combo_at(
            "cboTrade",
            "##resources.trade",
            int(importing),
            ("Export", "Import"),
            "resources.policy.trade",
            enabled=manual,
        )
        if manual and direction_changed:
            self.importing[prefix] = bool(side)
        amount = abs(desired) / 1e6
        changed, value = ui.input_float(
            "frmDesired/edtText",
            "##resources.desired",
            amount,
            "resources.policy.desired_trade",
            enabled=manual,
            format="%.2f M",
        )
        for slot, ident, step in (
            ("btnDown", "decrement", -1),
            ("btnUp", "increment", 1),
        ):
            if ui.button(
                "frmDesired/" + slot,
                "-" if step < 0 else "+",
                "resources.policy.desired_trade." + ident,
                enabled=manual,
            ):
                changed, value = True, max(0, amount + step)
        if manual and (changed or direction_changed) and 0 <= value <= 1e15:
            self.policy.stage(incoming, data[incoming], value * 1e6 if side else 0.0)
            self.policy.stage(outgoing, data[outgoing], 0.0 if side else value * 1e6)

    def _policy(self, state, frame, ui, data):
        prefix = self.resource + "_"
        editable = owned(state, frame) and not self.policy.pending and not self.investment.active
        draft = self.policy.changes
        for suffix, slot, labels, ident in (
            ("gvt_ctrl", "cboManagement", ("Private", "Government"), "management"),
            ("legal", "cboStatus", ("Illegal", "Legal"), "status"),
        ):
            field = prefix + suffix
            if data.get(field) is None:
                ui.text_at(slot, "--")
                continue
            changed, index = ui.combo_at(
                slot,
                "##resources." + ident,
                int(draft.get(field, data[field])),
                labels,
                "resources.policy." + ident,
                enabled=editable,
            )
            if changed and editable:
                self.policy.stage(field, data[field], bool(index))
                if suffix == "gvt_ctrl":
                    # A control change invalidates edits belonging to the old manager.
                    invalid = (
                        ("taxes",)
                        if index
                        else ("import_order", "export_order", "meet_consumption")
                    )
                    for other in invalid:
                        draft.pop(prefix + other, None)

        controlled = draft.get(prefix + "gvt_ctrl", data.get(prefix + "gvt_ctrl"))
        share = data.get(prefix + "market_share")
        ui.text(
            "txtMarketShare", f"{share * 100:.2f} %" if share is not None else "--",
            test_id="resources.market_share",
        )
        self._orders(ui, data, prefix, controlled, editable)
        ui.text("txtGdp", pct(data.get(prefix + "gdp")), tooltip="Sector GDP share")
        # Net domestic supply is not the SDK's world market availability.
        availability = state.globals.get("sp2_market_availability", {}).get(
            self.resource, data.get(prefix + "market_availability")
        )
        ui.text(
            "txtAvailability",
            f"{availability / 1e6:,.0f} M".replace(",", " ") if availability is not None else "--",
            test_id="resources.market_availability",
        )
        for slot, image in self.market_images.items():
            frame.ui.image_at("Resources_Window/frmInner/frmResources/frmStockMarket/" + slot, image)
        if prefix + "export" in data and prefix + "import" in data:
            ui.text(
                "txtActual",
                compact_amount(data[prefix + "export"] - data[prefix + "import"]),
                test_id="resources.actual_trade",
            )
        self.policy.control(
            ui,
            "frmSectorTax/edtText",
            prefix + "taxes",
            data.get(prefix + "taxes"),
            "resources.policy.tax",
            editable and controlled is False,
        )
        self.policy.control(
            ui,
            "frmGlobalTaxMod/edtText",
            "global_tax_mod",
            country_row(state, frame).get("global_tax_mod"),
            "resources.policy.global_tax_modifier",
            editable,
        )
        self.investment.launcher(
            ui, data.get(prefix + "export_desired"),
            editable and not self.investment.pending and not self.policy.dirty,
        )


@dataclass
class TradeSide:
    """Keep asset edits local until both packages are sent as one offer."""

    assets: list[tuple[str, float] | int | TechnologyItem] = data_field(default_factory=list)
    holdings: TradeRegions = data_field(default_factory=TradeRegions)
    technology: TechnologyPicker = data_field(default_factory=TechnologyPicker)
    entry: str = "0"
    selected: int = 0
    region: int | None = None
    cash_repeat: ValueRepeatPair = data_field(default_factory=ValueRepeatPair)

    @property
    def cash_total(self) -> float:
        return sum(item[1] for item in self.assets if isinstance(item, tuple))

    @property
    def region_ids(self) -> tuple[int, ...]:
        return tuple(item for item in self.assets if isinstance(item, int))

    @property
    def technologies(self) -> tuple[Technology, ...]:
        return tuple(item.terms for item in self.assets if isinstance(item, TechnologyItem))

    def _display(self, state: Snapshot, item: tuple[str, float] | int | TechnologyItem) -> tuple[str, float | None]:
        if isinstance(item, int):
            return self.holdings.label(state, item), self.holdings.prices.get(item)
        if isinstance(item, TechnologyItem):
            return item.label, self.technology.price(item)
        return item

    def cash(self, widgets, ui, path, key):
        # ImGui input_float rounds 123456789 to 123456792 before the command is built.
        edited, self.entry = widgets.input_text(
            "##" + key + ".cash", self.entry, test_id=key + ".cash", anchor=path + "/frmMoney/edtText",
        )
        if edited:
            self.cash_repeat.reset()
        amount = cash_value(self.entry)
        # GTradeDetailedWindow::InitTradeMoneyEdit, GUpdatableValue::OnMouseDown.
        now = monotonic()
        for name, direction in (("down", -1), ("up", 1)):
            clicked, active = ui.button_state(
                "frmMoney/btn" + name.title(),
                "-" if direction < 0 else "+",
                key + ".cash." + name,
                enabled=amount is not None,
            )
            if amount is None:
                self.cash_repeat[name].reset()
                continue
            amount, changed = self.cash_repeat[name].advance(
                amount, active=active, clicked=clicked, direction=direction, now=now,
                minimum=0, maximum=MAX_CASH, step_size=CASH_STEP, step_tiers=((10, 10),),
            )
            if changed:
                self.entry = str(amount)
        room = MAX_CASH - self.cash_total
        price = cash_label(amount) if amount is not None and amount <= room else "Invalid amount"
        ui.text("txtPrice", price, test_id=key + ".cash_amount", tooltip=price)
        enabled = amount is not None and 0 < amount <= room
        if ui.button("btnAdd", "ADD", key + ".add_cash", enabled=enabled) and amount is not None and enabled:
            self.assets.append(("Cash", amount))
            self.entry = "0"

    def regions(self, state, ui, key):
        ids = tuple(self.holdings.prices)
        index = ids.index(self.region) if self.region in ids else 0
        _, index = ui.combo_at(
            "cboRegion",
            "##" + key + ".region",
            index,
            tuple(self.holdings.label(state, i) for i in ids) or ("No territories",),
            key + ".region",
            enabled=bool(ids),
        )
        self.region = ids[index] if ids else None
        value = self.holdings.prices.get(self.region)
        ui.text(
            "txtPrice", "N/A" if value is None else compact_amount(value),
            tooltip=None if value is None else cash_label(value), test_id=key + ".region_value",
        )
        available = value is not None and self.region not in self.assets
        if (
            ui.button("btnAdd", "ADD", key + ".add_region", enabled=available)
            and available
        ):
            self.assets.append(self.region)

    def render(self, state, frame, giver, receiver, side, category):
        key = "trade." + ("offer" if side == "A" else "request")
        root = "Trade_Detailed_Window/frmInner/frmSide" + side
        path = root + "/tabGroups/Tab" + ("3", "1", "2")[category]
        ui = frame.ui.slots(path)
        if category == 1 or self.region_ids:
            self.holdings.refresh(state, giver)
        if category == 2 or self.technologies:
            self.technology.refresh(state, giver, receiver)
        if category != 0:
            self.cash_repeat.reset()
        if category == 0:
            self.cash(frame.ui, ui, path, key)
        elif category == 1:
            self.regions(state, ui, key)
        else:
            chosen = self.technology.pick(ui, key, self.technologies)
            if chosen is not None:
                # A higher level replaces an earlier proposal for the same
                # track. Counting both would price one upgrade twice.
                for index, old in enumerate(self.assets):
                    if isinstance(old, TechnologyItem) and old.terms[:2] == chosen.terms[:2]:
                        self.assets[index] = chosen
                        break
                else:
                    self.assets.append(chosen)
        ui = frame.ui.slots(root + "/frmItems")
        rows = [self._display(state, item) for item in self.assets]
        clicked = item_rows(frame.ui, root + "/frmItems/lstItems", key, rows, self.selected)
        if clicked is not None:
            self.selected = clicked
        if (
            ui.button(
                "btnRemoveSelected",
                "REMOVE SELECTED",
                key + ".remove_selected",
                enabled=bool(self.assets),
            )
            and self.assets
        ):
            self.assets.pop(self.selected)
            self.selected = max(0, min(self.selected, len(self.assets) - 1))
        if ui.button(
            "btnRemoveAll", "REMOVE ALL", key + ".remove_all", enabled=bool(self.assets)
        ):
            self.assets.clear()
            self.selected = 0
        total = 0.0
        for item in self.assets:
            value = self._display(state, item)[1]
            if value is None:
                return None
            total += value
        return total


class TradePanel:
    """Present the proposal, ledger and response states of the authored trade pages."""

    def __init__(self):
        self.offers = False
        self.selected = None
        self.details = False
        self.pending = None
        self.message = ""
        self.recipient = None
        self.giver = None
        self.category = 0
        self._mail_offer: int | None = None
        self._regions = TradeRegions()
        self._review = {"A": TechnologyPicker(), "B": TechnologyPicker()}
        self.reset()

    def inspect_offer(self, offer_id: int) -> None:
        # Returning from foreign inspection resets the previous selection.
        # Resolve the mail link after that transition.
        self._mail_offer = offer_id

    def reset(self):
        self.left = TradeSide()
        self.right = TradeSide()
        self.days = 30

    def _submit(self, frame, operation, **kwargs):
        if self.pending or not frame.is_own_country:
            return
        client = frame.net_client
        self.pending = client.send_action(
            TradeAction(client.player_id, self.giver, operation, **kwargs)
        )
        self.message = "Pending"

    def _receive(self, state):
        if not self.pending:
            return
        for receipt in reversed(state.journal.command_results):
            if receipt["command_id"] != self.pending:
                continue
            self.pending = None
            self.message = receipt.get("message") or receipt["status"]
            if receipt["status"] == "executed":
                self.offers = True
                self.details = False
                self.reset()
            break

    def _ledger(self, state, frame, ui, rows):
        path = "Trade_Window/frmInner/frmList/lstTrade"
        if not rows:
            ui.text_at(
                "frmList/lstTrade",
                self.message or "No trade proposals",
                offset=(10, 10),
            )
        else:
            clicked = frame.ui.table(
                "trade.deals",
                ("Proposer", "Recipient", "Status"),
                tuple(
                    (
                        country_label(state, r["proposer"]),
                        country_label(state, r["recipient"]),
                        r["status"],
                    )
                    for r in rows
                ),
                anchor=path,
                row_ids=tuple(f"trade.deal.{r['offer_id']}.row" for r in rows),
            )
            if clicked is not None:
                self.selected = rows[clicked]["offer_id"]
        enabled = any(r["offer_id"] == self.selected for r in rows)
        if (
            ui.button(
                "frmList/btnViewTrade", "VIEW", "trade.deal.view", enabled=enabled
            )
            and enabled
        ):
            self.offers = False
            self.details = True
            self.message = ""

    @staticmethod
    def _balance(ui, give, take):
        if give is None or take is None:
            ui.text("frmBalance/txtPriceA", "N/A")
            ui.text("frmBalance/txtPriceB", "N/A")
            return
        for side, total, suffix in (("A", -give, "offered"), ("B", take, "requested")):
            ui.text_at(
                "frmBalance/txtPrice" + side, compact_amount(total), offset=(3, 2),
                font_size=10, tooltip=cash_label(total), test_id="trade.balance." + suffix,
            )
        ui.meter(
            "frmBalance/frmOverviewMeter",
            give / (give + take) if give + take else 0,
            _GREEN,
        )

    def _detail(self, state, frame, ui, offer):
        ident = offer["offer_id"]
        totals = []
        for side, party, amount, territories in (
            ("A", "proposer", "give_cash", "give_regions"),
            ("B", "recipient", "request_cash", "request_regions"),
        ):
            path = "frmSide" + side
            root = "Trade_Detailed_Window/frmInner/" + path
            frame.ui.image_at(root + "/picFlag", str(offer[party]))
            label = country_label(state, offer[party])
            ui.text_at(
                path + ("/txtCountry" if side == "A" else "/cboCountry"),
                label, offset=(26, 1), font_size=12, tooltip=label, test_id=f"trade.deal.{ident}.{side}.country",
            )
            # SDK UpdateMoneyTradeValues also fills the money field. The
            # compact row alone can hide the difference between two large sums.
            ui.text_at(
                path + "/tabGroups/Tab3/frmMoney/edtText", cash_label(offer[amount]),
                offset=(3, 1), font_size=12, test_id=f"trade.deal.{ident}.{side}.cash",
            )
            items = [("Cash", offer[amount])] if offer[amount] else []
            if ids := offer.get(territories):
                self._regions.refresh(state, None)
                items.extend((self._regions.label(state, i), self._regions.prices.get(i)) for i in ids)
            terms = offer.get("give_technologies" if side == "A" else "request_technologies", ())
            if not valid_technologies(terms):
                items.append(("Invalid technology", None))
            elif terms:
                picker = self._review[side]
                receiver = offer["recipient" if side == "A" else "proposer"]
                picker.refresh(state, offer[party], receiver)
                for tech in terms:
                    item = TechnologyItem(tuple(tech))
                    value = picker.price(item) if offer["status"] == "pending" else item.estimate
                    items.append((item.label, value))
            totals.append(None if any(v is None for _, v in items) else sum(v for _, v in items))
            item_rows(
                frame.ui, root + "/frmItems/lstItems",
                f"trade.deal.{ident}.{side}", items,
            )
        self._balance(ui, *totals)
        ui.text(
            "frmBalance/lblBalance",
            self.message or offer["status"],
            test_id="trade.balance",
        )
        available = offer["status"] == "pending" and not self.pending
        buttons = (
            (("btnAccept", "accept"), ("btnCounterOffer1", "reject"))
            if self.giver == offer["recipient"]
            else (("btnAccept", "withdraw"),)
        )
        for slot, op in buttons:
            enabled = available and (op != "accept" or None not in totals)
            if (
                ui.button(
                    slot, op.upper(), f"trade.deal.{ident}.{op}", enabled=enabled,
                    tooltip="An asset is no longer available" if available and not enabled else None,
                )
                and enabled
            ):
                self._submit(frame, op, offer_id=ident)

    def render(self, state: Snapshot, frame: Frame) -> bool:
        country = target_id(state, frame)
        if country != self.giver:
            self.giver = country
            self.reset()
            self.details = False
            self.selected = None
            self.pending = None
            self.message = ""
        self._receive(state)
        if self._mail_offer is not None and owned(state, frame):
            self.selected, self._mail_offer = self._mail_offer, None
            self.offers = False
            self.details = True
            self.message = ""
        key = "Trade_Window" if self.offers else "Trade_Detailed_Window"
        width, height = (630, 245) if self.offers else (648, 423)
        with frame.ui.window(
            "BILATERAL TRADE",
            x=max(0, int((frame.ui.viewport_width() - width) / 2)),
            y=max(0, int((frame.ui.viewport_height() - height) / 2)),
            w=width,
            h=height,
            test_id="trade.panel",
            layout_template=key,
        ) as opened:
            if not opened:
                self.left.cash_repeat.reset()
                self.right.cash_repeat.reset()
                return False
            title = frame.ui.slots(key + "/frmTitle")
            if title.button(
                "btnApply",
                "\uf362",
                "trade.page.proposal" if self.offers else "trade.page.offers",
                tooltip="Proposal" if self.offers else "Offers",
            ):
                self.offers = not self.offers
                self.details = False
                self.message = ""
                return True
            ui = frame.ui.slots(key + "/frmInner")
            if self.offers or self.details:
                self.left.cash_repeat.reset()
                self.right.cash_repeat.reset()
                rows = []
                ledger = state.tables.get("sp2_trade_offers")
                if ledger is not None and owned(state, frame):
                    for row in ledger.iter_rows(named=True):
                        if country in (row["proposer"], row["recipient"]):
                            if (
                                row["status"] == "pending"
                                and row["expires"] <= state.time.total_minutes
                            ):
                                row["status"] = "expired"
                            rows.append(row)
                if self.offers:
                    self._ledger(state, frame, ui, rows)
                else:
                    offer = next(
                        (r for r in rows if r["offer_id"] == self.selected), None
                    )
                    if offer:
                        self._detail(state, frame, ui, offer)
                    else:
                        self.offers = True
                        self.details = False
                return True
            countries = state.tables["sp2_countries"]
            if "activated" in countries.columns:
                countries = countries.filter(pl.col("activated"))
            options = [int(i) for i in countries["id"] if i != country]
            ui.text(
                "frmSideA/txtCountry",
                "YOU GIVE  " + country_label(state, country),
                test_id="trade.offer.country",
                max_width=145,
            )
            ui.rule("picSep")
            ui.rule("picSep1")
            categories = ("Cash", "Regions", "Technology")
            opened_menu = ui.button_at(
                "frmSideA/txtCountry",
                categories[self.category] + "  v",
                "trade.asset_category",
                offset=(150, 0),
                size=(147, 16),
            )
            chosen = frame.ui.popup_menu(
                "trade.categories",
                opened_menu,
                tuple(
                    ("trade.category." + label.lower(), label) for label in categories
                ),
            )
            if chosen:
                self.category = tuple(label.lower() for label in categories).index(
                    chosen.rsplit(".", 1)[-1]
                )
            if options:
                if self.recipient not in options:
                    self.recipient = options[0]
                    self.reset()
                changed, index = ui.combo_at(
                    "frmSideB/cboCountry",
                    "##recipient",
                    options.index(self.recipient),
                    tuple(country_label(state, i) for i in options),
                    "trade.partner",
                )
                if changed:
                    self.recipient = options[index]
                    self.reset()
            if not options or not owned(state, frame):
                self.reset()
                ui.text(
                    "frmBalance/lblBalance",
                    "Select your own country and a partner",
                    test_id="trade.balance",
                )
                return True
            ui.text_at("frmBalance/frmOverviewMeter", "DAYS", offset=(-73, -17))
            changed, days = frame.ui.slider_float(
                "##trade_expiry_days",
                float(self.days),
                1,
                365,
                "%.0f",
                test_id="trade.expiry_days",
                enabled=True,
                width=60,
                anchor=key + "/frmInner/frmBalance/lblBalance",
                offset=-166,
            )
            if changed:
                self.days = min(365, max(1, round(days)))
            give = self.left.render(state, frame, country, self.recipient, "A", self.category)
            take = self.right.render(state, frame, self.recipient, country, "B", self.category)
            ui.text(
                "frmBalance/lblBalance",
                self.message or "Bilateral offer",
                test_id="trade.balance",
            )
            self._balance(ui, give, take)
            priced = give is not None and take is not None
            enabled = priced and bool(self.left.assets or self.right.assets) and not self.pending
            if (
                ui.button(
                    "btnPropose",
                    "SEND",
                    "trade.send",
                    enabled=enabled,
                    tooltip="Send proposal" if priced else "Remove unavailable assets",
                )
                and enabled
            ):
                self._submit(
                    frame,
                    "propose",
                    target_country_id=self.recipient,
                    give_cash=self.left.cash_total,
                    request_cash=self.right.cash_total,
                    give_regions=self.left.region_ids,
                    request_regions=self.right.region_ids,
                    give_technologies=self.left.technologies,
                    request_technologies=self.right.technologies,
                    days=self.days,
                )
            if ui.button("btnCancel", "CLEAR", "trade.cancel"):
                self.reset()
            return True


def panels(market_images: dict[str, str] | None = None, trade: TradePanel | None = None):
    return tuple(
        PanelContribution(key, factory, title, "economy", show_in_toggle_bar=False)
        for key, factory, title in (
            ("ECONOMIC_HEALTH", EconomicHealth, "Economic Health"),
            ("RESOURCES", lambda: ResourcesPanel(market_images), "Resources"),
            ("TRADE", TradePanel if trade is None else lambda: trade, "Trade"),
        )
    )
