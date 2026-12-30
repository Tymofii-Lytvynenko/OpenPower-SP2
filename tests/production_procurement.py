"""BYOD foreign procurement with allied and newly authorized builders."""

import math
import os
from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import TREATY_WEAPON_TRADE, SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import (
    foreign_builders,
    iterate_unit_production,
    production_status,
    reserve_group_id,
)
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def prepare(profile: Path):
    if (profile / "sp2").exists():
        raise FileExistsError("Procurement requires an unused test profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "86"), services)
    assert foreign_builders(game.state.tables, 86) == {184}
    assert game.execute(ActionSaveGame(PLAYER, "procurement")).accepted
    return services, game


def prepare_partner(profile: Path):
    if (profile / "sp2").exists():
        raise FileExistsError("Partner procurement requires an unused test profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    assert game.state.globals["sp2_foreign_management"]
    assert 32 in foreign_builders(game.state.tables, 184)
    # US and Canada already share NATO at import. Remove that access through
    # the player command so only a new agreement can authorize this order.
    assert game.execute(SP2DiplomaticAction(PLAYER, "leave_treaty", 184, treaty_id=1)).accepted
    assert 32 not in foreign_builders(game.state.tables, 184)
    invitation = SP2DiplomaticAction(
        PLAYER, "create_treaty", 184, treaty_type=TREATY_WEAPON_TRADE,
        side_a_invitees=(32,), is_private=True,
    )
    assert game.execute(invitation).accepted
    assert 32 not in foreign_builders(game.state.tables, 184)
    assert game.execute(ActionSaveGame(PLAYER, "procurement")).accepted
    return services, game


def test_new_supplier_delivery(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game = prepare_partner(tmp_path)
    order = SP2MilitaryAction(PLAYER, "build_units", 184, 32, design_id=157, qty=1, priority=3)
    assert not game.execute(order).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    game = start(SessionRequest(tmp_path, "procurement", PLAYER, None), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    tables = game.state.tables
    assert tables["sp2_response_history"].select("responder_country", "outcome").rows() == [(32, "accept")]
    assert 32 in foreign_builders(tables, 184)
    print("Builders after acceptance", sorted(foreign_builders(tables, 184)))
    assert game.execute(SP2MilitaryAction(PLAYER, "refuse_foreign_orders", 184)).accepted
    _order_and_restore(tmp_path, services, game, order, 8375000, 1675000)


def test_delivery_after_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services, game = prepare(tmp_path)
    assert game.execute(SP2MilitaryAction(PLAYER, "refuse_foreign_orders", 86)).accepted
    order = SP2MilitaryAction(PLAYER, "build_units", 86, 184, design_id=321, qty=1, priority=3)
    _order_and_restore(tmp_path, services, game, order, 412500, 82500)


def test_capacity_interruption_and_recovery_on_disk(tmp_path, monkeypatch):
    """Isolate factory updates from the economy that normally refreshes GDP."""
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services, game = prepare(tmp_path)
    order = SP2MilitaryAction(PLAYER, "build_units", 86, 184, design_id=321, qty=1, priority=3)
    assert game.execute(order).accepted
    state = game.state
    countries = state.tables["sp2_countries"]
    units = state.tables["sp2_units"]
    queue = state.tables["sp2_production_queue"]
    key = queue["request_id"].item()
    expected = production_status(state.tables, 184)[key].days
    assert expected and expected <= 60
    state.update_table("sp2_countries", countries.with_columns(
        pl.when(pl.col("id") == 184).then(1e9).otherwise(pl.col("gdp_value")).alias("gdp_value"),
        pl.when(pl.col("id") == 184).then(0.0).otherwise(pl.col("infrastructure")).alias("infrastructure"),
    ))
    assert production_status(state.tables, 184)[key].days is None
    for _ in range(expected + 1):
        assert iterate_unit_production(state, 1.0) == 0
    assert state.tables["sp2_production_queue"]["qty_accumulated"].item() == 0
    assert state.globals["sp2_production_remaining"] == {"184": 0.0}
    assert game.execute(ActionSaveGame(PLAYER, "idle-factory")).accepted
    restored = start(SessionRequest(tmp_path, "idle-factory", PLAYER, None), services)
    for branch in (state, restored.state):
        assert branch.tables["sp2_units"].equals(units)
        assert production_status(branch.tables, 184)[key].days is None
        assert branch.globals["sp2_production_remaining"] == {"184": 0.0}
        assert branch.tables["sp2_countries"]["available_money"].equals(countries["available_money"])
        branch.update_table("sp2_countries", countries)
        remaining = production_status(branch.tables, 184)[key].days
        assert remaining and remaining <= expected
        deliveries = [iterate_unit_production(branch, 1.0) for _ in range(remaining + 1)]
        assert deliveries == [0] * (remaining - 1) + [1, 0]
        assert branch.tables["sp2_production_queue"].is_empty()
        added = branch.tables["sp2_units"].filter(pl.col("unit_id") > units["unit_id"].max())
        assert added.select("owner_id", "design_id", "qty").rows() == [(86, 321, 1)]
    assert state.tables.keys() == restored.state.tables.keys()
    for name, frame in state.tables.items():
        assert frame.equals(restored.state.tables[name]), name
    print("Interrupted export", expected + 1, "idle updates,", remaining, "to recover,", len(state.tables), "tables")


def _order_and_restore(tmp_path, services, game, order, price, markup):
    tables = game.state.tables
    buyer = order.actor_country_id
    reserve = reserve_group_id(tables, buyer)
    assert reserve is not None
    previous = tables["sp2_units"]["unit_id"].max()
    before = dict(tables["sp2_countries"].select("id", "available_money").rows())
    assert game.execute(order).accepted
    factory = order.target_country_id
    key = tables["sp2_production_queue"]["request_id"].item()
    quoted_days = production_status(tables, factory)[key].days
    assert quoted_days is not None
    before[buyer] -= price
    before[order.target_country_id] += markup
    assert dict(tables["sp2_countries"].select("id", "available_money").rows()) == before
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    opened = game.state.time.total_minutes
    game.advance(1.8)
    assert game.state.time.total_minutes - opened == 4320
    elapsed = tables["sp2_production_queue"]["days_in_production"].item()
    if buyer == 86:
        assert elapsed == 3
    else:
        # The later start accumulates fractional military intervals one ULP below three.
        assert abs(elapsed - 3) <= math.ulp(3.0)
    assert game.execute(ActionSaveGame(PLAYER, "ordered")).accepted
    restored = start(SessionRequest(tmp_path, "ordered", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.state.tables["sp2_production_queue"].equals(tables["sp2_production_queue"])
    assert restored.state.globals["sp2_production_remaining"] == game.state.globals["sp2_production_remaining"]
    assert game.state.globals["sp2_production_remaining"] == {str(order.target_country_id): 1.0}
    after_load = production_status(restored.state.tables, factory)
    assert after_load == production_status(tables, factory)
    remaining_days = after_load[key].days
    assert remaining_days is not None
    countries = restored.state.tables["sp2_countries"]
    assert countries.filter(pl.col("id") == buyer)["accept_foreign_order"].item() is False
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 61):
        for _ in range(6):
            game.advance(0.1)
        if tables["sp2_production_queue"].is_empty():
            break
    else:
        raise AssertionError("No delivery in 60 days")
    print("ETA", quoted_days, "after reload", remaining_days, "actual", day + 3)
    assert abs(quoted_days - (day + 3)) <= 1 and abs(remaining_days - day) <= 1
    restored.advance(day * 0.6)
    for branch in game, restored:
        rows = branch.state.tables
        assert rows["sp2_production_queue"].is_empty()
        shipped = rows["sp2_units"].filter(pl.col("unit_id") > previous)
        assert shipped.select("owner_id", "group_id", "design_id", "qty").rows() == [(buyer, reserve, order.design_id, 1)]
    remaining = game.state.globals.get("sp2_production_remaining")
    assert remaining == restored.state.globals.get("sp2_production_remaining")
    if buyer == 184:
        assert remaining and 0 <= remaining[str(order.target_country_id)] < 1
    else:
        # A further military update after the US delivery found an empty queue.
        assert remaining is None
    assert game.state.time == restored.state.time
    assert tables.keys() == restored.state.tables.keys()
    for name, table in tables.items():
        assert table.equals(restored.state.tables[name]), name
    print("DELIVERY day", day + 3, "reserve", reserve, "matching tables", len(tables))


if __name__ == "__main__":
    setup = prepare_partner if os.getenv("OPENPOWER_NATIVE_FACTORY") == "partner" else prepare
    setup(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
