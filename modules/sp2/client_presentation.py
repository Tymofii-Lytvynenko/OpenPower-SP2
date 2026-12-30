"""SP2 owns the gameplay surface and its bindings to the public UI SDK."""

import hashlib
import os
from functools import lru_cache
from pathlib import Path
from typing import cast

import polars as pl
from sp2.audio_controller import SP2AudioController
from sp2.battle_map import battle_markers
from sp2.battle_window import BattleOverview
from sp2.budget_panel import Budget, BudgetPanel, compact_amount
from sp2.byod_assets import (
    build_sp2_audio_assets,
    build_sp2_flag_assets,
    build_sp2_region_assets,
    build_sp2_ui_layout_assets,
)
from sp2.calendar_dates import display_date
from sp2.checkpoints import AutoCheckpoint
from sp2.client_locale import ClientLabels
from sp2.country_labels import country_label
from sp2.country_management import ManageForeignCountries
from sp2.economy_details import TradePanel
from sp2.economy_details import panels as economy_panels
from sp2.free_play_setup import encode_selection, management_default
from sp2.free_play_windows import (
    RegionControlChangePopup,
    SaveConfirmationPrompt,
    SmallUnitInfoOverlay,
    StrategicAlertModal,
    StrategicNewsBar,
)
from sp2.game_over_panel import GameOverModal
from sp2.group_split import GroupSplit
from sp2.inspection_panels import RegionInspector
from sp2.inspection_panels import panels as inspection_panels
from sp2.map_bombardment import MapBombardment
from sp2.map_groups import (
    AttackConfirmation,
    activate_group,
    deployed_groups,
    drag_owner,
    move_selected,
)
from sp2.map_modes import ThematicMaps
from sp2.map_navigation import country_focus_point, focus_location, navigation_menu
from sp2.map_routes import selected_group_routes
from sp2.map_text import tr
from sp2.military_panels import CovertOps
from sp2.military_panels import panels as military_panels
from sp2.military_ui_units import DesignSelection, Inventory
from sp2.pillars import country_row, target_id
from sp2.pillars import panels as pillars
from sp2.politics_panels import panels as politics_panels
from sp2.politics_ui_diplomacy import Proposal, Relations, Treaties, diplomacy_menu
from sp2.service_panels import panels as service_panels
from sp2.system_strip import render_system_strip
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.mod_api import (
    CLIENT_PRESENTATION_API_VERSION,
    ClientPresentationContribution,
)
from src.shared.ui_sdk import (
    Frame,
    LayoutSlots,
    MapAssets,
    MapPresentation,
    NewGameToggle,
    PanelContribution,
    Resources,
    SessionSetup,
    Snapshot,
    UIExtension,
    UIFeature,
)


def map_assets(cache_root: Path) -> MapAssets:
    regions, terrain = build_sp2_region_assets(cache_root / "sp2")
    return MapAssets(regions, terrain, regions.with_name("metadata.json"))


@lru_cache(maxsize=256)
def owner_color(owner_id: int) -> tuple[int, int, int]:
    digest = hashlib.sha256(f"sp2-owner-{owner_id}".encode()).digest()
    return digest[0], digest[1], digest[2]


def region_colors(state: Snapshot) -> dict[int, tuple[int, int, int]]:
    # Political ownership is independent of military control and graph coverage.
    territories = state.tables["sp2_territories"]
    return {
        int(region): owner_color(int(owner))
        for region, owner in territories.select("id", "country_id").iter_rows()
        if owner and owner > 0
    }


def country_choices(state: Snapshot) -> tuple[tuple[str, str], ...]:
    countries = state.tables["sp2_countries"].filter(pl.col("activated")).sort("id")
    return tuple((str(cid), country_label(state, cid)) for cid in countries["id"])


def _world_date(state: Snapshot) -> str:
    # The scheduler commits whole days. Display only the server's accepted
    # minutes, including the partial day retained in its checkpoint.
    pending = state.globals.get("sp2_pending_minutes", 0)
    return display_date(state.time.total_minutes, pending)


def _selected_territory_label(state: Snapshot, region_id: int | None) -> str:
    if region_id is None or region_id <= 0:
        return "Territory: None"
    territories = state.tables.get("sp2_territories")
    if territories is None or territories.is_empty():
        return f"Territory: #{region_id}"
    rows = territories.filter(pl.col("id") == region_id).select("country_id").to_dicts()
    if not rows:
        return f"Territory: #{region_id} (Unclaimed)"
    owner = rows[0].get("country_id")
    if not owner or owner <= 0:
        return f"Territory: #{region_id} (Unclaimed)"
    return f"#{region_id} | {country_label(state, owner)}"


class StrategicHUD:
    """Keep transient command feedback local to this composed session."""

    def __init__(self, maps: ThematicMaps | None = None) -> None:
        self.maps = maps
        self.attacks = AttackConfirmation()
        self.bombardment = MapBombardment()
        self.split = GroupSplit()
        self.battles = BattleOverview()
        self.game_over = GameOverModal()
        self.audio = SP2AudioController()
        self.unit_info = SmallUnitInfoOverlay()
        self.region_changes = RegionControlChangePopup()
        self.strategic_alert = StrategicAlertModal()
        self.strategic_news = StrategicNewsBar()
        self.save_confirm = SaveConfirmationPrompt()
        self.unit_list = Inventory(DesignSelection())
        self.reserves = Inventory(self.unit_list.selection)
        self.pending: str | None = None
        self.clock_pending: str | None = None
        self._clock_request = "Clock"
        self.feedback = ""
        self.options: tuple[tuple[str, str], ...] = ()
        self.metrics = {}
        self.tag = ""
        self.snapshot: Snapshot | None = None
        self.summary = ""

    def _refresh_country_cache(self, state: Snapshot, country: int, frame: Frame) -> None:
        if state is self.snapshot and self.tag == str(country):
            return
        self.tag = str(country)
        countries = state.tables["sp2_countries"]
        if "activated" in countries.columns:
            self.options = country_choices(state)
        else:
            ids = cast(list[int], countries["id"].to_list())
            self.options = tuple((str(key), country_label(state, key)) for key in ids)
        budget = Budget.read(state, country)
        self.metrics = self._metrics(state, country)
        funds = compact_amount(budget.treasury) if budget.treasury is not None else "--"
        income = (
            compact_amount(budget.amounts[0]) + tr(frame, "/yr") if budget.has_income else "--"
        )
        self.summary = f"{tr(frame, 'Funds')} {funds}    {tr(frame, 'Income')} {income}"
        self.snapshot = state

    def _poll_save_result(self, state: Snapshot, frame: Frame) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] != self.pending or result["status"] not in ("executed", "rejected"):
                continue
            self.pending = None
            self.feedback = "Saved" if result["status"] == "executed" else "Save failed"
            if result["status"] != "executed" and frame.show_message:
                frame.show_message(
                    "Save game", str(result.get("message") or result.get("code") or "Save failed")
                )
            break

    def __call__(self, state: Snapshot, frame: Frame) -> None:
        self.unit_list.follow_selection(frame)
        if not frame.is_own_country or not frame.panel_visible("UNIT_RESERVES"):
            self.reserves.training_question = None
        if frame.unit_drop is not None:
            move_selected(state, frame, confirmation=self.attacks)
        if frame.activated_battle_id is not None and not self.attacks.orders:
            self.battles.activate(state, frame)
        if frame.activated_unit_id is not None and not self.attacks.orders:
            activate_group(state, frame, self.unit_list.set_group)
        raw_player = state.globals.get("sp2_player_country_id")
        player = raw_player if type(raw_player) is int else 0
        country = target_id(state, frame) or player
        self._refresh_country_cache(state, country, frame)
        self._poll_save_result(state, frame)

        client = frame.net_client

        def save(name: str) -> None:
            if self.pending:
                return
            self.pending = client.send_action(ActionSaveGame(client.player_id, name))
            self.feedback = "Saving..." if self.pending else "Save failed"
            if not self.pending and frame.show_message:
                frame.show_message("Save game", "Could not send the save request.")

        render_system_strip(frame, save=save, saving=self.pending is not None)
        self.attacks.render(state, frame)
        self.bombardment.render(state, frame)
        self.split.render(state, frame)
        self.game_over.render(state, frame)
        self.unit_info.render(state, frame)
        self.region_changes.render(state, frame)
        self.strategic_alert.render(state, frame)
        self.strategic_news.render(state, frame)
        self.save_confirm.render(frame)
        self.audio.update(state, frame)
        if self.maps is not None:
            self.maps.legend(state, frame, int(self.tag))
        with frame.ui.dock(
            "Main_Bar", "hud.central_bar", content_origin=("btnFlag", 12, 10)
        ) as bar:
            if bar is not None:
                self._central_bar(state, frame, bar)

    @staticmethod
    def _metrics(state: Snapshot, country: int):
        row = (
            state.tables["sp2_countries"]
            .filter(pl.col("id") == country)
            .row(0, named=True)
        )
        groups = state.tables.get("sp2_unit_groups")
        military = None
        if groups is not None:
            # SDK EMilitaryStatus defines Ready and Fortified as 1 and 2.
            own = groups.filter(pl.col("owner_id") == country)
            count = own["unit_count"].sum()
            if count:
                military = (
                    own.filter(pl.col("status").is_in([1, 2]))["unit_count"].sum()
                    / count
                )
        return {
            "Politic": (
                "Government approval",
                row.get("gvt_approval"),
                (0.26, 0.59, 0.85, 1.0),
            ),
            "Military": ("Ready or fortified units", military, (1.0, 0.4, 0.4, 1.0)),
            "Economic": (
                "Economic health",
                row.get("economic_health"),
                (0.30, 0.95, 0.60, 1.0),
            ),
        }

    def _focus(self, state: Snapshot, frame: Frame, region: int | None = None) -> None:
        focus_location(state, frame, region=region, country=int(self.tag))

    def _clock_result(self, state: Snapshot, frame: Frame) -> None:
        if self.clock_pending:
            for result in reversed(state.journal.command_results):
                if result["command_id"] == self.clock_pending and result["status"] in ("executed", "rejected"):
                    self.clock_pending = None
                    if result["status"] != "executed":
                        self.feedback = f"{self._clock_request} change rejected"
                        if frame.show_message:
                            frame.show_message(
                                self._clock_request, str(result.get("message") or result.get("code") or self.feedback)
                            )
                    elif self.feedback in ("Clock change rejected", "Foreign AI change rejected"):
                        self.feedback = ""
                    break

    def _clock(self, state: Snapshot, frame: Frame, bar: LayoutSlots) -> None:
        self._clock_result(state, frame)
        player = frame.net_client.player_id
        enabled = (
            state.globals.get("sp2_mode") == "free_play"
            and state.globals.get("sp2_player_id") == player
            and self.clock_pending is None
        )
        managed = state.globals.get("sp2_foreign_management") is True
        mode = "ON" if managed else "OFF"
        opened = bar.button(
            "btnTime",
            "\uf252",
            "hud.clock",
            enabled=enabled,
            tooltip=f"Pause, resume and speed. Other countries AI: {mode}. Pause to change."
            if enabled
            else "Clock unavailable",
        )
        if not enabled:
            return
        speed = state.time.speed_level
        levels = ("Very slow", "Slow", "Normal", "Fast", "Very fast")
        items = tuple(
            (
                f"clock.speed.{level}",
                f"{'*' if speed == level else ' '} {level}  {tr(frame, label)}",
            )
            for level, label in enumerate(levels, 1)
        )
        management = (
            (("clock.management", "Stop AI for other countries" if managed else "Enable AI for other countries"),)
            if state.time.is_paused else ()
        )
        choice = frame.ui.popup_menu(
            "hud.clock.menu",
            opened,
            (("clock.toggle", tr(frame, "Resume" if state.time.is_paused else "Pause")), *items, *management),
        )
        self._clock_request = "Foreign AI" if choice == "clock.management" else "Clock"
        if choice == "clock.management" and state.time.is_paused:
            self.clock_pending = frame.net_client.send_action(
                ManageForeignCountries(player, not managed)
            )
        elif choice == "clock.toggle":
            self.clock_pending = frame.net_client.send_action(
                ActionSetPaused(player, not state.time.is_paused)
            )
        elif choice in dict(items):
            self.clock_pending = frame.net_client.send_action(
                ActionSetGameSpeed(player, int(choice.rsplit(".", 1)[1]))
            )
        else:
            return
        if not self.clock_pending and frame.show_message:
            frame.show_message(self._clock_request, "Could not send the change.")

    def _render_bar_shortcuts(
        self, frame: Frame, bar: LayoutSlots, player: str
    ) -> None:
        shortcuts = {
            "advisor": "ADVISOR_SETTINGS",
            "history": "HISTORY",
            "mail": "MAIL",
            "news": "NEWS_LOG",
        }
        for slot, key, icon in (
            ("togAdvisor", "advisor", "\uf5dc"),
            ("togHistory", "history", "\uf201"),
            ("togMail", "mail", "\uf0e0"),
            ("togNews", "news", "\uf1ea"),
        ):
            panel = shortcuts[key]
            enabled = frame.has_panel(panel) and (
                key != "advisor" or player == self.tag
            )
            changed, _ = bar.toggle(
                slot,
                frame.panel_visible(panel),
                "hud." + key,
                icon=icon,
                color=(0.3, 0.95, 0.6, 1.0),
                tooltip=tr(frame, key.title()) if enabled else key.title() + " unavailable",
                enabled=enabled,
            )
            if changed and enabled:
                frame.toggle_panel(panel)

    def _central_bar(self, state: Snapshot, frame: Frame, bar: LayoutSlots) -> None:
        frame.ui.band_background("Main_Bar/frmNews")
        for key, panel in (
            ("Politic", "POL"),
            ("Military", "MIL"),
            ("Economic", "ECO"),
        ):
            label, value, color = self.metrics[key]
            tooltip = (
                f"{label}: {value:.1%}" if value is not None else label + " unavailable"
            )
            frame.ui.panel_meter(
                panel,
                "Main_Bar/frmMeter" + key,
                value or 0.0,
                color,
                "hud." + key.lower(),
                tooltip=tooltip,
            )
        date, time = _world_date(state).split()
        player = str(state.globals["sp2_player_country_id"])
        selected = frame.ui.image_selector(
            "Main_Bar/cboCountry",
            "Main_Bar/btnFlag",
            self.options,
            self.tag,
            "hud.country",
        )
        if not isinstance(selected, str):
            bar.text_at(
                "cboCountry", country_label(state, self.tag), test_id="hud.country"
            )
        elif selected != self.tag:
            frame.select_target(selected, selected == player)
        if bar.hitbox("btnFlag", "hud.country_focus") is True:
            self._focus(state, frame)
        bar.button(
            "btnStatus",
            tr(frame, "PLAYER" if player == self.tag else "FOREIGN"),
            "hud.country_status",
            enabled=False,
        )
        for slot, label, key, panel in (
            ("btnRelations", "RELATIONS", "hud.relations", "RELATIONS"),
            ("btnMoreInfo", "MORE INFO", "hud.more_info", "COUNTRY_MORE_INFO"),
        ):
            if bar.button(slot, tr(frame, label), key, enabled=frame.has_panel(panel)):
                frame.open_panel(panel)
        self._render_bar_shortcuts(frame, bar, player)
        self._clock(state, frame, bar)
        for slot, value, key in (
            ("lblDate", date, "date"),
            (
                "lblTime",
                time
                + (
                    " " + tr(frame, "Paused")
                    if state.time.is_paused
                    else f" {tr(frame, 'Speed')} {state.time.speed_level}"
                ),
                "time",
            ),
        ):
            bar.text(
                slot,
                value,
                right=True,
                font_size=13,
                color=(0.48, 1, 0.46, 1),
                test_id="hud." + key,
            )
        if (
            bar.hitbox(
                "btnLocate", "hud.locate", enabled=bool(frame.selected_region_id)
            )
            is True
            and frame.selected_region_id
        ):
            self._focus(state, frame, frame.selected_region_id)
        context = tr(frame, _selected_territory_label(state, frame.selected_region_id))
        bar.text_at(
            "frmNews",
            f"{context}   {self.summary}   {self.feedback}",
            test_id="hud.ticker",
            max_width=449,
            font_size=12,
        )


class EconomyPanel:
    """Bind the authored Economic_Window sections to the player's fiscal snapshot."""

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "ECONOMY",
            x=0,
            y=100,
            horizontal_anchor="right",
            horizontal_margin=19,
            w=280,
            h=480,
            test_id="economy.panel",
            layout_template="Economic_Window",
        ) as opened:
            if not opened:
                return False
            slots = ui.slots("Economic_Window/frmInner")
            row = country_row(state, context)
            model = row.get("country_economic_model")
            slots.text(
                "frmEconomicModel/lblTitle",
                "ECONOMIC MODEL" if model is not None else "MODEL UNAVAILABLE",
            )
            if model is not None:
                slots.meter(
                    "frmEconomicModel/frmModelCursor",
                    model,
                    (0.3, 0.95, 0.6, 1.0),
                    cursor=True,
                )
            slots.text("frmEconomicModel/lblStateControlled", "State")
            slots.text("frmEconomicModel/lblFreeMarket", "Market", right=True)
            destinations = {
                "frmEconomicHealth": "ECONOMIC_HEALTH",
                "frmResources": "RESOURCES",
                "frmBudget": "BUDGET",
            }
            for section, label, button, key in (
                (
                    "frmEconomicHealth",
                    "ECONOMIC HEALTH",
                    "btnMoreEconomicHealth",
                    "economy.health_btn",
                ),
                (
                    "frmResources",
                    "RESOURCES",
                    "btnMoreResources",
                    "economy.resources_btn",
                ),
                ("frmBudget", "BUDGET", "btnMoreBudget", "economy.budget_btn"),
            ):
                slots.text_at(section + "/lblTitle", label)
                if slots.button(
                    section + "/" + button,
                    "more",
                    key,
                    enabled=context.has_panel(destinations[section]),
                ):
                    context.open_panel(destinations[section])
                if section != "frmBudget":
                    value = (
                        row.get("economic_health")
                        if section == "frmEconomicHealth"
                        else None
                    )
                    if (
                        section == "frmResources"
                        and row.get("resource_demand_total")
                        and row.get("resource_production_total") is not None
                    ):
                        supply = (
                            row["resource_production_total"]
                            + row["resource_import_total"]
                            - row["resource_export_total"]
                        )
                        value = max(0, min(1, supply / row["resource_demand_total"]))
                    slots.text(
                        section + "/txtValue", "--" if value is None else f"{value:.0%}"
                    )
                    if value is not None:
                        slots.meter(
                            section + "/frmGradient", value, (0.3, 0.95, 0.6, 1.0)
                        )
            budget = Budget.read(state, target_id(state, context))
            complete = len(budget.capacities) == 10 and len(budget.charges) == 6
            cost = (
                sum(budget.charges.values())
                + sum(v * budget.rates[k] for k, v in budget.capacities.items())
                if complete
                else None
            )
            for label_id, value_id, label, value in (
                (
                    "lblIncome",
                    "txtIncome",
                    "INCOME",
                    budget.amounts[0] if budget.has_income else None,
                ),
                ("lblExpenses", "txtExpenses", "EXPENSES", cost),
                (
                    "lblBalance",
                    "txtBalance",
                    "BALANCE",
                    budget.amounts[0] - cost
                    if cost is not None and budget.has_income
                    else None,
                ),
                ("lblAvailable", "txtDebt", "FUNDS", budget.treasury),
            ):
                slots.text(
                    "frmBudget/" + label_id,
                    label,
                    tooltip="Available country reserves"
                    if label_id == "lblAvailable"
                    else None,
                )
                slots.text(
                    "frmBudget/" + value_id,
                    "--" if value is None else compact_amount(value),
                    color=(1, 0.4, 0.4, 1) if value is not None and value < 0 else None,
                    right=True,
                )
            if slots.button(
                "btnTrade",
                "TRADE",
                "economy.trade_btn",
                enabled=context.has_panel("TRADE"),
            ):
                context.open_panel("TRADE")
            return True


def _context_actions(
    state: Snapshot,
    frame: Frame,
    maps: ThematicMaps,
    relations: Relations,
    proposal: Proposal,
    attacks: AttackConfirmation | None = None,
    unit_list: Inventory | None = None,
    split: GroupSplit | None = None,
    bombardment: MapBombardment | None = None,
) -> None:
    ui = frame.ui
    clicked = frame.context_unit_id
    if isinstance(clicked, str) and (
        clicked == frame.selected_unit_id or clicked in frame.selected_unit_ids
    ):
        # A marker can overlap a different territory at globe scale.
        # SDK sp2_background_earth.cpp:8355–8389 uses a separate group menu.
        ui.text_disabled(f"Group {clicked}")
        move_selected(
            state,
            frame,
            maps.inspected_country(),
            attacks,
            view_units=unit_list.set_group if unit_list else None,
            split_menu=split.menu if split else None,
        )
        return
    region = frame.selected_region_id
    if region:
        label = state.globals.get("sp2_region_labels", {}).get(str(region))
        ui.text_disabled(f"{label or 'Region'} #{region}")
    move_selected(state, frame, maps.inspected_country(), attacks)
    if region:
        if bombardment is not None:
            bombardment.menu(state, frame, region)
        if ui.menu_item(tr(frame, "Inspect territory"), test_id="map.inspect"):
            frame.select_region(region)
            frame.open_panel("INSPECTOR")
        owner = RegionInspector.owner_at(state, region)
        if owner is not None and ui.menu_item(
            tr(frame, "Country information"), test_id="map.open.country_more_info"
        ):
            frame.select_target(
                str(owner), owner == state.globals.get("sp2_player_country_id")
            )
            frame.open_panel("COUNTRY_MORE_INFO")
        if owner is not None:
            diplomacy_menu(state, frame, owner, relations, proposal)
        ui.separator()
    navigation_menu(state, frame, region)
    maps.menu(state, frame)
    ui.separator()
    for key, title in (
        ("CONSOLE", "Command log"),
        ("DATA_INSPECTOR", "Data inspector"),
        ("SETTINGS", "Settings"),
    ):
        if ui.menu_item(tr(frame, title), test_id="map.open." + key.lower()):
            frame.open_panel(key)


def build_ui(
    _resources: Resources, maps: ThematicMaps | None = None
) -> tuple[UIFeature, ...]:
    thematic = maps or ThematicMaps(region_colors)
    hud = StrategicHUD(thematic)
    political, military, demographics = pillars(hud.unit_list.set_group)
    treaties = Treaties()
    trade = TradePanel()
    cells = CovertOps()
    relations = Relations()
    proposal = Proposal()
    market_images: dict[str, str] = {}

    def images(root: Path) -> Path:
        directory = build_sp2_flag_assets(root / "sp2", include_market=True)
        market_images.clear()
        if all(
            (directory / f"market_{side}.png").is_file() for side in ("left", "right")
        ):
            market_images.update(
                picStockMarketLeft="market_left", picStockMarketRight="market_right"
            )
        return directory

    def layouts(root: Path) -> Path:
        return build_sp2_ui_layout_assets(root / "sp2")

    def audio(root: Path) -> Path:
        return build_sp2_audio_assets(root / "sp2")

    return (
        UIFeature(
            "sp2.hud",
            image_directory=images,
            layout_directory=layouts,
            audio_directory=audio,
            panels=(political, military),
            hud=hud,
            context_actions=lambda state, frame: _context_actions(
                state,
                frame,
                thematic,
                relations,
                proposal,
                hud.attacks,
                hud.unit_list,
                hud.split,
                hud.bombardment,
            ),
            provides_menu=True,
        ),
        UIFeature(
            "sp2.economy",
            panels=(
                PanelContribution(
                    "ECO",
                    EconomyPanel,
                    "Economy",
                    "economy",
                    icon="\uf81d",
                    color=(0.3, 0.95, 0.6, 1),
                ),
            ),
        ),
        UIFeature("sp2.demographics", panels=(demographics,)),
        UIFeature("sp2.inspection", panels=inspection_panels()),
        UIFeature("sp2.economic_details", panels=economy_panels(market_images, trade)),
        UIFeature(
            "sp2.military",
            panels=military_panels(hud.unit_list, hud.battles, hud.reserves, cells),
        ),
        UIFeature(
            "sp2.politics", panels=politics_panels(treaties, relations, proposal)
        ),
        UIFeature(
            "sp2.services",
            panels=service_panels(
                treaties.inspect_invitation, trade.inspect_offer, cells.inspect_ready
            ),
        ),
        UIFeature(
            "sp2.budget",
            panels=(
                PanelContribution(
                    "BUDGET",
                    lambda: BudgetPanel(hud.unit_list.set_group),
                    "Budget",
                    "economy",
                    default_visible=False,
                    show_in_toggle_bar=False,
                    hotkey="B",
                ),
            ),
        ),
    )


def contribute_client_presentation() -> ClientPresentationContribution:
    direct = bool(
        os.getenv("OPENPOWER_SP2_RESUME") or os.getenv("OPENPOWER_SP2_COUNTRY_ID")
    )
    setup = SessionSetup(
        country_choices,
        "sp2",
        direct,
        start_label="Start Free Play",
        autosave_action=AutoCheckpoint,
        new_game_toggle=NewGameToggle(
            "AI for other countries",
            encode_selection,
            default=management_default(),
            tooltip="Manage other active countries in this new game. Your advisers stay off.",
        ),
    )
    maps = ThematicMaps(region_colors)
    map_presentation = MapPresentation(
        map_assets,
        maps.colors,
        unit_groups=lambda state: deployed_groups(state, maps.inspected_country()),
        overlay_key=maps.overlay_key,
        unit_key=maps.inspected_country,
        battles=battle_markers,
        unit_drag_owner=drag_owner,
        unit_routes=selected_group_routes,
        country_focus=country_focus_point,
        globe_time=maps.globe_time,
    )
    return ClientPresentationContribution(
        CLIENT_PRESENTATION_API_VERSION,
        {},
        UIExtension(
            lambda resources: ClientLabels().bind(build_ui(resources, maps)),
            setup=setup,
            map_presentation=map_presentation,
        ),
    )
