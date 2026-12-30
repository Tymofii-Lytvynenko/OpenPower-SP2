"""Map deployment against the installed day-zero world, with isolated profiles."""

from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest
from sp2.capital_location import REGION_CAPITAL, capital_position
from sp2.interactive import start
from sp2.map_groups import deployed_groups
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import reserve_group_id
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


@pytest.fixture
def services(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    return headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))


def test_all_regional_capital_locations(tmp_path, services):
    game = start(SessionRequest(tmp_path, None, PLAYER, "9"), services)
    tables = game.state.tables
    nodes = tables["sp2_regions"].filter(pl.col("id") > 0)
    regions = nodes.group_by("id").agg(
        pl.col("node_index").min(), pl.len().alias("vertices"),
    ).join(nodes, on=["id", "node_index"], validate="1:1")
    assert regions.height == 2605
    controlled = tables["sp2_territories"].filter(
        pl.col("country_id") == pl.col("military_owner_id"), pl.col("country_id") > 0,
    )
    rural = (
        regions.filter(pl.col("vertices") > 1).join(controlled.select("id", "country_id"), on="id")
        .join(tables["sp2_cities"], left_on="id", right_on="region_id", how="anti")
    )
    assert (rural.height, rural["country_id"].n_unique()) == (519, 122)
    for graph in (nodes, nodes.reverse()):
        view = {"sp2_regions": graph}
        for rid, lon, lat in regions.select("id", "longitude", "latitude").iter_rows():
            assert capital_position(view, REGION_CAPITAL | rid) == (lon, lat), rid
    print("Regional capital locations", regions.height, "multi-vertex", regions.filter(pl.col("vertices") > 1).height)


def test_all_reserve_ships_and_coasts(tmp_path, services):
    game = start(SessionRequest(tmp_path, None, PLAYER, "9"), services)
    t = game.state.tables
    nodes = t["sp2_regions"]
    water = nodes.filter(pl.col("id") == 0)["node_index"]
    sites = (
        nodes.filter(pl.col("coastal_node").is_not_null()).select("id", "coastal_node").unique()
        .join(t["sp2_territories"].select("id", "country_id", "military_owner_id"), on="id")
    )
    assert sites.height == sites["id"].n_unique() == 1060
    assert sites["country_id"].n_unique() == 152
    assert len(set(sites["coastal_node"])) == 814
    assert set(sites["coastal_node"]) <= set(water)
    controlled = sites.filter(pl.col("country_id") == pl.col("military_owner_id"))
    ships = (
        t["sp2_units"].join(t["sp2_unit_groups"].filter(pl.col("status") == 10), on=["group_id", "owner_id"])
        .join(t["sp2_unit_designs"], on="design_id")
        .join(t["sp2_unit_type_defs"].filter(pl.col("category") == 3), left_on="unit_type_id", right_on="id")
    )
    assert ships.height == 41 and ships["owner_id"].n_unique() == 28
    for uid, actor in ships.select("unit_id", "owner_id").iter_rows():
        home = set(controlled.filter(pl.col("country_id") == actor)["coastal_node"])
        away = set(controlled["coastal_node"]) - home
        order = SP2MilitaryAction(PLAYER, "deploy_at", actor, unit_id=uid, deployment_node=min(home))
        assert order_blocker(t, order) is None, (actor, uid)
        assert order_blocker(t, replace(order, deployment_node=min(away)))
        if actor != 9:
            assert not game.execute(order).accepted
    print("NAVAL PREFLIGHT", ships.height, "stacks in 28 countries, 1060 regions at 814 sites")


@pytest.mark.parametrize(("actor", "site"), [(9, 6004), (184, 3167)])
def test_reserve_ship_to_active_fleet(tmp_path, services, actor, site):
    game = start(SessionRequest(tmp_path, None, PLAYER, str(actor)), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    uid = 9100
    if actor == 184:
        design = 752
        reserve = reserve_group_id(game.state.tables, actor)
        before = game.state.tables["sp2_units"]["unit_id"]
        assert game.execute(SP2MilitaryAction(PLAYER, "build_units", actor, design_id=design, qty=1)).accepted
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        for days in range(1, 366):
            game.advance(0.6)
            if game.state.tables["sp2_production_queue"].is_empty():
                break
        else:
            raise AssertionError("Ship still in production after a year")
        assert game.execute(ActionSetPaused(PLAYER, True)).accepted
        delivered = game.state.tables["sp2_units"].filter(
            pl.col("group_id") == reserve, pl.col("design_id") == design, ~pl.col("unit_id").is_in(before.implode()),
        )
        uid = delivered["unit_id"].item()
        assert delivered["qty"].item() == 1
        print("NAVAL BUILD", days, "days, unit", uid)
    order = SP2MilitaryAction(PLAYER, "deploy_at", actor, unit_id=uid, deployment_node=site)
    assert not game.execute(replace(order, deployment_node=0)).accepted
    assert game.execute(order).accepted
    assert not game.execute(order).accepted
    groups = game.state.tables["sp2_unit_groups"]
    gid = groups.filter(pl.col("deploy_node") == site)["group_id"].item()
    assert str(gid) not in deployed_groups(game.state)["id"]
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "fleet")).accepted
    loaded = start(SessionRequest(tmp_path, "fleet", PLAYER, None), services)
    for session in (game, loaded):
        assert session.state.tables["sp2_unit_groups"].equals(groups)
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 14):
        game.advance(0.6)
        for _ in range(6):
            loaded.advance(0.1)
        assert game.state.time == loaded.state.time
        tables = game.state.tables
        assert tables.keys() == loaded.state.tables.keys()
        for name, table in tables.items():
            assert table.equals(loaded.state.tables[name]), (day, name)
        gid = tables["sp2_units"].filter(pl.col("unit_id") == uid)["group_id"].item()
        if str(gid) in deployed_groups(game.state)["id"]:
            break
    else:
        raise AssertionError("Fleet never appeared")
    edges = tables["sp2_region_adjacency"]
    target = edges.filter(pl.col("source_id") == site, pl.col("target_id") != site)["target_id"].min()
    assert target is not None
    move = SP2MilitaryAction(PLAYER, "move_unit_group", actor, group_id=gid, naval_node=target)
    for session in (game, loaded):
        assert session.execute(move).accepted
    print("NAVAL ARRIVAL", actor, "day", day, "matching tables", len(tables), "sailed to", target)
