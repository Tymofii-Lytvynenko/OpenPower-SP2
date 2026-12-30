"""Full Free Play sessions with the two active orders in the installed late v7 save."""

from pathlib import Path
from struct import pack

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import production_status, reserve_group_id
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from test_sp2_differential_comparison import decode_snapshot_records

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.save_importer import parse_server_save_block

QUEUE = "sp2_production_queue"
WANTED = {9: 32_044, 10: 13_601}


@pytest.fixture
def session(tmp_path, monkeypatch):
    path = discover_sp2_installation().mod_dir / "save" / "usa_day_375_approx.gss"
    monkeypatch.setenv("OPENPOWER_SP2_SAVE", str(path))
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))

    def open_game(save=None):
        return start(SessionRequest(tmp_path, save, PLAYER, None if save else "9"), services)

    return open_game


def stocks(tables, cid):
    row = tables["sp2_countries"].filter(pl.col("id") == cid)
    return row.select("available_money", "mili_manpower_available", "pop_15_65").row(0)


def infantry(tables, cid):
    group = reserve_group_id(tables, cid)
    assert group is not None
    return tables["sp2_units"].filter((pl.col("group_id") == group) & (pl.col("design_id") == 1))["qty"].sum()


def test_import_ownership_and_refund_once(session):
    game = session()
    tables = game.state.tables
    assert game.state.time.is_paused
    assert tables["sp2_selling_units"].height == 541
    assert game.state.globals["sp2_production_last_id"] == 2
    assert len(game.state.globals["sp2_production_remaining"]) == 194
    assert tables[QUEUE].rows() == [
        (1, 9, 9, 1, 32_044, 0, 0.0, 0.10650847852230072, 0, 2, 1.0),
        (2, 10, 10, 1, 13_601, 0, 0.0, 0.06093350797891617, 0, 2, 1.0),
    ]
    source = discover_sp2_installation().mod_dir / "save" / "usa_day_375_approx.gss"
    _, _, countries, _ = decode_snapshot_records(source)
    original = {row.country_id: row for row in countries}
    for cid in WANTED:
        assert stocks(tables, cid)[:2] == (
            original[cid].monetary_supply_amount, original[cid].mili_manpower_available,
        )
    queue = tables[QUEUE]
    own, other = stocks(tables, 9), stocks(tables, 10)
    for actor in (9, 10):
        assert not game.execute(SP2MilitaryAction(PLAYER, "cancel_production", actor, request_id=2)).accepted
        assert game.state.tables[QUEUE].equals(queue)
    assert game.execute(SP2MilitaryAction(PLAYER, "production_priority", 9, request_id=1, priority=0)).accepted
    assert production_status(game.state.tables, 9)[1].days is None
    assert game.execute(ActionSaveGame(PLAYER, "held")).accepted
    restored = session("held")
    for branch in (game, restored):
        current = branch.state.tables
        assert current[QUEUE].sort("request_id")["priority"].to_list() == [0, 2]
        assert stocks(current, 9) == own
        cancel = SP2MilitaryAction(PLAYER, "cancel_production", 9, request_id=1)
        assert branch.execute(cancel).accepted
        assert not branch.execute(cancel).accepted
        current = branch.state.tables
        assert current[QUEUE].equals(queue.tail(1))
        price = current["sp2_unit_designs"].filter(pl.col("design_id") == 1)["cost"].item()
        assert stocks(current, 9) == (own[0] + 32_044 * price * 0.9, own[1] + 32_044, own[2] + 32_044)
        assert stocks(current, 10) == other
        assert branch.execute(SP2MilitaryAction(PLAYER, "build_units", 9, design_id=1, qty=3)).accepted
        assert sorted(current[QUEUE]["request_id"]) == [2, 3]
        assert not branch.execute(cancel).accepted
        assert sorted(branch.state.tables[QUEUE]["request_id"]) == [2, 3]
    print("Imported cancellation, player authority and next request ID verified")


def test_both_deliveries_continue_after_partial_restore(session):
    game = session()
    tables = game.state.tables
    opening = {cid: infantry(tables, cid) for cid in WANTED}
    estimates = {cid: production_status(tables, cid)[cid - 8].days for cid in WANTED}
    assert estimates == {9: 138, 10: 64}
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(11):
        game.advance(0.6)
    assert all(0 < shipped < wanted for shipped, wanted in tables[QUEUE].select("qty_shipped", "qty_wanted").rows())
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "partial")).accepted
    other = session("partial")
    assert tables[QUEUE].equals(other.state.tables[QUEUE])
    for branch in (game, other):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    completed = {}
    for day in range(12, 161):
        game.advance(0.6)
        for _ in range(6):
            other.advance(0.1)
        assert tables[QUEUE].equals(other.state.tables[QUEUE])
        remaining = dict(tables[QUEUE].select("destination_country_id", "qty_shipped").iter_rows())
        for cid, wanted in WANTED.items():
            if cid not in remaining:
                completed.setdefault(cid, day)
            assert infantry(tables, cid) == opening[cid] + remaining.get(cid, wanted)
        if tables[QUEUE].is_empty():
            break
    assert completed == estimates
    assert game.state.time == other.state.time
    assert tables.keys() == other.state.tables.keys()
    for key, table in tables.items():
        assert table.equals(other.state.tables[key]), key
    print("Delivered", completed, "matching tables", len(tables))


def test_empty_queue_retains_the_saved_id_cursor_across_restore(session, tmp_path, monkeypatch):
    # A synthetic cursor in a temporary copy models completed requests. The
    # eight unmodified captures have no gap between the last and next IDs.
    source = discover_sp2_installation().mod_dir / "save" / "usa_day0.gss"
    raw = source.read_bytes()
    day = parse_server_save_block(raw).game_time_days
    original = pack("<dII", day, 1, 194)
    assert raw.count(original) == 1
    copy = tmp_path / "drained.gss"
    copy.write_bytes(raw.replace(original, pack("<dII", day, 724, 194)))
    monkeypatch.setenv("OPENPOWER_SP2_SAVE", str(copy))
    game = session()
    assert game.state.globals["sp2_production_last_id"] == 723
    assert game.execute(ActionSaveGame(PLAYER, "empty")).accepted
    restored = session("empty")
    for branch in (game, restored):
        assert branch.execute(SP2MilitaryAction(PLAYER, "build_units", 9, design_id=1, qty=3)).accepted
        queue = branch.state.tables[QUEUE]
        assert queue["request_id"].item() == 724
        for stale in (1, 723):
            assert not branch.execute(SP2MilitaryAction(PLAYER, "cancel_production", 9, request_id=stale)).accepted
        assert branch.state.tables[QUEUE].equals(queue)
    print("Drained producer retained cursor 724 across restore")
