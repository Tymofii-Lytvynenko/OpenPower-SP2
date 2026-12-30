"""Installed v7 market inventory, ownership and continuation."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.military_ui_units import _inventory
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def test_local_sale_sets():
    folder = discover_sp2_installation().mod_dir / "save"
    for source in sorted(folder.glob("usa_day*.gss")):
        world = build_sp2_world(source)
        listings = world.tables["sp2_selling_units"]
        print(source.stem, listings.height)
        assert listings.height == (541 if "375" in source.stem else 540)
        assert (24 in listings["unit_id"]) == ("375" in source.stem)


def test_opening_market_trade_survives_checkpoint(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    initial = game.state.tables
    market = _inventory(game.state, 184, market=True)
    assert any(row["unit_id"] == 17 and row["qty"] == 20 for row in market)
    assert initial["sp2_selling_units"].height == 540
    first = SP2MilitaryAction(PLAYER, "buy_used_unit", 184, unit_id=17, qty=3)
    assert game.execute(first).accepted
    assert initial["sp2_units"].filter(pl.col("unit_id") == 17)["qty"].item() == 17
    assert game.execute(ActionSaveGame(PLAYER, "partial")).accepted
    restored = start(SessionRequest(tmp_path, "partial", PLAYER, None), services)
    for branch in game, restored:
        order = SP2MilitaryAction(PLAYER, "buy_used_unit", 184, unit_id=17, qty=17)
        assert branch.execute(order).accepted
        assert not branch.execute(order).accepted
        tables = branch.state.tables
        assert tables["sp2_selling_units"].height == 539
        assert 17 not in tables["sp2_selling_units"]["unit_id"]
        assert tables["sp2_units"].filter(pl.col("unit_id") == 17)["owner_id"].item() == 184
    assert initial.keys() == restored.state.tables.keys()
    for name, frame in initial.items():
        assert frame.equals(restored.state.tables[name]), name
    print("MARKET", len(market), "visible", len(initial), "tables matched")


def test_foreign_buyer_deploys_on_its_own_turn_and_finishes_after_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    tables = game.state.tables
    # The purchase is a controlled input. Only the deployment is autonomous.
    purchase = SP2MilitaryAction("ai_fiscal_9", "buy_used_unit", 9, unit_id=17, qty=20)
    assert not game.execute(purchase).accepted
    assert execute_military_action(game.state, purchase).accepted

    def group(session):
        frames = session.state.tables
        unit = frames["sp2_units"].filter(pl.col("unit_id") == 17)
        assert unit["owner_id"].item() == 9
        return frames["sp2_unit_groups"].filter(pl.col("group_id") == unit["group_id"].item()).row(0, named=True)

    assert group(game)["status"] == 10
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    deployed = group(game)
    assert deployed["status"] == 4 and deployed["region_id"] > 0, deployed
    assert tables["sp2_selling_units"].height == 539
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "field")).accepted
    restored = start(SessionRequest(tmp_path, "field", PLAYER, None), services)
    assert group(restored) == deployed
    for branch in game, restored:
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 14):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        assert game.state.time == restored.state.time
        assert tables.keys() == restored.state.tables.keys()
        for key, table in tables.items():
            assert table.equals(restored.state.tables[key]), key
        if group(game)["status"] != 4:
            break
    assert group(game)["status"] in (0, 1, 2)
    assert group(game)["region_id"] == deployed["region_id"]
    assert tables["sp2_selling_units"].height == 539
    print("MOBILIZED", deployed["region_id"], deployed["deploy_due_day"], day, len(tables), "tables matched")


def test_managed_attacker_recalls_its_listings_only_while_fighting(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    tables = game.state.tables
    opening = set(tables["sp2_selling_units"]["unit_id"])
    assert {17, 331} <= opening
    # Isolate the war response. The declaration is an explicit scenario input.
    declaration = SP2MilitaryAction("ai_fiscal_9", "declare_war", 9, target_country_id=1)
    assert not game.execute(declaration).accepted
    result = execute_military_action(game.state, declaration)
    assert result.accepted, result
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "before_review")).accepted
    restored = start(SessionRequest(tmp_path, "before_review", PLAYER, None), services)
    settled = start(SessionRequest(tmp_path, "before_review", PLAYER, None), services)
    assert execute_military_action(
        settled.state, SP2MilitaryAction("ai_fiscal_9", "offer_peace", 9, war_id=result.war_id),
    ).accepted
    for branch in game, restored, settled:
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    settled.advance(0.6)
    for _ in range(6):
        restored.advance(0.1)
    assert tables.keys() == restored.state.tables.keys()
    for name, frame in tables.items():
        assert frame.equals(restored.state.tables[name]), name
    recalled = opening - set(tables["sp2_selling_units"]["unit_id"])
    assert len(recalled) == 3 and {331, 9100} <= recalled and 17 not in recalled
    assert set(settled.state.tables["sp2_selling_units"]["unit_id"]) == opening
    moved = tables["sp2_units"].filter(pl.col("unit_id").is_in(sorted(recalled)))
    assert set(moved["owner_id"]) == {9}
    groups = tables["sp2_unit_groups"].filter(pl.col("group_id").is_in(moved["group_id"].implode()))
    assert set(groups["status"]) == {4}
    ship = moved.filter(pl.col("unit_id") == 9100)["group_id"].item()
    fleet = groups.filter(pl.col("group_id") == ship)
    assert fleet["region_id"].item() == 0 and fleet["deploy_node"].item() is not None
    print("RECALL", len(recalled), "peace", len(opening), len(tables), "tables matched")
