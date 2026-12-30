"""Installed-world contact and third-country recovery without staged armies or treaties."""

import os
from pathlib import Path

import polars as pl
from production_annexation import declaration
from production_peace import compare, war
from sp2.battle_map import battle_markers
from sp2.interactive import start
from sp2.session_host import SP2HeadlessSession
from sp2.systems.region_control import occupied
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def approach(tmp_path):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "90"), services)
    initial = game.state.tables["sp2_units"]
    assert occupied(game.state.tables, 86, 66) == [1090]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    for group in (684, 682):
        if group == 682:
            # The first route also crosses 1126. Offset departure by one day.
            compare(tmp_path, services, game, 1, "stagger", player=90)
        result = game.execute(SP2MilitaryAction(
            PLAYER, "move_unit_group", 90, group_id=group,
            target_region_id=1090, attack_country_id=86, attack_group_id=617,
        ))
        assert result.accepted, result
    assert war(game)["defending_side"] == [86]
    compare(tmp_path, services, game, 4, "ready", player=90)
    assert "sp2_combat_arenas" not in game.state.tables
    approaching = game.state.tables["sp2_unit_groups"].filter(pl.col("group_id").is_in([682, 684]))
    assert approaching.select("region_id", "status", "path_waypoints").rows() == [(1126, 3, [1090])] * 2
    return services, game, initial


def test_two_arrivals_one_arena_then_restore_third_party(tmp_path, monkeypatch):
    for name in ("OPENPOWER_SP2_SAVE", "OPENPOWER_SP2_FOREIGN_MANAGEMENT"):
        monkeypatch.delenv(name, raising=False)
    services, game, initial = approach(tmp_path)
    compare(tmp_path, services, game, 1, "simultaneous", player=90)
    first = game.state.tables
    assert first["sp2_combat_arenas"].height == 1
    assert first["sp2_combat_arenas"]["is_active"].item()
    center = first["sp2_combat_arenas"].select("longitude", "latitude").row(0)
    target = first["sp2_unit_groups"].filter(pl.col("group_id") == 617)
    assert center == target.select("longitude", "latitude").row(0)
    assert battle_markers(game.state).select("anchor_longitude", "anchor_latitude").row(0) == center
    groups = first["sp2_unit_groups"].filter(pl.col("group_id").is_in([682, 684]))
    assert groups.select("region_id", "status", "path_waypoints").rows() == [(1090, 5, [])] * 2
    assert not game.state.globals.get("sp2_control_events")
    compare(tmp_path, services, game, 38, "fighting", player=90)
    assert occupied(game.state.tables, 86, 66) == [1090]
    assert not game.state.globals.get("sp2_control_events")
    compare(tmp_path, services, game, 1, "outcome", player=90)
    final = game.state.tables
    arena = final["sp2_combat_arenas"].row(0, named=True)
    assert (arena["longitude"], arena["latitude"]) == center
    assert battle_markers(game.state).is_empty()
    assert not arena["is_active"] and arena["winner_country_id"] == 90
    assert final["sp2_territories"].filter(pl.col("id") == 1090).select(
        "country_id", "military_owner_id"
    ).row(0) == (66, 66)
    owner = final["sp2_countries"].filter(pl.col("id") == 66)
    assert owner["pop_political_control"].item() == owner["population"].item() > 0
    assert not occupied(final, 90, 66) and not game.execute(declaration(90, 66, (1090,))).accepted
    for side, ids in (("attacker", [682, 684]), ("defender", [617])):
        members = pl.col("group_id").is_in(ids)
        loss = initial.filter(members)["qty"].sum() - final["sp2_units"].filter(members)["qty"].sum()
        assert loss == sum(arena[side + "_losses"]) == arena["casualties_" + side]
    compare(tmp_path, services, game, 1, "recovered", player=90)
    report, = game.state.globals["sp2_control_events"]
    assert (report["region"], report["previous"], report["country"], report["owner"]) == (1090, 86, 66, 66)
    assert war(game)["defending_side"] == [86]
    print("RECOVERY", report, arena["winner_country_id"], arena["rounds_resolved"], flush=True)


def observe(profile):
    # As in war_observer_fixture, the conflict predates player selection.
    installation = discover_sp2_installation()
    world = build_sp2_world(installation.mod_dir / "save" / "usa_day0.gss", installation.root)
    result = execute_military_action(world, SP2MilitaryAction(
        "player", "move_unit_group", 90, group_id=684,
        target_region_id=1090, attack_country_id=86, attack_group_id=617,
    ))
    assert result.accepted, result.reason
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    observer = SP2HeadlessSession.create(
        world, player_country_id=66, player_id=PLAYER, services=services,
    )
    observer.advance_days(6)
    assert world.tables["sp2_combat_arenas"]["is_active"].item()
    observer.save(profile / "sp2", "relief")


if __name__ == "__main__":
    profile = Path(os.environ["OPENPOWER_USER_DATA_DIR"])
    if os.getenv("OPENPOWER_NATIVE_BATTLE_OBSERVER") == "1":
        observe(profile)
    else:
        _, session, _ = approach(profile)
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        for _ in range(32):
            session.advance(0.6)
        assert session.execute(ActionSetPaused(PLAYER, True)).accepted
        assert session.state.tables["sp2_combat_arenas"]["is_active"].item()
        assert session.execute(ActionSaveGame(PLAYER, "relief")).accepted
