"""Player catalogue creation, production and checkpoint continuation on the local world."""

from dataclasses import replace
from pathlib import Path

import polars as pl
from sp2.design_rules import design_limits, design_types
from sp2.interactive import start
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import reserve_group_id
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_design_editor import MINIMUM
from test_session_lifecycle import _config

from sp2_importer.design_prices import DESIGN_FIELDS, design_price


def test_all_opening_design_permissions(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    tables = game.state.tables
    countries = tables["sp2_countries"].filter("activated")["id"]
    assert len(countries) == 194
    types = design_types(tables, True)
    assert set(types) == MINIMUM.keys()
    available = 0
    for actor in countries:
        for kind, category in types.items():
            limits = design_limits(tables, actor, kind, category)
            assert limits, (actor, kind)
            draft = SP2MilitaryAction(
                PLAYER, "create_design", actor, unit_type_id=kind, design_name="Trial", design_specs=limits,
            )
            options = [MINIMUM[kind]]
            if kind == 3:
                options.append(MINIMUM[4])
            if 13 <= kind <= 16:
                options.append(MINIMUM[17])
            expected = any(
                all(limits[key] >= int(level) for key, level in zip(DESIGN_FIELDS, required, strict=True))
                for required in options
            )
            allowed = order_blocker(tables, draft) is None
            assert allowed == expected, (actor, kind, limits)
            available += allowed
    print("DESIGN PERMISSIONS", len(countries) * len(types), "country/type pairs,", available, "available")


def test_player_catalogue_and_delivery(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    tables = game.state.tables
    old = tables["sp2_unit_designs"]
    types = design_types(tables, True)
    assert set(types) == set(range(2, 21))
    for kind, branch in types.items():
        specs = design_limits(tables, 184, kind, branch)
        draft = SP2MilitaryAction(
            PLAYER, "create_design", 184, unit_type_id=kind, design_name=f"Series {kind}", design_specs=specs,
        )
        before = tables["sp2_unit_designs"]
        cash = tables["sp2_countries"]
        for invalid in (
            replace(draft, actor_country_id=7), replace(draft, player_id="ai_fiscal_184"),
            replace(draft, design_specs=dict.fromkeys(DESIGN_FIELDS, 0)), replace(draft, design_name=""),
            replace(draft, design_specs={**specs, "gun_damage": specs["gun_damage"] + 1}),
        ):
            assert not game.execute(invalid).accepted
            assert game.state.tables["sp2_unit_designs"].equals(before)
        assert game.execute(draft).accepted
        assert game.state.tables["sp2_countries"].equals(cash)
        catalogue = game.state.tables["sp2_unit_designs"]
        assert catalogue.height == before.height + 1
        row = catalogue.row(-1, named=True)
        assert row["unit_type_id"] == row["display_type_id"] == kind
        assert row["cost"] == design_price(kind, tuple(specs[field] for field in DESIGN_FIELDS), 0.0)
        assert row["designer_id"] == 184 and row["name"] == draft.design_name
        build = SP2MilitaryAction(PLAYER, "build_units", 184, design_id=row["design_id"], qty=1)
        assert game.execute(build).accepted
        queue = game.state.tables["sp2_production_queue"]
        assert queue["design_id"].to_list() == [row["design_id"]]
        cancel = SP2MilitaryAction(PLAYER, "cancel_production", 184, request_id=queue["request_id"].item())
        assert game.execute(cancel).accepted
        assert game.state.tables["sp2_production_queue"].is_empty()
    assert catalogue.head(old.height).equals(old)
    print("PLAYER CATALOGUE", len(types), "creations, builds and cancellations, 95 invalid requests rejected")
    first = catalogue.filter(pl.col("name") == "Series 2")["design_id"].item()
    assert game.execute(SP2MilitaryAction(PLAYER, "build_units", 184, design_id=first, qty=1)).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(1.3)
    assert game.state.globals["sp2_pending_minutes"] == 240
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "designs")).accepted
    loaded = start(SessionRequest(tmp_path, "designs", PLAYER, None), services)
    for session in (game, loaded):
        assert session.state.tables["sp2_unit_designs"].equals(catalogue)
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 61):
        game.advance(0.6)
        for _ in range(6):
            loaded.advance(0.1)
        assert game.state.time == loaded.state.time
        assert game.state.tables.keys() == loaded.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.equals(loaded.state.tables[name]), (day, name)
        if game.state.tables["sp2_production_queue"].is_empty():
            break
    else:
        raise AssertionError("Player design still in production after 60 days")
    units = game.state.tables["sp2_units"].filter(pl.col("design_id") == first)
    reserve = reserve_group_id(game.state.tables, 184)
    assert units.select("owner_id", "group_id", "qty").rows() == [(184, reserve, 1)]
    print("PLAYER DELIVERY day", day + 2, "reserve", reserve, "matching tables", len(game.state.tables))
