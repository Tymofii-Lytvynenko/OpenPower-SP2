"""Opt-in production replay, run separately from other workloads and the native client."""

import sys
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

import polars as pl
from sp2.interactive import start
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

ROOT = Path(__file__).resolve().parents[1]


def _running(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPOWER_USER_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(ROOT, tmp_path))
    session = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    return session, services


def test_day_cost_and_continuation(tmp_path, monkeypatch):
    session, services = _running(tmp_path, monkeypatch)
    initial = session.state.time.total_minutes
    costs = []
    for _ in range(30):
        before = perf_counter()
        session.advance(0.6)
        costs.append(perf_counter() - before)
    assert session.state.time.total_minutes == initial + 30 * 1440
    print("30 days (seconds)", sum(costs), "median", median(costs), "max", max(costs))

    assert session.execute(ActionSaveGame(PLAYER, "profile")).accepted
    loaded = start(SessionRequest(tmp_path, "profile", PLAYER, None), services)
    assert loaded.state.time.is_paused
    assert loaded.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(31, 38):
        session.advance(0.6)
        for _ in range(6):
            loaded.advance(0.1)
        assert session.state.time.total_minutes == initial + day * 1440
        assert loaded.state.time == session.state.time
        assert loaded.state.tables.keys() == session.state.tables.keys()
        for name, table in session.state.tables.items():
            other = loaded.state.tables[name]
            assert table.schema == other.schema and table.equals(other), (day, name)
        for key in ("sp2_pending_minutes", "sp2_minute_millionths", "sp2_controllers",
                    "sp2_controller_countries", "sp2_fiscal_review_diagnostics"):
            assert session.state.globals.get(key) == loaded.state.globals.get(key), (day, key)
    print("Matched through day 37", len(session.state.tables), "tables")


def test_named_row_volume(tmp_path, monkeypatch):
    session, _ = _running(tmp_path, monkeypatch)
    counts = Counter()

    def observe(name):
        original = getattr(pl.DataFrame, name)

        def measured(frame, *args, **kwargs):
            if name == "to_dicts" or kwargs.get("named"):
                caller = sys._getframe(1)
                source = Path(caller.f_code.co_filename)
                if source.is_relative_to(ROOT / "modules" / "sp2"):
                    location = f"{source.relative_to(ROOT)}:{caller.f_lineno} {name}"
                    rows = 1 if name == "row" else frame.height
                    counts[location] += rows * frame.width
            return original(frame, *args, **kwargs)

        monkeypatch.setattr(pl.DataFrame, name, measured)

    # Count input cells once, excluding calls made internally by Polars.
    # Lazy iterators may stop early, so this measures exposure, not allocations.
    for method in ("to_dicts", "iter_rows", "rows", "row"):
        observe(method)
    for _ in range(12):
        session.advance(0.6)
    print("Named input cells in 12 days", counts.total())
    for site, cells in counts.most_common():
        print(cells, site)
