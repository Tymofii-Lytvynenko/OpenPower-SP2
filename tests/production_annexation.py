"""Exercise the entire 180-day clock and a political capital relocation on BYOD."""

from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.map_modes import _empire
from sp2.systems.annexation import TABLE, pending_regions, settle
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def declaration(actor, target, ids):
    return SP2DiplomaticAction(
        PLAYER, "annex_regions", actor, target_country_id=target, treaty_type=18, region_ids=ids,
    )


def session(tmp_path, monkeypatch, country):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    return services, start(SessionRequest(tmp_path, None, PLAYER, str(country)), services)


def test_full_duration_and_restore(tmp_path, monkeypatch):
    services, game = session(tmp_path, monkeypatch, 177)
    order = declaration(177, 45, (534, 535))
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    state = game.state
    before = dict(state.tables)
    assert state.globals["sp2_pending_minutes"] == 240
    result = game.execute(order)
    assert result.accepted, result
    assert not game.execute(order).accepted
    assert not state.globals.get("sp2_player_proposals")
    assert pending_regions(state.tables) == {534, 535}
    assert state.tables[TABLE]["started_at"][0] == state.time.total_minutes + 240
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])
    assert state.tables["sp2_treaties"].equals(before["sp2_treaties"])
    assert not state.tables["sp2_relations"].equals(before["sp2_relations"])
    assert _empire(state, 177)[0][534][:3] == (26, 69, 88)
    assert _empire(state, 45)[0][534][:3] == (68, 5, 5)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(179):
        game.advance(0.6)
    assert game.execute(ActionSaveGame(PLAYER, "before")).accepted
    restored = start(SessionRequest(tmp_path, "before", PLAYER, None), services)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(180, 186):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        for branch in (game.state, restored.state):
            assert branch.globals["sp2_player_country_id"] == 177
            regions = branch.tables["sp2_territories"]
            pair = regions.filter(pl.col("id").is_in([534, 535]))
            assert pair["country_id"].to_list() == [45 if day == 180 else 177] * 2
            assert pair["military_owner_id"].to_list() == [177] * 2
            assert pair["original_owner_id"].equals(
                before["sp2_territories"].filter(pl.col("id").is_in([534, 535]))["original_owner_id"]
            )
            assert pending_regions(branch.tables) == ({534, 535} if day == 180 else set())
            reports = [
                (e["region"], e["previous"], e["country"])
                for e in branch.globals.get("sp2_political_events", ()) if e["kind"] == "territory"
            ]
            assert reports == ([] if day == 180 else [(534, 45, 177), (535, 45, 177)])
        assert game.state.globals.get("sp2_political_events") == restored.state.globals.get("sp2_political_events")
        assert game.state.time == restored.state.time
        assert game.state.tables.keys() == restored.state.tables.keys()
        for key, table in game.state.tables.items():
            assert table.equals(restored.state.tables[key]), (day, key)
    assert _empire(game.state, 177)[0][534][:3] == (129, 185, 117)
    for name in ("language_populations", "religion_populations"):
        regions = game.state.tables["sp2_territories"]
        cohorts = pl.sum_horizontal("population_15", "population_15_65", "population_65")
        assert regions.select((pl.col(name).list.sum() == cohorts).all()).item(), name
        countries = game.state.tables["sp2_countries"]
        assert countries.select((pl.col(name).list.sum() == pl.col("population")).all()).item(), name
    assert game.execute(ActionSaveGame(PLAYER, "complete")).accepted
    saved = start(SessionRequest(tmp_path, "complete", PLAYER, None), services)
    assert saved.state.tables[TABLE].equals(game.state.tables[TABLE])
    assert not saved.execute(order).accepted
    print("Annexation day 185", len(game.state.tables), "matching tables, owners 177/177")


def test_transfer_capital_population_and_trade_without_advancing_economy(tmp_path, monkeypatch):
    _, game = session(tmp_path, monkeypatch, 86)
    state = game.state
    before = dict(state.tables)
    assert game.execute(declaration(86, 66, (1090,))).accepted
    state.time.total_minutes += 180 * 1440
    settle(state)
    assert pending_regions(state.tables) == {1090}
    state.time.total_minutes += 1
    settle(state)
    now = state.tables
    assert not pending_regions(now)
    assert now[TABLE]["status"].item() == "complete"
    for name in ("sp2_cities", "sp2_units", "sp2_unit_groups", "sp2_treaties"):
        assert now[name].equals(before[name])
    countries = now["sp2_countries"]
    for column in ("population", "mili_manpower_available", "available_money"):
        assert countries[column].sum() == before["sp2_countries"][column].sum()
    recipient = countries.filter(pl.col("id") == 86).row(0, named=True)
    previous = countries.filter(pl.col("id") == 66).row(0, named=True)
    assert previous["capital_id"] == 3297
    assert previous["population"] == 312257 and recipient["population"] == 6803954
    assert previous["mili_manpower_available"] == 0 and recipient["mili_manpower_available"] == 1070571
    assert previous["area_land"] == pytest.approx(281.64)
    for nation in (previous, recipient):
        for field in ("religion_populations", "language_populations"):
            assert sum(nation[field]) == nation["population"]
    ledger = now["sp2_country_resources"]
    for key in ("cereals_import", "cereals_export"):
        assert ledger[key].equals(before["sp2_country_resources"][key])
    for key in ("cereals_import_desired", "cereals_export_desired"):
        assert not ledger[key].equals(before["sp2_country_resources"][key])
