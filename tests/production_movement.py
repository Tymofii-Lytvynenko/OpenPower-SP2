"""Opt-in BYOD movement, authority and in-transit checkpoint exercise."""

from collections import Counter, defaultdict
from itertools import pairwise
from math import cos, radians, sin
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.land_routes import access_costs, overland_roster, plan_land_route
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _group(session):
    return (
        session.state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 7)
        .row(0, named=True)
    )


def test_land_attack_continues_through_active_encounter(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    tables = game.state.tables
    assert tables["sp2_unit_type_characteristics"].height == 200
    assert tables["sp2_combat_efficiency"].height == 400
    original = tables["sp2_units"].filter(pl.col("group_id").is_in([7, 419]))
    bystanders = ~pl.col("id").is_in([2, 62])
    upkeep = tables["sp2_countries"].filter(bystanders)["budget_expense_unit_upkeep"]
    target = (
        tables["sp2_unit_groups"].filter(pl.col("group_id") == 419).row(0, named=True)
    )
    order = SP2MilitaryAction(
        PLAYER,
        "move_unit_group",
        2,
        group_id=7,
        target_region_id=1370,
        attack_country_id=62,
        attack_group_id=419,
    )
    result = game.execute(order)
    assert result.accepted and "War declared" in result.message
    assert _group(game)["path_waypoints"] == [61, 51, 1370]
    assert _group(game)["attack_longitude"] == target["longitude"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(4.3)
    assert _group(game)["region_id"] == 1370 and _group(game)["status"] == 5
    assert _group(game)["longitude"] == target["longitude"]
    assert tables["sp2_arena_unit_positions"].height > 0
    assert tables["sp2_combat_arenas"]["is_active"].item()
    assert game.execute(ActionSaveGame(PLAYER, "encounter")).accepted
    restored = start(SessionRequest(tmp_path, "encounter", PLAYER, None), services)
    assert restored.state.time.is_paused
    strategies = tables["sp2_battle_strategies"]
    assert strategies.height == 11 and tables["sp2_battle_layout"].height == 192
    assert strategies.filter(pl.col("domain") != "Naval").height == 6
    retreat = strategies.filter(pl.col("retreat"))["strategy_id"].item()
    alternate = start(SessionRequest(tmp_path, "encounter", PLAYER, None), services)
    command = SP2MilitaryAction(PLAYER, "battle_strategy", 2, arena_id=1, strategy_id=retreat)
    assert alternate.execute(command).accepted
    assert alternate.execute(ActionSaveGame(PLAYER, "withdrawal")).accepted
    branch = start(SessionRequest(tmp_path, "withdrawal", PLAYER, None), services)
    for session in (branch, alternate):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    alternate.advance(3.)
    for _ in range(30):
        branch.advance(0.1)
    for name, table in alternate.state.tables.items():
        assert table.equals(branch.state.tables[name]), name
    ended = branch.state.tables["sp2_combat_arenas"].row(0, named=True)
    assert not ended["is_active"] and ended["winner_country_id"] == 62
    assert ended["attacker_participants"] == [2] and not ended["attacker_countries"]
    assert ended["attacker_losses"] == [0, 0, 0, 0]
    assert not branch.execute(command).accepted
    assert _group(branch)["region_id"] == 1370 and _group(branch)["status"] == 1
    print("WITHDRAWAL", ended, flush=True)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    # Compare after contact and damage. Day 15 can still be an approach
    # when each country/type formation advances only once per round.
    game.advance(13.7)
    for _ in range(137):
        restored.advance(0.1)
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    arena = game.state.tables["sp2_combat_arenas"].row(0, named=True)
    assert arena["rounds_resolved"] > 1
    assert arena["casualties_attacker"] + arena["casualties_defender"] > 0
    day = 30
    while arena["is_active"] and day < 365:
        restored.advance(0.6)
        day += 1
        arena = restored.state.tables["sp2_combat_arenas"].row(0, named=True)
    print("ENCOUNTER", day, arena, flush=True)
    assert not arena["is_active"] and arena["winner_country_id"] in (2, 62)
    settled = restored.state.tables
    assert settled["sp2_countries"].filter(bystanders)["budget_expense_unit_upkeep"].equals(upkeep)
    region = settled["sp2_territories"].filter(pl.col("id") == 1370)
    assert region["military_owner_id"].item() == arena["winner_country_id"]
    for gid, side in ((7, "attacker"), (419, "defender")):
        roster = settled["sp2_units"].filter(pl.col("group_id") == gid)
        group = settled["sp2_unit_groups"].filter(pl.col("group_id") == gid)
        assert original.filter(pl.col("group_id") == gid)["qty"].sum() == (
            roster["qty"].sum() + arena["casualties_" + side]
        )
        assert sum(arena[side + "_losses"]) == arena["casualties_" + side]
        designs = settled["sp2_unit_designs"].select("design_id", "unit_type_id")
        kinds = settled["sp2_unit_type_defs"].select(pl.col("id").alias("unit_type_id"), "category")
        initial = original.filter(pl.col("group_id") == gid).join(designs, on="design_id").join(kinds, on="unit_type_id")
        survivors = roster.join(designs, on="design_id").join(kinds, on="unit_type_id")
        for category, losses in enumerate(arena[side + "_losses"]):
            assert losses == (
                initial.filter(pl.col("category") == category)["qty"].sum()
                - survivors.filter(pl.col("category") == category)["qty"].sum()
            )
        if roster.height:
            assert group["unit_count"].item() == roster.height
            assert group["status"].item() == 1
        else:
            assert group.is_empty()
    assert restored.execute(ActionSaveGame(PLAYER, "settled")).accepted
    final = start(SessionRequest(tmp_path, "settled", PLAYER, None), services)
    assert final.state.time.is_paused
    for name, table in settled.items():
        assert table.equals(final.state.tables[name]), name


def test_fortification_restores_both_stages_without_moving(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    opening = _group(live)
    assert opening["status"] == 0

    def upkeep():
        countries = live.state.tables["sp2_countries"]
        return countries.filter(pl.col("id") == 2)["budget_expense_unit_upkeep"].item()

    initial_cost = upkeep()
    ready_cost = None
    assert not live.execute(SP2MilitaryAction(PLAYER, "ready_group", 1, group_id=7)).accepted
    order = SP2MilitaryAction(PLAYER, "fortify_group", 2, group_id=7)
    assert live.execute(order).accepted
    assert _group(live)["readiness_days"] == 6
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    branches = [live]
    for day in range(1, 7):
        live.advance(0.6)
        for restored in branches[1:]:
            for _ in range(6):
                restored.advance(0.1)
            assert restored.state.time == live.state.time
            assert restored.state.tables.keys() == live.state.tables.keys()
            for name, table in live.state.tables.items():
                assert table.equals(restored.state.tables[name]), (day, name)
        current = _group(live)
        assert current["status"] == (0 if day < 4 else 1 if day < 6 else 2)
        if day < 6:
            # The military cursor starts 329 minutes into the day. Compare
            # civil days to the binary elapsed time, keeping both branches exact.
            assert current["readiness_days"] == pytest.approx(6 - day, abs=1e-12, rel=0)
        else:
            assert current["readiness_days"] is None
        if day < 4:
            assert upkeep() == initial_cost
        elif day == 4:
            ready_cost = upkeep()
            assert ready_cost > initial_cost
        else:
            assert upkeep() == ready_cost
        assert current["region_id"] == opening["region_id"]
        if day in (2, 5):
            slot = f"status_{day}"
            assert live.execute(ActionSaveGame(PLAYER, slot)).accepted
            restored = start(SessionRequest(tmp_path, slot, PLAYER, None), services)
            assert _group(restored) == current
            assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
            branches.append(restored)
    print("Status checkpoints", len(branches) - 1, "tables", len(live.state.tables),
          "upkeep", initial_cost, ready_cost)


def test_merge_restores_during_readiness_and_conserves_unit_ids(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    groups = game.state.tables["sp2_unit_groups"]
    target = groups.filter(pl.col("group_id") == 6).row(0, named=True)
    units = game.state.tables["sp2_units"]
    identifiers = units.filter(pl.col("group_id").is_in([6, 7]))["unit_id"].sort()
    action = SP2MilitaryAction(
        PLAYER, "move_unit_group", 2, group_id=7, merge_with_group_id=6
    )
    result = game.execute(action)
    assert result.accepted and "Group 7 to merge with group 6" in result.message, result
    pending = _group(game)
    assert pending["action_at_dest"] == 2 and pending["move_city_id"] is None
    assert pending["merge_longitude"] == target["longitude"]
    assert pending["merge_latitude"] == target["latitude"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.7)
    assert game.execute(ActionSaveGame(PLAYER, "meeting")).accepted
    restored = start(SessionRequest(tmp_path, "meeting", PLAYER, None), services)
    assert restored.state.time.is_paused and _group(restored) == _group(game)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    ticks = (4 + len(pending["path_waypoints"])) * 6 - 7
    for _ in range(ticks):
        game.advance(0.1)
    restored.advance(ticks / 10)
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    after = game.state.tables["sp2_unit_groups"]
    assert after.height == groups.height - 1 and 7 not in after["group_id"]
    receiver = after.filter(pl.col("group_id") == 6).row(0, named=True)
    assert receiver["unit_count"] == len(identifiers) == 18
    for field in ("longitude", "latitude", "region_id", "status", "owner_id"):
        assert receiver[field] == target[field]
    roster = game.state.tables["sp2_units"]
    assert roster.filter(pl.col("group_id") == 6)["unit_id"].sort().equals(identifiers)
    assert 7 not in roster["group_id"]


def test_overland_checkpoint_continues_without_local_graph(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    before = dict(game.state.tables)
    for actor, duration in ((1, 1.0), (2, 0.01)):
        forged = SP2MilitaryAction(
            PLAYER,
            "move_unit_group",
            actor,
            group_id=7,
            target_region_id=71,
            travel_days=duration,
        )
        denial = game.execute(forged)
        assert not denial.accepted
        if actor == 2:
            assert "Group 7 to region 71" in denial.message
            assert "Invalid movement duration" in denial.message
        assert all(game.state.tables[k].equals(v) for k, v in before.items())
    assert _group(game)["region_id"] == 53
    assert game.execute(
        SP2MilitaryAction(PLAYER, "move_unit_group", 2, group_id=7, target_region_id=71)
    ).accepted
    route = _group(game)
    assert route["status"] == 0 and route["move_days_remaining"] == 4
    assert route["path_waypoints"] == [50, 73, 55, 71]
    nodes = before["sp2_regions"]
    regions = dict(nodes.select("node_index", "id").iter_rows())
    assert [regions[n] for n in route["path_node_ids"]] == route["path_waypoints"]
    edges = before["sp2_region_adjacency"].select("source_id", "target_id")
    crossings = {(regions[a], regions[b]) for a, b in edges.iter_rows()}
    last = 53
    for region in route["path_waypoints"]:
        assert (last, region) in crossings
        last = region
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.7)
    parked = _group(game)
    assert parked["status"] == 0 and parked["move_days_remaining"] == 3
    assert parked["region_id"] == 53
    assert game.execute(ActionSaveGame(PLAYER, "preparing")).accepted
    prepared = start(SessionRequest(tmp_path, "preparing", PLAYER, None), services)
    assert prepared.state.time.is_paused and _group(prepared) == parked
    assert prepared.execute(ActionSetPaused(PLAYER, False)).accepted
    prepared.advance(1.7)
    assert _group(prepared)["status"] == 3
    assert _group(prepared)["region_id"] == 53
    prepared.advance(0.7)
    game.advance(2.4)
    for name, table in game.state.tables.items():
        assert table.equals(prepared.state.tables[name]), name
    moving = _group(game)
    assert moving["region_id"] == 50
    assert moving["path_node_ids"] == route["path_node_ids"][1:]
    assert game.state.globals["sp2_pending_minutes"] == 240
    assert game.execute(ActionSaveGame(PLAYER, "transit")).accepted
    monkeypatch.setattr(
        "sp2.interactive.discover_sp2_installation",
        lambda: pytest.fail("A checkpoint with its own graph must be self-contained"),
    )
    restored = start(SessionRequest(tmp_path, "transit", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert _group(restored) == moving
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(17):
        game.advance(0.1)
    restored.advance(0.5)
    assert _group(restored)["region_id"] == 73
    restored.advance(1.2)
    assert _group(restored)["region_id"] == 71
    assert _group(restored)["path_node_ids"] == []
    assert _group(restored)["waypoint_count"] == 0
    assert game.state.time == restored.state.time
    assert (
        game.state.globals["sp2_pending_minutes"]
        == restored.state.globals["sp2_pending_minutes"]
        == 0
    )
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name


@pytest.mark.parametrize("region,enemy", [(801, 0), (1032, 85)])
def test_crossing_continues_from_saved_shore(tmp_path, monkeypatch, region, enemy):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "183"), services)

    def group(session):
        return session.state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 1323).row(0, named=True)

    assert group(game)["region_id"] == 800
    if enemy:
        before = dict(game.state.tables)
        denied = game.execute(SP2MilitaryAction(
            PLAYER, "move_unit_group", 183, group_id=1323, target_region_id=71, attack_country_id=2,
        ))
        assert not denied.accepted and "750 km" in denied.message, denied
        assert before.keys() == game.state.tables.keys()
        assert all(game.state.tables[name].equals(frame) for name, frame in before.items())
    action = SP2MilitaryAction(
        PLAYER, "move_unit_group", 183, group_id=1323, target_region_id=region, attack_country_id=enemy,
    )
    assert game.execute(action).accepted
    planned = group(game)
    assert planned["path_waypoints"] == [803, 0, region]
    assert bool(planned.get("wartime_passage")) == bool(enemy)
    assert planned["move_days_remaining"] == 4
    links = game.state.tables["sp2_shore_links"]
    assert links.height == 164094
    for a, b in pairwise(planned["path_node_ids"]):
        assert links.filter(pl.col("source_id") == a, pl.col("target_id") == b).height
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(3.7)
    waiting = group(game)
    assert waiting["region_id"] == 803 and waiting["path_waypoints"] == [0, region]
    assert waiting["move_days_remaining"] == 1 and game.state.globals["sp2_pending_minutes"] == 240
    assert game.execute(ActionSaveGame(PLAYER, "crossing")).accepted
    monkeypatch.setattr("sp2.interactive.discover_sp2_installation", lambda: pytest.fail("Unexpected local graph"))
    loaded = start(SessionRequest(tmp_path, "crossing", PLAYER, None), services)
    assert loaded.state.time.is_paused and group(loaded) == waiting
    assert loaded.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(5):
        game.advance(0.1)
    loaded.advance(0.5)
    arrived = group(loaded)
    assert arrived["region_id"] == region and not arrived["path_node_ids"] and not arrived.get("wartime_passage")
    assert game.state.time == loaded.state.time
    assert game.state.tables.keys() == loaded.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(loaded.state.tables[name]), name
    if enemy:
        arenas = loaded.state.tables["sp2_combat_arenas"]
        assert arrived["status"] == 5
        assert arenas.select("region_id", "attacker_country_id", "defender_country_id").rows() == [(region, 183, enemy)]
        print("SUPPORTED CROSSING", planned["path_node_ids"], "matching tables", len(game.state.tables))
        return
    assert arrived["status"] == 1
    back = SP2MilitaryAction(PLAYER, "move_unit_group", 183, group_id=1323, target_region_id=800)
    assert loaded.execute(back).accepted and 0 in group(loaded)["path_waypoints"]
    print("CROSSING", planned["path_node_ids"], "matching tables", len(game.state.tables), "return", group(loaded)["path_waypoints"])


def test_crossing_capacity_for_every_english_group(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "183"), services)
    assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 183, target_country_id=9)).accepted
    tables = game.state.tables
    groups = tables["sp2_unit_groups"].filter(
        pl.col("owner_id") == 183, pl.col("region_id") == 800, pl.col("status").is_in([0, 1, 2, 3]),
    )
    units = tables["sp2_units"].join(
        tables["sp2_unit_designs"].select("design_id", "unit_type_id", "cost"), on="design_id",
    )
    # Both nearby fleets can support the destination. Neither may borrow
    # the other's capital ships, or multiply design cost by stack size.
    limits = units.filter(
        pl.col("group_id").is_in([1614, 1615]), pl.col("unit_type_id").is_in([16, 19]), pl.col("qty") > 0,
    ).group_by("group_id").agg(pl.col("cost").sum())
    assert dict(limits.iter_rows()) == {1614: 215400000.0, 1615: 2110399968.0}
    limit = limits["cost"].max()
    rejected = set()
    accepted = set()
    for gid in groups["group_id"]:
        if not overland_roster(game.state, 183, gid):
            continue
        value = units.filter(pl.col("group_id") == gid).select((pl.col("cost") * pl.col("qty")).sum()).item()
        before = dict(game.state.tables)
        result = game.execute(SP2MilitaryAction(PLAYER, "move_unit_group", 183, group_id=gid, target_region_id=801))
        assert result.accepted == (value <= limit), (gid, value, result)
        if result.accepted:
            moving = game.state.tables["sp2_unit_groups"].filter(pl.col("group_id") == gid).row(0, named=True)
            assert moving["wartime_passage"] and 0 in moving["path_waypoints"]
            accepted.add(gid)
        else:
            assert before.keys() == game.state.tables.keys()
            assert all(frame.equals(game.state.tables[name]) for name, frame in before.items())
            assert "exceeds available naval support" in result.message
            rejected.add(gid)
    assert len(accepted) == 19 and rejected == {1338, 1344, 1345}
    print("CROSSING CAPACITY", limit, "accepted", len(accepted), "denied", sorted(rejected))


def _nearest(points, position):
    # An independent angular comparison for the unweighted reachability check.
    x, y = map(radians, position)

    def score(point):
        key, lon, lat = point
        u, v = radians(lon), radians(lat)
        return sin(y) * sin(v) + cos(y) * cos(v) * cos(x - u), -key

    return max(points, key=score)


def _reachable_sources(reverse, end, allowed):
    visited = {end}
    stack = [end]
    while stack:
        for predecessor in reverse[stack.pop()]:
            if predecessor not in visited and predecessor in allowed:
                visited.add(predecessor)
                stack.append(predecessor)
    return visited


def test_capital_routes_agree_with_reverse_reachability(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    state = start(SessionRequest(tmp_path, None, PLAYER, "2"), services).state
    tables = state.tables
    nodes = tables["sp2_regions"]
    regions = dict(nodes.select("node_index", "id").iter_rows())
    vertices = defaultdict(list)
    for region, vertex, lon, lat in nodes.select(
        "id", "node_index", "longitude", "latitude"
    ).iter_rows():
        vertices[region].append((vertex, lon, lat))
    cities = defaultdict(list)
    city_regions = {}
    for region, city, lon, lat in (
        tables["sp2_cities"]
        .select("region_id", "id", "longitude", "latitude")
        .iter_rows()
    ):
        cities[region].append((city, lon, lat))
        city_regions[city] = region
    owners = dict(
        tables["sp2_territories"].select("id", "military_owner_id").iter_rows()
    )
    reverse = defaultdict(list)
    crossings = set()
    for a, b in (
        tables["sp2_region_adjacency"].select("source_id", "target_id").iter_rows()
    ):
        assert (regions[a] == 0) == (regions[b] == 0), (a, b)
        reverse[b].append(a)
        crossings.add((regions[a], regions[b]))
    for a, b in tables["sp2_shore_links"].select("source_id", "target_id").iter_rows():
        assert (regions[a] == 0) != (regions[b] == 0)
        reverse[b].append(a)
        crossings.add((regions[a], regions[b]))
    groups = tables["sp2_unit_groups"]
    counts = Counter()
    lengths = []
    active = tables["sp2_countries"].filter(pl.col("activated"))
    participating = set()
    routed = set()
    for actor, capital in active.select("id", "capital_id").iter_rows():
        target = city_regions.get(capital)
        costs = access_costs(actor, tables.get("sp2_treaties"), tables.get("sp2_wars"))
        allowed = {v for v, r in regions.items() if costs.get(owners.get(r)) in (1, 2)}
        if 10 not in costs.values():
            allowed.update(v for v, r in regions.items() if r == 0)
        reachable = {}
        for group in groups.filter(
            (pl.col("owner_id") == actor)
            & (pl.col("region_id") > 0)
            & pl.col("status").is_in([0, 1, 2, 3])
        ).iter_rows(named=True):
            if not overland_roster(state, actor, group["group_id"]):
                continue
            departure = group["region_id"]
            if not target or owners.get(target) != actor:
                counts["no_controlled_capital"] += 1
                continue
            if departure == target:
                counts["already_there"] += 1
                continue
            participating.add(actor)
            point = group["longitude"], group["latitude"]
            origin = _nearest(vertices[departure], point)[0]
            city, lon, lat = _nearest(cities[target], point)
            end = _nearest(vertices[target], (lon, lat))[0]
            if end not in reachable:
                reachable[end] = _reachable_sources(reverse, end, allowed)
            route = plan_land_route(state, group, target)
            assert (route is not None) == (origin in reachable[end]), (
                actor,
                group["group_id"],
            )
            if route is None:
                connected = origin in _reachable_sources(reverse, end, regions)
                counts["access" if connected else "disconnected"] += 1
                continue
            assert route.city == city and route.nodes[-1] == end
            assert [regions[v] for v in route.nodes] == route.regions
            assert all(v in allowed for v in route.nodes)
            assert all(
                edge in crossings for edge in pairwise([departure, *route.regions])
            )
            routed.add(actor)
            lengths.append(len(route.regions))
            counts["routed"] += 1
            counts["crossings"] += int(0 in route.regions)
    assert counts["crossings"] > 0
    assert lengths and max(lengths) > 1
    print(
        "Capital routes",
        dict(counts),
        "owners",
        len(routed),
        len(participating),
        "legs",
        min(lengths),
        max(lengths),
    )
