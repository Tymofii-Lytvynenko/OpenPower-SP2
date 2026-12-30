"""Authored POL, MIL and DEM windows bound to the current SP2 snapshot."""

from collections import Counter
from collections.abc import Callable, Iterator
from typing import cast

import polars as pl
from sp2.military_orders import order_blocker
from sp2.player_history import population_cohorts
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_nuclear import (
    NUCLEAR_RESEARCH_COST,
    RELATIONS_LOSS_AMDS_START,
    RELATIONS_LOSS_NUCLEAR_START,
)
from sp2.systems.sp2_research_and_design import DEFAULT_AMDS_COST
from src.shared.ui_sdk import Frame, LayoutSlots, PanelContribution, Snapshot

_DIM = (0.6, 0.6, 0.6, 1.0)
_BLUE = (0.26, 0.59, 0.85, 1.0)
_GREEN = (0.3, 0.95, 0.6, 1.0)
_RED = (1.0, 0.4, 0.4, 1.0)
_WARNING = (0.9, 0.7, 0, 1.0)
# EGovernmentType, SDK 1.5.7 includes/common_lib/sp2_constants.h.
GOVERNMENT_FORMS = {
    1: "Anarchy",
    2: "Conquered",
    3: "Protectorate",
    4: "Theocracy",
    5: "Military dictatorship",
    6: "Monarchy",
    7: "Communist",
    8: "Single-party democracy",
    9: "Multi-party democracy",
}


def target_id(state: Snapshot, frame: Frame) -> int | None:
    value = frame.target_tag or state.globals.get("sp2_player_country_id")
    return int(str(value)) if str(value).isdecimal() else None


def owned(state: Snapshot, frame: Frame) -> bool:
    country = target_id(state, frame)
    return (
        country is not None
        and frame.is_own_country
        and country == state.globals.get("sp2_player_country_id")
    )


def country_row(state: Snapshot, frame: Frame) -> dict:
    countries = state.tables.get("sp2_countries")
    if countries is None or "id" not in countries.columns:
        return {}
    match = countries.filter(pl.col("id") == target_id(state, frame))
    return match.row(0, named=True) if match.height == 1 else {}


def navigate(
    frame: Frame,
    slots: LayoutSlots,
    slot: str,
    label: str,
    test_id: str,
    panel: str,
    *,
    allowed: bool = True,
    offset=None,
    size=(100, 18),
    tooltip=None,
) -> bool:
    enabled = allowed and frame.has_panel(panel)
    if offset is None:
        clicked = slots.button(slot, label, test_id, enabled=enabled, tooltip=tooltip)
    else:
        clicked = slots.button_at(
            slot, label, test_id, enabled=enabled, offset=offset, size=size
        )
    if enabled and clicked:
        frame.open_panel(panel)
        return True
    return False


def _treaty_counts(state: Snapshot, country: int | None) -> str | None:
    treaties = state.tables.get("sp2_treaties")
    if treaties is None or not {"side_a_active", "side_b_active", "is_active"} <= set(
        treaties.columns
    ):
        return None
    member = treaties.filter(
        pl.col("side_a_active").list.contains(country)
        | pl.col("side_b_active").list.contains(country)
    )
    return f"Active treaties: {member['is_active'].sum()}"


class PoliticsPanel:
    def render(self, state: Snapshot, context: Frame) -> bool:
        x, y = (0, 0) if context.ui.viewport_width() >= 1473 else (10, 100)
        with context.ui.window(
            "POLITICS",
            x=x,
            y=y,
            w=240,
            h=520,
            test_id="politics.panel",
            layout_template="Politic_Window",
        ) as opened:
            if not opened:
                return False
            row = country_row(state, context)
            ui = context.ui.slots("Politic_Window/frmInner")
            ui.text("frmConstitutionalForm/lblTitle", "CONSTITUTIONAL FORM")
            ui.text(
                "frmConstitutionalForm/txtValue",
                GOVERNMENT_FORMS.get(row.get("gvt_type", 0), "N/A"),
            )
            navigate(
                context,
                ui,
                "frmConstitutionalForm/btnMoreConstitutionalForm",
                "more",
                "politics.open_constitution",
                "CONSTITUTIONAL_FORM",
            )
            ui.text("frmIdeology/lblTitle", "IDEOLOGY")
            ideology = row.get("country_political_ideology")
            if ideology is not None:
                ui.meter("frmIdeology/frmIdeologyCursor", ideology, _BLUE, cursor=True)
            ui.text("frmIdeology/lblLeft", "Left", color=_DIM)
            ui.text("frmIdeology/lblRight", "Right", color=_DIM, right=True)
            own = owned(state, context)
            navigate(
                context,
                ui,
                "frmIdeology/btnInternalLaws",
                "INTERNAL LAWS",
                "politics.open_laws",
                "INTERNAL_LAWS",
                allowed=own,
            )
            self._indicators(ui, row)
            navigate(
                context,
                ui,
                "btnTreaties",
                "TREATIES" if own else "DIPLOMATIC ACTIONS",
                "politics.open_treaties",
                "TREATIES",
                tooltip=_treaty_counts(state, target_id(state, context)),
            )
            return True

    @staticmethod
    def _indicators(ui: LayoutSlots, row: dict) -> None:
        for section, label, key, limit, low, high in (
            ("frmApproval", "APPROVAL", "gvt_approval", 0.4, _RED, _GREEN),
            ("frmStability", "STABILITY", "gvt_stability", 0.5, _WARNING, _GREEN),
            ("frmCorruption", "CORRUPTION", "corruption_level", 0.3, _GREEN, _RED),
            (
                "frmPressure",
                "POLITICAL PRESSURE",
                "political_pressure",
                0,
                _WARNING,
                _WARNING,
            ),
        ):
            ratio = row.get(key)
            ui.text(f"{section}/lblTitle", label)
            text = (
                "N/A"
                if ratio is None
                else (f"{ratio:.1%}" if key == "political_pressure" else f"{ratio:.0%}")
            )
            ui.text(f"{section}/txtValue", text)
            if ratio is not None:
                ui.meter(
                    f"{section}/frmGradient", ratio, high if ratio > limit else low
                )


# SDK sp2_unit_type.h, c_eUnitCategoryByType. ASW helicopters are naval.
_BRANCH = {
    **dict.fromkeys(range(1, 7), "LAND"),
    **dict.fromkeys((7, 8, 10, 11, 12), "AIR"),
    **dict.fromkeys((9, *range(13, 20)), "NAVAL"),
    20: "STRATEGIC",
}


def _forces(state: Snapshot, country: int | None):
    units = state.tables.get("sp2_units")
    designs = state.tables.get("sp2_unit_designs")
    if units is None or designs is None:
        return None
    # Older v7 projections expose COUNTERMEASURES (payload byte 5) as
    # unit_type. DESIGN.TYPE_ID matches byte 28. Do not turn unknown classes
    # into an apparent absence of ships or aircraft.
    column = next(
        (key for key in ("display_type_id", "type_id") if key in designs.columns),
        "unit_type",
    )
    if column not in designs.columns or not set(designs[column]) <= _BRANCH.keys():
        return None
    types = dict(designs.select("design_id", column).iter_rows())
    strength, count = Counter(), Counter()
    for design, qty in cast(
        Iterator[tuple[int, int]],
        units.filter(pl.col("owner_id") == country)
        .select("design_id", "qty")
        .iter_rows(),
    ):
        if design not in types:
            return None
        branch = _BRANCH[types[design]]
        strength[branch] += qty
        count[branch] += 1
    return strength, count


class MilitaryPanel:
    def __init__(self, reset_unit_list: Callable[[], None] | None = None):
        self.reset_unit_list = reset_unit_list
        self.pending: str | None = None
        self.notice = ""

    def _program(self, state, frame, ui, *, defense):
        for result in reversed(state.journal.command_results) if self.pending else ():
            if result["command_id"] == self.pending:
                self.pending = None
                self.notice = result.get("message") or result["status"]
                break
        actor = target_id(state, frame)
        if actor is None:
            return
        action = SP2MilitaryAction(
            player_id=frame.net_client.player_id,
            actor_country_id=actor,
            action_type="start_amds" if defense else "start_nuclear_research",
        )
        blocker = order_blocker(state.tables, action)
        price = NUCLEAR_RESEARCH_COST
        loss = RELATIONS_LOSS_NUCLEAR_START
        if defense:
            loss = RELATIONS_LOSS_AMDS_START
            config = state.tables.get("sp2_common_config")
            price = DEFAULT_AMDS_COST
            if config is not None and config.height and "amds_research_cost" in config:
                price = config["amds_research_cost"][0] or DEFAULT_AMDS_COST
        enabled = not blocker and self.pending is None
        if (
            ui.button(
                "frmStrategicWeapons/"
                + ("btnResearch" if defense else "btnNuclearProgram"),
                "RESEARCH" if defense else "START PROGRAM",
                "military.open_missile_research"
                if defense
                else "military.start_nuclear_research",
                enabled=enabled,
                tooltip=blocker
                or f"Cost: {price:,.0f}. Relations: -{loss:g}. {self.notice}",
            )
            and enabled
        ):
            self.pending = frame.net_client.send_action(action)
            self.notice = ""

    def render(self, state: Snapshot, context: Frame) -> bool:
        x, y = (700, 164) if context.ui.viewport_width() >= 1473 else (260, 100)
        with context.ui.window(
            "MILITARY",
            x=x,
            y=y,
            w=250,
            h=520,
            test_id="military.panel",
            layout_template="Military_Window",
        ) as opened:
            if not opened:
                return False
            ui = context.ui.slots("Military_Window/frmInner")
            own = owned(state, context)
            self._conventional(state, context, ui, own)
            self._strategic(
                state,
                context,
                ui,
                own,
                country_row(state, context)
                if own and state.globals.get("sp2_nuclear_allowed", True)
                else {},
            )
            return True

    def _conventional(self, state, frame, ui, own):
        root = "frmConventionalWarfare/"
        ui.text(root + "lblTitle", "CONVENTIONAL FORCES", max_width=165)
        if navigate(
            frame,
            ui,
            root + "btnConventionalForcesMore",
            "more",
            "military.open_unit_list",
            "UNIT_LIST",
            allowed=own,
            tooltip="Unit list",
        ) and self.reset_unit_list:
            self.reset_unit_list()
        ui.text(root + "lblSoldiers", "UNITS", test_id="military.units_header")
        forces = _forces(state, target_id(state, frame))
        for branch, label, value, count in (
            ("LAND", "lblLand", "lblLandNb", "lblLandRank"),
            ("AIR", "lblAir", "lblAirNb", "lblAirRank"),
            ("NAVAL", "lblNaval", "lblNavalNb", "lblNavalRank"),
            ("STRATEGIC", "lblSoldier", "lblSoldiersNb", "lblSoldiersRank"),
        ):
            ui.text(
                root + label,
                "STRAT." if branch == "STRATEGIC" else branch,
                color=_DIM,
                tooltip=branch,
            )
            ui.text(
                root + value,
                f"{forces[0][branch]:,}".replace(",", " ") if forces else "N/A",
                right=True,
            )
            ui.text(root + count, forces[1][branch] if forces else "N/A")
        for slot, label, key, panel in (
            ("btnBuy", "BUY", "market", "UNIT_MARKET"),
            ("btnBuild", "BUILD", "production", "UNIT_PRODUCTION"),
            ("btnResearch", "RESEARCH", "research", "UNIT_RESEARCH"),
            ("btnDesign", "DESIGN", "design", "UNIT_DESIGN"),
        ):
            navigate(
                frame,
                ui,
                root + slot,
                label,
                "military.open_" + key,
                panel,
                allowed=own,
            )
        navigate(
            frame,
            ui,
            root + "btnDeploy",
            "RESERVES",
            "military.open_reserves",
            "UNIT_RESERVES",
            allowed=own,
        )

    def _strategic(self, state, frame, ui, own, row):
        root = "frmStrategicWeapons/"
        ui.text(root + "lblTitle", "STRATEGIC FORCES", max_width=165)
        navigate(
            frame,
            ui,
            root + "lblTitle",
            "more",
            "military.open_strategic",
            "STRATEGIC_WARFARE",
            offset=(169, 0),
            size=(37, 12),
            allowed=own,
        )
        readiness = row.get("nuclear_ready")
        defense = row.get("amds_level")
        ui.text(
            root + "frmNuclearProgress",
            "N/A"
            if readiness is None
            else "Not started"
            if readiness < 0
            else f"{readiness:.0%}",
            max_width=96,
        )
        if readiness is not None and readiness < 0:
            self._program(state, frame, ui, defense=False)
        elif readiness is not None and readiness >= 1:
            navigate(
                frame,
                ui,
                root + "btnBuild",
                "BUILD",
                "military.open_strategic_build",
                "UNIT_PRODUCTION",
                allowed=own,
            )
        ui.text(root + "lblMissileDefense", "MISSILE DEFENSE")
        ui.text(
            root + "txtMissileDefenseStatus",
            "N/A" if defense is None else f"{defense:.0%}",
        )
        if defense == 0:
            self._program(state, frame, ui, defense=True)
        elif defense is not None:
            ui.meter(root + "frmAmdsProgress", defense, _BLUE)
        for slot, label, key, panel in (
            ("btnCovertActions", "COVERT ACTIONS", "covert", "COVERT_OPS"),
            (
                "btnStrategicWarfare",
                "STRATEGIC WARFARE",
                "strategic_warfare",
                "STRATEGIC_WARFARE",
            ),
            ("btnWarList", "WAR LIST", "war_list", "WAR_LIST"),
        ):
            navigate(
                frame,
                ui,
                slot,
                label,
                "military.open_" + key,
                panel,
                allowed=own or panel == "WAR_LIST",
            )


def migration_balance(row: dict) -> float | None:
    # SP2DemographicsSystem suppresses flows at closed borders without
    # overwriting the saved levels shown alongside the policy controls.
    rates = []
    for field in ("immigration", "emigration"):
        closed = row.get(field + "_closed")
        level = row.get(field + "_level")
        if not isinstance(closed, bool) or (not closed and level is None):
            return None
        rates.append(0.0 if closed else level)
    return rates[0] - rates[1]


class DemographicsPanel:
    def render(self, state: Snapshot, context: Frame) -> bool:
        x = 970 if context.ui.viewport_width() >= 1473 else 520
        ui = context.ui
        with ui.window(
            "DEMOGRAPHICS", x=x, y=100, w=240, h=480, test_id="demographics.panel"
        ) as opened:
            if not opened:
                return False
            row = country_row(state, context)
            if not row:
                ui.text_disabled("Country unavailable")
                return True
            cohorts = self._cohorts(state, target_id(state, context))
            total = sum(cohorts) if cohorts else row.get("population")
            ui.header("POPULATION SUMMARY")
            ui.text("Total:")
            ui.same_line()
            ui.right_align_text(f"{total:,}" if total is not None else "N/A", _BLUE)
            ui.header("AGE STRUCTURE", show_bg=False)
            for index, (label, color) in enumerate(
                (
                    ("Youth", (0.4, 0.7, 1, 1)),
                    ("Working", (0.3, 0.8, 0.4, 1)),
                    ("Elderly", (0.8, 0.4, 0.4, 1)),
                )
            ):
                text = f"{label}: {cohorts[index]:,}" if cohorts else f"{label}: N/A"
                ui.meter(
                    text,
                    100 * cohorts[index] / total if cohorts and total else 0,
                    color,
                )
            ui.header("DEVELOPMENT")
            hdi = row.get("human_development")
            ui.meter(
                f"HDI Score: {hdi:.2f}" if hdi is not None else "HDI Score: N/A",
                100 * (hdi or 0),
                _BLUE if hdi is not None else _DIM,
            )
            rates = []
            for key, label in (("birth_rate", "Birth"), ("death_rate", "Death")):
                rate = row.get(key)
                rates.append(f"{label} {rate:.2%}" if rate is not None else f"{label} N/A")
            ui.text("   ".join(rates))
            net = migration_balance(row)
            ui.text(f"Net migration: {net:+.2%}" if net is not None else "Net migration: N/A")
            if owned(state, context):
                self._actions(context)
            else:
                ui.text_disabled("Internal Policies Restricted")
            return True

    @staticmethod
    def _cohorts(state, country):
        return population_cohorts(state.tables, country)

    @staticmethod
    def _actions(frame):
        for label, test_id, panel in (
            ("MIGRATION POLICY", "demographics.open_migration", "INTERNAL_LAWS"),
            ("SOCIAL PROGRAMS", "demographics.open_budget", "BUDGET"),
        ):
            enabled = frame.has_panel(panel)
            if (
                frame.ui.button(label, test_id=test_id, size=(-1, 30), enabled=enabled)
                and enabled
            ):
                frame.open_panel(panel)


def panels(reset_unit_list: Callable[[], None] | None = None) -> tuple[PanelContribution, ...]:
    return (
        PanelContribution(
            "POL",
            PoliticsPanel,
            "Politics",
            "politics",
            icon="\uf19c",
            color=(1, 0.78, 0.25, 1),
        ),
        PanelContribution(
            "MIL", lambda: MilitaryPanel(reset_unit_list), "Military", "military", icon="\ue54b", color=_RED
        ),
        PanelContribution(
            "DEM",
            DemographicsPanel,
            "Demographics",
            "society",
            icon="\ue533",
            color=(0.75, 0.5, 1, 1),
        ),
    )
