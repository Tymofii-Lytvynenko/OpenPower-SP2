"""Render the existing relations and treaties windows using SP2 country and treaty IDs."""

from collections.abc import Mapping
from typing import Any

import polars as pl
from sp2 import relation_series
from sp2.budget_panel import compact_amount
from sp2.country_labels import country_label
from sp2.debt_assumption import payment
from sp2.map_text import tr
from sp2.military_orders import declaration_blocker
from sp2.pillars import country_row, owned, target_id
from sp2.systems.annexation import DAYS, TREATY_ANNEXATION, candidates
from sp2.systems.land_attack import controller
from sp2.systems.military_withdrawal import presence
from sp2.systems.region_control import contested, occupied
from sp2.systems.sp2_diplomacy import (
    EMBARGO_TYPES,
    PUNCTUAL_TREATY_TYPES,
    REQUESTABLE_TREATIES,
    TREATY_ALLIANCE,
    TREATY_FOREIGN_DEBT,
    TREATY_FREE_REGION,
    TREATY_MILITARY_ACCESS,
    TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
    TREATY_WAR,
    SP2DiplomaticAction,
    active_allies,
    active_war_pairs,
    pending_treaty_invitations,
    side_b_can_leave,
    transit_partner,
    treaty_join_blocker,
)
from sp2.systems.sp2_military import SP2MilitaryAction, observed_unit_values
from sp2.treaty_conditions import (
    RANK_CONDITION_LIMITS,
    RELATION_CONDITION_NOT_AT_WAR,
    compute_eligible_countries,
    normalize_conditions,
)
from sp2.treaty_finance import bilateral_fees, pending_partnership, public_entry_dues
from sp2.treaty_management_ui import TreatyManagement
from sp2.treaty_management_ui import authority as treaty_management_authority
from sp2.treaty_rows import PRESSURE_COLOR, eligible_rows, member_rows, pressure_rows
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot, Widgets

Row = dict[str, Any]
_LIST = "Treaties_Window/frmInner"
_DETAILS = "Treaty_Details_Window/frmInner"
_TYPES = {
    0: "Alliance",
    1: "War",
    2: "Military trespassing right",
    6: "Economic partnership",
    7: "Common market",
    8: "Economic aid",
    9: "Assume foreign debt",
    10: "Economic embargo",
    11: "Weapon trade",
    12: "Weapon trade embargo",
    13: "Human development",
    14: "Cultural exchanges",
    15: "Research partnership",
    16: "Military withdrawal",
    17: "Noble cause",
    18: "Annexation",
    19: "Liberate regions",
}
_PROPOSALS = (6, 7, 8, 13, 14, 15, 0, 2, 10, 11, 12, 17, 1, 9, 16, 19, 18)
# GTreatyDetailsWindow::IsTreatyTwoSided, limited to supported proposals.
_TWO_SIDED = frozenset({1, 2, 8, 9, 10, 12, 16, 18, 19})
_BILATERAL = frozenset({TREATY_MILITARY_ACCESS, TREATY_WAR, TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL, TREATY_FREE_REGION, TREATY_ANNEXATION})
# SDK sp2_background_earth.cpp:3927–3944, 8696–8706 and 8731–8744.
_QUICK = (0, 2, 7, 14, 8, 10, 6, 13, 17, 16, 15, 11, 12, TREATY_WAR, TREATY_FOREIGN_DEBT)
_ASK_FREE = "map.treaty.19.request"
_FREE = "map.treaty.19"
_ASK_DEBT = "map.treaty.9.request"
_PAY_DEBT = "map.treaty.9"


def _quick_options(state: Snapshot, actor: int, other: int, holder: int = 0) -> dict[str, int]:
    options = {}
    requests = {}
    if holder and _countries(state).count(holder) == 1 and occupied(state.tables, holder, actor):
        requests[_ASK_FREE] = TREATY_FREE_REGION
    if actor == other:
        return requests
    countries = state.tables["sp2_countries"]
    for kind in _QUICK:
        if kind == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL and not presence(state.tables, actor, other):
            continue
        options[f"map.treaty.{kind}"] = kind
        if kind == TREATY_ALLIANCE and occupied(state.tables, actor, other):
            if candidates(state.tables, actor, other)[0]:
                options["map.treaty.18"] = TREATY_ANNEXATION
            options[_FREE] = TREATY_FREE_REGION
        # Earth lines 3931 and 3944 use opposite argument orders. The
        # treaty editor swaps both again before displaying the two sides.
        if kind == TREATY_MILITARY_ACCESS:
            request = payment(countries, [other], [actor])
            if request and request.debts and request.charges:
                options[_ASK_DEBT] = TREATY_FOREIGN_DEBT
    options.update(requests)
    plan = payment(countries, [actor], [other])
    if not plan or not plan.debts or not plan.charges:
        del options[_PAY_DEBT]
    if declaration_blocker(state.tables, actor, other):
        del options[f"map.treaty.{TREATY_WAR}"]
    if (actor, other) in active_war_pairs(state.tables.get("sp2_wars")):
        del options[f"map.treaty.{TREATY_ALLIANCE}"]
        del options[f"map.treaty.{TREATY_MILITARY_ACCESS}"]
        return options
    treaties = state.tables.get("sp2_treaties")
    if treaties is None or "treaty_type" not in treaties:
        return options
    if other in active_allies(treaties, actor):
        del options[f"map.treaty.{TREATY_ALLIANCE}"]
    access = treaties.filter(pl.col("treaty_type") == TREATY_MILITARY_ACCESS)
    if any(transit_partner(row, actor) == other for row in access.iter_rows(named=True)):
        del options[f"map.treaty.{TREATY_MILITARY_ACCESS}"]
    return options


def _side_title(kind: int, side: str) -> str:
    if kind in (TREATY_FREE_REGION, TREATY_ANNEXATION):
        return "CONTROLLER" if side == "A" else "OWNER"
    if kind == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL:
        return "REQUESTER" if side == "A" else "WITHDRAWING"
    if kind == TREATY_FOREIGN_DEBT:
        return "PAYERS" if side == "A" else "RECIPIENTS"
    if kind == TREATY_WAR:
        return "ATTACKER" if side == "A" else "DEFENDER"
    if kind == 8:
        return "DONORS" if side == "A" else "RECIPIENTS"
    return "SIDE " + side


def _side_heading(ui: Widgets, slots: LayoutSlots, kind: int, side: str, prefix: str) -> None:
    slot = "frmMain/lblSide" + side
    label = _side_title(kind, side)
    # The 45-pixel label truncates long roles with the scaled HUD font.
    # Use the remaining space over the same side without moving its list.
    if len(label) > 7:
        ui.adjust_layout(f"{_DETAILS}/{slot}", width=84)
    slots.text(slot, label, test_id=f"{prefix}.side_{side.lower()}.label")


def _countries(state: Snapshot) -> tuple[int, ...]:
    table = state.tables.get("sp2_countries")
    if table is None or "id" not in table.columns:
        return ()
    if "activated" in table.columns:
        table = table.filter(pl.col("activated"))
    return tuple(sorted(int(val) for val in table["id"] if val is not None and val > 0))


def _relation(state: Snapshot, left: int, right: int) -> str:
    table = state.tables.get("sp2_relations")
    if table is None or not {"country_a", "country_b", "relation"}.issubset(
        table.columns
    ):
        return "Unavailable"
    match = table.filter(
        (pl.col("country_a") == min(left, right))
        & (pl.col("country_b") == max(left, right))
    )
    return f"{match['relation'][0]:+.1f}" if match.height else "Unavailable"


class Relations:
    def __init__(self) -> None:
        self.pair: dict[str, int] = {}
        self.target: int | None = None
        self.requested_pair: tuple[int, int] | None = None

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "RELATIONS",
            x=300,
            y=130,
            w=317,
            h=170,
            test_id="relations.panel",
            layout_template="Relations_Window",
        ) as opened:
            if not opened:
                return False
            countries = _countries(state)
            if len(countries) < 2:
                ui.text_disabled("Relations unavailable")
                return True
            target = target_id(state, context)
            if self.target != target:
                self.pair.clear()
                self.target = target
            if self.requested_pair is not None:
                left, right = self.requested_pair
                self.requested_pair = None
                if left not in countries or right not in countries or left == right:
                    return False
                self.pair = {"A": left, "B": right}
            slots = ui.slots("Relations_Window/frmInner/frmRelations")
            for side, default in (
                ("A", state.globals.get("sp2_player_country_id")),
                ("B", target),
            ):
                options = tuple(
                    c for c in countries if side == "A" or c != self.pair["A"]
                )
                selected = self.pair.get(side, default)
                index = options.index(selected) if selected in options else 0
                slots.text("lblCountry" + side, "Country " + side)
                _, idx = slots.combo_at(
                    "cboCountry" + side,
                    "##country" + side,
                    index,
                    [country_label(state, c) for c in options],
                    "relations.country_" + side.lower(),
                )
                self.pair[side] = options[idx]
            score = _relation(state, self.pair["A"], self.pair["B"])
            slots.text("lblTitle", "RELATIONS  " + score, test_id="relations.summary")
            history = relation_series.points(state.tables, self.pair["A"], self.pair["B"])
            if history:
                ui.trend(
                    "Relations_Window/frmInner/frmRelations/UIGraph", history,
                    0, relation_series.SLOTS - 1, step=False, test_id="relations.chart",
                    value_range=(-100.0, 100.0),
                )
            else:
                slots.text_at("UIGraph", "No observations yet", test_id="relations.no_history")
            return True


def _members(row: Row, side: str) -> tuple[int, ...]:
    return tuple(
        val
        for status in ("active", "pending", "suspended")
        for val in (row.get(f"side_{side}_{status}") or ())
    )


def _type(row: Row) -> str:
    value = row["treaty_type"]
    return _TYPES.get(value, f"Type {value}")


def _filter(
    slots: LayoutSlots,
    name: str,
    test_id: str,
    selected: int | None,
    labels: dict[int, str],
) -> int | None:
    ids = (None, *labels)
    _, idx = slots.combo_at(
        "frmFilters/cbo" + name,
        "##" + test_id,
        ids.index(selected) if selected in ids else 0,
        ("All", *labels.values()),
        test_id,
    )
    return ids[idx]


def _table(
    ui: Widgets, rows: list[Row], group: str, selected: int | None
) -> int | None:
    key = "treaties." + group.lower()
    index = ui.table(
        key,
        ("Name", "Type", "Members"),
        tuple(
            (
                ("* " if row["treaty_id"] == selected else "") + row["name"],
                _type(row),
                str(len(_members(row, "a")) + len(_members(row, "b"))),
            )
            for row in rows
        ),
        anchor=f"{_LIST}/frm{group}Treaties/lstTreaties",
        row_ids=tuple(f"{key}.{row['treaty_id']}" for row in rows),
    )
    return rows[index]["treaty_id"] if index is not None else selected


def _responses(state: Snapshot, context: Frame, row: Row, slots: LayoutSlots) -> None:
    actor = target_id(state, context)
    if actor is None or not owned(state, context):
        return
    pending = actor in pending_treaty_invitations(row)
    if not side_b_can_leave(row["treaty_type"]) and actor in _members(row, "b") and not pending:
        return
    if pending:
        buttons = (
            ("btnModify", "ACCEPT", "accept", "join_treaty"),
            ("btnRefuse", "REJECT", "reject", "leave_treaty"),
        )
    elif actor in (row.get("side_a_active") or ()) or actor in (
        row.get("side_b_active") or ()
    ):
        buttons = (("btnModify", "LEAVE", "leave", "leave_treaty"),)
    elif actor in (row.get("side_a_suspended") or ()) or actor in (row.get("side_b_suspended") or ()):
        buttons = (("btnRefuse", "LEAVE", "leave", "leave_treaty"),)
    elif row["treaty_type"] in _BILATERAL | {TREATY_FOREIGN_DEBT}:
        return
    elif row.get("is_active") and not row.get("is_private"):
        buttons = (("btnModify", "JOIN", "join", "join_treaty"),)
    else:
        return
    for name, label, key, action in buttons:
        blocker = treaty_join_blocker(state, row, actor) if action == "join_treaty" else None
        if slots.button(
            "frmMain/frmModify/" + name, label, "treaties.details." + key,
            enabled=blocker is None, tooltip=blocker,
        ) and blocker is None:
            context.net_client.send_action(
                SP2DiplomaticAction(
                    player_id=context.net_client.player_id,
                    action_type=action,
                    actor_country_id=actor,
                    treaty_id=row["treaty_id"],
                    side="B" if actor in (row.get("side_b_pending") or ()) else "A",
                )
            )


def _conditions(slots: LayoutSlots, codes: list[int], *, draft: int | None = None) -> None:
    # ETreatyConditions stores geographic proximity first, but layout displays relations first.
    slots.text(
        "frmConditions/lblTitle",
        "CONDITIONS",
        test_id="treaties.details.conditions.label",
    )
    fields = _condition_fields()
    for i, ((slot, label, values), code) in enumerate(zip(fields, codes, strict=False)):
        label_id = slot.replace("Strength", "Str").replace("Level", "Lvl")
        # The layout classifier reads "Geographic" as a graph. Use the
        # source rectangle explicitly so its label stays beside the combo.
        slots.text_at("frmConditions/lbl" + label_id, label, offset=(0, 3))
        path = "frmConditions/cbo" + slot
        if draft is None:
            slots.text_at(path, values.get(code, f"Code {code}"), offset=(3, 2))
        else:
            _, index = slots.combo_at(
                path, "##" + slot, tuple(values).index(code), tuple(values.values()),
                "treaty.proposal.condition." + slot,
                enabled=draft != -1 and draft not in PUNCTUAL_TREATY_TYPES and not (draft == 0 and slot == "Relations"),
            )
            codes[i] = tuple(values)[index]


def _condition_fields():
    return (
        (
            "GeographicProximity",
            "Region",
            dict(
                enumerate(
                    (
                        "Any",
                        "America",
                        "Europe",
                        "Asia",
                        "Oceania",
                        "Africa",
                        "Western Europe",
                        "Central America",
                        "South America",
                        "Eastern Europe",
                        "Eastern Asia",
                        "Far East",
                        "Middle East",
                        "Northern Africa",
                        "Western Africa",
                        "Eastern Africa",
                        "Southern Africa",
                        "Pacific Islands",
                        "Northern America",
                        "Southern Oceania",
                    )
                )
            ),
        ),
        (
            "MilitaryStrength",
            "Military",
            {
                0: "Any",
                **{key: f"Top {limit}" for key, limit in RANK_CONDITION_LIMITS.items()},
            },
        ),
        (
            "EconomicStrength",
            "Economic",
            {
                0: "Any",
                **{key: f"Top {limit}" for key, limit in RANK_CONDITION_LIMITS.items()},
            },
        ),
        (
            "PoliticalStrength",
            "Government",
            {
                0: "Any",
                1: "Democracy",
                2: "Communist",
                3: "Dictatorship",
                4: "Monarchy",
                5: "Multi-party",
                6: "Single-party",
                7: "Theocracy",
            },
        ),
        ("ResearchLevel", "Research", {0: "Any", 1: "Low", 2: "Average", 3: "High"}),
        ("Relations", "Relations", {0: "Any", 1: "Not at war"}),
    )


def _unit_shares(
    units: pl.DataFrame | None, designs: pl.DataFrame | None
) -> dict[int, float] | None:
    """SDK treaty details use world unit value, not the server's bilateral pressure."""
    values = observed_unit_values(units, designs)
    if values is None:
        return None
    total = max(1.0, sum(values.values()))
    return {cid: value / total for cid, value in values.items()}


def _eligible_for_details(state: Snapshot, row: Row) -> tuple[int, ...]:
    if row["treaty_type"] in PUNCTUAL_TREATY_TYPES:
        return ()
    # New agreements may not yet have a stored list. Even a treaty with
    # unrestricted terms cannot admit an enemy of a current or invited party.
    terms = normalize_conditions(row.get("conditions"), strict=False)
    parties = {
        cid for side in ("a", "b") for status in ("active", "pending")
        for cid in (row.get(f"side_{side}_{status}") or ())
    }
    eligible = compute_eligible_countries(
        state, (*terms[:5], RELATION_CONDITION_NOT_AT_WAR), parties,
        hostile_pairs=active_war_pairs(state.tables.get("sp2_wars")),
    )
    stored = row.get("eligible_countries")
    if stored is None:
        return tuple(eligible)
    allowed = set(stored)
    return tuple(cid for cid in eligible if cid in allowed)


def _description(
    state: Snapshot, ui: Widgets, slots: LayoutSlots, kind: int, status: str, test_id: str,
) -> None:
    descriptions = state.globals.get("sp2_treaty_descriptions")
    body = descriptions.get(str(kind)) if isinstance(descriptions, Mapping) else None
    slot = "frmMain/frmDescription/txtDetail"
    if isinstance(body, str) and body.strip():
        text = f"{status}\n{body}" if status else body
        ui.scroll_text(f"{_DETAILS}/{slot}", text, test_id=test_id)
    else:
        slots.text(slot, status, test_id=test_id)


def _details(
    state: Snapshot, context: Frame, row: Row, shares: dict[int, float] | None,
    eligible: tuple[int, ...], management: TreatyManagement,
) -> bool:
    ui = context.ui
    with ui.window(
        "Treaty Details",
        x=440,
        y=150,
        w=634,
        h=448,
        test_id="treaties.details.dialog",
        layout_template="Treaty_Details_Window",
    ) as opened:
        if not opened:
            return False
        slots = ui.slots(_DETAILS)
        for root in ("frmMain", "frmConditions", "frmPressure", "frmEligibleCountries"):
            slots.frame(root)
        slots.text("frmMain/lblType", "TYPE", test_id="treaties.details.type.label")
        slots.text_at(
            "frmMain/cboType", _type(row), test_id="treaties.details.type.value"
        )
        slots.text("frmMain/lblName", "NAME", test_id="treaties.details.name.label")
        slots.text_at("frmMain/edtName", row["name"], test_id="treaties.details.title")
        slots.text(
            "frmMain/lblName1", "STATUS", test_id="treaties.details.status.label"
        )
        slots.text(
            "frmMain/txtStatus",
            "Active" if row["is_active"] else "Pending",
            test_id="treaties.details.status.value",
        )
        slots.text(
            "frmMain/lblOpen",
            "CLOSED TO NEW MEMBERS" if row.get("is_private") else "OPEN TO NEW MEMBERS",
            test_id="treaties.details.open_to_new_members.label",
        )
        slots.toggle(
            "frmMain/togOpen",
            not row.get("is_private"),
            "treaties.details.open_to_new_members",
            icon="",
            color=(0.35, 0.78, 0.42, 1.0),
            enabled=False,
        )
        pending = len(pending_treaty_invitations(row))
        members = sum(
            len(row.get(key) or ()) for key in ("side_a_active", "side_b_active")
        )
        description = f"{members} active, {pending} invitations pending"
        pair = pending_partnership(row)
        player = state.globals.get("sp2_player_country_id")
        if pair and pair[1] == player:
            countries = state.tables["sp2_countries"]
            if "economic_strength" in countries:
                members_frame = countries.filter(pl.col("id").is_in(pair))
                fees = bilateral_fees(dict(members_frame.select("id", "economic_strength").iter_rows()))
                if player in fees:
                    description = f"Your estimated dues {compact_amount(fees[player])}/year"
        elif type(player) is int and row.get("is_active") and not row.get("is_private"):
            countries = state.tables["sp2_countries"]
            if {"activated", "economic_strength"} <= set(countries.columns):
                active = countries.filter(pl.col("activated"), pl.col("id").is_unique())
                fee = public_entry_dues(row, player, dict(active.select("id", "economic_strength").iter_rows()))
                if fee is not None and treaty_join_blocker(state, row, player) is None:
                    description = f"Your estimated dues {compact_amount(fee)}/year"
        if row["treaty_type"] == TREATY_FOREIGN_DEBT:
            plan = payment(
                state.tables["sp2_countries"],
                row.get("side_a_originals") or (), row.get("side_b_originals") or (),
            )
            if plan and player in plan.charges:
                description = f"Your share now {compact_amount(plan.charges[player])}, {pending} pending"
            elif plan and player in plan.debts:
                description = f"Your debt now {compact_amount(plan.debts[player])}, {pending} pending"
        _description(state, ui, slots, row["treaty_type"], description, "treaties.details.description")
        # Preserve a populated second side even on an unfamiliar imported treaty.
        dual = row["treaty_type"] in _TWO_SIDED or bool(_members(row, "b") or row.get("side_b_originals"))
        for side in ("A", "B") if dual else ("A",):
            key = "treaties.details.side_" + side.lower()
            if dual:
                _side_heading(ui, slots, row["treaty_type"], side, "treaties.details")
            prefix = f"side_{side.lower()}_"
            entries = dict.fromkeys(row.get(prefix + "originals") or (), "refused")
            for status in ("active", "pending", "suspended"):
                entries.update(dict.fromkeys(row.get(prefix + status) or (), status))
            member_rows(
                state, ui, _DETAILS + "/frmMain/lstCountries" + side, key, entries, paired=not dual,
            )
        slots.text("frmEligibleCountries/lblTitle", "ELIGIBLE COUNTRIES", test_id="treaties.details.eligibility.label")
        if eligible:
            eligible_rows(state, ui, _DETAILS + "/frmEligibleCountries/lstEligibleCountries", eligible)
        slots.text("frmPressure/lblTitle", "PRESSURE", test_id="treaties.details.pressure.label")
        # SDK Update clears the pressure list at activation, including on imported agreements.
        sponsors = () if row["is_active"] else tuple(sorted(set(row.get("pressure_members") or ())))
        if sponsors:
            pressure_rows(state, ui, _DETAILS + "/frmPressure/lstPressure", sponsors, shares)
        pressure = (
            None
            if row["is_active"] or shares is None
            else sum(shares.get(cid, 0.0) for cid in sponsors)
        )
        slots.text(
            "frmPressure/txtValue",
            "N/A" if pressure is None else f"{pressure:.1%}",
            test_id="treaties.details.pressure.value",
        )
        if pressure is not None:
            slots.meter("frmPressure/frmGradient/btnUnfilled", pressure, PRESSURE_COLOR)
        actor = target_id(state, context)
        sponsor = actor in sponsors
        can_sponsor = (
            actor is not None
            and owned(state, context)
            and not row["is_active"]
            and (
                sponsor
                or actor not in _members(row, "a") + _members(row, "b")
                and actor not in (row.get("side_a_originals") or ())
                and actor not in (row.get("side_b_originals") or ())
            )
        )
        if (
            slots.button(
                "frmPressure/btnSponsor",
                "Withdraw" if sponsor else "Sponsor",
                "treaties.details.sponsor",
                enabled=can_sponsor,
            )
            and can_sponsor
        ):
            context.net_client.send_action(
                SP2DiplomaticAction(
                    player_id=context.net_client.player_id,
                    action_type="withdraw_sponsorship" if sponsor else "sponsor_treaty",
                    actor_country_id=actor,
                    treaty_id=row["treaty_id"],
                )
            )
        slots.button(
            "frmEligibleCountries/btnRemoveNotEligible",
            "Remove ineligible members",
            "treaties.details.remove_ineligible",
            enabled=False,
            tooltip="Available while editing a proposal",
        )
        _conditions(slots, row.get("conditions") or [])
        _responses(state, context, row, slots)
        if slots.button(
            "frmMain/btnConfirm", "MANAGE", "treaties.details.manage",
            enabled=treaty_management_authority(state, context, row),
        ) and treaty_management_authority(state, context, row) and not management.pending:
            management.open(row)
        return not slots.button("frmMain/btnCancel", "CLOSE", "treaties.details.close")


def _fit_treaty_lists(ui: Widgets, shrink: int) -> None:
    # All controls are top-anchored in layout. Shorten only the two scrolling
    # lists so the filters and action buttons stay below the last row.
    active = shrink // 2
    for group, offset, cut in (("Active", 0, active), ("Pending", active, shrink - active)):
        path = f"{_LIST}/frm{group}Treaties"
        ui.adjust_layout(path, y=-offset, height=208 - cut)
        ui.adjust_layout(path + "/lstTreaties", height=171 - cut)
    for slot in ("frmFilters", "btnNew", "btnView"):
        ui.adjust_layout(f"{_LIST}/{slot}", y=-shrink)


class Treaties:
    def __init__(self) -> None:
        self.country: int | None = None
        self.kind: int | None = None
        self.selected: int | None = None
        self.show = False
        self._source: pl.DataFrame | None = None
        self._rows: list[Row] = []
        self._units: pl.DataFrame | None = None
        self._designs: pl.DataFrame | None = None
        self._shares: dict[int, float] | None = None
        self._eligibility_sources: tuple[object, ...] = ()
        self._eligible: tuple[int, ...] = ()
        self.management = TreatyManagement()

    def inspect_invitation(self, treaty_id: int) -> None:
        # A mailbox deep link must not be hidden by an earlier filter.
        self.country = self.kind = None
        self.selected = treaty_id
        self.show = True

    def _filtered(self, state: Snapshot, slots: LayoutSlots) -> list[Row]:
        table = state.tables.get("sp2_treaties")
        # The nested membership lists are expensive to materialize every render.
        # Session snapshots replace their immutable Arrow tables on change.
        if table is not self._source:
            self._source = table
            self._rows = table.to_dicts() if table is not None else []
        rows = self._rows
        slots.text("frmFilters/lblMember", "Member")
        slots.text("frmFilters/lblType", "Type")
        self.country = _filter(
            slots,
            "Country",
            "treaties.filter_member",
            self.country,
            {cid: country_label(state, cid) for cid in _countries(state)},
        )
        self.kind = _filter(
            slots,
            "Type",
            "treaties.filter_type",
            self.kind,
            {row["treaty_type"]: _type(row) for row in rows},
        )
        return [
            row
            for row in rows
            if (self.kind is None or row["treaty_type"] == self.kind)
            and (
                self.country is None
                or self.country in _members(row, "a") + _members(row, "b")
            )
        ]

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        available = int(ui.viewport_height())
        shrink = min(240, max(0, 547 - available))
        with ui.window(
            "Treaties",
            x=max(0, int((ui.viewport_width() - 422) * 0.5)),
            y=min(90, max(0, available - 547)),
            w=422,
            h=547,
            test_id="treaties.panel",
            layout_template="Treaties_Window",
            size_override=(422, 547 - shrink) if shrink else None,
        ) as opened:
            if not opened:
                self.show = False
                return False
            if shrink:
                _fit_treaty_lists(ui, shrink)
            slots = ui.slots(_LIST)
            for name, label in (
                ("frmFilters", "FILTERS"),
                ("frmPendingTreaties", "PENDING TREATIES"),
                ("frmActiveTreaties", "ACTIVE TREATIES"),
            ):
                slots.frame(name)
                slots.text(name + "/lblTitle", label)
            rows = self._filtered(state, slots)
            for group, active in (("Pending", False), ("Active", True)):
                self.selected = _table(
                    ui,
                    [row for row in rows if bool(row["is_active"]) == active],
                    group,
                    self.selected,
                )
            selected = next(
                (row for row in rows if row["treaty_id"] == self.selected), None
            )
            if selected is None:
                self.show = False
                self.selected = None
            if slots.button(
                "btnNew",
                "NEW TREATY",
                "treaties.new_treaty",
                enabled=owned(state, context) and country_row(state, context).get("gvt_type") != 1,
            ):
                self.selected = None
                self.show = False
                context.open_panel("NEW_TREATY")
            if slots.button(
                "btnView",
                "VIEW DETAILS",
                "treaties.view_selected",
                enabled=selected is not None,
            ):
                self.show = True
        if self.show and selected is not None:
            units = state.tables.get("sp2_units")
            designs = state.tables.get("sp2_unit_designs")
            if not selected["is_active"] and (
                units is not self._units or designs is not self._designs
            ):
                self._units, self._designs = units, designs
                self._shares = _unit_shares(units, designs)
            sources = (
                selected, state.tables.get("sp2_countries"), state.tables.get("sp2_wars"),
                state.tables.get("sp2_territories"),
            )
            if not self._eligibility_sources or any(
                current is not old for current, old in zip(sources, self._eligibility_sources, strict=True)
            ):
                self._eligible = _eligible_for_details(state, selected)
                self._eligibility_sources = sources
            self.show = _details(state, context, selected, self._shares, self._eligible, self.management)
        managed = next((row for row in self._rows if row["treaty_id"] == self.management.treaty_id), None)
        self.management.render(state, context, managed)
        return True


class Participants:
    """Keep edits local until Apply, even when moving members between sides."""

    def __init__(
        self,
        side_a: tuple[int, ...],
        side_b: tuple[int, ...],
        *,
        kind: int,
        sponsor_on_b: bool = False,
    ):
        self.side_a = list(side_a)
        self.side_b = list(side_b)
        self.kind = kind
        self.sponsor_on_b = sponsor_on_b
        self.selected: int | None = None
        self.closed = False

    def render(
        self, state: Snapshot, ui: Widgets, sponsor: int, countries: tuple[int, ...]
    ) -> bool:
        with ui.window(
            "Treaty participants",
            x=320,
            y=130,
            w=635,
            h=437,
            test_id="treaty.participants.dialog",
            layout_template="Add_Remove_Window",
        ) as opened:
            if not opened:
                self.closed = True
                return False
            prefix = "Add_Remove_Window/frmInner/frmItems"
            slots = ui.slots(prefix)
            available = sorted(
                (c for c in countries if c not in self.side_a + self.side_b),
                key=lambda c: (country_label(state, c).casefold(), c),
            )
            for key, title, path, ids in (
                ("available", "AVAILABLE", "frmUnselected/lstUnselected", available),
                ("side_a", _side_title(self.kind, "A"), "frmSideA/lstSelectedA",
                 self.side_a if self.sponsor_on_b else [sponsor, *self.side_a]),
                (
                    "side_b",
                    _side_title(self.kind, "B"),
                    "frmSideB/lstSelectedB",
                    [sponsor, *self.side_b] if self.sponsor_on_b else self.side_b,
                ),
            ):
                if key == "side_b" and self.kind not in _TWO_SIDED:
                    continue
                clicked = ui.table(
                    "treaty.participants.list." + key.removeprefix("side_"),
                    (title,),
                    tuple(
                        (
                            ("* " if cid == self.selected else "")
                            + country_label(state, cid),
                        )
                        for cid in ids
                    ),
                    anchor=prefix + "/" + path,
                    row_ids=tuple(f"treaty.participants.{key}.{cid}" for cid in ids),
                )
                if clicked is not None:
                    self.selected = ids[clicked]

            for direction, label, action, source, destination in (
                ("RightA", ">", "add_a", available, self.side_a),
                ("LeftA", "<", "remove_a", self.side_a, available),
                ("RightAB", "v", "move_a_to_b", self.side_a, self.side_b),
                ("LeftAB", "^", "move_b_to_a", self.side_b, self.side_a),
                ("RightB", ">", "add_b", available, self.side_b),
                ("LeftB", "<", "remove_b", self.side_b, available),
            ):
                if self.kind not in _TWO_SIDED and "B" in direction:
                    continue
                cid = self.selected
                allowed = cid in source
                if self.kind in _BILATERAL and destination is not available:
                    invited_side = self.side_a if self.sponsor_on_b else self.side_b
                    allowed = allowed and destination is invited_side and not invited_side
                if (
                    slots.button(
                        "btn" + direction,
                        label,
                        "treaty.participants." + action,
                        enabled=allowed,
                    )
                    and allowed and cid is not None
                ):
                    source.remove(cid)
                    destination.append(cid)
                    self.selected = None
            chosen = self.side_a + self.side_b
            # The participant editor applies a draft, including removal of the
            # final invitee. Proposal confirmation checks the required side.
            valid = all(c in countries for c in chosen)
            if (
                ui.slots("Add_Remove_Window").button(
                    "frmTitle/btnApply",
                    "A",
                    "treaty.participants.apply",
                    enabled=valid,
                )
                and valid
            ):
                self.closed = True
                return True
            return False


class Proposal:
    """Creation mode of Treaty_Details_Window (SDK Update(-1))."""

    def __init__(self) -> None:
        self.kind = -1
        self.invade = False
        self.region_ids: tuple[int, ...] = ()
        self.sponsor_on_b = False
        self.name = ""
        self.conditions = [0] * len(_condition_fields())
        self.open_membership = False
        self.editor: Participants | None = None
        self.side_a: tuple[int, ...] = ()
        self.side_b: tuple[int, ...] = ()
        self.pending = ""
        self.message = ""

    def _receive(self, state: Snapshot) -> None:
        if self.pending:
            for entry in reversed(state.journal.command_results):
                if entry.get("command_id") == self.pending:
                    self.message = str(entry.get("message") or entry["status"])
                    self.pending = ""
                    break

    def _set_type(self, state: Snapshot, actor: int, kind: int) -> None:
        self.kind = kind
        self.invade = False
        self.region_ids = ()
        self.sponsor_on_b = False
        self.side_a = self.side_b = ()
        self.conditions = [0] * len(_condition_fields())
        if kind == 0:
            self.conditions[-1] = 1
        if kind in PUNCTUAL_TREATY_TYPES:
            self.open_membership = False
        label = country_label(state, actor)
        if kind in (TREATY_MILITARY_ACCESS, TREATY_FOREIGN_DEBT, TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL, TREATY_FREE_REGION, TREATY_ANNEXATION):
            # The full type and country name overflow the original edtName slot.
            label = label.rpartition(" (")[2].removesuffix(")") or label
        self.name = f"{_TYPES[kind]} - {label}" if kind != -1 else ""
        self.message = ""

    def quick_menu(self, state: Snapshot, frame: Frame, actor: int, other: int) -> None:
        # Never replace a visible draft or an outstanding submission.
        self._receive(state)
        if frame.panel_visible("NEW_TREATY") or self.editor or self.pending:
            return
        region = frame.selected_region_id
        holder = (controller(state.tables, region) or 0) if region else 0
        options = _quick_options(state, actor, other, holder)
        if not options:
            return
        labels = {
            _ASK_FREE: "Request liberation",
            _ASK_DEBT: "Request debt relief", "map.treaty.1": "Request war",
            "map.treaty.16": "Request military withdrawal",
        }
        choice = frame.ui.submenu(
            tr(frame, "Quick Treaty"),
            tuple((key, tr(frame, labels.get(key, _TYPES[kind]))) for key, kind in options.items()),
            test_id="map.treaty",
        )
        if choice not in options:
            return
        kind = options[choice]
        self._set_type(state, actor, kind)
        self.open_membership = False
        self.sponsor_on_b = kind in REQUESTABLE_TREATIES and choice not in (_PAY_DEBT, _FREE)
        if choice == _ASK_FREE:
            other = holder
        if kind in _TWO_SIDED and not self.sponsor_on_b:
            self.side_b = (other,)
        else:
            self.side_a = (other,)
        frame.select_target(str(actor), True)
        frame.open_panel("NEW_TREATY")

    def _choose_type(self, state: Snapshot, actor: int, slots: LayoutSlots) -> None:
        slots.text("frmMain/lblType", "TYPE")
        choices = (-1, *_PROPOSALS)
        changed, index = slots.combo_at(
            "frmMain/cboType", "##proposalType", choices.index(self.kind),
            ("Select treaty type", *(_TYPES[t] for t in _PROPOSALS)),
            "treaty.proposal.type", enabled=not self.pending,
        )
        if changed and self.kind != choices[index]:
            self._set_type(state, actor, choices[index])

    def _eligible(self, state: Snapshot, actor: int) -> tuple[int, ...]:
        if self.kind == -1:
            return ()
        if self.kind in (TREATY_FREE_REGION, TREATY_ANNEXATION):
            regions = state.tables.get("sp2_territories")
            if regions is None or not {"military_owner_id", "country_id"} <= set(regions.columns):
                return (actor,)
            source, target = "military_owner_id", "country_id"
            if self.sponsor_on_b:
                source, target = target, source
            parties = set(regions.filter(pl.col(source) == actor)[target])
            return tuple(cid for cid in _countries(state) if cid == actor or cid in parties)
        return tuple(compute_eligible_countries(
            state, self.conditions, {actor, *self.side_a, *self.side_b},
            hostile_pairs=active_war_pairs(state.tables.get("sp2_wars")),
            is_punctual=self.kind in PUNCTUAL_TREATY_TYPES,
        ))

    def _sides(self, actor: int) -> tuple[tuple[int, ...], tuple[int, ...]]:
        if self.sponsor_on_b:
            return self.side_a, (actor, *self.side_b)
        return (actor, *self.side_a), self.side_b

    def _participants(
        self, state: Snapshot, ui: Widgets, slots: LayoutSlots, actor: int, eligible: tuple[int, ...]
    ) -> bool:
        valid = set(eligible)
        targets = set(self.side_b) if self.kind in EMBARGO_TYPES else set()
        invalid = {actor, *self.side_a, *self.side_b} - valid - targets
        slots.text("frmEligibleCountries/lblTitle", "ELIGIBLE COUNTRIES")
        if self.kind != -1 and self.kind not in PUNCTUAL_TREATY_TYPES and eligible:
            eligible_rows(state, ui, _DETAILS + "/frmEligibleCountries/lstEligibleCountries", eligible)
        can_remove = bool(invalid - {actor}) and not self.pending
        if slots.button(
            "frmEligibleCountries/btnRemoveNotEligible", "REMOVE INELIGIBLE",
            "treaty.proposal.remove_ineligible", enabled=can_remove,
        ) and can_remove:
            self.side_a = tuple(cid for cid in self.side_a if cid not in invalid)
            self.side_b = tuple(cid for cid in self.side_b if cid not in invalid)
            invalid.intersection_update({actor})
        members_a, members_b = self._sides(actor)
        for side, members in (("A", members_a), ("B", members_b)):
            if self.kind in _TWO_SIDED:
                _side_heading(ui, slots, self.kind, side, "treaty.proposal")
            elif side == "B":
                continue
            member_rows(
                state, ui, _DETAILS + "/frmMain/lstCountries" + side,
                "treaty.proposal.side_" + side.lower(), dict.fromkeys(members, ""),
                paired=self.kind not in _TWO_SIDED, invalid=invalid if self.kind != -1 else None,
            )
        required = self.side_b if self.kind in _TWO_SIDED and not self.sponsor_on_b else self.side_a
        return not invalid and bool(required)

    def _submit(self, context: Frame, actor: int) -> None:
        if self.kind == TREATY_WAR:
            self.pending = context.net_client.send_action(
                SP2MilitaryAction(
                    context.net_client.player_id, "one_click_invade" if self.invade else "declare_war",
                    actor, self.side_b[0],
                )
            )
            return
        self.pending = context.net_client.send_action(
            SP2DiplomaticAction(
                player_id=context.net_client.player_id,
                action_type="annex_regions" if self.kind == TREATY_ANNEXATION else "create_treaty",
                actor_country_id=actor,
                treaty_type=self.kind,
                side="B" if self.sponsor_on_b else "A",
                name=self.name.strip(),
                target_country_id=self.side_b[0] if self.side_b else 0,
                side_a_invitees=self.side_a,
                side_b_invitees=self.side_b[1:],
                region_ids=self.region_ids,
                is_private=not self.open_membership,
                conditions=tuple(self.conditions) if self.kind not in (TREATY_WAR, TREATY_ANNEXATION) else None,
            )
        )

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        actor = target_id(state, context)
        writable = owned(state, context) and country_row(state, context).get("gvt_type") != 1
        if not writable:
            self.editor = None
        if self.editor and actor is not None:
            choices = self._eligible(state, actor) if self.kind in (TREATY_FREE_REGION, TREATY_ANNEXATION) else _countries(state)
            countries = tuple(c for c in choices if c != actor)
            if self.editor.render(state, ui, actor, countries):
                self.side_a = tuple(self.editor.side_a)
                if self.side_b != tuple(self.editor.side_b):
                    self.invade = False
                self.side_b = tuple(self.editor.side_b)
                self.message = ""
            if self.editor.closed:
                self.editor = None
            return True
        with ui.window(
            "Treaty Details", x=440, y=150, w=634, h=448,
            test_id="treaty_proposal.panel", layout_template="Treaty_Details_Window",
        ) as opened:
            if not opened:
                return False
            slots = ui.slots(_DETAILS)
            for root in ("frmMain", "frmConditions", "frmPressure", "frmEligibleCountries"):
                slots.frame(root)
            if actor is None or not writable:
                slots.text("frmMain/txtStatus", "Unavailable")
                return True
            self._receive(state)
            self._choose_type(state, actor, slots)
            annex = self.kind == TREATY_ANNEXATION
            war = self.kind == TREATY_WAR
            slots.text("frmMain/lblName", "NAME")
            if war or annex:
                slots.text_at("frmMain/edtName", self.name, offset=(3, 2))
            else:
                _, self.name = ui.input_text(
                    "##proposalName", self.name, test_id="treaty.proposal.title",
                    anchor=_DETAILS + "/frmMain/edtName",
                )
            slots.text("frmMain/lblName1", "STATUS")
            slots.text("frmMain/txtStatus", "Declaration" if war or annex else "Pending")
            if war:
                slots.text("frmMain/lblOpen", "DISPATCH LAND GROUPS")
                _, self.invade = slots.toggle(
                    "frmMain/togOpen", self.invade, "treaty.proposal.invade",
                    icon="", color=(0.91, 0.54, 0.22, 1.0),
                    enabled=not self.pending and len(self.side_b) == 1,
                )
            else:
                slots.text("frmMain/lblOpen", "OPEN")
                _, self.open_membership = slots.toggle(
                    "frmMain/togOpen", self.open_membership, "treaty.proposal.membership",
                    icon="", color=(0.35, 0.78, 0.42, 1.0),
                    enabled=not self.pending and self.kind not in PUNCTUAL_TREATY_TYPES,
                )
            _conditions(slots, self.conditions, draft=self.kind)
            eligible = self._eligible(state, actor)
            ready = self._participants(state, ui, slots, actor, eligible)
            detail = self.message
            if annex:
                owner = self.side_b[0] if len(self.side_b) == 1 else 0
                ids, blocker = candidates(state.tables, actor, owner)
                self.region_ids = tuple(ids)
                ready = ready and bool(ids) and not self.side_a and not self.sponsor_on_b
                label = "region" if len(ids) == 1 else "regions"
                detail = detail or blocker or f"Annex {len(ids)} {label} in {DAYS} days"
            if self.kind == TREATY_FREE_REGION:
                a, b = self._sides(actor)
                ids = occupied(state.tables, a[0], b[0]) if len(a) == len(b) == 1 else []
                self.region_ids = tuple(ids)
                blocked = contested(state.tables, ids)
                ready = ready and bool(ids) and not blocked
                summary = "No occupied regions"
                if ids:
                    label = "region" if len(ids) == 1 else "regions"
                    summary = f"Return {len(ids)} {label}"
                    numbers = ", ".join(f"#{rid}" for rid in ids)
                    if len(summary) + len(numbers) <= 34:
                        summary += f" ({numbers})"
                detail = detail or ("Battle in progress" if blocked else summary)
            if self.kind == TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL:
                guest = self.side_b[0] if len(self.side_b) == 1 else 0
                groups = presence(state.tables, actor, guest)
                ready = ready and bool(groups) and not self.side_a and not self.sponsor_on_b
                detail = detail or (
                    f"Inside {sum(groups.values())}, inbound {len(groups) - sum(groups.values())}"
                    if groups else "No military presence"
                )
            if self.kind == TREATY_FOREIGN_DEBT:
                plan = payment(state.tables["sp2_countries"], *self._sides(actor))
                if plan and plan.debts and plan.charges:
                    if self.sponsor_on_b:
                        detail = detail or f"Your debt now {compact_amount(plan.debts.get(actor, 0.0))}"
                    else:
                        detail = detail or f"Your share now {compact_amount(plan.charges[actor])}"
                else:
                    ready = False
                    detail = detail or "No payable debt selected"
            if war:
                target = self.side_b[0] if len(self.side_b) == 1 else 0
                blocker = declaration_blocker(state.tables, actor, target)
                ready = ready and not blocker and not self.side_a and not self.sponsor_on_b
                verb = "Declare war and invade" if self.invade else "Declare war on"
                detail = detail or blocker or f"{verb} {country_label(state, target)}"
            slots.text("frmPressure/lblTitle", "PRESSURE")
            slots.text("frmPressure/txtValue", "0%")
            _description(
                state, ui, slots, self.kind,
                "Awaiting the server" if self.pending else detail,
                "treaty.proposal.result",
            )
            editable = self.kind != -1 and not self.pending
            if slots.button(
                "frmMain/frmModify/btnModify", "MODIFY",
                "treaty.proposal.edit_participants", enabled=editable,
            ) and editable:
                self.editor = Participants(
                    self.side_a, self.side_b, kind=self.kind, sponsor_on_b=self.sponsor_on_b
                )
                return True
            if slots.button("frmMain/btnCancel", "CANCEL", "treaty.proposal.cancel"):
                return False
            confirm = editable and ready and bool(self.name.strip())
            label = "ANNEX" if annex else "CONFIRM"
            if war:
                label = "INVADE" if self.invade else "DECLARE WAR"
            if slots.button("frmMain/btnConfirm", label, "treaty.proposal.submit", enabled=confirm) and confirm:
                self._submit(context, actor)
            return True


def diplomacy_menu(
    state: Snapshot, frame: Frame, owner: int, relations: Relations, proposal: Proposal
) -> None:
    # SDK sp2_background_earth.cpp:3910–3952,7959–7964,8752–8769.
    actor = state.globals.get("sp2_player_country_id")
    if type(actor) is not int:
        return
    countries = _countries(state)
    if countries.count(actor) != 1 or countries.count(owner) != 1:
        return
    if actor != owner and frame.ui.menu_item(tr(frame, "Relations"), test_id="map.relations"):
        relations.requested_pair = (actor, owner)
        frame.open_panel("RELATIONS")
        return
    if frame.net_client.player_id != state.globals.get("sp2_player_id"):
        return
    source = state.tables["sp2_countries"].filter(pl.col("id") == actor)
    if "gvt_type" in source and source["gvt_type"].item() not in (None, 1):
        proposal.quick_menu(state, frame, actor, owner)
