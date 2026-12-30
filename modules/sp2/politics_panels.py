"""Country policy windows bound to session snapshots through the public UI SDK."""

from collections.abc import Mapping
from datetime import timedelta
from math import isfinite
from typing import Any, cast

from sp2.calendar_dates import decode_date
from sp2.capital import REGION_CAPITAL, CapitalAction, capital_choices
from sp2.country_labels import LAW_LABELS, active_parties, capital_label, country_label
from sp2.domestic import BORDER_FLAGS, DomesticAction
from sp2.government_change import PLAYABLE_GOVERNMENTS, ConstitutionalAction
from sp2.internal_laws import (
    GROUP_STATUSES,
    InternalLawsAction,
    group_status,
    laws_available,
)
from sp2.pillars import GOVERNMENT_FORMS, country_row, owned
from sp2.politics_ui_diplomacy import Proposal, Relations, Treaties
from src.shared.state import GAME_EPOCH
from src.shared.ui_sdk import Frame, LayoutSlots, PanelContribution, Snapshot, Widgets

_POLICIES = ("freedom_of_speech", "freedom_of_demonstration", "child_labor")
_LAW_ORDER = tuple(LAW_LABELS.items())
_MIGRATION = ("Immigration", "Emigration")
_LAWS = "Internal_Laws/frmInner"
Row = dict[str, Any]


def _form(row: Row) -> str:
    value = row.get("gvt_type")
    return (
        GOVERNMENT_FORMS.get(value, str(value)) if value is not None else "Unavailable"
    )


def _status(value: object) -> str:
    if value is None:
        return "Unavailable"
    return "Allowed" if value else "Prohibited"


def _law_status(key: str, value: bool | None) -> str:
    if key == "number_of_children" and value is not None:
        return "Unlimited" if value else "Limited"
    return _status(value)


class PoliticalOverview:
    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "POLITICAL OVERVIEW",
            x=260,
            y=32,
            w=520,
            h=640,
            test_id="political_overview.panel",
        ) as opened:
            if not opened:
                return False
            row = country_row(state, context)
            if not row:
                ui.text_disabled("Country unavailable")
                return True
            ui.header("GOVERNMENT")
            ui.text(f"{country_label(state, row['id'])} - {_form(row)}")
            parties = active_parties(state, row)
            leaders = [
                party["label"]
                for party in parties
                if row.get("leader_party_id") is not None
                and party.get("party_id") == row["leader_party_id"]
            ]
            authority = leaders[0] if len(leaders) == 1 else "Unavailable"
            ui.text_wrapped(f"Ruling authority: {authority}")
            ui.text_wrapped(f"Capital: {capital_label(state, row)}")
            martial = row.get("martial_law")
            if martial is None:
                ui.text_disabled("Martial law and election eligibility unavailable")
            else:
                ui.text("Martial law: " + ("Active" if martial else "Inactive"))
                ui.text(f"Next election: {election_date(row, martial)}")
            if ui.button("Constitutional form", test_id="political_overview.form"):
                context.open_panel("CONSTITUTIONAL_FORM")
            ui.same_line()
            if ui.button("Internal laws", test_id="political_overview.laws"):
                context.open_panel("INTERNAL_LAWS")
            ui.text_disabled("Election overrides and past results unavailable")
            ui.header("PUBLIC INDICATORS")
            for key, label in (
                ("gvt_approval", "Approval"),
                ("gvt_stability", "Stability"),
                ("corruption_level", "Corruption"),
                ("political_pressure", "Political pressure"),
            ):
                if row.get(key) is not None:
                    ui.meter(
                        f"{label}: {row[key]:.1%}",
                        float(row[key]) * 100,
                        (0.8, 0.35, 0.2, 1)
                        if key == "corruption_level"
                        else (0.25, 0.7, 0.45, 1),
                    )
            ui.header("PARTIES AND FACTIONS")
            ui.table(
                "political_overview.parties",
                ("Share", "In power", "Party"),
                tuple(
                    (
                        f"{p['percentage']:.1%}"
                        if p.get("percentage") is not None
                        else "-",
                        "-"
                        if p.get("in_power") is None
                        else ("Yes" if p["in_power"] else "No"),
                        p["label"],
                    )
                    for p in parties
                ),
                height=120,
            )
            ui.header("ACTIVE LAWS")
            saved = row.get("internal_laws") or ()
            for position, (key, label) in enumerate(_LAW_ORDER):
                value = row.get(key, saved[position] if position < len(saved) else None)
                ui.text(f"{label} - {_law_status(key, value)}")
            ui.header("RECENT POLITICAL CAUSES")
            ui.text_disabled("No cause history in the current snapshot.")
            return True


def election_date(row: Row, martial: bool) -> str:
    if martial or row.get("gvt_type") not in (8, 9):
        return "-"
    scheduled = row.get("next_election_day")
    if type(scheduled) in (int, float) and isfinite(scheduled):
        try:
            return (GAME_EPOCH + timedelta(days=scheduled)).date().isoformat()
        except OverflowError:
            return "-"
    value = decode_date(row.get("next_election"))
    return value.date().isoformat() if value else "-"


class Constitution:
    def __init__(self) -> None:
        self.draft: DomesticAction | None = None
        self.capital: int | None = None
        self.gvt_type: int | None = None
        self.pending: str | None = None
        self.closing = False
        self.error = ""

    def request_close(self):
        self.closing = True

    def _reset_drafts(self) -> None:
        self.draft = None
        self.capital = None
        self.gvt_type = None
        self.pending = None
        self.error = ""

    def _poll_pending(self, state: Snapshot) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] != self.pending:
                continue
            self.pending = None
            if result["status"] == "executed":
                self.draft = None
                self.capital = None
                self.gvt_type = None
            else:
                self.error = str(result.get("message") or "Rejected")
                self.closing = False
            break

    def _submit(self, context: Frame, country: int):
        action = self.draft
        if self.gvt_type is not None:
            action = ConstitutionalAction(
                context.net_client.player_id,
                country,
                gvt_type=self.gvt_type,
            )
        elif self.capital is not None:
            action = CapitalAction(
                context.net_client.player_id,
                country,
                self.capital,
                bool(self.draft.value) if self.draft else None,
            )
        if action:
            self.pending = context.net_client.send_action(action)
            self.error = ""

    def _has_changes(self) -> bool:
        return (
            self.capital is not None
            or self.draft is not None
            or self.gvt_type is not None
        )

    def _render_controls(
        self, state: Snapshot, context: Frame, row: Row, own: bool
    ) -> None:
        slots = context.ui.slots("Constitutional_Form")
        for name in (
            "frmInner",
            "frmInner/frmConstitutionalForm",
            "frmInner/frmCapital",
            "frmInner/frmNextElection",
        ):
            slots.frame(name)
        cid = cast(int, row["id"])
        raw_gvt = row.get("gvt_type")
        current_gvt = raw_gvt if type(raw_gvt) is int else None
        can_change_gvt = own and current_gvt in PLAYABLE_GOVERNMENTS
        gvt_choices: list[int | None] = (
            list(PLAYABLE_GOVERNMENTS)
            if current_gvt in PLAYABLE_GOVERNMENTS
            else [current_gvt]
        )
        gvt_labels = [
            GOVERNMENT_FORMS.get(gid, str(gid)) if gid is not None else "Unavailable"
            for gid in gvt_choices
        ]
        selected_gvt: int | None = (
            self.gvt_type if self.gvt_type in gvt_choices else current_gvt
        )
        gvt_changed, gvt_idx = slots.combo_at(
            "frmInner/frmConstitutionalForm/cboConstitutionalForm",
            "##constitutional-form",
            gvt_choices.index(selected_gvt),
            gvt_labels,
            "constitutional_form.government_form",
            enabled=can_change_gvt,
        )
        if gvt_changed and can_change_gvt:
            picked = gvt_choices[gvt_idx]
            self.gvt_type = picked if picked != current_gvt else None

        slots.text("frmInner/frmCapital/lblTitle", "CAPITAL")
        raw_cap = row.get("capital_id")
        current_id = raw_cap if type(raw_cap) is int else None
        options = capital_choices(state.tables, cid) if current_id is not None else {}
        raw_names = state.globals.get("sp2_region_labels")
        names: Mapping[str, str] = (
            cast(Mapping[str, str], raw_names) if isinstance(raw_names, Mapping) else {}
        )
        labels: dict[int | None, str] = {
            k: names.get(str(k ^ REGION_CAPITAL), v) if k & REGION_CAPITAL else v
            for k, v in options.items()
        }
        if current_id not in labels:
            labels[current_id] = capital_label(state, row)
        if self.capital not in options:
            self.capital = None
        can_move = own and bool(options) and current_gvt in range(2, 10)
        selected_cap: int | None = (
            self.capital if self.capital is not None else current_id
        )
        changed, index = slots.combo_at(
            "frmInner/frmCapital/cboCapital",
            "##constitutional-capital",
            list(labels).index(selected_cap),
            list(labels.values()),
            "constitutional_form.capital",
            enabled=can_move,
        )
        if changed and can_move:
            choice = list(labels)[index]
            self.capital = choice if choice != current_id else None

        current_martial = bool(
            self.draft.value if self.draft else row.get("martial_law")
        )
        slots.text("frmInner/frmNextElection/lblTitle", "NEXT ELECTION")
        slots.text(
            "frmInner/frmNextElection/lblElectionDate",
            election_date(row, current_martial),
            test_id="constitutional_form.next_election",
        )
        can_override = own and current_gvt in (8, 9) and not current_martial
        if (
            slots.button(
                "frmInner/frmNextElection/btnOverride",
                "Override",
                "constitutional_form.override",
                enabled=can_override,
            )
            and can_override
        ):
            self.pending = context.net_client.send_action(
                ConstitutionalAction(
                    context.net_client.player_id,
                    cid,
                    override_election=True,
                )
            )
            self.error = ""

        if (
            slots.button(
                "frmInner/btnDeclareMartialLaw",
                "Lift martial law" if current_martial else "Declare martial law",
                "constitutional_form.martial_law",
                enabled=own,
            )
            and own
        ):
            self.draft = (
                None
                if self.draft
                else DomesticAction(
                    context.net_client.player_id,
                    cid,
                    "martial_law",
                    not current_martial,
                )
            )
        tooltip = self.error or (
            "Changing government type reduces stability by 20%"
            if self.gvt_type is not None
            else (
                "Moving the capital reduces stability by 5%" if self.capital else None
            )
        )
        if (
            slots.button(
                "frmTitle/btnApply",
                "A",
                "constitutional_form.apply",
                enabled=own and self._has_changes(),
                tooltip=tooltip,
            )
            and own
        ):
            self._submit(context, cid)

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "CONSTITUTIONAL FORM",
            x=260,
            y=120,
            w=352,
            h=153,
            test_id="constitutional_form.panel",
            layout_template="Constitutional_Form",
        ) as opened:
            if not opened:
                self.closing = True
            row = country_row(state, context)
            own = (
                owned(state, context)
                and bool(row)
                and isinstance(row.get("martial_law"), bool)
                and isinstance(row.get("gvt_stability"), float)
                and 0 <= row["gvt_stability"] <= 1
            )
            if not own:
                self._reset_drafts()
            self._poll_pending(state)
            if self.closing and not self.pending:
                decision = (
                    ui.confirm_close(
                        "constitutional_form.close", "Apply changes before closing?"
                    )
                    if self._has_changes()
                    else False
                )
                if decision:
                    self._submit(context, row["id"])
                elif decision is False:
                    self.closing = False
                    self._reset_drafts()
                    return False
            if not opened:
                return True
            # A modal spans multiple frames. Keep the draft visible beneath it.
            self._render_controls(
                state, context, row, own and not self.pending and not self.closing
            )
            return True


class IdentityGroups:
    """Keep the original religion/language pages tied to the inspected country."""

    def __init__(self):
        self.kind = "language"
        self.drafts: dict[tuple[str, int], str] = {}

    def draw(self, ui: Widgets, row: Row, state: Snapshot, editable: bool) -> None:
        anchor = "frmDemographicGroups/tabGroups"
        slots = ui.slots(_LAWS)
        for i, kind in enumerate(("religion", "language")):
            if slots.button_at(
                anchor,
                kind.title() + "s",
                "identity.tab." + kind,
                offset=(i * 100, 89),
                size=(101, 16),
            ):
                self.kind = kind
        page = "Tab2" if self.kind == "language" else "Tab1"
        ids = tuple(row.get(self.kind + "_ids") or ())
        labels = state.globals.get(f"sp2_{self.kind}_labels", {})
        populations = tuple(row.get(self.kind + "_populations") or ())
        total = sum(populations) if len(populations) == len(ids) else 0
        keys = tuple(f"identity.{row['id']}.{self.kind}.{key}" for key in ids)
        options = tuple(status.title() for status in GROUP_STATUSES)
        known = all(
            row.get(f"{tag}_{self.kind}_ids") is not None
            for tag in ("illegal", "official")
        )
        enabled = editable and laws_available(row) and total > 0 and known

        def draw_group(index: int, controls: LayoutSlots) -> None:
            key = ids[index]
            name = labels.get(str(key)) or f"#{key}"
            tip = f"{name} / {populations[index]:,}" if total else name
            controls.text("lblName", name, tooltip=tip)
            share = f"{100 * populations[index] / total:.1f}%" if total else "-"
            controls.text("lblPerc", share, right=True)
            if not known:
                controls.text_at("cboStatus", "Unavailable", offset=(3, 2))
                return
            saved = group_status(row, self.kind, key)
            status = self.drafts.get((self.kind, key), saved)
            changed, selected = controls.combo_at(
                "cboStatus",
                "##status",
                GROUP_STATUSES.index(status),
                options,
                keys[index] + ".status",
                enabled=enabled,
            )
            if enabled and changed and 0 <= selected < len(GROUP_STATUSES):
                value = GROUP_STATUSES[selected]
                if value == saved:
                    self.drafts.pop((self.kind, key), None)
                else:
                    self.drafts[self.kind, key] = value

        ui.row_list(
            f"{_LAWS}/{anchor}/{page}/lstGroups",
            "lstInternalLawsGroups",
            keys,
            draw_group,
        )


def _migration_controls(
    context: Frame,
    row: Row,
    editable: bool,
    drafts: dict[tuple[str, int | None], DomesticAction],
) -> None:
    slots = context.ui.slots(_LAWS + "/frmHumanMigration")
    for title in _MIGRATION:
        field = title.lower()
        slots.text("lbl" + title, title)
        rate = row.get(field + "_level")
        slots.text("txt" + title + "Value", "-" if rate is None else f"{rate:.1%}")
        key = field + "_closed"
        path = "cbo" + title + "Status"
        saved = row.get(key)
        if type(saved) is not bool:
            slots.text_at(path, "Unavailable", offset=(3, 2))
            continue
        draft = drafts.get((key, None))
        closed = draft.value if draft else saved
        changed, index = slots.combo_at(
            path,
            "##" + field,
            0 if closed else 1,
            ("Closed", "Open"),
            "migration." + field,
            enabled=editable,
        )
        if editable and changed and index in (0, 1):
            if (index == 0) == saved:
                drafts.pop((key, None), None)
            else:
                drafts[key, None] = DomesticAction(
                    context.net_client.player_id, row["id"], key, index == 0
                )


class Laws:
    def __init__(self) -> None:
        self.groups = IdentityGroups()
        self.pending: str | None = None
        self.notice = ""
        self.drafts: dict[tuple[str, int | None], DomesticAction] = {}
        self.closing = False
        self.batch_available: bool | None = None

    def request_close(self) -> None:
        self.closing = True

    def _policy_choice(
        self,
        context: Frame,
        row: Row,
        slots: LayoutSlots,
        field: str,
        saved: bool,
        enabled: bool,
        test_id: str,
        party: int | None = None,
    ) -> None:
        draft = self.drafts.get((field, party))
        value = draft.value if draft else saved
        # SDK BuildLawChoicesList puts permission first. Party orders store a ban.
        first = party is None
        options = ("Allowed", "Prohibited")
        if field == "number_of_children":
            options = ("Unlimited", "Limited")
        elif party is not None:
            options = ("Legal", "Illegal")
        changed, index = slots.combo_at(
            "cboStatus",
            "##status",
            int(value != first),
            options,
            test_id,
            enabled=enabled,
        )
        if not enabled or not changed or index not in (0, 1):
            return
        selected = first if index == 0 else not first
        if selected == saved:
            self.drafts.pop((field, party), None)
        else:
            self.drafts[field, party] = DomesticAction(
                context.net_client.player_id, row["id"], field, selected, party
            )

    def _law_table(self, context: Frame, row: Row, own: bool) -> None:
        saved = row.get("internal_laws") or ()
        batch = laws_available(row)
        fields = []
        for position, (key, label) in enumerate(_LAW_ORDER):
            direct = key in _POLICIES and type(row.get(key)) is bool
            if not direct and position >= len(saved):
                continue
            value = row[key] if direct or (batch and key in row) else saved[position]
            fields.append((key, label, value, own and (batch or direct)))
        keys = tuple("laws.value." + field[0] for field in fields)

        def draw_law(index: int, slots: LayoutSlots) -> None:
            key, label, value, enabled = fields[index]
            slots.text("lblName", label)
            if type(value) is not bool:
                slots.text_at("cboStatus", "Unavailable", offset=(3, 2))
                return
            self._policy_choice(context, row, slots, key, value, enabled, keys[index])

        context.ui.row_list(
            _LAWS + "/frmLaws/lstLaws", "lstInternalLawsLawsItem", keys, draw_law
        )

    def _party_table(
        self, context: Frame, row: Row, own: bool, parties: list[Row]
    ) -> None:
        keys = tuple(f"laws.party.{party['party_id']}.status" for party in parties)

        def draw_party(index: int, slots: LayoutSlots) -> None:
            party = parties[index]
            share = party.get("percentage")
            slots.text("lblName", party["label"], tooltip=party["label"])
            slots.text("lblPerc", "--" if share is None else f"{share:.1%}", right=True)
            if party.get("in_power") is True:
                slots.text_at("cboStatus", "In power", offset=(3, 2))
                return
            if party.get("status") not in (1, 2):
                slots.text_at("cboStatus", "Unavailable", offset=(3, 2))
                return
            enabled = (
                own
                and party.get("in_power") is False
                and row.get("leader_party_id") is not None
                and party["party_id"] != row["leader_party_id"]
            )
            self._policy_choice(
                context,
                row,
                slots,
                "party_banned",
                cast(int | None, party.get("status")) == 2,
                enabled,
                keys[index],
                cast(int, party["party_id"]),
            )

        context.ui.row_list(
            _LAWS + "/frmOrganizations/lstOrganization",
            "lstInternalLawsGroups",
            keys,
            draw_party,
        )

    def _poll_pending(self, state: Snapshot) -> None:
        if not self.pending:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] == self.pending:
                self.pending = None
                self.notice = str(result.get("message") or result["status"])
                if result["status"] == "executed":
                    self.drafts.clear()
                    self.groups.drafts.clear()
                else:
                    self.closing = False
                break

    def _render_body(
        self, state: Snapshot, context: Frame, row: Row, own: bool
    ) -> None:
        ui = context.ui
        slots = ui.slots(_LAWS)
        for name, title in (
            ("frmDemographicGroups", "DEMOGRAPHIC GROUPS"),
            ("frmLaws", "CIVIL AND FAMILY LAWS"),
            ("frmOrganizations", "POLITICAL PARTIES"),
            ("frmHumanMigration", "HUMAN MIGRATION"),
        ):
            slots.frame(name)
            slots.text(name + "/lblTitle", title)
        editable = own and not self.pending and not self.closing
        self.groups.draw(ui, row, state, editable)
        self._law_table(context, row, editable)
        parties = active_parties(state, row, internal_laws=True)
        self._party_table(context, row, editable, parties)
        _migration_controls(context, row, editable, self.drafts)
        if slots.button_at(
            "frmOrganizations/lblTitle",
            "Overview",
            "laws.open_politics",
            offset=(245, -1),
            size=(95, 17),
        ):
            context.open_panel("POLITICAL_OVERVIEW")
        if self.notice and own:
            slots.text_at(
                "frmHumanMigration/lblTitle",
                self.notice,
                offset=(102, 0),
                max_width=205,
            )
        if (
            editable
            and (self.drafts or self.groups.drafts)
            and slots.button_at(
                "frmLaws/lblTitle",
                "Discard",
                "laws.discard",
                offset=(245, -1),
                size=(95, 17),
            )
        ):
            self.drafts.clear()
            self.groups.drafts.clear()
        ready = editable and bool(self.drafts or self.groups.drafts)
        if (
            ui.slots("Internal_Laws").button(
                "frmTitle/btnApply", "A", "laws.apply", enabled=ready
            )
            and ready
        ):
            self._apply(context, row, own)

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "INTERNAL LAWS",
            x=260,
            y=60,
            w=399,
            h=455,
            test_id="laws.panel",
            layout_template="Internal_Laws",
        ) as opened:
            if not opened:
                self.closing = True
            row = country_row(state, context)
            own = owned(state, context) and bool(row)
            # Never reinterpret a full policy batch as an older save's
            # standalone edit when the snapshot loses required fields.
            batch = laws_available(row)
            if not own or (
                not self.pending and self.batch_available not in (None, batch)
            ):
                self.drafts.clear()
                self.groups.drafts.clear()
                self.notice = ""
                self.pending = None
                if not row and not self.closing:
                    ui.text_disabled("Country unavailable")
                    return True
            if not self.pending:
                self.batch_available = batch
            self._poll_pending(state)
            if self.closing and not self.pending:
                decision = (
                    ui.confirm_close("laws.close", "Apply changes before closing?")
                    if self.drafts or self.groups.drafts
                    else False
                )
                if decision:
                    self._apply(context, row, own)
                elif decision is False:
                    self.closing = False
                    self.drafts.clear()
                    self.groups.drafts.clear()
                    return False
            if not opened:
                return True
            self._render_body(state, context, row, own)
        return True

    def _apply(self, context: Frame, row: Row, own: bool) -> None:
        if not own or self.pending:
            return
        if laws_available(row):
            changes: tuple[tuple[str, int, bool | str], ...] = tuple(
                (action.field, action.party_id or 0, bool(action.value))
                for action in self.drafts.values()
            ) + tuple(
                (kind, key, status)
                for (kind, key), status in self.groups.drafts.items()
            )
            if not changes:
                return
            action = InternalLawsAction(
                context.net_client.player_id, cast(int, row["id"]), changes
            )
        else:
            # Older saves can only execute one supported policy at a time.
            if self.groups.drafts or len(self.drafts) != 1:
                self.notice = "Only one available law can be changed at a time"
                self.closing = False
                return
            action = next(iter(self.drafts.values()))
            if action.field != "party_banned" and (
                action.field not in (*_POLICIES, *BORDER_FLAGS)
                or row.get(action.field) is None
            ):
                self.notice = "Law data unavailable"
                self.closing = False
                return
        self.pending = context.net_client.send_action(action)
        self.notice = "Pending"


def panels(
    treaties: Treaties | None = None,
    relations: Relations | None = None,
    proposal: Proposal | None = None,
) -> tuple[PanelContribution, ...]:
    return (
        PanelContribution(
            "POLITICAL_OVERVIEW",
            PoliticalOverview,
            "Political overview",
            "politics",
            show_in_toggle_bar=False,
        ),
        PanelContribution(
            "CONSTITUTIONAL_FORM",
            Constitution,
            "Constitutional form",
            "politics",
            show_in_toggle_bar=False,
        ),
        PanelContribution(
            "INTERNAL_LAWS", Laws, "Internal laws", "politics", show_in_toggle_bar=False
        ),
        PanelContribution(
            "TREATIES",
            (lambda: treaties) if treaties is not None else Treaties,
            "Treaties",
            "politics",
            show_in_toggle_bar=False,
        ),
        PanelContribution(
            "RELATIONS",
            (lambda: relations) if relations is not None else Relations,
            "Relations",
            "politics",
            show_in_toggle_bar=False,
        ),
        PanelContribution(
            "NEW_TREATY",
            (lambda: proposal) if proposal is not None else Proposal,
            "New treaty",
            "politics",
            show_in_toggle_bar=False,
        ),
        # The older registry key remains valid for saved navigation. All
        # in-game links now use the same Internal_Laws contribution.
        PanelContribution(
            "MIGRATION", Laws, "Internal laws", "society", show_in_toggle_bar=False
        ),
    )
