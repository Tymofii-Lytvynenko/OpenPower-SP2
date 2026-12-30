"""Opt-in BYOD check of political reactions and the following cash settlement."""

from pathlib import Path

import polars as pl
import pytest
from sp2.domestic import BudgetAction
from sp2.interactive import start
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_funding_response_survives_restore_and_settles(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))

    def restore(name):
        return start(SessionRequest(tmp_path, name, PLAYER, None), services)

    def country(session):
        return (
            session.state.tables["sp2_countries"]
            .filter(pl.col("id") == 1)
            .row(0, named=True)
        )

    live = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(15):
        live.advance(0.6)
    live.advance(0.1)
    assert live.execute(ActionSetPaused(PLAYER, True)).accepted
    assert live.state.globals["sp2_pending_minutes"] == 240
    assert live.execute(ActionSaveGame(PLAYER, "before")).accepted
    control = restore("before")
    old = country(control)

    order = BudgetAction(
        PLAYER,
        1,
        (
            ("budget_expense_ratio_propaganda", 0.0),
            ("budget_expense_ratio_imf", 1.0),
            ("budget_expense_ratio_infra", 1.0),
        ),
    )
    assert live.execute(order).accepted
    new = country(live)
    assert new["available_money"] == old["available_money"]
    assert new["gvt_approval"] == pytest.approx(
        min(
            1.0,
            old["gvt_approval"] * (1 + 0.25 * (1 - old["budget_expense_ratio_infra"])),
        ),
        abs=2e-7,
    )
    source = control.state.tables["sp2_relations"]
    pairs = live.state.tables["sp2_relations"]
    own = (pl.col("country_a") == 1) | (pl.col("country_b") == 1)
    assert source.filter(~own).equals(pairs.filter(~own))
    assert source.drop("relation").equals(pairs.drop("relation"))
    expected = source.filter(own)["relation"] + 15 * (
        1 - old["budget_expense_ratio_imf"]
    )
    expected = (
        expected.clip(-100, 100) + 15 * old["budget_expense_ratio_propaganda"]
    ).clip(-100, 100)
    assert len(expected) == 193
    assert pairs.filter(own)["relation"].to_list() == pytest.approx(
        expected.to_list(), abs=2e-5, rel=0
    )
    assert live.execute(ActionSaveGame(PLAYER, "after")).accepted
    loaded = restore("after")
    assert pairs.equals(loaded.state.tables["sp2_relations"])
    assert new == country(loaded)
    for branch in (control, live, loaded):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
        if branch is loaded:
            for _ in range(5):
                branch.advance(0.1)
        else:
            branch.advance(0.5)
    assert loaded.state.time == live.state.time
    assert loaded.state.tables.keys() == live.state.tables.keys()
    for key, frame in live.state.tables.items():
        assert frame.equals(loaded.state.tables[key]), key
    history = live.state.tables["sp2_fiscal_history"].filter(pl.col("country_id") == 1)
    assert history.height == 1
    assert history["before"].item() == old["available_money"]
    assert history["after"].item() == country(live)["available_money"]
    difference = country(live)["available_money"] - country(control)["available_money"]
    assert difference < 0
    print(
        "FUNDING",
        old["gvt_approval"],
        new["gvt_approval"],
        "pairs",
        len(expected),
        "tables",
        len(live.state.tables),
        "cash difference",
        difference,
    )
