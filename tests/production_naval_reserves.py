"""Scheduled deployment of the installed naval reserve after controlled sale withdrawals."""

from pathlib import Path

import polars as pl
import pytest
from bilateral_fixture import existing_wars
from sp2.interactive import start
from sp2.systems import sp2_military
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import (
    STATUS_DEPLOYING,
    STATUS_PARKED,
    STATUS_READY,
    STATUS_READY_TO_DEPLOY,
)
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _reserve_ships(t):
    return (
        t["sp2_units"]
        .join(t["sp2_unit_groups"].filter(pl.col("status") == STATUS_READY_TO_DEPLOY),
              on=["group_id", "owner_id"], how="semi")
        .join(t["sp2_unit_designs"], on="design_id")
        .join(t["sp2_unit_type_defs"].filter(pl.col("category") == 3),
              left_on="unit_type_id", right_on="id", how="semi")
        .select("unit_id", "owner_id", "qty", "group_id").sort("unit_id")
    )


def _snapshot(t, original):
    ships = t["sp2_units"].join(original, on="unit_id", how="semi").sort("unit_id")
    assert ships.select("unit_id", "owner_id", "qty").equals(original.drop("group_id"))
    assert ships.filter(pl.col("owner_id") == 9)["group_id"].item() == original.filter(
        pl.col("owner_id") == 9
    )["group_id"].item()
    return ships.join(t["sp2_unit_groups"], on=["owner_id", "group_id"]).filter(pl.col("owner_id") != 9)


def test_managed_fleet_deployment_and_replay(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "9"), services)
    state = game.state
    ships = _reserve_ships(state.tables)
    assert ships.height == 41 and ships["owner_id"].n_unique() == 28
    listings = state.tables["sp2_selling_units"]
    assert listings.join(ships, on="unit_id", how="semi").height == 41
    # Only the withdrawal is staged. No deployment order, clock or grant is injected.
    for uid, owner in ships.select("unit_id", "owner_id").iter_rows():
        principal = PLAYER if owner == 9 else f"ai_fiscal_{owner}"
        action = SP2MilitaryAction(principal, "sell_unit", owner, unit_id=uid)
        if owner == 9:
            assert game.execute(action).accepted
        else:
            assert not game.execute(action).accepted
            assert execute_military_action(state, action).accepted
    assert state.tables["sp2_selling_units"].height == listings.height - 41
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted

    # A day may span multiple scheduler batches. The end-of-day snapshot
    # retains only the final batch, so observe eligibility at dispatch.
    planning = sp2_military.pending_deployments
    scheduled = {}

    def observe(current, **kwargs):
        for principal, actor, uid in planning(current, **kwargs):
            if current is state:
                assert actor in {cid for cid, _ in current.globals["sp2_scheduled_countries"]}
                scheduled[uid] = actor
            yield principal, actor, uid

    monkeypatch.setattr(sp2_military, "pending_deployments", observe)
    restored = None
    anchors = {}
    departures = {}
    for day in range(1, 32):
        game.advance(0.6)
        if restored is not None:
            for _ in range(6):
                restored.advance(0.1)
            other = restored.state
            assert state.time == other.time and state.globals == other.globals, day
            assert state.tables.keys() == other.tables.keys()
            for key, table in state.tables.items():
                assert table.equals(other.tables[key]), (day, key)
        foreign = _snapshot(state.tables, ships)
        assert foreign.height == 40 and foreign["region_id"].to_list() == [0] * 40
        moving = foreign.filter(pl.col("status") == STATUS_DEPLOYING)
        for row in moving.iter_rows(named=True):
            uid, actor = row["unit_id"], row["owner_id"]
            if uid not in departures:
                assert scheduled[uid] == actor
                departures[uid] = day
            if row.get("deploy_fleet_id") is not None:
                anchors[uid] = row["deploy_fleet_id"]
                assert row.get("deploy_node") is None
            else:
                assert row["deploy_node"] is not None
        if restored is None and anchors:
            assert game.execute(ActionSetPaused(PLAYER, True)).accepted
            assert game.execute(ActionSaveGame(PLAYER, "reinforcement")).accepted
            restored = start(SessionRequest(tmp_path, "reinforcement", PLAYER, None), services)
            assert restored.state.tables["sp2_unit_groups"].equals(state.tables["sp2_unit_groups"])
            for session in (game, restored):
                assert session.execute(ActionSetPaused(PLAYER, False)).accepted
            print("FLEET CHECKPOINT", day, "anchors", anchors, flush=True)
        if foreign["status"].is_in([STATUS_READY, STATUS_PARKED]).all():
            break
    else:
        raise AssertionError(foreign.group_by("status").len())
    assert len(departures) == 40 and restored is not None
    assert anchors == {9356: 1571, 8494: 1618, 8499: 1618}
    assert foreign.filter(pl.col("status") == STATUS_PARKED)["unit_id"].sort().to_list() == sorted(anchors)
    for uid, target in anchors.items():
        assert foreign.filter(pl.col("unit_id") == uid)["group_id"].item() == target
    fleets = naval_rosters(state.tables, foreign["group_id"].unique().to_list())
    assert set(foreign.select("group_id", "owner_id").iter_rows()) == fleets
    assert _reserve_ships(state.tables).equals(ships.filter(pl.col("owner_id") == 9))
    print("MANAGED NAVY", day, "days,", len(departures), "stacks,", len(fleets), "fleets,",
          foreign["owner_id"].n_unique(), "owners,", len(state.tables), "matching tables", flush=True)


@pytest.mark.parametrize("coalition", [False, True])
def test_wartime_naval_purchase_and_build_through_deployment(tmp_path, monkeypatch, coalition):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    before = game.state.tables["sp2_units"]
    buyer, builder = 64, 70
    original_groups = game.state.tables["sp2_unit_groups"]
    for actor in (buyer, builder):
        war = SP2MilitaryAction(f"ai_fiscal_{actor}", "declare_war", actor, target_country_id=184)
        assert not game.execute(war).accepted
        if coalition:
            assert execute_military_action(game.state, war).accepted
    if coalition:
        assert builder in game.state.tables["sp2_wars"]["defending_side"][0].to_list()
    else:
        existing_wars(game.state, 184, (buyer, builder))
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(6):
        game.advance(0.6)
    t = game.state.tables
    queue = t["sp2_production_queue"]
    assert queue.select("builder_country_id", "destination_country_id", "design_id", "qty_wanted").rows() == [
        (builder, builder, 1215, 5 if coalition else 3)
    ]
    seller = before.filter(pl.col("unit_id") == 9478).row(0, named=True)
    assert seller["design_id"] == 645
    remaining = t["sp2_units"].filter(pl.col("unit_id") == 9478)["qty"].item()
    assert remaining == seller["qty"] - (0 if coalition else 5)
    bought = t["sp2_units"].join(before, on="unit_id", how="anti")
    if coalition:
        assert bought.is_empty()
    else:
        assert bought.select("owner_id", "design_id", "qty").rows() == [(buyer, 645, 5)]
        assert bought.join(t["sp2_unit_groups"], on="group_id")["status"].item() == STATUS_DEPLOYING
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "at_sea")).accepted
    loaded = start(SessionRequest(tmp_path, "at_sea", PLAYER, None), services)
    for branch in (game, loaded):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(7, 61):
        game.advance(0.6)
        for _ in range(6):
            loaded.advance(0.1)
        if day == 9:
            # End both conflicts to isolate fulfillment after the first orders.
            for branch in (game, loaded):
                for war, actor in enumerate((buyer, builder), 1):
                    peace = SP2MilitaryAction(f"ai_fiscal_{actor}", "offer_peace", actor, war_id=war)
                    assert execute_military_action(branch.state, peace).accepted
        assert game.state.time == loaded.state.time and game.state.globals == loaded.state.globals, day
        t = game.state.tables
        assert t.keys() == loaded.state.tables.keys()
        for name, table in t.items():
            assert table.equals(loaded.state.tables[name]), (day, name)
        new = t["sp2_units"].join(before, on="unit_id", how="anti")
        arrived = new.join(t["sp2_unit_groups"], on=["group_id", "owner_id"])
        if not t["sp2_production_queue"].is_empty():
            continue
        if coalition:
            # Reinforcements inherit the receiving fleet's readiness.
            if arrived["status"].is_in([STATUS_PARKED, STATUS_READY]).all():
                break
        elif arrived["status"].eq(STATUS_READY).all():
            break
    else:
        raise AssertionError("Fleet deliveries failed to deploy")
    delivered = arrived.group_by("owner_id", "design_id").agg(pl.col("qty").sum()).sort("owner_id").rows()
    expected = [(builder, 1215, 5)] if coalition else [(buyer, 645, 5), (builder, 1215, 3)]
    assert delivered == expected
    assert day == 40
    if coalition:
        parked = arrived.filter(pl.col("status") == STATUS_PARKED)
        ready = arrived.filter(pl.col("status") == STATUS_READY)
        assert parked["group_id"].to_list() == [1529, 1529]
        assert original_groups.filter(pl.col("group_id") == 1529).select(
            "owner_id", "status", "region_id",
        ).rows() == [(builder, STATUS_PARKED, 0)]
        assert ready.height == ready["group_id"].n_unique() == 3
        assert set(ready["group_id"]).isdisjoint(original_groups["group_id"])
        assert naval_rosters(t, arrived["group_id"].unique().to_list()) == set(
            arrived.select("group_id", "owner_id").iter_rows()
        )
    assert arrived["region_id"].eq(0).all()
    print("NAVAL SUPPLY", day, "days", delivered, len(t), "matching tables", flush=True)
