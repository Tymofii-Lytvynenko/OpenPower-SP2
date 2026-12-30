"""Server-side economic updates from SDK 1.5.7 sp2_economic_event_handler.cpp."""

from dataclasses import dataclass
from math import isfinite

import polars as pl
from sp2.authority import authorized, foreign_principal, known_country
from sp2.domestic import DomesticResult
from sp2.production_increase import ProductionIncreaseAction, increase_production
from sp2.response_history import append_response
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.trade_regions import (
    settle_regions,
    valid_ids,
    validate_regions,
)
from sp2.trade_review import favorable_exchange
from sp2.trade_technology import (
    RESEARCH,
    Technology,
    research_updates,
    valid_technologies,
)
from sp2.transactions import atomic
from sp2.treasury import adjust_balance, balance_field
from src.shared.actions import GameAction
from src.shared.state import GameState


@dataclass
class ResourcePolicyAction(GameAction):
    actor_country_id: int
    changes: tuple[tuple[str, float | bool], ...]


@dataclass
class TradeAction(GameAction):
    actor_country_id: int
    action_type: str
    target_country_id: int = 0
    offer_id: int = 0
    give_cash: float = 0
    request_cash: float = 0
    days: int = 30
    give_regions: tuple[int, ...] = ()
    request_regions: tuple[int, ...] = ()
    give_technologies: tuple[Technology, ...] = ()
    request_technologies: tuple[Technology, ...] = ()


_FLAGS = ("legal", "gvt_ctrl", "meet_consumption")
_AMOUNTS = ("import_order", "export_order")
_FIELDS = {
    f"{p}_{s}": (p, s)
    for p in SP2_RESOURCE_PREFIXES
    for s in (*_FLAGS, *_AMOUNTS, "taxes")
}
_FIELDS["global_tax_mod"] = ("", "global_tax_mod")


def _amount(value, maximum):
    return type(value) in (int, float) and 0 <= value <= maximum and isfinite(value)


def _resources(state: GameState, order: ResourcePolicyAction) -> DomesticResult:
    if not isinstance(order.changes, tuple) or not 1 <= len(order.changes) <= len(
        _FIELDS
    ):
        return DomesticResult(False, "Invalid policy batch")
    tables = {"sp2_country_resources": {}, "sp2_countries": {}}
    selected = {}
    for entry in order.changes:
        if not isinstance(entry, tuple) or len(entry) != 2:
            return DomesticResult(False, "Malformed policy entry")
        field, value = entry
        if not isinstance(field, str) or field not in _FIELDS:
            return DomesticResult(False, "Unsupported resource policy")
        prefix, suffix = _FIELDS[field]
        key = "sp2_country_resources" if prefix else "sp2_countries"
        source = state.tables.get(key)
        if (
            source is None
            or field not in source
            or "id" not in source
            or field in tables[key]
        ):
            return DomesticResult(False, "Duplicate or missing resource field")
        if key not in selected:
            match = source.filter(pl.col("id") == order.actor_country_id)
            if match.height != 1:
                return DomesticResult(False, "Missing or ambiguous resource owner")
            selected[key] = match.row(0, named=True)
        dtype = source.schema[field]
        if suffix in _FLAGS:
            valid = type(value) is bool and dtype == pl.Boolean
        else:
            valid = dtype.is_float() and _amount(
                value, 1e21 if suffix in _AMOUNTS else 1
            )
        if not valid:
            return DomesticResult(False, "Invalid resource policy value")
        tables[key][field] = value

    updates = tables["sp2_country_resources"]
    final = selected.get("sp2_country_resources", {}) | updates
    for field in updates:
        prefix, suffix = _FIELDS[field]
        controlled = final.get(prefix + "_gvt_ctrl")
        if suffix == "taxes" and controlled is not False:
            return DomesticResult(False, "Sector taxes require private management")
        if suffix in (*_AMOUNTS, "meet_consumption") and controlled is not True:
            return DomesticResult(False, "Trade orders require government management")
        if suffix in _AMOUNTS:
            incoming, outgoing = (final.get(prefix + "_" + side) for side in _AMOUNTS)
            if (
                final.get(prefix + "_meet_consumption") is not False
                or not all(_amount(v, 1e21) for v in (incoming, outgoing))
                or incoming
                and outgoing
            ):
                return DomesticResult(False, "Invalid manual trade direction")

    for key, fields in tables.items():
        if fields:
            source = state.tables[key]
            state.update_table(
                key,
                source.with_columns(
                    pl.when(pl.col("id") == order.actor_country_id)
                    .then(pl.lit(value, dtype=source.schema[field]))
                    .otherwise(pl.col(field))
                    .alias(field)
                    for field, value in fields.items()
                ),
            )
    return DomesticResult(True, "Resource policy applied")


def _append_offer(offers: pl.DataFrame | None, row: pl.DataFrame, order: TradeAction) -> pl.DataFrame:
    # Upgrade only the required columns so older cash and territory saves
    # remain readable regardless of which kind of asset was first proposed.
    for kind, dtype, give, request in (
        ("regions", pl.List(pl.Int64), order.give_regions, order.request_regions),
        ("technologies", pl.List(pl.List(pl.Int64)), order.give_technologies, order.request_technologies),
    ):
        if not give and not request and (offers is None or "give_" + kind not in offers):
            continue
        for direction, items in (("give_", give), ("request_", request)):
            column = direction + kind
            values = sorted(map(tuple, items)) if kind == "technologies" else sorted(items)
            row = row.with_columns(pl.lit(values, dtype=dtype).alias(column))
            if offers is not None and column not in offers:
                offers = offers.with_columns(pl.lit([], dtype=dtype).alias(column))
    return row if offers is None else offers.vstack(row.select(offers.columns))


def _trade(state: GameState, order: TradeAction) -> DomesticResult:
    actor = order.actor_country_id
    if not all(
        type(v) is int and 0 <= v < 2**63
        for v in (order.offer_id, order.target_country_id, order.days)
    ) or not all(_amount(v, 2**53 - 1) for v in (order.give_cash, order.request_cash)):
        return DomesticResult(False, "Invalid trade fields")
    if not valid_ids(order.give_regions) or not valid_ids(order.request_regions):
        return DomesticResult(False, "Invalid trade regions")
    if not valid_technologies(order.give_technologies) or not valid_technologies(order.request_technologies):
        return DomesticResult(False, "Invalid trade technologies")
    technologies = bool(order.give_technologies or order.request_technologies)
    key = "sp2_trade_offers"
    offers = state.tables.get(key)
    now = state.time.total_minutes
    countries = state.tables["sp2_countries"]
    balance = balance_field(countries.columns)
    if order.action_type == "propose":
        recipient = order.target_country_id
        if (
            recipient == actor
            or not known_country(state, recipient)
            or order.offer_id
            or not 1 <= order.days <= 365
            or not (order.give_cash or order.request_cash or order.give_regions or order.request_regions or technologies)
            or not balance
        ):
            return DomesticResult(False, "Invalid trade proposal")
        if (
            "activated" in countries
            and not countries.filter(pl.col("id") == recipient)["activated"].item()
        ):
            return DomesticResult(False, "Inactive recipient")
        error = validate_regions(state.tables, actor, recipient, order.give_regions, order.request_regions)
        if error:
            return DomesticResult(False, error)
        if technologies and research_updates(
            state.tables.get(RESEARCH), actor, recipient, order.give_technologies, order.request_technologies,
        ) is None:
            return DomesticResult(False, "Technology level unavailable")
        offer_id = int(offers["offer_id"].max() or 0) + 1 if offers is not None else 1
        row = pl.DataFrame(
            {
                "offer_id": [offer_id],
                "proposer": [actor],
                "recipient": [recipient],
                "give_cash": [float(order.give_cash)],
                "request_cash": [float(order.request_cash)],
                "expires": [now + 1440 * order.days],
                "status": ["pending"],
            }
        )
        regional = bool(order.give_regions or order.request_regions)
        state.update_table(key, _append_offer(offers, row, order))
        return DomesticResult(True, "Trade proposal sent" if regional or technologies else "Cash proposal sent")

    if (
        offers is None
        or not {
            "offer_id",
            "proposer",
            "recipient",
            "give_cash",
            "request_cash",
            "expires",
            "status",
        }.issubset(offers.columns)
        or order.target_country_id
        or order.give_cash
        or order.request_cash
        or order.give_regions
        or order.request_regions
        or technologies
        or order.days != 30
    ):
        return DomesticResult(False, "Unexpected response fields")
    matches = pl.col("offer_id") == order.offer_id
    found = offers.filter(matches)
    if found.height != 1:
        return DomesticResult(False, "Unknown offer")
    row = found.row(0, named=True)
    give, request = row.get("give_regions", ()), row.get("request_regions", ())
    supply, demand = row.get("give_technologies", ()), row.get("request_technologies", ())
    if (
        type(row["proposer"]) is not int
        or type(row["recipient"]) is not int
        or row["proposer"] == row["recipient"]
        or not known_country(state, row["proposer"])
        or not known_country(state, row["recipient"])
        or not all(_amount(row[k], 2**53 - 1) for k in ("give_cash", "request_cash"))
        or not valid_ids(give) or not valid_ids(request)
        or not valid_technologies(supply) or not valid_technologies(demand)
        or not (row["give_cash"] or row["request_cash"] or give or request or supply or demand)
        or type(row["expires"]) is not int
    ):
        return DomesticResult(False, "Malformed offer")
    if row["status"] != "pending" or now >= row["expires"]:
        return DomesticResult(False, "Offer closed")
    source, target = row["proposer"], row["recipient"]
    if actor == source and order.action_type == "withdraw":
        status = "withdrawn"
    elif actor == target and order.action_type in ("accept", "reject"):
        status = "rejected"
        if order.action_type == "accept":
            if not balance:
                return DomesticResult(False, "Missing treasury")
            # A response carries only an ID. Never trust a client-supplied settlement amount.
            net = row["give_cash"] - row["request_cash"]
            for country, delta in ((source, -net), (target, net)):
                account = countries.filter(pl.col("id") == country)
                value = account[balance].item()
                if (
                    value is None
                    or not isfinite(value)
                    or not isfinite(value + delta)
                    or (delta < 0 and value < -delta)
                    or ("activated" in account and not account["activated"].item())
                ):
                    return DomesticResult(False, "Unavailable trade participant")
            updates = research_updates(state.tables.get(RESEARCH), source, target, supply, demand)
            if updates is None:
                return DomesticResult(False, "Technology level unavailable")
            if give or request:
                error = validate_regions(state.tables, source, target, give, request)
                if error:
                    return DomesticResult(False, error)
                try:
                    settle_regions(state, source, target, give, request)
                except ValueError as exc:
                    return DomesticResult(False, str(exc))
            if updates:
                state.update_table(RESEARCH, state.tables[RESEARCH].with_columns(updates))
            if net:
                for country, delta in ((source, -net), (target, net)):
                    adjust_balance(state, country, delta)
            status = "accepted"
    else:
        return DomesticResult(False, "Unauthorized trade response")
    state.update_table(
        key,
        offers.with_columns(
            pl.when(matches)
            .then(pl.lit(status))
            .otherwise(pl.col("status"))
            .alias("status")
        ),
    )
    return DomesticResult(True, status.title())


@atomic
def execute_economy(
    state: GameState, order: ResourcePolicyAction | TradeAction | ProductionIncreaseAction
) -> DomesticResult:
    if not authorized(state, order.player_id, order.actor_country_id):
        return DomesticResult(False, "Unauthorized actor")
    if isinstance(order, ResourcePolicyAction):
        return _resources(state, order)
    if isinstance(order, ProductionIncreaseAction):
        return increase_production(state, order)
    return _trade(state, order)


@atomic
def _execute_foreign_trade_response(state: GameState, order: TradeAction) -> DomesticResult:
    result = execute_economy(state, order)
    if result.accepted:
        append_response(state, player=state.globals["sp2_player_country_id"],
                        responder=order.actor_country_id, kind="trade",
                        proposal=order.offer_id, outcome=order.action_type)
    return result


def review_trade_offers(state: GameState) -> None:
    """Respond to a bounded set of player offers under explicit controller grants."""
    if state.globals.get("sp2_foreign_management") is not True:
        return
    offers = state.tables.get("sp2_trade_offers")
    required = {
        "offer_id",
        "proposer",
        "recipient",
        "give_cash",
        "request_cash",
        "expires",
        "status",
    }
    if offers is None or offers.is_empty() or not required.issubset(offers.columns):
        return
    player = state.globals.get("sp2_player_country_id")
    if not known_country(state, player):
        return
    pending = offers.filter(
        (pl.col("status") == "pending")
        & (pl.col("proposer") == player)
        & (pl.col("expires") > state.time.total_minutes)
    )
    if pending.is_empty():
        return
    # Offers to inactive or unmanaged countries can remain open for a
    # year. They must not occupy every review slot for that whole time.
    principals = {
        recipient: principal
        for recipient in pending["recipient"].unique()
        if (principal := foreign_principal(state, recipient)) is not None
    }
    if not principals:
        return
    eligible = pending.filter(pl.col("recipient").is_in(list(principals)))
    for row in eligible.head(32).iter_rows(named=True):
        recipient, ident = row["recipient"], row["offer_id"]
        if type(ident) is not int:
            continue
        principal = principals[recipient]
        countries = state.tables["sp2_countries"]
        field = balance_field(countries.columns)
        proposer = countries.filter(pl.col("id") == player)
        if field is None:
            continue
        balance = proposer[field].item()
        give, request = row["give_cash"], row["request_cash"]
        if not all(_amount(v, 2**53 - 1) for v in (give, request)):
            continue
        net = give - request
        accept = (
            net > 0
            and type(balance) in (int, float)
            and isfinite(balance)
            and balance >= net
        )
        if any(row.get(key) for key in ("give_regions", "request_regions", "give_technologies", "request_technologies")):
            accept = (net <= 0 or accept) and favorable_exchange(state, row, field)
        _execute_foreign_trade_response(
            state,
            TradeAction(
                player_id=principal,
                actor_country_id=recipient,
                action_type="accept" if accept else "reject",
                offer_id=ident,
            ),
        )
