"""Real Free Play resource orders across the first two market clearings."""

from ctypes import c_float
from pathlib import Path

import polars as pl
import pytest
from sp2.economy_orders import ResourcePolicyAction
from sp2.funding import WEIGHTS
from sp2.interactive import start
from sp2.systems import sp2_market_system as market
from sp2.treasury import DEBT_INTEREST_RATE
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _check_plan(countries, source, result):
    budget = {row["id"]: row for row in countries.iter_rows(named=True)}
    planned = capped = 0
    for old, new in zip(source.iter_rows(named=True), result.iter_rows(named=True), strict=True):
        assert old["id"] == new["id"]
        row = budget[old["id"]]
        sectors = [k for k in market.SP2_RESOURCE_PREFIXES if old[k + "_gvt_ctrl"]]
        if not sectors or old["id"] == 13:
            assert old == new
            continue
        planned += 1
        net = {k: old[k + "_export_desired"] - old[k + "_import_desired"] for k in sectors}
        income = sum(row["budget_revenue_" + k] for k in ("tax", "imf", "tourism"))
        expenses = sum(row["budget_expense_" + k] for k in ("unit_upkeep", "security", "diplomacy", "corruption"))
        expenses += sum(row["resource_demand_total"] * 0.15 * weight * row[k] for k, weight in WEIGHTS.items())
        expenses += max(0, -row["available_money"]) * DEBT_INTEREST_RATE
        for key, balance in net.items():
            assert new[key + "_meet_consumption"] is False
            assert new[key + "_export_order"] == max(0, balance)
            income += max(0, balance)
        for key, balance in net.items():
            amount = min(max(0, -balance), max(0, income - expenses))
            assert new[key + "_import_order"] == pytest.approx(amount, rel=1e-12, abs=0.0001)
            capped += amount < -balance
            expenses += amount
    assert planned and capped
    print("Public orders", planned, "countries,", capped, "limited imports", flush=True)


def test_player_orders_and_managed_markets_across_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "13"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    supplied = 12_345_678.0
    policy = ResourcePolicyAction(PLAYER, 13, (
        ("cereals_meet_consumption", False),
        ("cereals_export_order", 0.0),
        ("cereals_import_order", supplied),
    ))
    assert game.execute(policy).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(15):
        game.advance(0.6)
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "orders")).accepted
    resumed = start(SessionRequest(tmp_path, "orders", PLAYER, None), services)
    for branch in (game, resumed):
        assert branch.state.time.is_paused
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted

    original = market.public_orders
    observations = []

    def observe(state, resources, prefixes):
        result = original(state, resources, prefixes)
        if state is game.state:
            _check_plan(state.tables["sp2_countries"], resources, result)
            observations.append(result)
        return result

    monkeypatch.setattr(market, "public_orders", observe)
    for _ in range(18):
        game.advance(0.6)
        for _ in range(6):
            resumed.advance(0.1)
        assert game.state.time == resumed.state.time
        assert game.state.tables.keys() == resumed.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.equals(resumed.state.tables[name]), name
        assert game.state.globals["sp2_controllers"] == resumed.state.globals["sp2_controllers"]
    assert len(observations) == 2
    resources = game.state.tables["sp2_country_resources"]
    assert resources.filter(pl.col("id") == 13)["cereals_import_order"].item() == supplied
    assert "ai_fiscal_13" not in game.state.globals["sp2_controller_countries"]
    assert game.state.globals["sp2_player_country_id"] == 13
    print("Manual order preserved,", len(game.state.tables), "tables matched daily")


def test_bahamas_private_request_at_clearing_and_after_country_turn(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "12"), services)

    def cereals():
        return game.state.tables["sp2_country_resources"].filter(pl.col("id") == 12).row(0, named=True)

    original = cereals()
    rate = original["cereals_taxes"] + 0.01
    assert game.execute(ResourcePolicyAction(PLAYER, 12, (("cereals_taxes", rate),))).accepted
    clear = market.SP2MarketSystem.update
    fills = []

    def observe(system, state, dt):
        clear(system, state, dt)
        if state.globals.get("sp2_global_cycles_elapsed_days"):
            fills.append(cereals())

    monkeypatch.setattr(market.SP2MarketSystem, "update", observe)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(20):
        game.advance(0.6)
    fill, = fills
    request = fill["cereals_import_desired"] - fill["cereals_export_desired"]
    assert request != original["cereals_import_order"]
    assert request == fill["cereals_import_order"] == fill["cereals_import_gross"]
    assert fill["cereals_import"] == pytest.approx(request * (1 - c_float(rate).value), abs=0.01)
    latest = cereals()
    assert latest["cereals_import_order"] != request
    assert latest["cereals_import_order"] == latest["cereals_import_desired"] - latest["cereals_export_desired"]
    assert latest["cereals_import_gross"] == request
    assert latest["cereals_import"] == fill["cereals_import"]
    print("Bahamas request at clearing, credit, day 20 request", request, fill["cereals_import"], latest["cereals_import_order"])
