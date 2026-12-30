"""Opt-in installed roster coverage and independent training receipts."""

from math import isfinite
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.military_ui_units import _inventory
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import reserve_group_id
from sp2.treasury import balance_field
from sp2.unit_list import _upkeep
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def test_before_first_tick_course_on_late_save(tmp_path, monkeypatch):
    source = discover_sp2_installation().mod_dir / "save" / "usa_day_375_approx.gss"
    monkeypatch.setenv("OPENPOWER_SP2_SAVE", str(source))
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    assert live.state.time.is_paused and live.state.time.total_minutes == 344.25 * 1440
    order = SP2MilitaryAction(PLAYER, "train_unit", 2, unit_id=41)
    assert live.execute(order).accepted
    assert live.state.tables["sp2_training_queue"].select("start_day", "completion_day").row(0) == (344.25, 374.25)
    assert live.execute(ActionSaveGame(PLAYER, "before_tick")).accepted
    restored = start(SessionRequest(tmp_path, "before_tick", PLAYER, None), services)
    for branch in (live, restored):
        assert branch.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for days, grade in ((1, 0), (28, 0), (1, 1)):
        live.advance(0.6 * days)
        for _ in range(days * 6):
            restored.advance(0.1)
        for branch in (live, restored):
            units = branch.state.tables["sp2_units"]
            assert units.filter(pl.col("unit_id") == 41)["training"].item() == grade
            assert branch.state.tables["sp2_training_queue"].height == 1 - grade
        assert live.state.tables.keys() == restored.state.tables.keys()
        for name, table in live.state.tables.items():
            assert table.equals(restored.state.tables[name]), name
    print("Late training", 344.25, 374.25, len(live.state.tables), "tables after restore")


def test_imported_inventory_coverage(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    state = start(SessionRequest(tmp_path, None, PLAYER, "2"), services).state
    units = state.tables["sp2_units"]
    countries = {
        c["id"]: c for c in state.tables["sp2_countries"].iter_rows(named=True)
    }
    labels = state.globals["sp2_unit_type_labels"]
    owners = set(units["owner_id"])
    seen = set()
    kinds = set()
    for owner in sorted(owners):
        roster = _inventory(state, owner)
        actual = [(r["unit_id"], r["qty"]) for r in roster]
        expected = units.filter(pl.col("owner_id") == owner).sort("unit_id")
        assert actual == expected.select("unit_id", "qty").rows()
        for row in roster:
            assert row["owner_id"] == owner and row["unit_id"] not in seen
            seen.add(row["unit_id"])
            assert labels[str(row["type_id"])]
            kinds.add(row["type_id"])
            quote = _upkeep(row, countries[owner], False, False)
            assert quote is not None and isfinite(quote) and quote > 0, row["unit_id"]
    assert len(seen) == units.height > 0
    assert not state.journal.command_results
    print("INVENTORY", len(owners), "owners", len(seen), "records", len(kinds), "types")


@pytest.mark.parametrize("grouped", [False, True])
def test_two_trainees_keep_independent_charges_and_deadlines_across_restore(
    tmp_path, monkeypatch, grouped
):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    reserve = reserve_group_id(live.state.tables, 2)
    assert reserve and live.state.time.is_paused
    money = balance_field(live.state.tables["sp2_countries"].columns)
    assert money

    def cash():
        return (
            live.state.tables["sp2_countries"].filter(pl.col("id") == 2)[money].item()
        )

    def pair():
        return (
            live.state.tables["sp2_units"]
            .filter(pl.col("unit_id").is_in([32, 41]))
            .sort("unit_id")
        )

    def quote():
        nation = live.state.tables["sp2_countries"].filter(pl.col("id") == 2).row(0, named=True)
        assert nation["gvt_type"] != 5
        return nation["budget_expense_unit_upkeep"], 0.10 * (nation["human_development"] + 0.25)

    prices = live.state.tables["sp2_unit_designs"].select("design_id", "cost")
    values = pair().join(prices, on="design_id").sort("unit_id")
    regular, recruit = (values["cost"] * values["qty"]).to_list()
    initial, rate = quote()
    before = cash()
    bystanders = live.state.tables["sp2_countries"].filter(pl.col("id") != 2).select(
        "id", "budget_expense_unit_upkeep"
    )
    assert pair().select("group_id", "qty", "training").rows() == [
        (7, 3474, 1),
        (7, 12, 0),
    ]
    if grouped:
        selection = tuple(pair().select("unit_id", "group_id", "qty", "training").iter_rows())
        stale = SP2MilitaryAction(
            PLAYER, "train_unit", 2, unit_id=32, training_units=(selection[0], (41, 7, 13, 0)),
        )
        opening = dict(live.state.tables)
        assert not live.execute(stale).accepted
        assert opening.keys() == live.state.tables.keys()
        assert all(live.state.tables[key].equals(table) for key, table in opening.items())
        orders = [SP2MilitaryAction(PLAYER, "train_unit", 2, unit_id=32, training_units=selection)]
    else:
        orders = [SP2MilitaryAction(PLAYER, "train_unit", 2, unit_id=uid) for uid in (32, 41)]
    for order in orders:
        assert live.execute(order).accepted
        # Rejected commands restore a fresh table mapping in GameState.
        committed = dict(live.state.tables)
        assert not live.execute(order).accepted
        assert committed.keys() == live.state.tables.keys()
        for name, frame in committed.items():
            assert frame.equals(live.state.tables[name]), name
    pending = initial + (regular + recruit * 0.75) * rate * (2.5 - 1.0)
    assert quote()[0] == pytest.approx(pending, rel=1e-12, abs=1e-6)
    assert before - cash() == pytest.approx(3474 * 1500 + 12 * 500, abs=1e-5)
    assert pair()["group_id"].to_list() == [reserve, reserve]
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(17.4)
    assert pair()["training"].to_list() == [1, 0]
    assert live.execute(ActionSaveGame(PLAYER, "pair")).accepted
    restored = start(SessionRequest(tmp_path, "pair", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for days, expected in ((1, [1, 1]), (29, [1, 1]), (1, [2, 1])):
        live.advance(days * 0.6)
        for _ in range(days * 6):
            restored.advance(0.1)
        assert pair()["training"].to_list() == expected
        amount, rate = quote()
        if days == 1:
            if expected[0] == 1:
                pending += recruit * rate * (1.0 - 0.75 * 2.5)
            else:
                pending += regular * rate * (1.5 - 2.5)
        assert amount == pytest.approx(pending, rel=1e-12, abs=1e-6)
        assert live.state.tables["sp2_countries"].filter(pl.col("id") != 2).select(
            bystanders.columns
        ).equals(bystanders)
        assert live.state.time == restored.state.time
        assert live.state.tables.keys() == restored.state.tables.keys()
        for name, frame in live.state.tables.items():
            assert frame.equals(restored.state.tables[name]), name
    assert live.state.tables["sp2_training_queue"].is_empty()
    assert pair()["qty"].to_list() == [3474, 12]
    print(
        "TRAINING 32 41, 5217000 charged, days 30/59/60 matched",
        len(live.state.tables),
        "tables",
    )
