"""Opt-in v7 inventory, design links, authority and continuation verification."""

from collections import Counter
from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.map_modes import country_ranking
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from test_sp2_differential_comparison import decode_snapshot_records

from sp2_importer import military_save_decoder as military
from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.save_importer import parse_server_save_block


def test_v7_inventory_and_carrier_links():
    saves = sorted((discover_sp2_installation().mod_dir / "save").glob("usa_day*.gss"))
    assert saves
    for path in saves:
        _, _, countries, _ = decode_snapshot_records(path)
        raw = path.read_bytes()
        designs, end, count = military.parse_unit_designs_semantic(
            raw, 181, parse_server_save_block(raw).dal_unit_design_count
        )
        _, units, _, _ = military.parse_unit_groups_and_units_semantic(
            raw, end + 4, count
        )
        types = {d.design_id: d.display_type_id for d in designs}
        by_unit = {u.unit_id: u for u in units}
        seen = set()
        owners = Counter()
        carriers = set()
        for country in countries:
            for stack in country.missiles:
                assert country.activated and stack.country_id == country.country_id
                assert stack.missile_id not in seen and stack.quantity > 0
                seen.add(stack.missile_id)
                owners[stack.country_id] += stack.quantity
                assert types[stack.design_id] == (18 if stack.from_sub else 20)
                if stack.from_sub:
                    unit = by_unit[stack.sub_id]
                    assert unit.owner_id == stack.country_id
                    assert unit.design_id == stack.design_id
                    carriers.add(stack.sub_id)
                else:
                    assert stack.sub_id == 0
        assert owners and carriers
        print(
            path.name,
            len(seen),
            "records",
            len(owners),
            "owners",
            len(carriers),
            "carriers",
        )


def test_retired_delivery_stays_retired_across_checkpoint(tmp_path, monkeypatch):
    for key in (
        "OPENPOWER_SP2_FOREIGN_MANAGEMENT",
        "OPENPOWER_SP2_SAVE",
        "OPENPOWER_SP2_RESUME",
    ):
        monkeypatch.delenv(key, raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)

    def deliver(session):
        previous = session.state.tables["sp2_units"]
        assert session.execute(
            SP2MilitaryAction(PLAYER, "build_units", 1, design_id=1, qty=1)
        ).accepted
        assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        for _ in range(30):
            session.advance(0.6)
            if session.state.tables["sp2_production_queue"].is_empty():
                break
        assert session.execute(ActionSetPaused(PLAYER, True)).accepted
        new = session.state.tables["sp2_units"].join(previous, on="unit_id", how="anti")
        return new["unit_id"].item()

    retired = deliver(game)
    action = SP2MilitaryAction(PLAYER, "disband_unit", 1, unit_id=retired)
    assert game.execute(action).accepted
    assert retired not in game.state.tables["sp2_units"]["unit_id"]
    assert game.execute(ActionSaveGame(PLAYER, "retired")).accepted
    restored = start(SessionRequest(tmp_path, "retired", PLAYER, None), services)
    replacement = deliver(restored)
    assert replacement == deliver(game) > retired
    for branch in (game, restored):
        assert not branch.execute(action).accepted
        assert replacement in branch.state.tables["sp2_units"]["unit_id"]
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    print("Retired delivery", retired, "replacement", replacement, "all tables matched")


def test_installed_strategic_delivery_and_map_deployment(tmp_path, monkeypatch):
    for key in (
        "OPENPOWER_SP2_FOREIGN_MANAGEMENT",
        "OPENPOWER_SP2_SAVE",
        "OPENPOWER_SP2_RESUME",
    ):
        monkeypatch.delenv(key, raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    start_tables = dict(game.state.tables)
    roster = start_tables["sp2_missiles"]
    design = 1116
    build = SP2MilitaryAction(PLAYER, "build_units", 184, design_id=design, qty=1)
    assert game.execute(build).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    last_day = 0
    for day in range(1, 91):
        last_day = day
        game.advance(0.6)
        if game.state.tables["sp2_production_queue"].is_empty():
            break
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    before = dict(game.state.tables)
    assert before["sp2_production_queue"].is_empty()
    assert before["sp2_missiles"].equals(roster)
    stock = before["sp2_units"].filter(
        pl.col("owner_id") == 184, pl.col("design_id") == design
    )
    uid = stock["unit_id"].item()
    assert stock["qty"].item() == 1
    held = before["sp2_territories"].filter(
        pl.col("country_id") == 184,
        pl.col("military_owner_id") == 184,
    )
    node, region, lon, lat = (
        before["sp2_regions"]
        .filter(
            pl.col("id").is_in(held["id"].implode()),
            pl.col("node_index") >= 0,
        )
        .select("node_index", "id", "longitude", "latitude")
        .sort("node_index")
        .row(0)
    )
    order = SP2MilitaryAction(
        PLAYER,
        "deploy_at",
        184,
        unit_id=uid,
        target_region_id=region,
        deployment_node=node,
    )
    assert game.execute(order).accepted
    assert not game.execute(order).accepted
    after = game.state.tables
    inventory = after["sp2_missiles"]
    assert inventory.height == roster.height + 1
    assert inventory.head(roster.height).select(roster.columns).equals(roster)
    expected = (
        max(uid, roster["missile_id"].max()) + 1,
        design,
        184,
        1,
        False,
        0,
        region,
        lon,
        lat,
    )
    assert inventory.row(-1) == expected
    assert uid not in after["sp2_units"]["unit_id"]
    assert after["sp2_unit_groups"].height == before["sp2_unit_groups"].height
    assert (
        before["sp2_countries"]
        .drop("budget_expense_unit_upkeep")
        .equals(after["sp2_countries"].drop("budget_expense_unit_upkeep"))
    )
    assert game.execute(ActionSaveGame(PLAYER, "deployed")).accepted
    other = start(SessionRequest(tmp_path, "deployed", PLAYER, None), services)
    for branch in (game, other):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(3):
        game.advance(0.6)
        for _ in range(6):
            other.advance(0.1)
        assert game.state.time == other.state.time
        assert game.state.tables.keys() == other.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.equals(other.state.tables[name]), name
        assert other.state.tables["sp2_missiles"].equals(inventory)
    print(
        "Strategic delivery day",
        last_day,
        "inventory",
        roster.height,
        inventory.height,
        len(game.state.tables),
        "tables matched for three days",
    )


def test_world_strength_and_carrier_guards_survive_save(tmp_path, monkeypatch):
    for key in (
        "OPENPOWER_SP2_FOREIGN_MANAGEMENT",
        "OPENPOWER_SP2_SAVE",
        "OPENPOWER_SP2_RESUME",
    ):
        monkeypatch.delenv(key, raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    tables = live.state.tables
    missiles = tables["sp2_missiles"]
    assert missiles.height == 4416
    assert missiles.filter(pl.col("from_sub"))["quantity"].sum() == 1812
    assert missiles.filter(~pl.col("from_sub"))["quantity"].sum() == 2604
    specs = {
        i: (kind, level)
        for i, kind, level in tables["sp2_unit_designs"]
        .select("design_id", "unit_type_id", "missile_damage")
        .iter_rows()
    }
    weights = {
        (kind, level): value
        for kind, level, value in tables["sp2_unit_type_characteristics"]
        .select("unit_type_id", "level", "missile_damage")
        .iter_rows()
    }
    totals = Counter()
    for owner, design, count in missiles.select(
        "country_id", "design_id", "quantity"
    ).iter_rows():
        totals[owner] += count * weights[specs[design]]
    expected = tuple(sorted(totals, key=lambda cid: (totals[cid], cid), reverse=True))
    assert country_ranking(live.state, "nuclear") == expected
    own = missiles.filter((pl.col("country_id") == 184) & pl.col("from_sub"))
    carrier = own["sub_id"][0]
    mid = own["missile_id"][0]
    before = dict(tables)
    for kind in ("disband_unit", "launch_nuke"):
        action = SP2MilitaryAction(
            PLAYER,
            kind,
            184,
            unit_id=carrier if kind == "disband_unit" else 0,
            missile_id=0 if kind == "disband_unit" else mid,
        )
        result = live.execute(action)
        assert not result.accepted, kind
        expected_reason = (
            "Cannot disband a unit carrying missiles"
            if kind == "disband_unit"
            else "Invalid nuclear launch parameters"
        )
        assert result.message == expected_reason
        for name, table in before.items():
            assert table.equals(live.state.tables[name]), name
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSaveGame(PLAYER, "roster")).accepted
    restored = start(SessionRequest(tmp_path, "roster", PLAYER, None), services)
    assert restored.state.time.is_paused
    for branch in (live, restored):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(8):
        if day:
            live.advance(0.6)
            for _ in range(6):
                restored.advance(0.1)
        assert live.state.time == restored.state.time
        assert live.state.tables.keys() == restored.state.tables.keys()
        for name, table in live.state.tables.items():
            assert table.equals(restored.state.tables[name]), (day, name)
        assert missiles.equals(restored.state.tables["sp2_missiles"])
        assert country_ranking(restored.state, "nuclear") == expected
    print(
        "Strategic inventory",
        len(live.state.tables),
        "tables matched on days 0 through 7",
    )
