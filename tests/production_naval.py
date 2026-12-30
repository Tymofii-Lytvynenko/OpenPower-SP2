"""Opt-in fleet projection and deterministic passage on the installed world."""

from itertools import pairwise
from pathlib import Path

import polars as pl
import pytest
from bilateral_fixture import existing_wars
from production_peace import compare, war
from sp2.battle_map import battle_markers, formations
from sp2.battle_review import ineffective, matchups
from sp2.interactive import start
from sp2.map_groups import deployed_groups
from sp2.systems.fleet_tracks import Track, closest_passage
from sp2.systems.naval_routes import fleet_engagements, near_contact, nearest_water
from sp2.systems.sp2_combat import create_combat_arena
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import STATUS_READY_TO_DEPLOY, can_participate
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def _fleet(session, gid=1463):
    return session.state.tables["sp2_unit_groups"].filter(pl.col("group_id") == gid).row(0, named=True)


def test_all_visible_map_groups_match_the_installed_rosters(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    state = start(SessionRequest(tmp_path, None, PLAYER, "2"), services).state
    tables = state.tables
    designs = dict(tables["sp2_unit_designs"].select("design_id", "unit_type_id").iter_rows())
    branches = dict(tables["sp2_unit_type_defs"].select("id", "category").iter_rows())
    rosters = {}
    for group, owner, design, qty in tables["sp2_units"].select("group_id", "owner_id", "design_id", "qty").iter_rows():
        if qty > 0:
            counts = rosters.setdefault((group, owner), [0] * 5)
            counts[branches[designs[design]]] += qty
    owners = tables["sp2_countries"].filter(pl.col("activated"))["id"].to_list()
    assert len(owners) == 194
    seen = set()
    for country in owners:
        markers = deployed_groups(state, country)
        for row in markers.iter_rows(named=True):
            key = int(row["id"]), int(row["owner"])
            foot, vehicles, aircraft, ships, nuclear = rosters[key]
            assert row["strength"] == sum(rosters[key]), key
            expected = (None,) * 4 if nuclear else (foot, vehicles, ships, aircraft)
            observed = tuple(row[f"{branch}_count"] for branch in ("infantry", "ground", "naval", "air"))
            assert observed == expected, key
            if row["current_region_id"] == 0:
                assert ships == row["strength"], key
            seen.add(key)
    assert state.globals["sp2_player_country_id"] == 2
    assert {(1463, 2), (1464, 2)} <= seen
    mixed = sum(sum(value > 0 for value in rosters[key]) > 1 for key in seen)
    assert (len(seen), mixed) == (1591, 1353)
    assert rosters[1463, 2] == [0, 0, 0, 9, 0]
    print("GROUPS", len(owners), len(seen), "mixed", mixed, "fleet", rosters[1463, 2])


def test_fleet_moves_only_at_sea_and_survives_checkpoint(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    tables = game.state.tables
    markers = deployed_groups(game.state).filter((pl.col("current_region_id") == 0) & (pl.col("owner") == "2"))
    assert markers["id"].to_list() == ["1463", "1464"]
    nodes = tables["sp2_regions"].filter(pl.col("id") == 0)
    ocean = nodes["node_index"].implode()
    water_edges = tables["sp2_region_adjacency"].filter(
        pl.col("source_id").is_in(ocean), pl.col("target_id").is_in(ocean)
    )
    assert nodes.height == 1437 and water_edges.height == 108042
    links = set(water_edges.select("source_id", "target_id").iter_rows())
    initial = _fleet(game)
    origin = nearest_water(tables, (initial["longitude"], initial["latitude"]))
    target = nearest_water(tables, (5.0, 38.0))
    assert target is not None and origin is not None
    for invalid in (7, 1465):
        assert not game.execute(
            SP2MilitaryAction(PLAYER, "move_unit_group", 2, group_id=invalid, naval_node=target)
        ).accepted
    receipt = game.execute(SP2MilitaryAction(PLAYER, "move_unit_group", 2, group_id=1463, naval_node=target))
    assert receipt.accepted, receipt
    route = _fleet(game)["path_node_ids"]
    print("Fleet", origin, route, "readiness", _fleet(game)["move_days_remaining"])
    assert len(route) >= 2 and route[-1] == target
    assert all(edge in links for edge in pairwise([origin, *route]))
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(9):
        game.advance(0.6)
    game.advance(0.3)
    mid = _fleet(game)
    assert mid["region_id"] == 0 and mid["status"] == 3
    assert mid["path_node_ids"] == route[1:]
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "fleet")).accepted
    restored = start(SessionRequest(tmp_path, "fleet", PLAYER, None), services)
    assert restored.state.time.is_paused and _fleet(restored) == mid
    for session in (game, restored):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(4 * len(route) - 5):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
    endpoint = _fleet(game)
    assert endpoint["status"] == 1 and endpoint["region_id"] == 0
    assert not endpoint["path_node_ids"] and not endpoint["path_waypoints"]
    point = nodes.filter(pl.col("node_index") == target).select("longitude", "latitude").row(0)
    assert (endpoint["longitude"], endpoint["latitude"]) == point
    assert restored.state.time == game.state.time
    assert restored.state.tables.keys() == game.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    print("Fleet arrived", point, len(game.state.tables), "matching tables")
    units = game.state.tables["sp2_units"]
    roster = units.filter(pl.col("group_id").is_in([1463, 1464])).sort("unit_id")
    merge = SP2MilitaryAction(PLAYER, "move_unit_group", 2, group_id=1463, merge_with_group_id=1464)
    receipt = game.execute(merge)
    assert receipt.accepted, receipt
    legs = _fleet(game)["path_node_ids"]
    assert legs
    for _ in range(4 * len(legs)):
        game.advance(0.6)
    assert 1463 not in game.state.tables["sp2_unit_groups"]["group_id"]
    joined = game.state.tables["sp2_units"].filter(pl.col("group_id") == 1464).sort("unit_id")
    assert joined.drop("group_id").equals(roster.drop("group_id"))
    print("Fleet merge", len(legs), "legs", joined.height, "unit records")


def test_fleet_attack_restore_and_retreat(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    tables = game.state.tables
    others = ~pl.col("group_id").is_in([1463, 1543])
    # The first detailed encounter adds two nullable ammunition columns.
    before = tables["sp2_units"].filter(others).sort("unit_id").with_columns(
        pl.lit(None, dtype=pl.Int64).alias("missile_count"),
        pl.lit(None, dtype=pl.Float64).alias("no_more_missiles_day"),
    )
    control = tables["sp2_territories"]["military_owner_id"]
    order = SP2MilitaryAction(
        PLAYER, "move_unit_group", 2, group_id=1463, attack_country_id=87, attack_group_id=1543
    )
    receipt = game.execute(order)
    assert receipt.accepted and "attacking fleet 1543" in receipt.message
    bystander = _fleet(game, 1464)
    assert len(_fleet(game)["path_node_ids"]) == 5
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(23 * 0.6)
    assert "sp2_combat_arenas" not in tables
    game.advance(0.6)
    arena = tables["sp2_combat_arenas"].row(0, named=True)
    assert arena["is_active"] and arena["region_id"] == 0
    assert arena["fleet_ids"] == [1463, 1543]
    assert battle_markers(game.state)["anchor_longitude"].item() == _fleet(game, 1543)["longitude"]
    assert formations(game.state, arena)
    assert game.execute(ActionSaveGame(PLAYER, "naval")).accepted
    restored = start(SessionRequest(tmp_path, "naval", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted

    def compare():
        assert game.state.time == restored.state.time
        assert game.state.tables.keys() == restored.state.tables.keys()
        for key, table in game.state.tables.items():
            assert table.equals(restored.state.tables[key]), key
        assert tables["sp2_units"].filter(others).sort("unit_id").equals(before)
        assert _fleet(game, 1464) == bystander
        assert control.equals(tables["sp2_territories"]["military_owner_id"])

    for _ in range(36):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
    compare()
    battle = tables["sp2_combat_arenas"].row(0, named=True)
    assert battle["casualties_attacker"] > 0 and battle["casualties_defender"] > 0
    strategies = tables["sp2_battle_strategies"]
    retreat = strategies.filter(
        pl.col("retreat") & pl.col("domain").is_in(["Naval", "Any"])
    )["strategy_id"][0]
    for branch in (game, restored):
        assert branch.execute(SP2MilitaryAction(
            PLAYER, "battle_strategy", 2, arena_id=arena["arena_id"], strategy_id=retreat
        )).accepted
    for days in range(1, 121):
        game.advance(0.6)
        restored.advance(0.6)
        if not tables["sp2_combat_arenas"]["is_active"].item():
            break
    compare()
    assert tables["sp2_combat_arenas"]["winner_country_id"].item() == 87
    assert _fleet(game)["region_id"] == 0 and _fleet(game)["status"] == 1
    print("NAVAL retreat day", 60 + days, "matched", len(tables), "tables")


def test_installed_efficiencies_and_all_foreign_fleet_pairs(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    tables = game.state.tables
    matrix = matchups(game.state)
    zeros = set()
    for row in tables["sp2_combat_efficiency"].iter_rows(named=True):
        pair = row["attacker_type_id"], row["target_type_id"]
        if row["gun_efficiency"] == row["missile_efficiency"] == 0:
            zeros.add(pair)
        assert matrix[pair] == (pair not in zeros)
    assert len(matrix) == 400
    designs = dict(tables["sp2_unit_designs"].select("design_id", "unit_type_id").iter_rows())
    at_sea = tables["sp2_unit_groups"].filter(pl.col("region_id") == 0)
    fleets = {(g["group_id"], g["owner_id"]): set() for g in at_sea.iter_rows(named=True) if can_participate(g)}
    reserves = at_sea.filter(pl.col("status") == STATUS_READY_TO_DEPLOY)
    assert len(fleets) == 154 and reserves.height == 194
    assert not set(fleets).intersection(reserves.select("group_id", "owner_id").iter_rows())
    for group, owner, design, qty in tables["sp2_units"].select("group_id", "owner_id", "design_id", "qty").iter_rows():
        if qty > 0 and (group, owner) in fleets:
            fleets[group, owner].add(designs[design])
    assert fleets and all(fleets.values())
    pairs = excluded = 0
    for (_, actor), source in fleets.items():
        for (_, opponent), target in fleets.items():
            if actor == opponent:
                continue
            expected = {(a, b) for a in source for b in target} <= zeros
            assert ineffective(matrix, source, target) == expected
            pairs += 1
            excluded += expected
    print("MATCHUPS", len(matrix), len(zeros), len(fleets), pairs, excluded)
    # A split or attrition can leave a single type even when every opening
    # group has another weapon. Compare every such type and original mix.
    groups = tables["sp2_unit_groups"].filter(pl.col("region_id") > 0)
    land = {(g["group_id"], g["owner_id"]): set() for g in groups.iter_rows(named=True) if can_participate(g)}
    for group, owner, design, qty in tables["sp2_units"].select("group_id", "owner_id", "design_id", "qty").iter_rows():
        if qty > 0 and (group, owner) in land:
            land[group, owner].add(designs[design])
    assert len(land) == 1437 and all(land.values())
    for domain, rosters in (("land", land), ("sea", fleets)):
        mixes = {frozenset(roster) for roster in rosters.values()}
        projected = mixes | {frozenset([kind]) for mix in mixes for kind in mix}
        excluded = 0
        for source in projected:
            for target in projected:
                expected = {(a, b) for a in source for b in target} <= zeros
                assert ineffective(matrix, source, target) == expected
                excluded += expected
        assert excluded > 0
        print("MIXES", domain, len(mixes), len(projected) ** 2, excluded)


@pytest.mark.parametrize("managed", [False, True])
def test_foreign_decision_against_an_unhittable_fleet(tmp_path, monkeypatch, managed):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1" if managed else "0")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(SP2MilitaryAction(
        PLAYER, "split_group", 2, group_id=1463, split_units=((51, 4),), split_source_qty=9,
    )).accepted
    tables = game.state.tables
    source = tables["sp2_units"].filter(pl.col("unit_id") == 51)["group_id"].item()
    existing_wars(game.state, 32, [2])
    # Stage only the contact. The installed units, formations, clock and
    # country controller decide whether the defender can fight and when to leave.
    groups = tables["sp2_unit_groups"]
    point = groups.filter(pl.col("group_id") == 1491).select("longitude", "latitude").row(0)
    game.state.update_table("sp2_unit_groups", groups.with_columns(
        pl.when(pl.col("group_id") == source).then(point[i]).otherwise(pl.col(key)).alias(key)
        for i, key in enumerate(("longitude", "latitude"))
    ))
    ident = create_combat_arena(game.state, 0, 2, 32, fleets=(source, 1491), midpoint=point)
    compare(tmp_path, services, game, 2, "before_review", player=2)
    assert not game.state.tables["sp2_arena_unit_positions"]["is_retreating"].any()
    compare(tmp_path, services, game, 1, "decision", player=2)
    positions = game.state.tables["sp2_arena_unit_positions"].filter(pl.col("arena_id") == ident)
    assert positions.filter(pl.col("country_id") == 2).select("unit_type_id", "strategy_id").row(0) == (9, 0)
    defender = positions.filter(pl.col("country_id") == 32)
    assert defender["unit_type_id"].item() == 17
    assert defender["is_retreating"].item() is managed
    assert defender["strategy_id"].item() == (102202 if managed else 0)
    compare(tmp_path, services, game, 3, "withdrawal", player=2)
    result = game.state.tables["sp2_combat_arenas"].filter(pl.col("arena_id") == ident).row(0, named=True)
    assert result["is_active"] is not managed
    assert result["winner_country_id"] == (2 if managed else 0)
    assert result["casualties_attacker"] == result["casualties_defender"] == 0
    assert (1491 in fleet_engagements(game.state.tables)) is not managed
    assert war(game)["is_active"]


def test_coalition_reinforcement_retreat_and_legacy_contact(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=87)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(51 * 0.6)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    tables = game.state.tables
    first = pl.col("arena_id") == 1
    arena = tables["sp2_combat_arenas"].filter(first).row(0, named=True)
    assert arena["attacker_countries"] == [32, 177] and arena["fleet_ids"] == [1463, 1491, 1609]
    strategies = tables["sp2_battle_strategies"]
    retreat = strategies.filter(pl.col("retreat") & pl.col("domain").is_in(["Naval", "Any"]))
    order = SP2MilitaryAction("ai_fiscal_177", "battle_strategy", 177, arena_id=1, strategy_id=retreat["strategy_id"][0])
    assert not game.execute(order).accepted
    assert execute_military_action(game.state, order).accepted
    compare(tmp_path, services, game, 1, "reinforcement_retreat", player=2)
    arena = tables["sp2_combat_arenas"].filter(first).row(0, named=True)
    assert arena["is_active"] and arena["attacker_countries"] == [32]
    assert arena["attacker_participants"] == [32, 177]
    assert arena["fleet_ids"] == [1463, 1491] and 1609 not in fleet_engagements(tables)
    assert _fleet(game, 1609)["status"] == 1
    assert tables["sp2_combat_arenas"].filter(~first)["fleet_ids"].to_list() == [[1464, 1477]]

    # Earlier saves retained withdrawn fleets in contacts that continued without them.
    clean = tables["sp2_combat_arenas"]
    game.state.update_table("sp2_combat_arenas", clean.with_columns(
        pl.when(first).then(pl.lit([1463, 1491, 1609, 1609])).otherwise(pl.col("fleet_ids")).alias("fleet_ids")
    ))
    assert game.execute(ActionSaveGame(PLAYER, "stale_contact")).accepted
    restored = start(SessionRequest(tmp_path, "stale_contact", PLAYER, None), services)
    assert restored.state.tables["sp2_combat_arenas"].equals(clean)
    assert 1609 not in fleet_engagements(restored.state.tables)
    assert restored.state.globals["sp2_player_country_id"] == 2
    game.state.update_table("sp2_combat_arenas", clean)
    for branch in (game, restored):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(3):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        assert game.state.time == restored.state.time
        assert tables.keys() == restored.state.tables.keys()
        for name, table in tables.items():
            assert table.equals(restored.state.tables[name]), name
    print("RESTORED CONTACT", len(tables), "matching tables after three days")


@pytest.mark.parametrize("coalition", [False, True])
def test_managed_opponent_sends_two_fleets_without_taking_player_control(tmp_path, monkeypatch, coalition):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    if coalition:
        assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 2, target_country_id=87)).accepted
        assert war(game)["attacking_side"] == [2]
        assert war(game)["defending_side"] == [
            87, 17, 32, 46, 48, 63, 68, 70, 77, 80, 104, 123, 129, 138, 139, 161, 177, 183, 184,
        ]
        compare(tmp_path, services, game, 7, "coalition_orders", player=2)
        groups = game.state.tables["sp2_unit_groups"]
        assert groups.filter(pl.col("attack_country_id") == 2).select(
            "owner_id", "group_id",
        ).sort("owner_id").rows() == [(17, 1477), (32, 1491)]
        for gid in (1463, 1464, 1542, 1543):
            assert not _fleet(game, gid)["attack_country_id"]
        compare(tmp_path, services, game, 53, "coalition_contact", player=2)
        arenas = game.state.tables["sp2_combat_arenas"].sort("arena_id")
        assert arenas["fleet_ids"].to_list() == [[1463, 1491, 1609], [1464, 1477]]
        assert battle_markers(game.state).height == 2
        assert game.state.globals["sp2_player_country_id"] == 2
        assert "ai_fiscal_2" not in game.state.globals["sp2_controllers"]
        return
    existing_wars(game.state, 87, (2,))
    assert war(game)["attacking_side"] == [2] and war(game)["defending_side"] == [87]
    control = game.state.tables["sp2_territories"]["military_owner_id"]
    compare(tmp_path, services, game, 7, "orders", player=2)
    for gid, target, legs in ((1543, 1464, 4), (1542, 1463, 5)):
        fleet, enemy = _fleet(game, gid), _fleet(game, target)
        assert fleet["status"] == 0 and fleet["move_days_remaining"] == 4
        assert len(fleet["path_node_ids"]) == legs
        assert fleet["attack_country_id"] == 2
        assert (fleet["attack_longitude"], fleet["attack_latitude"]) == (
            enemy["longitude"], enemy["latitude"]
        )
        assert not enemy["path_node_ids"] and not enemy["attack_country_id"]
    compare(tmp_path, services, game, 20, "first_contact", player=2)
    assert game.state.tables["sp2_combat_arenas"]["fleet_ids"].to_list() == [[1464, 1543]]
    assert _fleet(game, 1542)["status"] == 3 and not _fleet(game, 1463)["path_node_ids"]
    compare(tmp_path, services, game, 4, "second_contact", player=2)
    arenas = game.state.tables["sp2_combat_arenas"].sort("arena_id")
    assert arenas["fleet_ids"].to_list() == [[1464, 1543], [1463, 1542]]
    assert arenas.select("attacker_country_id", "defender_country_id", "region_id").rows() == [
        (87, 2, 0), (87, 2, 0)
    ]
    assert battle_markers(game.state).height == 2
    compare(tmp_path, services, game, 29, "parallel_battles", player=2)
    assert control.equals(game.state.tables["sp2_territories"]["military_owner_id"])
    assert game.state.tables["sp2_wars"].height == 1
    print("FOREIGN FLEETS", game.state.tables["sp2_combat_arenas"].select(
        "fleet_ids", "rounds_resolved", "casualties_attacker", "casualties_defender"
    ).rows())


def test_passage_off_libya_before_the_next_water_vertex(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "70"), services)
    source = _fleet(game, 1529)
    other = _fleet(game, 1553)
    assert (source["owner_id"], other["owner_id"]) == (70, 101)
    point = (other["longitude"], other["latitude"])
    nodes = game.state.tables["sp2_regions"]
    target = nodes.filter(pl.col("node_index") == 4218).select("longitude", "latitude").row(0)
    assert not near_contact((source["longitude"], source["latitude"]), point)
    assert not near_contact(target, point)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "neutral")).accepted
    neutral = start(SessionRequest(tmp_path, "neutral", PLAYER, None), services)
    assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 70, target_country_id=101)).accepted
    for branch in game, neutral:
        assert branch.execute(SP2MilitaryAction(
            PLAYER, "move_unit_group", 70, group_id=1529, naval_node=4218
        )).accepted
        assert _fleet(branch, 1529)["path_node_ids"] == [4218]
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
        branch.advance(6 * 0.6)
        assert "sp2_combat_arenas" not in branch.state.tables
        assert _fleet(branch, 1529)["move_days_remaining"] == 2
    neutral.advance(2 * 0.6)
    assert "sp2_combat_arenas" not in neutral.state.tables
    end = _fleet(neutral, 1529)
    assert (end["longitude"], end["latitude"]) == target
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    compare(tmp_path, services, game, 1, "crossing", player=70)
    battle, = game.state.tables["sp2_combat_arenas"].iter_rows(named=True)
    assert battle["is_active"] and battle["fleet_ids"] == [1529, 1553]
    stopped = _fleet(game, 1529)
    contact = (stopped["longitude"], stopped["latitude"])
    assert not stopped["path_node_ids"] and near_contact(contact, point)
    assert battle["longitude"] == pytest.approx((point[0] + contact[0]) / 2)
    assert battle["latitude"] == pytest.approx((point[1] + contact[1]) / 2)
    print("SEA PASSAGE", contact, point, target)


def test_opposing_tracks_on_every_installed_water_link(tmp_path, monkeypatch):
    """Geometry only. Opposite vessels taking equal time must meet at half time."""
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    tables = game.state.tables
    points = {
        node: (x, y) for node, x, y in tables["sp2_regions"].filter(pl.col("id") == 0)
        .select("node_index", "longitude", "latitude").iter_rows()
    }
    links = tables["sp2_region_adjacency"].filter(
        pl.col("source_id").is_in(list(points)), pl.col("target_id").is_in(list(points)),
    ).select("source_id", "target_id")
    assert len(points) == 1437 and links.height == 108042
    assert set(links.iter_rows()) == {(b, a) for a, b in links.iter_rows()}
    wrap = opposite = 0
    for a, b in links.iter_rows():
        origin, finish = points[a], points[b]
        dx = abs(origin[0] - finish[0])
        wrap += dx > 180
        opposite += dx == 180
        lon = (origin[0] + finish[0]) / 2 + (180 if dx > 180 else 0)
        expected = ((lon + 180) % 360 - 180, (origin[1] + finish[1]) / 2)
        for left in (4, 3.75, 2 + 1 / 24):
            forward = Track(origin, finish, left, 4)
            reverse = Track(finish, origin, left, 4)
            time = closest_passage(forward, reverse, 0, left)
            assert time is not None and time.elapsed == left - 2, (a, b, time, left)
            assert forward.at(time) == reverse.at(time) == expected, (a, b, left)
    assert wrap == 19940 and opposite == 4
    print("WATER LINKS", links.height, wrap, opposite)
