"""Opt-in installed-world checks across mobilization, occupation and a live battle."""

from pathlib import Path

import polars as pl
import pytest
from bilateral_fixture import existing_wars
from production_annexation import declaration
from production_peace import compare, create, war
from sp2.interactive import start
from sp2.systems.annexation import TABLE
from sp2.systems.battle_orders import battle_options
from sp2.systems.region_control import occupied
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSetGameSpeed
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_recapture_cancels_each_annexation_before_peace(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game = create(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    result = game.execute(declaration(177, 45, (534, 535)))
    assert result.accepted, result
    compare(tmp_path, services, game, 4, "mobilize")
    groups = game.state.tables["sp2_unit_groups"].filter(
        (pl.col("owner_id") == 45) & (pl.col("path_waypoints").list.len() > 0)
    )
    assert groups.sort("group_id").select("group_id", "path_waypoints", "move_days_remaining").rows() == [
        (324, [534], 4.0), (325, [537, 538, 535], 4.0),
    ]
    assert not war(game)["defender_wants_peace"]
    compare(tmp_path, services, game, 2, "prepare")
    assert game.execute(SP2MilitaryAction(PLAYER, "offer_peace", 177, war_id=1)).accepted
    compare(tmp_path, services, game, 3, "first")
    assert occupied(game.state.tables, 177, 45) == [535]
    assert game.state.tables[TABLE].sort("region_id")["status"].to_list() == ["cancelled", "pending"]
    compare(tmp_path, services, game, 2, "second")
    assert not occupied(game.state.tables, 177, 45)
    assert game.state.tables[TABLE]["status"].to_list() == ["cancelled", "cancelled"]
    assert war(game)["is_active"]
    reports = game.state.globals["sp2_control_events"]
    assert [(r["region"], r["previous"], r["country"]) for r in reports] == [(534, 177, 45), (535, 177, 45)]
    compare(tmp_path, services, game, 9, "peace")
    assert not war(game)["is_active"]


@pytest.mark.parametrize("coalition", [False, True])
def test_counterattack_and_withdrawal_across_reloads(tmp_path, monkeypatch, coalition):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    if not coalition:
        existing_wars(game.state, 70, [2])
    order = SP2MilitaryAction(PLAYER, "move_unit_group", 2, group_id=7, target_region_id=878, attack_country_id=70)
    assert game.execute(order).accepted
    if coalition:
        assert {17, 32, 70} <= set(war(game)["defending_side"])
    else:
        assert war(game)["defending_side"] == [70]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    compare(tmp_path, services, game, 9, "capture", player=2)
    assert occupied(game.state.tables, 2, 70) == [878]
    assert not war(game)["defender_wants_peace"]
    compare(tmp_path, services, game, 13, "respond", player=2)
    groups = game.state.tables["sp2_unit_groups"]
    assert groups.filter(pl.col("group_id") == 493)["path_waypoints"].to_list() == [[879, 878]]
    compare(tmp_path, services, game, 6, "engage", player=2)
    arenas = game.state.tables["sp2_combat_arenas"]
    sea = arenas.filter(pl.col("region_id") == 0)
    if coalition:
        assert sea.is_empty()
        inbound = game.state.tables["sp2_unit_groups"].filter(pl.col("attack_country_id") == 2)
        assert inbound.filter(pl.col("group_id").is_in([1477, 1491])).sort("group_id").select(
            "group_id", "owner_id"
        ).rows() == [(1477, 17), (1491, 32)]
    else:
        assert sea.sort("arena_id")["fleet_ids"].to_list() == [[1464, 1529], [1463, 1530]]
        assert sea["is_active"].all()
    land = arenas.filter(pl.col("region_id") == 878)
    assert land.height == 1
    arena = land.row(0, named=True)
    assert (arena["region_id"], arena["attacker_countries"], arena["defender_countries"]) == (878, [70], [2])
    assert arena["is_active"] and war(game)["master_attacking"] == 2
    retreat = next(s for s in battle_options(game.state.tables, 878) if s["retreat"])
    result = game.execute(SP2MilitaryAction(
        PLAYER, "battle_strategy", 2, arena_id=arena["arena_id"], strategy_id=retreat["strategy_id"],
    ))
    assert result.accepted, result
    if coalition:
        compare(tmp_path, services, game, 2, "before_contact", player=2)
        assert not game.state.tables["sp2_combat_arenas"]["is_active"].any()
        compare(tmp_path, services, game, 1, "first_ally", player=2)
        active = game.state.tables["sp2_combat_arenas"].filter("is_active")
        assert active["fleet_ids"].to_list() == [[1463, 1491]]
    compare(tmp_path, services, game, 12 if coalition else 15, "retreat", player=2)
    settled = game.state.tables["sp2_combat_arenas"].filter(pl.col("arena_id") == arena["arena_id"])
    assert settled["winner_country_id"].item() == 70
    assert not settled["is_active"].item()
    remaining = game.state.tables["sp2_combat_arenas"].filter("is_active").sort("arena_id")
    if coalition:
        assert remaining["fleet_ids"].to_list() == [[1463, 1491]]
        compare(tmp_path, services, game, 2, "second_approach", player=2)
        active = game.state.tables["sp2_combat_arenas"].filter("is_active")
        assert active["fleet_ids"].to_list() == [[1463, 1491]]
        compare(tmp_path, services, game, 1, "second_ally", player=2)
        active = game.state.tables["sp2_combat_arenas"].filter("is_active").sort("arena_id")
        assert active["fleet_ids"].to_list() == [[1463, 1491], [1464, 1477]]
    else:
        assert remaining["fleet_ids"].to_list() == sea.sort("arena_id")["fleet_ids"].to_list()
    assert not game.state.tables["sp2_arena_unit_positions"]["is_retreating"].any()
    print("AFTER RETREAT", game.state.tables["sp2_combat_arenas"].select(
        "arena_id", "region_id", "fleet_ids", "is_active", "winner_country_id"
    ).rows())
    assert not occupied(game.state.tables, 2, 70)
    assert [(r["region"], r["country"]) for r in game.state.globals["sp2_control_events"]] == [(878, 2), (878, 70)]
