"""Opt-in local BYOD production, checkpoint and capital deployment exercise."""

from pathlib import Path

import polars as pl
import pytest
from sp2.authority import foreign_principal
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import (
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import reserve_group_id
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_foreign_listing_embargo_and_settlement_across_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    seller = foreign_principal(game.state, 2)
    assert seller and seller != PLAYER
    # Drive the registered seller at the domain boundary. This scenario
    # exercises settlement without granting a player control of country 2.
    sale = SP2MilitaryAction(seller, "sell_unit", 2, unit_id=39)
    assert not game.execute(sale).accepted
    assert execute_military_action(game.state, sale).accepted
    order = SP2MilitaryAction(PLAYER, "buy_used_unit", 1, unit_id=39, qty=4)
    embargo = execute_diplomatic_action(
        game.state,
        SP2DiplomaticAction(
            seller,
            "create_treaty",
            2,
            treaty_type=TREATY_WEAPON_TRADE_EMBARGO,
            target_country_id=1,
        ),
    )
    assert embargo.accepted
    assert game.execute(ActionSaveGame(PLAYER, "embargo")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "embargo", PLAYER, None), services)
    for branch in game, restored:
        tables = branch.state.tables
        before = dict(tables)
        assert not branch.execute(order).accepted
        assert all(tables[key].equals(table) for key, table in before.items())
        assert execute_diplomatic_action(
            branch.state,
            SP2DiplomaticAction(
                seller, "terminate_treaty", 2, treaty_id=embargo.treaty_id
            ),
        ).accepted
        assert branch.execute(order).accepted
        bystanders = ~pl.col("id").is_in([1, 2])
        expense = "budget_expense_unit_upkeep"
        assert branch.state.tables["sp2_countries"].filter(bystanders)[expense].equals(
            before["sp2_countries"].filter(bystanders)[expense]
        )
        original = (
            before["sp2_units"].filter(pl.col("unit_id") == 39).row(0, named=True)
        )
        design = tables["sp2_unit_designs"].filter(
            pl.col("design_id") == original["design_id"]
        )
        price = design["cost"].item() * 4 * 0.75
        assert price > 0
        for cid, delta in ((1, -price), (2, price)):
            country = pl.col("id") == cid
            prior = before["sp2_countries"].filter(country).row(0, named=True)
            grade = (0.75, 1.0, 1.5, 3.0)[original["training"]]
            rate = 0.10 * (prior["human_development"] + 0.25)
            if prior["gvt_type"] == 5:
                rate *= 0.75
            transferred = design["cost"].item() * 4 * grade * rate
            expected = prior[expense] + transferred * (1.0 if cid == 1 else -0.10)
            assert tables["sp2_countries"].filter(country)[expense].item() == pytest.approx(
                expected, rel=1e-12, abs=1e-6
            )
            balance = before["sp2_countries"].filter(country)["available_money"].item()
            assert (
                tables["sp2_countries"].filter(country)["available_money"].item()
                == balance + delta
            )
        units = tables["sp2_units"]
        added = units.filter(pl.col("unit_id") > before["sp2_units"]["unit_id"].max())
        hp = tables["sp2_unit_type_defs"].filter(
            pl.col("id") == design["unit_type_id"].item()
        )["hp"].item()
        assert added["hp"].item() == 4 * hp
        assert units.filter(pl.col("unit_id") == 39)["hp"].item() == original["hp"] - 4 * hp
        assert added.select("owner_id", "group_id", "qty", "design_id").rows() == [
            (1, reserve_group_id(tables, 1), 4, original["design_id"])
        ]
        assert (
            units.filter(pl.col("unit_id") == 39)["qty"].item() == original["qty"] - 4
        )
        assert 39 in tables["sp2_selling_units"]["unit_id"]
        assert branch.state.globals["sp2_player_country_id"] == 1
    assert game.state.tables.keys() == restored.state.tables.keys()
    for key, table in game.state.tables.items():
        assert table.equals(restored.state.tables[key]), key


@pytest.mark.parametrize("low_quote", [False, True])
def test_imported_listing_and_upkeep_survive_restore(tmp_path, monkeypatch, low_quote):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "55"), services)
    sale = SP2MilitaryAction(PLAYER, "sell_unit", 55, unit_id=2298)
    expense = "budget_expense_unit_upkeep"
    tables = game.state.tables
    assert 2298 in tables["sp2_selling_units"]["unit_id"]
    imported = tables["sp2_countries"][expense]
    if low_quote:
        # The live listing starts discounted. Recreate the prior low-quote
        # stress case explicitly after delisting in this isolated branch.
        assert game.execute(sale).accepted
        assert 2298 not in tables["sp2_selling_units"]["unit_id"]
        game.state.update_table("sp2_countries", tables["sp2_countries"].with_columns(imported))
    initial = tables["sp2_countries"][expense]
    previous = tables["sp2_countries"].filter(pl.col("id") == 55)[expense].item()
    assert game.execute(sale).accepted
    current = tables["sp2_countries"].filter(pl.col("id") == 55)[expense].item()
    if low_quote:
        assert current == 0
        assert game.state.globals["sp2_unapplied_upkeep_reductions"]["55"] > 0
    else:
        assert 2298 not in tables["sp2_selling_units"]["unit_id"]
        assert current > previous
    assert game.execute(ActionSaveGame(PLAYER, "listed")).accepted
    restored = start(SessionRequest(tmp_path, "listed", PLAYER, None), services)
    for branch in game, restored:
        assert branch.execute(sale).accepted
        assert (2298 in branch.state.tables["sp2_selling_units"]["unit_id"]) != low_quote
        assert branch.state.tables["sp2_countries"][expense].to_list() == pytest.approx(
            initial.to_list(), rel=1e-12, abs=1e-6
        )
        assert "sp2_unapplied_upkeep_reductions" not in branch.state.globals


def test_production_continues_into_reserve_and_deployment(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    tables = game.state.tables
    reserve = reserve_group_id(tables, 1)
    assert reserve is not None
    expense = "budget_expense_unit_upkeep"
    original = tables["sp2_countries"].filter(pl.col("id") == 1)[expense].item()
    before = tables["sp2_units"]["unit_id"].max()
    manpower = (
        tables["sp2_countries"]
        .filter(pl.col("id") == 1)["mili_manpower_available"]
        .item()
    )
    assert manpower >= 3
    assert game.execute(
        SP2MilitaryAction(PLAYER, "build_units", 1, design_id=1, qty=3)
    ).accepted
    assert (
        tables["sp2_countries"]
        .filter(pl.col("id") == 1)["mili_manpower_available"]
        .item()
        == manpower - 3
    )
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(4.3)
    assert tables["sp2_production_queue"].height == 1
    foreign = tables["sp2_countries"].filter(pl.col("id") != 1)["budget_expense_unit_upkeep"]
    assert game.execute(ActionSaveGame(PLAYER, "ordered")).accepted
    restored = start(SessionRequest(tmp_path, "ordered", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(30):
        game.advance(0.1)
    restored.advance(3.0)
    for branch in game, restored:
        assert branch.execute(ActionSetPaused(PLAYER, True)).accepted
        rows = branch.state.tables
        assert rows["sp2_production_queue"].is_empty()
        assert rows["sp2_countries"].filter(pl.col("id") != 1)["budget_expense_unit_upkeep"].equals(foreign)
        unit = rows["sp2_units"].filter(pl.col("unit_id") > before)
        assert unit.select("owner_id", "group_id", "training", "qty").rows() == [
            (1, reserve, 0, 3)
        ]
        recipient = rows["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
        cost = rows["sp2_unit_designs"].filter(pl.col("design_id") == 1)["cost"].item()
        assert recipient["gvt_type"] != 5
        charge = 3 * cost * 0.75 * 0.10 * (recipient["human_development"] + 0.25)
        assert recipient[expense] == pytest.approx(original + charge, rel=1e-12, abs=1e-6)
        uid = unit["unit_id"].item()
        kind = rows["sp2_unit_designs"].filter(
            pl.col("design_id") == unit["design_id"].item()
        )["unit_type_id"].item()
        per_unit = rows["sp2_unit_type_defs"].filter(pl.col("id") == kind)["hp"].item()
        assert unit["hp"].item() == 3 * per_unit
        assert branch.execute(
            SP2MilitaryAction(PLAYER, "deploy_capital", 1, unit_id=uid)
        ).accepted
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
        branch.advance(1.2)
        gid = rows["sp2_units"].filter(pl.col("unit_id") == uid)["group_id"].item()
        deployed = rows["sp2_unit_groups"].filter(pl.col("group_id") == gid)
        assert gid != reserve and deployed["status"].item() in (0, 1, 2)
        assert deployed["region_id"].item() == 14
        assert (
            deployed["unit_count"].item()
            == rows["sp2_units"].filter(pl.col("group_id") == gid).height
        )
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for key, table in game.state.tables.items():
        assert table.equals(restored.state.tables[key]), key
