"""Opt-in v7 day-zero agreement audit against the local, read-only BYOD database."""

from collections import defaultdict
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import active_war_pairs
from sp2.treaty_conditions import (
    build_country_geo_index,
    compute_eligible_countries,
    eligibility_rows,
)
from src.server.session import headless_services
from src.shared.actions import ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.gdb_adapter import extract_gdb_tables


def test_initial_agreements_and_first_budget(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    install = discover_sp2_installation()
    source = install.mod_dir / "data" / "DATABASE.GDB"
    tables = tmp_path / "gdb"
    tables.mkdir()
    extract_gdb_tables(install.root, source, tables)
    expected = {
        key: [0] * 6
        for key in pl.read_csv(
            tables / "TREATY.tsv", separator="\t", columns=["TREATY_ID"]
        )["TREATY_ID"]
    }
    conditions = pl.read_csv(tables / "TREATY_CONDITION.tsv", separator="\t")
    assert conditions.height == 218
    for row in conditions.iter_rows(named=True):
        expected[row["TREATY_ID"]][row["CONDITION_ID"]] = row["CONDITION_STATUS"]

    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    state = game.state
    treaties = state.tables["sp2_treaties"]
    assert treaties.height == len(expected) == 114
    assert treaties["country_costs"].list.len().sum() == 5017
    assert treaties["country_costs"].list.sum().sum() == pytest.approx(
        61_569_997_586.262245, abs=0.01
    )
    rows = eligibility_rows(state.tables["sp2_countries"])
    wars = active_war_pairs(state.tables.get("sp2_wars"))
    geo = build_country_geo_index(state.tables["sp2_territories"])
    for t in treaties.iter_rows(named=True):
        assert t["conditions"] == expected[t["treaty_id"]]
        members = set(t["side_a_active"] + t["side_b_active"])
        eligible = compute_eligible_countries(
            state,
            t["conditions"],
            members,
            hostile_pairs=wars,
            country_rows=rows,
            geo_index=geo,
        )
        assert members.issubset(eligible), t["treaty_id"]

    saved_ranks = state.tables["sp2_countries"].sort("id")["military_rank"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    updated = state.tables["sp2_treaties"]
    assert updated["is_active"].all()
    # Treating aggregate HP as quantity used to suspend countries 90
    # and 140 in agreements 10 and 60. The decoded roster preserves both.
    fresh = state.tables["sp2_countries"].sort("id")["military_rank"]
    assert len(fresh) == 194
    assert fresh.equals(saved_ranks)
    assert updated["side_a_suspended"].list.len().sum() == 4
    for field in ("country_costs", "side_a_suspended", "side_a_active"):
        assert updated[field].equals(treaties[field]), field
    for _ in range(15):
        game.advance(0.6)
    ledger = state.tables["sp2_countries"]
    # FG-4: a total expense delta cannot distinguish treaty dues from aid or imports.
    # Reconcile each payer against the imported allocations before any membership edit.
    dues = defaultdict(float)
    for treaty in treaties.iter_rows(named=True):
        payers = set(treaty["side_a_active"] + treaty["side_b_active"] + treaty["pressure_members"])
        for cid, fee in zip(treaty["cost_country_ids"], treaty["country_costs"], strict=True):
            if cid in payers:
                dues[cid] += fee
    for row in ledger.filter(pl.col("activated")).iter_rows(named=True):
        actual = row["budget_expense_diplomacy"] - row["budget_expense_foreign_aid"]
        assert actual == pytest.approx(dues[row["id"]], abs=0.01, rel=0), row["id"]
    paid = ledger["budget_expense_foreign_aid"].sum()
    assert paid > 0
    assert paid == pytest.approx(ledger["budget_revenue_foreign_aid"].sum(), abs=0.01)
    assert ledger["budget_revenue_imf"].sum() == pytest.approx(
        ledger["budget_revenue_imf_pool"].sum() + paid, abs=0.01
    )
