"""Opt-in installed-world check of splitting, upkeep and checkpoint continuation."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_equal_split_restores_and_preserves_training_health_and_upkeep(
    tmp_path, monkeypatch
):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)

    def upkeep():
        return (
            live.state.tables["sp2_countries"]
            .filter(pl.col("id") == 2)["budget_expense_unit_upkeep"]
            .item()
        )

    def inventory(groups):
        return live.state.tables["sp2_units"].filter(pl.col("group_id").is_in(groups))

    def totals(roster):
        return (
            roster.group_by("training", "design_id")
            .agg(pl.col("qty").sum(), pl.col("hp").sum())
            .sort("training", "design_id")
        )

    before = inventory([7])
    price = upkeep()
    assert before.height == 9
    groups = live.state.tables["sp2_unit_groups"]
    action = SP2MilitaryAction(
        PLAYER,
        "split_group",
        2,
        group_id=7,
        split_source_qty=before["qty"].sum(),
        split_units=tuple(
            (uid, (qty + 1) // 2)
            for uid, qty in before.select("unit_id", "qty").iter_rows()
        ),
    )
    result = live.execute(action)
    assert result.accepted, result
    added = live.state.tables["sp2_unit_groups"].join(groups, on="group_id", how="anti")
    assert added.height == 1 and added["status"].item() == 1
    new_id = added["group_id"].item()
    assert totals(inventory([7, new_id])).equals(totals(before))
    assert inventory([new_id]).height == added["unit_count"].item() == 9
    assert inventory([7]).height == 8
    assert upkeep() > price
    change = upkeep() - price
    completed = dict(live.state.tables)
    assert not live.execute(action).accepted
    assert completed.keys() == live.state.tables.keys()
    for key, table in completed.items():
        assert table.equals(live.state.tables[key]), key
    assert live.execute(ActionSaveGame(PLAYER, "split")).accepted
    restored = start(SessionRequest(tmp_path, "split", PLAYER, None), services)
    assert restored.state.time.is_paused
    for game in (live, restored):
        assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for days in (0, 1, 6):
        if days:
            live.advance(days * 0.6)
            for _ in range(6 * days):
                restored.advance(0.1)
        assert live.state.time == restored.state.time
        assert live.state.tables.keys() == restored.state.tables.keys()
        for name, frame in live.state.tables.items():
            assert frame.equals(restored.state.tables[name]), name
        assert totals(inventory([7, new_id])).equals(totals(before))
    print(
        "SPLIT",
        new_id,
        before["qty"].sum(),
        "units",
        before["hp"].sum(),
        "HP, upkeep delta",
        change,
        "days 0/1/7 matched",
        len(live.state.tables),
        "tables",
    )
