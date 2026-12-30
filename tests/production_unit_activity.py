"""Temporary v7 activity records in an installed late world with real reserves."""

from pathlib import Path
from struct import pack, unpack_from

import polars as pl
from sp2.interactive import start
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.save_importer import parse_server_save_block


def pending_copy(folder: Path) -> Path:
    """Stage two pending deadlines without touching the installed source."""
    path = discover_sp2_installation().mod_dir / "save" / "usa_day_375_approx.gss"
    source = path.read_bytes()
    # This fixture targets one capture. Validate both unique boundaries
    # and the old market contents before changing the temporary copy.
    reserves = pack("<195I", 194, *range(1626, 1820))
    producer = pack("<dII", parse_server_save_block(source).game_time_days, 3, 194)
    position = source.index(reserves) + len(reserves)
    end = source.index(producer, position)
    assert source[position:end] == pack("<I", 194) + bytes(4 * (194 + 3))
    index = source.index(pack("<I", 541), end)
    listed = list(unpack_from("<541I", source, index + 4))
    assert len(set(listed)) == 541 and 331 in listed
    listed.remove(331)
    data = source[:index] + pack("<541I", 540, *listed) + source[index + 4 * 542:]
    field = pack("<IIffB", 65, 9, 146.74, -19.25, 0)
    assert data.count(field) == 1
    data = data.replace(field, field[:-1] + bytes([STATUS_DEPLOYING]))
    queues = b"".join((
        pack("<I", 194), bytes(8 * 4), pack("<II4xd", 1, 65, 345.75), bytes((194 - 9) * 4),
        pack("<IIffI", 1, 331, 346.125, 340.5, 0), pack("<II", 0, 0),
    ))
    target = folder / "pending.gss"
    target.write_bytes(data[:position] + queues + data[end:])
    return target


def test_pending_queues_across_restore(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPOWER_SP2_SAVE", str(pending_copy(tmp_path)))
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "9"), services)
    tables = live.state.tables
    assert live.state.time.is_paused
    assert tables["sp2_training_queue"].rows() == [(331, 9, 0, 1, 340.5, 346.125)]
    assert tables["sp2_production_queue"]["request_id"].to_list() == [1, 2]
    assert 331 not in tables["sp2_selling_units"]["unit_id"]
    before = tables["sp2_countries"]
    assert before.filter(pl.col("id") == 9)["available_money"].item() == -250578718513.06262
    initial = dict(tables)
    for tag in ("deploy_capital", "train_unit", "sell_unit"):
        assert not live.execute(SP2MilitaryAction(PLAYER, tag, 9, unit_id=331)).accepted
        # A rejected action can replace the whole mapping during rollback.
        assert initial.keys() == live.state.tables.keys()
        for name, original in initial.items():
            assert live.state.tables[name].equals(original), (tag, name)
    tables = live.state.tables
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.6)
    assert tables["sp2_training_queue"].height == 1
    group = pl.col("group_id") == 65
    assert tables["sp2_unit_groups"].filter(group).select("status", "deploy_due_day").row(0) == (
        STATUS_DEPLOYING, 345.75,
    )
    assert live.execute(ActionSaveGame(PLAYER, "pending")).accepted
    restored = start(SessionRequest(tmp_path, "pending", PLAYER, None), services)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(2):
        live.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        assert tables.keys() == restored.state.tables.keys()
        for key, table in tables.items():
            assert table.equals(restored.state.tables[key]), key
        assert tables["sp2_training_queue"].is_empty()
        assert tables["sp2_units"].filter(pl.col("unit_id") == 331)["training"].item() == 1
        assert tables["sp2_unit_groups"].filter(group).select("status", "deploy_due_day").row(0) == (
            STATUS_READY, 0.0,
        )
    assert live.execute(SP2MilitaryAction(PLAYER, "deploy_capital", 9, unit_id=331)).accepted
    print("Controlled v7 course and group deadlines, matching tables", len(tables))
