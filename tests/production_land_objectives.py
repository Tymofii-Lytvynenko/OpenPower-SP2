"""Installed land graph, controlled wars and scheduled foreign movement."""

import os
from collections import Counter
from pathlib import Path

import polars as pl
from production_peace import compare, war
from sp2.field_defense import _contacts, dispatch_defense
from sp2.interactive import start
from sp2.systems.region_control import occupied
from sp2.systems.sp2_military import (
    SP2MilitaryAction,
    _defense_order,
    execute_military_action,
)
from sp2.systems.sp2_movement import advance_group_movements
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config


def _start(tmp_path, monkeypatch, player):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, str(player)), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    return services, game


def _fronts(state, player):
    contacts = _contacts(state)
    active = set(state.tables["sp2_countries"].filter("activated")["id"])
    return sorted({
        (owner, other)
        for region, owner in state.tables["sp2_territories"].select("id", "country_id").iter_rows()
        if owner in active and owner != player
        for other in contacts.get(region, ())
        if other in active and other != owner
    })


def _conflict(opening, actor, target):
    state = GameState()
    state.restore_checkpoint(opening.create_checkpoint())
    state.globals["sp2_scheduled_countries"] = [(actor, state.time.total_minutes / 1440)]
    state.update_table("sp2_wars", pl.DataFrame({
        "war_id": [1], "is_active": [True], "declared_minute": [0],
        "master_attacking": [actor], "master_defending": [target],
        "attacking_side": [[actor]], "defending_side": [[target]],
        "attacker_wants_peace": [False], "defender_wants_peace": [True],
    }))
    return state


def _verify_front(state, actor, target):
    opening = state.tables["sp2_wars"]
    groups = set()
    targets = set()
    routed = set()

    def submit(move):
        assert move.country == actor and move.principal == f"ai_fiscal_{actor}"
        assert move.group not in groups
        if move.offensive:
            assert move.opponent == target and move.region
            assert state.tables["sp2_territories"].filter(pl.col("id") == move.region).select(
                "country_id", "military_owner_id"
            ).row(0) == (target, target)
            # Route the first proposed advance on each directed border. Other
            # assignments are checked for unique groups and correct authority.
            if not routed:
                if not _defense_order(state, move):
                    return False
                routed.add(move.group)
            targets.add(move.region)
        groups.add(move.group)
        return True

    assert dispatch_defense(state, submit) == len(groups)
    assert state.tables["sp2_wars"].equals(opening)
    if routed:
        active = state.tables["sp2_unit_groups"].filter(pl.col("group_id").is_in(sorted(routed)))
        assert active["attack_country_id"].item() == target
        assert active["path_waypoints"].to_list()[0][-1] in targets
        peace = SP2MilitaryAction(f"ai_fiscal_{actor}", "offer_peace", actor, war_id=1)
        result = execute_military_action(state, peace)
        assert result.accepted and not state.tables["sp2_wars"]["is_active"].item(), (actor, target, result)
        stopped = state.tables["sp2_unit_groups"].filter(pl.col("group_id").is_in(sorted(routed)))
        assert stopped["region_id"].equals(active["region_id"])
        assert stopped["path_waypoints"].to_list() == [[]]
        assert stopped["attack_country_id"].item() == stopped["action_at_dest"].item() == 0
    return len(targets)


def test_each_directed_border_in_isolation(tmp_path, monkeypatch):
    _, game = _start(tmp_path, monkeypatch, 184)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    fronts = _fronts(game.state, 184)
    counts = Counter()
    for actor, target in fronts:
        state = _conflict(game.state, actor, target)
        count = _verify_front(state, actor, target)
        counts["acted" if count else "held"] += 1
        counts["targets"] += count
    assert counts["acted"] and counts["held"] and counts["targets"] >= counts["acted"]
    print("BORDERS", len(fronts), len({a for a, _ in fronts}), dict(counts))


def _declare_distant_war(game):
    declaration = SP2MilitaryAction("ai_fiscal_89", "declare_war", 89, target_country_id=124)
    assert not game.execute(declaration).accepted
    assert execute_military_action(game.state, declaration).accepted
    assert game.execute(SP2MilitaryAction(PLAYER, "withdraw_peace", 124, war_id=1)).accepted


def test_distant_support_and_later_crossing_survive_reloads(tmp_path, monkeypatch):
    services, game = _start(tmp_path, monkeypatch, 124)
    _declare_distant_war(game)

    def forces():
        return game.state.tables["sp2_unit_groups"].filter(pl.col("owner_id") == 89)

    def fleet():
        return forces().filter(pl.col("group_id") == 1545).row(0, named=True)

    compare(tmp_path, services, game, 8, "before-station", player=124)
    assert fleet()["path_node_ids"] == [4969, 6034]
    assert fleet()["action_at_dest"] == 0 and fleet()["attack_country_id"] == 124
    assert forces().filter(pl.col("group_id") == 1544)["action_at_dest"].item() == 1
    assert not forces().filter(pl.col("region_id") > 0, pl.col("path_waypoints").list.contains(0)).height
    compare(tmp_path, services, game, 8, "sailing", player=124)
    assert fleet()["path_node_ids"] == [6034]
    compare(tmp_path, services, game, 4, "offshore", player=124)
    assert not fleet()["path_node_ids"] and not fleet()["attack_country_id"]
    point = game.state.tables["sp2_regions"].filter(pl.col("node_index") == 6034)
    assert (fleet()["longitude"], fleet()["latitude"]) == point.select("longitude", "latitude").row(0)
    compare(tmp_path, services, game, 4, "on-station", player=124)
    crossings = forces().filter(pl.col("wartime_passage"))
    assert crossings.height and 1587 in crossings["move_region_id"]
    assert not fleet()["path_node_ids"]
    compare(tmp_path, services, game, 11, "supported", player=124)
    assert not forces().filter(pl.col("wartime_passage")).height
    assert 1588 in occupied(game.state.tables, 89, 124)
    assert 1587 in game.state.tables["sp2_combat_arenas"].filter("is_active")["region_id"]
    print("DISTANT SUPPORT", crossings.height, occupied(game.state.tables, 89, 124))


def _declare_channel_war(game):
    declaration = SP2MilitaryAction("ai_fiscal_183", "declare_war", 183, target_country_id=85)
    assert not game.execute(declaration).accepted
    assert execute_military_action(game.state, declaration).accepted


def _departures():
    for gid, node in ((1614, 3366), (1615, 3044)):
        yield SP2MilitaryAction("ai_fiscal_183", "move_unit_group", 183, group_id=gid, naval_node=node)


def test_parked_groups_do_not_retry_the_same_unsupported_crossings(tmp_path, monkeypatch):
    _, game = _start(tmp_path, monkeypatch, 85)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    state = _conflict(game.state, 183, 85)
    for move in _departures():
        assert execute_military_action(state, move).accepted
    advance_group_movements(state, 6)
    attempts = []

    def submit(order):
        attempts.append((order.group, order.region))
        return _defense_order(state, order)

    assert dispatch_defense(state, submit) == 1
    assert attempts == [(1343, 1032)]


def test_departing_fleets_leave_only_the_overland_order_across_reloads(tmp_path, monkeypatch):
    services, game = _start(tmp_path, monkeypatch, 85)
    _declare_channel_war(game)
    compare(tmp_path, services, game, 8, "before-departure", player=85)
    for move in _departures():
        assert not game.execute(move).accepted
        assert execute_military_action(game.state, move).accepted

    def groups(*ids):
        return game.state.tables["sp2_unit_groups"].filter(pl.col("group_id").is_in(ids)).sort("group_id")

    def waiting():
        return groups(1330, 1334, 1341).select("region_id", "status", "path_waypoints").rows()

    parked = [(802, 0, []), (800, 0, []), (803, 0, [])]
    compare(tmp_path, services, game, 7, "departing", player=85)
    assert groups(1614, 1615).select("path_node_ids", "move_days_remaining").rows() == [
        ([3366], 1.0), ([3044], 1.0),
    ]
    assert waiting() == parked
    assert groups(1343)["path_waypoints"].to_list() == [[1032]]
    compare(tmp_path, services, game, 6, "overland", player=85)
    assert groups(1614, 1615)["path_node_ids"].to_list() == [[], []]
    assert waiting() == parked
    assert groups(1343)["region_id"].item() == 1032
    assert game.state.tables["sp2_combat_arenas"]["region_id"].to_list() == [1032]


def test_managed_crossings_hold_one_fleet_across_reloads(tmp_path, monkeypatch):
    services, game = _start(tmp_path, monkeypatch, 85)
    _declare_channel_war(game)

    def deployments():
        return game.state.tables["sp2_unit_groups"].filter(pl.col("owner_id") == 183)

    def verify_fleets():
        fleets = deployments().filter(pl.col("group_id").is_in([1614, 1615])).sort("group_id")
        assert fleets["bombard_region_id"].to_list() == [0, 1032]
        assert fleets["path_waypoints"].to_list()[0] == []

    compare(tmp_path, services, game, 15, "before-crossings", player=85)
    mobilizing = deployments().filter(pl.col("wartime_passage")).sort("group_id")
    assert mobilizing.select("group_id", "move_region_id").rows() == [(1330, 1034), (1334, 1031), (1341, 1033)]
    assert all(0 in path for path in mobilizing["path_waypoints"].to_list())
    assert deployments().filter(pl.col("group_id") == 1343)["path_waypoints"].to_list() == [[1032]]
    verify_fleets()
    compare(tmp_path, services, game, 5, "holding-support", player=85)
    assert deployments().filter(pl.col("wartime_passage")).height == 3
    verify_fleets()
    compare(tmp_path, services, game, 3, "at-sea", player=85)
    arrivals = deployments().filter(pl.col("group_id").is_in([1330, 1334, 1341])).sort("group_id")
    assert arrivals["region_id"].to_list() == [1034, 1031, 1033]
    assert not arrivals["wartime_passage"].any()
    assert occupied(game.state.tables, 183, 85) == [1031, 1034]
    assert set(game.state.tables["sp2_combat_arenas"]["region_id"]) == {1032, 1033}
    assert war(game)["attacking_side"] == [183] and war(game)["defending_side"] == [85]


def test_managed_attack_cancelled_during_mobilization_survives_reload(tmp_path, monkeypatch):
    services, game = _start(tmp_path, monkeypatch, 2)
    declaration = SP2MilitaryAction("ai_fiscal_70", "declare_war", 70, target_country_id=2)
    assert execute_military_action(game.state, declaration).accepted
    compare(tmp_path, services, game, 6, "before-peace", player=2)
    group = pl.col("group_id") == 493
    mobilizing = game.state.tables["sp2_unit_groups"].filter(group)
    assert mobilizing["path_waypoints"].to_list() == [[879, 58]]
    peace = SP2MilitaryAction("ai_fiscal_70", "offer_peace", 70, war_id=1)
    assert not game.execute(peace).accepted
    assert execute_military_action(game.state, peace).accepted
    assert not war(game)["is_active"]
    stopped = game.state.tables["sp2_unit_groups"].filter(group)
    assert stopped["path_waypoints"].to_list() == [[]]
    assert stopped["region_id"].equals(mobilizing["region_id"])
    assert stopped["attack_country_id"].item() == 0
    compare(tmp_path, services, game, 8, "after-peace", player=2)
    assert not occupied(game.state.tables, 70, 2)


def test_managed_advance_and_combat_across_reloads(tmp_path, monkeypatch):
    services, game = _start(tmp_path, monkeypatch, 2)
    declaration = SP2MilitaryAction("ai_fiscal_70", "declare_war", 70, target_country_id=2)
    assert not game.execute(declaration).accepted
    assert execute_military_action(game.state, declaration).accepted
    assert war(game)["attacking_side"] == [70] and war(game)["defending_side"] == [2]
    compare(tmp_path, services, game, 6, "planning", player=2)
    columns = ("move_region_id", "path_waypoints", "attack_country_id")
    groups = game.state.tables["sp2_unit_groups"]
    assert groups.filter(pl.col("group_id") == 493).select(columns).row(0) == (58, [879, 58], 2)
    assert not occupied(game.state.tables, 70, 2)
    compare(tmp_path, services, game, 5, "mobilized", player=2)
    groups = game.state.tables["sp2_unit_groups"]
    assert groups.filter(pl.col("group_id") == 493).select("region_id", "path_waypoints").row(0) == (879, [58])
    compare(tmp_path, services, game, 3, "crossing", player=2)
    assert occupied(game.state.tables, 70, 2) == [56, 57, 58, 67, 71]
    assert game.state.tables["sp2_combat_arenas"].filter("is_active")["region_id"].to_list() == [53]
    compare(tmp_path, services, game, 16, "advance", player=2)
    assert occupied(game.state.tables, 70, 2) == [54, 56, 57, 58, 63, 67, 71, 73]
    assert game.state.tables["sp2_combat_arenas"].height == 4
    assert war(game)["master_attacking"] == 70 and war(game)["master_defending"] == 2


if __name__ == "__main__":
    profile = Path(os.environ["OPENPOWER_USER_DATA_DIR"])
    if (profile / "sp2").exists():
        raise FileExistsError("Managed crossing requires an unused profile")
    os.environ.pop("OPENPOWER_SP2_SAVE", None)
    config = _config(Path(__file__).resolve().parents[1], profile)
    distant = os.getenv("OPENPOWER_NATIVE_PASSAGE") == "distant"
    session = start(SessionRequest(profile, None, PLAYER, "124" if distant else "85"), headless_services(config))
    if distant:
        _declare_distant_war(session)
        assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        for _ in range(8):
            session.advance(0.6)
        assert session.execute(ActionSetPaused(PLAYER, True)).accepted
    else:
        _declare_channel_war(session)
    assert session.execute(ActionSaveGame(PLAYER, "channel")).accepted
