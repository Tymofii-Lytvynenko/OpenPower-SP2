"""Native region exchange, replayed ownership and a fresh player proposal."""

import polars as pl
from native_news import inspect_report


def _check_owners(win, require, expected):
    tables = win.session.state.tables
    current = tables["sp2_territories"].sort("id").select("id", "country_id", "military_owner_id")
    require(current.equals(expected), "territorial control mismatch")


def exercise_regions(probe, win, require, load, leave):
    yield from load("invitation", "regions")
    state = win.session.state
    original = state.tables["sp2_territories"].sort("id").select("id", "country_id", "military_owner_id")
    countries = state.tables["sp2_countries"].clone()
    initial = len(state.journal.command_results)
    yield from probe.dispatch("hud.mail")
    yield from probe.wait_control(win, "mail.trade.1.view")
    yield from probe.dispatch("mail.trade.1.view")
    yield from probe.wait_control(win, "trade.deal.1.accept")
    yield from probe.capture_panel(win, "REGION_REVIEW")
    require(len(win.session.state.journal.command_results) == initial, "review sent a command")
    yield from probe.request(win, "trade.deal.1.accept", "TradeAction")
    expected = original.with_columns(
        pl.when(pl.col("id") == 50).then(1).when(pl.col("id") == 2).then(2)
        .otherwise(pl.col(field)).cast(original.schema[field]).alias(field)
        for field in ("country_id", "military_owner_id")
    )
    _check_owners(win, require, expected)
    saved = {name: win.session.state.tables[name].clone() for name in (
        "sp2_countries", "sp2_territories", "sp2_trade_offers", "sp2_country_resources",
    )}
    changed = saved["sp2_countries"]
    require(saved["sp2_trade_offers"]["status"].item() == "accepted", "offer did not settle")
    require(countries["available_money"].equals(changed["available_money"]), "region price transferred as cash")
    require(countries["population"].sum() == changed["population"].sum(), "population changed")
    events = win.session.state.globals["sp2_political_events"]
    transfers = [event for event in events if event["kind"] == "territory"]
    require(
        [(e["region"], e["previous"], e["country"]) for e in transfers] == [(2, 1, 2), (50, 2, 1)],
        transfers,
    )
    yield from probe.request(win, "regions.save", "ActionSaveGame", key="f3")
    yield from leave("regions")
    yield from load("quick", "regions.restored")
    for name, table in saved.items():
        require(table.equals(win.session.state.tables[name]), ("exchange changed on restore", name))
    print("EXCHANGE RESTORED", tuple(saved), flush=True)
    state = win.session.state
    require(state.globals["sp2_political_events"] == events, "political handovers changed on restore")
    for event in transfers:
        region = event["region"]
        lon, lat = state.tables["sp2_regions"].filter(pl.col("id") == region).select(
            "longitude", "latitude",
        ).row(0)
        yield from inspect_report(
            probe, win, require, f"news.item.territory.{event['sequence']}", "political",
            f"TRANSFER_{region}", lon, lat,
        )
    win.current_view.ui.open_panel("TRADE")
    yield from probe.wait_control(win, "trade.asset_category")
    yield from probe.dispatch("trade.asset_category")
    yield from probe.wait_control(win, "trade.category.regions")
    yield from probe.dispatch("trade.category.regions")
    for side in ("offer", "request"):
        key = f"trade.{side}.add_region"
        yield from probe.wait_control(win, key)
        yield from probe.dispatch(key)
    yield from probe.wait_control(win, "trade.send")
    yield from probe.capture_panel(win, "REGION_DRAFT")
    yield from probe.request(win, "trade.send", "TradeAction")
    offer = win.session.state.tables["sp2_trade_offers"].row(-1, named=True)
    require((offer["give_cash"], offer["request_cash"]) == (0, 0), offer)
    require((offer["proposer"], offer["recipient"], offer["status"]) == (1, 2, "pending"), offer)
    require((offer["give_regions"], offer["request_regions"]) == ([3], [2]), offer)
    _check_owners(win, require, expected)
    print("EXCHANGE PENDING", offer, flush=True)
