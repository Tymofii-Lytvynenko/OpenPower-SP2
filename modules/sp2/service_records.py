"""SP2 bindings for the authored Mail_Window, Event_Log and History_Window."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import cast

import polars as pl
from sp2.budget_panel import compact_amount
from sp2.capital_location import REGION_CAPITAL
from sp2.cell_controls import mission_label, received_outcome
from sp2.country_labels import LAW_LABELS, capital_label, country_label
from sp2.map_navigation import map_point
from sp2.player_history import INDICATORS, TABLE
from sp2.political_news import BORDER_REPORTS, MARTIAL_LAW_REPORTS
from sp2.systems import annexation
from sp2.systems.sp2_covert import CELL_STATE_READY_TO_EXECUTE
from sp2.systems.sp2_diplomacy import (
    EMBARGO_TYPES,
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_AID,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_RESEARCH_PARTNERSHIP,
    treaty_join_blocker,
)
from sp2.treaty_finance import public_entry_dues
from sp2.treaty_responses import observed_relations
from sp2.war_news import NEWS_LIMIT
from src.shared.state import GAME_EPOCH
from src.shared.ui_sdk import Frame, LayoutSlots, RowLayout, RowSlot, Snapshot

_BLUE = (0.26, 0.59, 0.85, 1.0)


@dataclass(frozen=True)
class _Notice:
    key: str
    category: str
    subject: str
    message: str
    treaty_id: int | None = None
    region: int | None = None
    country: int | None = None
    position: tuple[float, float] | None = None
    offer_id: int | None = None
    cell_id: int | None = None
    incident: dict | None = None


# SDK ShowTreatyRefusal names the agreement and the reason beside the country.
_REFUSAL_TEXT = {
    "hostile": "At war with another member",
    "conditions": "Entry conditions unmet",
    "upkeep": "Spending exceeds the budget limit",
    "surplus": "No budget surplus",
    "relations": "Relations too low",
    "rank": "Too few higher-ranked economies",
    "covered": "No new market partners",
    "public": "Requires a private agreement",
    "friends": "Friendly countries left out",
    "partner_relations": "Relations with an imposing partner are too friendly",
    "target_relations": "Relations with the target are too friendly",
    "supply": "Insufficient domestic resources",
    "military_balance": "The opposing coalition is stronger",
}


_ACTIONS = {
    "AdvisorSettingsAction": ("general", "Advisor settings"),
    "AdvisorPlanDecisionAction": ("general", "Advisor decision"),
    "CapitalAction": ("political", "Capital"),
    "InternalLawsAction": ("political", "Internal laws"),
    "ResourcePolicyAction": ("economic", "Resource policy"),
    "ProductionIncreaseAction": ("economic", "Increase production"),
    "TradeAction": ("economic", "Trade"),
    "ResearchAction": ("military", "Research funding"),
    "BudgetAction": ("economic", "Budget"),
    "DomesticAction": ("economic", "Domestic policy"),
    "SP2DiplomaticAction": ("political", "Diplomacy"),
    "SP2CovertAction": ("political", "Covert operation"),
    "SP2MilitaryAction": ("military", "Military order"),
    "ActionSaveGame": ("general", "Save game"),
    "ActionSetPaused": ("general", "Game clock"),
    "ActionSetGameSpeed": ("general", "Game speed"),
    "ManageForeignCountries": ("political", "Foreign administrations"),
    "ChangeAIAggressiveness": ("general", "AI aggressiveness"),
}


def command_title(action: str) -> str:
    return _ACTIONS.get(action, ("general", action))[1]


def _trade_mail(state: Snapshot, player: int) -> list[_Notice]:
    # SDK GEconomicEventHandler::HandleRegionsTradeProposal routes a private
    # proposal to AddTradeMail. Opening it never grants settlement authority.
    offers = state.tables.get("sp2_trade_offers")
    if offers is None or offers.is_empty():
        return []
    incoming = offers.filter(
        (pl.col("recipient") == player)
        & (pl.col("status") == "pending")
        & (pl.col("expires") > state.time.total_minutes)
    ).select("offer_id", "proposer")
    return [
        _Notice(
            f"trade.{ident}", "economic", "Trade proposal",
            f"{country_label(state, proposer)} / #{ident}", offer_id=ident,
        )
        for ident, proposer in incoming.reverse().iter_rows()
    ]


def _cell_mail(state: Snapshot, player: int) -> list[_Notice]:
    notices = []
    cells = state.tables.get("sp2_covert_cells")
    if cells is not None and {"owner_id", "actual_status", "cell_id"} <= set(cells.columns):
        ready = cells.filter(
            (pl.col("owner_id") == player) & (pl.col("actual_status") == CELL_STATE_READY_TO_EXECUTE)
        )
        for row in ready.iter_rows(named=True):
            cell = row["cell_id"]
            if any(type(row.get(k)) is not int for k in (
                "mission_type", "target_sector", "mission_complexity", "specific_target", "country_frame",
            )):
                continue
            notices.append(_Notice(
                f"ready.{cell}.{row.get('prepared_minute')}", "political", "Mission ready",
                row.get("name") or f"Cell #{cell}", cell_id=cell,
            ))
    for letter in reversed(state.globals.get("sp2_cell_mail", ())):
        if letter["recipient"] != player:
            continue
        title = "Attempt to blame your country" if letter["framed"] else "Covert action against you"
        result = "succeeded" if letter["succeeded"] else "failed"
        notices.append(_Notice(
            f"incident.{letter['sequence']}", "political", title,
            f"{mission_label(letter)} {result}", incident=letter,
        ))
    return notices


_PUBLIC_COOPERATION = {
    TREATY_COMMON_MARKET: "Common market",
    TREATY_ECONOMIC_PARTNERSHIP: "Economic partnership",
    TREATY_RESEARCH_PARTNERSHIP: "Research partnership",
}


def _public_opportunities(state: Snapshot, player: int, treaties: pl.DataFrame) -> list[_Notice]:
    """Surface one open agreement per category, separate from invitations."""
    countries = state.tables.get("sp2_countries")
    relations = state.tables.get("sp2_relations")
    if (
        countries is None or relations is None
        or not {"id", "activated", "economic_strength"} <= set(countries.columns)
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
        or not {"treaty_id", "treaty_type", "is_active", "is_private", "side_a_active"} <= set(treaties.columns)
    ):
        return []
    active = countries.filter(pl.col("activated"), pl.col("id").is_unique())
    strength = dict(cast(list[tuple[int, float]], active.select("id", "economic_strength").rows()))
    if player not in strength:
        return []
    ties = observed_relations(relations, {player}).get(player, {})
    best: dict[int, tuple[tuple[float, float, int], _Notice]] = {}
    for row in treaties.filter(
        pl.col("is_active"), ~pl.col("is_private"),
        pl.col("treaty_type").is_in(list(_PUBLIC_COOPERATION)),
    ).iter_rows(named=True):
        if player in (row.get("side_a_originals") or ()):
            continue
        fee = public_entry_dues(row, player, strength)
        members = cast(list[int], row["side_a_active"] or [])
        if fee is None or any(cid not in ties for cid in members):
            continue
        mean = sum(ties[cid] for cid in members) / len(members)
        if mean <= 0 or treaty_join_blocker(state, row, player) is not None:
            continue
        kind = cast(int, row["treaty_type"])
        ident = cast(int, row["treaty_id"])
        rank = (-mean, fee, ident)
        if kind in best and best[kind][0] <= rank:
            continue
        name = row.get("name") or f"Treaty #{ident}"
        best[kind] = rank, _Notice(
            f"public.{ident}", "economic", f"Open for entry · {_PUBLIC_COOPERATION[kind]}",
            f"{name} / {len(members)} members / Est. dues {compact_amount(fee)}/year", ident,
        )
    return [best[kind][1] for kind in _PUBLIC_COOPERATION if kind in best]


def _notices(state: Snapshot, context: Frame, *, feed: bool = False) -> list[_Notice]:
    """Show invitations and personal receipts without exposing other actors' orders."""
    notices: list[_Notice] = []
    public = {
        (event["war_id"], event["kind"]) for event in state.globals.get("sp2_war_events", ())
    } if feed else set()
    player = state.globals.get("sp2_player_country_id")
    treaties = state.tables.get("sp2_treaties")
    principal = state.globals.get("sp2_player_id")
    is_player = (
        context.net_client.player_id == principal
        if principal is not None
        else bool(getattr(context, "is_own_country", False))
    )
    if is_player and player is not None and treaties is not None:
        restrictions = []
        for row in treaties.iter_rows(named=True):
            kind = row.get("treaty_type")
            issuers = sorted(set(row.get("side_a_active") or ()))
            targets = row.get("side_b_active") or ()
            if player in (row.get("side_a_pending") or ()) or player in (row.get("side_b_pending") or ()):
                treaty = cast(int, row["treaty_id"])
                message = row.get("name") or f"Treaty #{treaty}"
                members = sorted(set(issuers).union(targets))
                # Generated titles already name the sponsor. Imported agreements may not.
                labels = [country_label(state, cid) for cid in members]
                missing = [label for label in labels if label not in message]
                if missing:
                    message += " / " + ", ".join(missing)
                if kind == TREATY_ECONOMIC_AID:
                    message += " / " + ("You provide aid" if player in (row.get("side_a_pending") or ()) else "You receive aid")
                notices.append(_Notice(
                    f"treaty.{treaty}", "political", "Treaty invitation", message, treaty,
                ))
            if kind in EMBARGO_TYPES and row.get("is_active") and player in targets and issuers:
                treaty = cast(int, row["treaty_id"])
                economic = kind == TREATY_ECONOMIC_EMBARGO
                restrictions.append(_Notice(
                    f"embargo.{treaty}." + ".".join(map(str, issuers)),
                    "economic" if economic else "military",
                    "Economic embargo" if economic else "Arms embargo",
                    "Trade restricted by " + ", ".join(country_label(state, cid) for cid in issuers),
                    treaty,
                ))
        notices.extend(restrictions)
        if not feed and type(player) is int and state.globals.get("sp2_foreign_management") is True:
            notices.extend(_public_opportunities(state, player, treaties))
    if is_player:
        if not feed and player is not None:
            notices.extend(_cell_mail(state, player))
            notices.extend(_trade_mail(state, player))
        claims = state.tables.get(annexation.TABLE)
        if claims is not None:
            transfers = {
                (event["region"], event["country"], event["previous"]): event["minute"]
                for event in state.globals.get("sp2_political_events", ())
                if event["kind"] == "territory"
            } if feed else {}
            visible = claims.filter((pl.col("holder_id") == player) | (pl.col("owner_id") == player))
            for claim in visible.sort(["started_at", "region_id"], descending=[True, False]).iter_rows(named=True):
                region = claim["region_id"]
                holder = claim["holder_id"]
                status = claim["status"]
                if (
                    status == "complete" and transfers
                    and transfers.get((region, holder, claim["owner_id"]), -1) > claim["complete_after"]
                ):
                    continue
                subject = {"pending": "Annexation started", "complete": "Annexed", "cancelled": "Annexation cancelled"}
                name = state.globals.get("sp2_region_labels", {}).get(str(region)) or f"Region #{region}"
                message = f"{name} / {country_label(state, holder)}"
                if status == "pending":
                    minute = state.time.total_minutes + state.globals.get("sp2_pending_minutes", 0)
                    left = max(0, (claim["complete_after"] - minute + 1439) // 1440)
                    message += f" / {left} days left" if left else " / awaiting settlement"
                notices.append(_Notice(
                    f"annex.{region}.{claim['started_at']}.{status}", "political", subject[status],
                    message, region=region, country=holder,
                ))
        responses = state.tables.get("sp2_response_history")
        required = {
            "sequence",
            "game_minute",
            "player_country",
            "responder_country",
            "kind",
            "proposal_id",
            "outcome",
        }
        if responses is not None and required.issubset(responses.columns):
            for row in reversed(
                responses.filter(pl.col("player_country") == player).to_dicts()
            ):
                if row["kind"] == "war":
                    if (row["proposal_id"], row["outcome"]) in public:
                        continue
                    status = {
                        "settled": "Peace concluded", "offer": "Peace offered",
                        "continue": "Peace withdrawn", "joined_defense": "Joined the defense",
                        "declared": "War declared against us",
                    }
                    if row["outcome"] in status:
                        when = GAME_EPOCH + timedelta(minutes=row["game_minute"])
                        notices.append(_Notice(
                            f"response.{row['sequence']}", "military", status[row["outcome"]],
                            f"War #{row['proposal_id']} / {country_label(state, row['responder_country'])}"
                            f" / {when:%Y-%m-%d %H:%M}",
                        ))
                    continue
                if row["kind"] == "treaty" and row["outcome"] == "withdraw":
                    member = country_label(state, row["responder_country"])
                    name = row.get("proposal_name") or f"Treaty #{row['proposal_id']}"
                    when = GAME_EPOCH + timedelta(minutes=row["game_minute"])
                    notices.append(_Notice(
                        f"response.{row['sequence']}", "political", f"{member} left the treaty",
                        f"{name} / {when:%Y-%m-%d %H:%M}",
                    ))
                    continue
                if row["kind"] not in ("trade", "treaty") or row["outcome"] not in (
                    "accept",
                    "reject",
                ):
                    continue
                label = "Trade" if row["kind"] == "trade" else "Treaty"
                response = "accepted" if row["outcome"] == "accept" else "rejected"
                respondent = country_label(state, row["responder_country"])
                reason = _REFUSAL_TEXT.get(row.get("refusal")) if row["outcome"] == "reject" else None
                description = f"{respondent} / {reason}" if reason else respondent
                if row.get("proposal_name"):
                    description += f" / {row['proposal_name']}"
                notices.append(
                    _Notice(
                        f"response.{row['sequence']}",
                        "economic" if row["kind"] == "trade" else "political",
                        f"{label} #{row['proposal_id']} {response}",
                        f"{description} - day {row['game_minute'] / 1440:.2f}",
                    )
                )
        history = state.tables.get("sp2_election_history")
        required = {
            "country_id",
            "simulation_day",
            "previous_leader",
            "resulting_leader",
        }
        if not feed and history is not None and required.issubset(history.columns):
            for row in reversed(
                history.filter(pl.col("country_id") == player).to_dicts()
            ):
                notices.append(
                    _Notice(
                        f"election.{player}.{row['simulation_day']}",
                        "political",
                        "Election result",
                        f"Day {row['simulation_day']:.2f}: leader party {row['previous_leader']} to {row['resulting_leader']}",
                    )
                )
    for result in reversed(state.journal.command_results):
        if result.get("actor_id") != context.net_client.player_id:
            continue
        action = str(result.get("action_type"))
        category, title = _ACTIONS.get(action, ("general", action))
        status = str(result.get("status"))
        detail = result.get("message") or result.get("code")
        # DomesticAction also carries economic edits with no public report.
        martial_law = action == "DomesticAction" and detail in MARTIAL_LAW_REPORTS.values()
        domestic = action in ("DomesticAction", "InternalLawsAction")
        if feed and domestic and status == "executed" and detail == "Unchanged":
            continue
        party = domestic and detail == "Party status applied"
        policies = domestic and detail == "Internal policies applied"
        border = (
            action == "DomesticAction" and detail in BORDER_REPORTS.values()
            or action == "InternalLawsAction" and detail == "Border policy applied"
        )
        if martial_law:
            category, title = "political", "Martial law"
        elif border:
            category, title = "political", "Migration"
        elif party:
            category, title = "political", "Political party"
        elif policies:
            category, title = "political", "Internal laws"
        if (
            feed and status == "executed" and (action == "CapitalAction" or martial_law or border or party or policies)
            and state.globals.get("sp2_political_events")
        ):
            continue
        notices.append(
            _Notice(
                f"command.{result['command_id']}",
                category,
                f"{title} #{result['sequence']}",
                f"{status} / {detail}" if detail else status,
            )
        )
        if len(notices) >= 100:
            break
    return notices


class MailPanel:
    """SDK sp2_mail_window.cpp:86–116 routes View and Delete per row."""

    def __init__(
        self, inspect_invitation: Callable[[int], None] | None = None,
        inspect_trade: Callable[[int], None] | None = None,
        inspect_ready: Callable[[int], None] | None = None,
    ) -> None:
        self._inspect_invitation = inspect_invitation
        self._inspect_trade = inspect_trade
        self._inspect_ready = inspect_ready
        self._incident: str | None = None
        self._dismissed: set[str] = set()

    def _row(
        self, state: Snapshot, context: Frame, item: _Notice, row: LayoutSlots
    ) -> None:
        identity = f"mail.item.{item.key}"
        text = f"{item.subject} — {item.message}"
        row.text("txtMail", text, tooltip=text, test_id=identity + ".subject")
        if item.incident is not None:
            if row.button("btnView", "VIEW", identity + ".view"):
                self._incident = item.key
                self._dismissed.add(item.key)
        elif item.treaty_id is not None or item.offer_id is not None or item.cell_id is not None:
            # The details window owns the response. Viewing and deleting are local.
            if item.cell_id is not None:
                inspect, ident, panel = self._inspect_ready, item.cell_id, "COVERT_OPS"
            elif item.treaty_id is not None:
                inspect, ident, panel = self._inspect_invitation, item.treaty_id, "TREATIES"
            else:
                inspect, ident, panel = self._inspect_trade, item.offer_id, "TRADE"
            if inspect and ident is not None and row.button("btnView", "VIEW", f"mail.{item.key}.view"):
                inspect(ident)
                context.select_target(str(state.globals["sp2_player_country_id"]), True)
                context.open_panel(panel)
                self._dismissed.add(item.key)
        elif context.show_message and row.button(
            "btnView", "VIEW", identity + ".view"
        ):
            context.show_message(item.subject, item.message)
            self._dismissed.add(item.key)
        if row.button("btnDelete", "DELETE", identity + ".delete"):
            self._dismissed.add(item.key)

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        width = ui.viewport_width()
        with ui.window(
            "MAIL",
            x=int(max(0, min((width - 689) / 2 + 190, width - 489))),
            y=int(max(0, ui.viewport_height() - 409)),
            w=489,
            h=219,
            test_id="mail.panel",
            layout_template="Mail_Window",
            closable=False,
            # Mail_Window has only frmInner. Its list starts seven pixels from the top.
            frameless=True,
        ) as opened:
            if not opened:
                self._incident = None
                return False
            root = "Mail_Window/frmInner"
            notices = _notices(state, context)
            self._dismissed.intersection_update(item.key for item in notices)
            items = [item for item in notices if item.key not in self._dismissed]
            ui.row_list(
                f"{root}/lstMail",
                "lstMailItem",
                tuple(item.key for item in items),
                lambda i, row: self._row(state, context, items[i], row),
            )
            if ui.slots(root).button(
                "btnDeleteAll", "DELETE ALL", "mail.delete_all", enabled=bool(items)
            ):
                self._dismissed.update(item.key for item in items)
                self._incident = None
                return False
        if self._incident:
            letter = next((item.incident for item in notices if item.key == self._incident), None)
            if letter and received_outcome(state, context, letter):
                return True
            self._incident = None
        return not items or any(item.key not in self._dismissed for item in items)


_FILTERS = (
    ("political", "togFilterPolitic", "\uf19c", (0.35, 0.7, 1.0, 1.0)),
    ("economic", "togFilterEconomic", "\uf81d", (0.3, 0.95, 0.6, 1.0)),
    ("military", "togFilterMilitary", "\ue54b", (1.0, 0.4, 0.4, 1.0)),
    ("demographic", "togFilterDemographic", "\uf0c0", (0.9, 0.7, 0.0, 1.0)),
)


# Local dialogs.layout lstEventLogItem inherits its flag and code from frmCountrySmall.
_EVENT_ROW = RowLayout(
    "lstEventLogItem", 432, 16, (
        RowSlot("picIcon", 1, 2, 13, 12),
        RowSlot("txtEvent", 62, 0, 369, 16),
        RowSlot("frmCountry", 15, 0, 52, 16),
        RowSlot("frmCountry/txtCode", 40, 2, 25, 13),
        RowSlot("frmCountry/picFlag", 17, 2, 22, 13),
    ),
)
_EVENT_ICONS = {category: (icon, color) for category, _, icon, color in _FILTERS}


def _election_reports(state: Snapshot) -> list[tuple[int, _Notice]]:
    history = state.tables.get("sp2_election_history")
    if history is None or not {"country_id", "simulation_day", "resulting_leader"} <= set(history.columns):
        return []
    labels = state.globals.get("sp2_party_labels", {})
    reports = []
    # History retains eight cycles per country, in country order.
    latest = history.sort("simulation_day", "country_id").tail(NEWS_LIMIT)
    for row in latest.iter_rows(named=True):
        country, day = row["country_id"], row["simulation_day"]
        minute = round(day * 1440)
        when = GAME_EPOCH + timedelta(minutes=minute)
        party = labels.get(str(row.get("winner_name_id"))) or f"Party #{row['resulting_leader']}"
        lon, lat = row.get("capital_longitude"), row.get("capital_latitude")
        reports.append((minute, _Notice(
            f"election.{country}.{day}", "political", f"{when:%Y-%m-%d}",
            f"{party} elected", country=country,
            position=(lon, lat) if lon is not None and lat is not None else None,
        )))
    return reports


def _political_reports(state: Snapshot) -> list[tuple[int, _Notice]]:
    reports = []
    for event in reversed(state.globals.get("sp2_political_events", ())):
        minute, kind = event["minute"], event["kind"]
        when = GAME_EPOCH + timedelta(minutes=minute)
        message = f"{when:%Y-%m-%d %H:%M}"
        if kind == "territory":
            region = event["region"]
            place = state.globals.get("sp2_region_labels", {}).get(str(region)) or f"Region #{region}"
            previous = country_label(state, event["previous"])
            reports.append((minute, _Notice(
                f"territory.{event['sequence']}", "political", "Territory acquired",
                f"{place} / from {previous} / {when:%Y-%m-%d}",
                region=region, country=event["country"],
            )))
            continue
        if kind == "capital":
            old, new = event["previous"], event["capital"]
            origin = capital_label(state, {"capital_id": old})
            destination = capital_label(state, {"capital_id": new})
            if new == REGION_CAPITAL:
                subject = "Capital lost"
                place = origin
            elif old == REGION_CAPITAL:
                subject = "Capital restored"
                place = destination
            else:
                subject = "Capital moved"
                place = f"{origin} → {destination}"
            message = f"{place} / {when:%Y-%m-%d}"
        elif kind in MARTIAL_LAW_REPORTS:
            subject = MARTIAL_LAW_REPORTS[kind]
        elif kind in BORDER_REPORTS:
            subject = BORDER_REPORTS[kind]
        elif kind == "policy":
            field, new = event["field"], event["new"]
            if field in ("language", "religion"):
                label = state.globals.get(f"sp2_{field}_labels", {}).get(str(event["key"]))
                subject = f"{field.title()} / {label or '#' + str(event['key'])}"
                message = f"{event['old'].title()} → {new.title()} / {when:%Y-%m-%d}"
            elif field in LAW_LABELS:
                status = "legalized" if new else "prohibited"
                if field == "number_of_children":
                    status = "unlimited" if new else "limited"
                subject = f"{LAW_LABELS[field]} {status}"
            else:
                continue
        elif kind in ("party_banned", "party_legal"):
            subject = "Party prohibited" if kind == "party_banned" else "Party legalized"
            label = state.globals.get("sp2_party_labels", {}).get(str(event["name_id"]))
            message = f"{label or 'Party #' + str(event['party'])} / {when:%Y-%m-%d}"
        else:
            continue
        point = event["position"]
        reports.append((minute, _Notice(
            f"constitution.{event['sequence']}", "political", subject, message,
            country=event["country"], position=(point[0], point[1]) if point is not None else None,
        )))
    return reports


def _regional_reports(state: Snapshot) -> list[_Notice]:
    reports = _political_reports(state) + _election_reports(state)
    labels = state.globals.get("sp2_region_labels", {})
    for event in reversed(state.globals.get("sp2_cell_events", ())):
        when = GAME_EPOCH + timedelta(minutes=event["minute"])
        status = "succeeded" if event["succeeded"] else "failed"
        other = event["other"]
        detail = ""
        if other:
            prefix = "Attributed to" if event["succeeded"] else "By"
            detail = f"{prefix} {country_label(state, other)} / "
        position = event["position"]
        reports.append((event["minute"], _Notice(
            f"operation.{event['sequence']}", "political", f"{mission_label(event)} {status}",
            f"{detail}{when:%Y-%m-%d %H:%M}", country=event["country"],
            position=(position[0], position[1]) if position is not None else None,
        )))
    for event in reversed(state.globals.get("sp2_war_events", ())):
        when = GAME_EPOCH + timedelta(minutes=event["minute"])
        other = country_label(state, event["other"])
        position = event["position"]
        reports.append((event["minute"], _Notice(
            f"war.{event['sequence']}", "military",
            "Ceasefire" if event["kind"] == "settled" else "War declared",
            f"{other} / {when:%Y-%m-%d %H:%M}", country=event["country"],
            position=(position[0], position[1]) if position is not None else None,
        )))
    for change in reversed(state.globals.get("sp2_control_events", ())):
        region = change["region"]
        place = labels.get(str(region)) or f"#{region}"
        restored = change["country"] == change["owner"]
        when = GAME_EPOCH + timedelta(minutes=change["minute"])
        reports.append((change["minute"], _Notice(
            f"control.{change['sequence']}", "military",
            "Control restored" if restored else "Control taken",
            f"{place} / {when:%Y-%m-%d}", region=region, country=change["country"],
        )))
    for event in reversed(state.globals.get("sp2_economic_events", ())):
        region = event["region"]
        place = labels.get(str(region)) or f"#{region}"
        reports.append((event["hour"] * 60, _Notice(
            f"economy.{event['hour']}.{region}",
            "economic",
            event["event"].replace("_", " ").capitalize(),
            f"{place} / day {event['hour'] / 24:.2f}",
            region=region,
            country=event["country"],
        )))
    reports.sort(key=lambda entry: entry[0], reverse=True)
    return [item for _, item in reports]


def _feed(state: Snapshot, context: Frame, hidden: set[str]) -> list[_Notice]:
    # GEventLogWindow::AddEvent keeps the newest 50 records of each sphere.
    counts = dict.fromkeys(_EVENT_ICONS, 0)
    items = []
    personal = _notices(state, context, feed=True)
    # Reserve category space for live decisions without reordering dated news.
    reserved = Counter(
        item.category for item in personal if item.key.startswith(("treaty.", "embargo."))
    )
    for item in _regional_reports(state):
        used = counts.get(item.category, NEWS_LIMIT) + reserved[item.category]
        if item.category not in hidden and used < NEWS_LIMIT:
            counts[item.category] += 1
            items.append(item)
    for item in personal:
        if item.category in hidden or counts.get(item.category, NEWS_LIMIT) >= NEWS_LIMIT:
            continue
        counts[item.category] += 1
        items.append(item)
    return items


class NewsPanel:
    def __init__(self) -> None:
        self._hidden: set[str] = set()
        self._selected: str | None = None

    def _row(self, state: Snapshot, context: Frame, item: _Notice, row: LayoutSlots) -> None:
        icon, color = _EVENT_ICONS[item.category]
        row.text_at("picIcon", icon, color=color, font_size=10, max_width=16)
        if item.country is not None:
            label = country_label(state, item.country)
            code = label.rpartition(" (")[2].rstrip(")") or str(item.country)
            context.ui.image_at(f"{_EVENT_ROW.name}/frmCountry/picFlag", str(item.country))
            row.text("frmCountry/txtCode", code, tooltip=label)
        text = f"{item.subject} — {item.message}"
        key = "news.item." + item.key
        if row.hitbox("txtEvent", key, tooltip=text if len(text) > 51 else None):
            self._selected = item.key
        row.text("txtEvent", text, color=_BLUE if item.key == self._selected else None)

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "EVENT FEED",
            x=int(max(0, (ui.viewport_width() - 488) / 2)),
            y=int(max(0, (ui.viewport_height() - 199) / 2)),
            w=488,
            h=199,
            closable=False,
            test_id="news.panel",
            layout_template="Event_Log",
            # The list and first filter start at y=7. A native title bar
            # would clip both controls on this titleless layout window.
            frameless=True,
        ) as opened:
            if not opened:
                return False
            root = "Event_Log/frmInner"
            slots = ui.slots(root)
            for category, slot, icon, color in _FILTERS:
                changed, enabled = slots.toggle(
                    slot,
                    category not in self._hidden,
                    f"news.filter.{category}",
                    icon=icon,
                    color=color,
                    tooltip=f"{category.title()} events",
                )
                if changed:
                    if enabled:
                        self._hidden.discard(category)
                    else:
                        self._hidden.add(category)
            items = _feed(state, context, self._hidden)
            ui.row_list(
                f"{root}/lstEvents",
                _EVENT_ROW,
                tuple(item.key for item in items),
                lambda index, row: self._row(state, context, items[index], row),
            )
            selected = next((item for item in items if item.key == self._selected), None)
            point = None
            if selected is None:
                self._selected = None
            elif selected.position is not None:
                lon, lat = selected.position
                point = (lon + 180) / 360, (90 - lat) / 180
            elif selected.region is not None:
                point = map_point(state, region=selected.region)
            # SDK sp2_event_log_window.cpp:118–160 moves only the camera.
            if slots.button(
                "btnGoto",
                "\uf601",
                "news.goto",
                enabled=point is not None,
                tooltip="Go to event" if point is not None else "Select an event with a location",
            ) and point is not None:
                context.focus_point(*point)
            return True


class HistoryPanel:
    """SDK 1.5.7 sp2_history_window.cpp uses a 300-sample player graph."""

    def __init__(self) -> None:
        self._field = "population"

    def _format(self, value: float) -> str:
        unit = INDICATORS[self._field][1]
        if unit == "percent":
            return f"{value:.1%}"
        if unit == "money":
            return compact_amount(value)
        return f"{value:,.0f}"

    def render(self, state: Snapshot, context: Frame) -> bool:
        ui = context.ui
        with ui.window(
            "HISTORY###HistoryPanel",
            x=int(min(900, max(0, ui.viewport_width() - 530))),
            y=int(min(90, max(0, ui.viewport_height() - 311))),
            w=530,
            h=311,
            test_id="history.panel",
            layout_template="History_Window",
        ) as opened:
            if not opened:
                return False
            root = "History_Window/frmInner/frmHistory"
            player = state.globals.get("sp2_player_country_id")
            history = state.tables.get(TABLE)
            today = state.time.total_minutes // 1440
            start = today - 299
            points = ()
            if history is not None and type(player) is int:
                observed = history.filter(
                    (pl.col("country_id") == player)
                    & pl.col("day").is_between(start, today)
                )
                fields = [
                    key
                    for key in INDICATORS
                    if key in observed and observed[key].count()
                ]
                if fields:
                    if self._field not in fields:
                        self._field = fields[0]
                    _, index = ui.slots(root).combo_at(
                        "cboDisplay",
                        "##history_indicator",
                        fields.index(self._field),
                        tuple(INDICATORS[key][0] for key in fields),
                        "history.indicator",
                    )
                    self._field = fields[index]
                    points = tuple(
                        observed.select("day", self._field).drop_nulls().iter_rows()
                    )
            graph = ui.slots(f"{root}/frmGraph")
            values = [value for _, value in points]
            for index, limit in enumerate((min, max)):
                graph.text(
                    f"txtV{index}",
                    self._format(limit(values)) if values else "—",
                    test_id=f"history.axis.{('min', 'max')[index]}",
                )
            for i in range(6):
                date = GAME_EPOCH + timedelta(
                    days=start + round((today - start) * i / 5)
                )
                graph.text(
                    f"txtH{i}", date.strftime("%d/%m"), test_id=f"history.axis.time.{i}"
                )
            ui.trend(
                f"{root}/frmGraph/Container",
                points,
                start,
                today,
                step=False,
                test_id="history.chart",
            )
            return True
