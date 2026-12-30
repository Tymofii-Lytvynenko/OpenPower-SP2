"""Production expansion survives an actual save and subsequent settlement."""

from math import fsum
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.production_increase import ProductionIncreaseAction
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_expansion_replays_after_save(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    resources = live.state.tables["sp2_country_resources"].filter(pl.col("id") == 1)
    output = resources["cereals_export_desired"].item()
    assert output > 0
    order = ProductionIncreaseAction(PLAYER, 1, "cereals", 5, output)
    assert live.execute(order).accepted
    ledger = live.state.tables["sp2_country_resources"].sort("id")
    for resource in SP2_RESOURCE_PREFIXES:
        amounts = ledger[resource + "_export_desired"].to_list()
        # Compare the fixed country-order accumulation to a compensated sum.
        # Save/restore comparisons below require exact equality.
        total = fsum(amounts)
        assert ledger[resource + "_market_share"].to_list() == pytest.approx(
            [amount / (total + 1) for amount in amounts], rel=5e-15, abs=0.0
        )
    actor = ledger.filter(pl.col("id") == 1).row(0, named=True)
    country = live.state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    assert actor["cereals_export_desired"] > output
    # The country ledger accumulates in sector order. Python's compensated
    # sum may differ by one unit in the last place.
    supply = demand = 0.0
    for key in SP2_RESOURCE_PREFIXES:
        supply += actor[key + "_export_desired"]
        demand += actor[key + "_import_desired"]
    assert country["gdp_value_base"] == supply
    assert country["resource_demand_total"] == demand
    assert country["gdp_value"] == max(0, country["gdp_value_base"] + 0.5 * country["economic_activity"])
    for key in SP2_RESOURCE_PREFIXES:
        if not actor[key + "_gvt_ctrl"] or actor[key + "_meet_consumption"]:
            net = actor[key + "_export_desired"] - actor[key + "_import_desired"]
            assert actor[key + "_export_order"] == max(0.0, net)
            assert actor[key + "_import_order"] == max(0.0, -net)
        assert actor[key + "_import"] == resources[key + "_import"].item()
        assert actor[key + "_export"] == resources[key + "_export"].item()
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSaveGame(PLAYER, "expanded")).accepted
    restored = start(SessionRequest(tmp_path, "expanded", PLAYER, None), services)
    for name, table in live.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    assert not restored.execute(order).accepted
    for branch in (live, restored):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(16):
        live.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
    assert live.state.time == restored.state.time
    assert live.state.tables.keys() == restored.state.tables.keys()
    for name, table in live.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    print("Production replay", len(live.state.tables), "tables, 27 sectors, 16 days")
