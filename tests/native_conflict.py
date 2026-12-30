"""Open the declaration notice and answer only the player's own war."""

import time

import polars as pl
from native_news import inspect_report


def _public_news(probe, win, require):
    state = win.session.state
    reports = state.globals["sp2_war_events"]
    require(len(reports) == 3, reports)
    report, = [r for r in reports if (r["country"], r["other"]) == (184, 84)]
    key = f"news.item.war.{report['sequence']}"
    country = state.tables["sp2_countries"].filter(pl.col("id") == 184)
    capital = state.tables["sp2_cities"].filter(pl.col("id") == country["capital_id"].item())
    lon, lat = capital.select("longitude", "latitude").row(0)
    require(tuple(report["position"]) == (lon, lat), report)
    yield from inspect_report(probe, win, require, key, "military", "WAR", lon, lat)
    print("PUBLIC WAR NEWS", len(reports), "events, focus", report["country"], flush=True)


def exercise_declaration(probe, win, change, require):
    def wars():
        return win.session.state.tables["sp2_wars"]

    def targeted():
        return wars().filter(pl.col("master_defending") == 131)

    state = win.session.state
    require(state.time.is_paused and targeted().is_empty(), "expected pre-declaration save")
    require(state.globals["sp2_player_country_id"] == 131, "unexpected player")
    require("ai_fiscal_131" not in state.globals["sp2_controllers"], "player adviser")
    yield from change("declaration.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 45
    while targeted().is_empty():
        require(time.monotonic() < deadline, "missing declaration")
        yield
    yield from change("declaration.pause", "clock.toggle", "ActionSetPaused")
    state = win.session.state
    current, = targeted().iter_rows(named=True)
    require(current["master_attacking"] == 81 and current["defender_wants_peace"], current)
    ident = current["war_id"]
    entry = state.tables["sp2_response_history"].filter(
        pl.col("kind") == "war", pl.col("proposal_id") == ident, pl.col("outcome") == "declared",
    )
    require(entry.height == 1 and entry["responder_country"].item() == 81, "missing personal notice")
    count = len(state.journal.command_results)
    before = wars().clone()
    yield from _public_news(probe, win, require)
    yield from probe.dispatch("hud.mail")
    key = f"mail.item.response.{entry['sequence'].item()}.view"
    yield from probe.wait_control(win, key)
    yield from probe.capture_panel(win, "DECLARATION_MAIL")
    yield from probe.dispatch("declaration.mail.view", op="click", target=key)
    yield from probe.wait_control(win, "generic_message.ok")
    yield from probe.capture_panel(win, "DECLARATION_MESSAGE")
    yield from probe.dispatch("generic_message.ok")
    yield from probe.dispatch("hud.mail")
    yield from probe.wait_control(win, "hud.panel.mil")
    yield from probe.dispatch("hud.panel.mil")
    yield from probe.wait_control(win, "military.open_war_list")
    yield from probe.dispatch("military.open_war_list")
    key = f"war_list.select.{ident}"
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.wait_control(win, "war_list.defender.war")
    require(before.equals(wars()) and len(win.session.state.journal.command_results) == count, "inspection mutated state")
    yield from probe.request(win, "war_list.defender.war", "SP2MilitaryAction")
    yield from probe.wait_control(win, "war_list.defender.peace")
    require(len(win.session.state.journal.command_results) == count + 1, "expected one war order")
    expected = before.with_columns(
        pl.when(pl.col("war_id") == ident).then(False).otherwise(pl.col("defender_wants_peace")).alias("defender_wants_peace")
    )
    require(wars().equals(expected), "a different position changed")
    yield from probe.capture_panel(win, "DECLARATION_POSITION")
    print("DECLARATION", ident, "player 131, one reply", flush=True)
