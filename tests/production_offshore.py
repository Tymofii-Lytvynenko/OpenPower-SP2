"""An installed offshore order must travel, survive restore and respect cancellation."""

import os
from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.interactive import start
from sp2.systems.offshore import capable_fleets
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

ORDER = SP2MilitaryAction(
    PLAYER, "bombard_region", 184, target_country_id=114, target_region_id=1338, group_id=1619,
)


def prepare(profile):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    points = game.state.tables["sp2_bombardment_points"]
    assert points.height == 1380 and points["region_id"].n_unique() == 1061
    assert ORDER.group_id in capable_fleets(game.state.tables, 184)
    assert game.execute(ActionSaveGame(PLAYER, "offshore")).accepted
    return game, services


def _read(game, name, key, value):
    return game.state.tables[name].filter(pl.col(key) == value).row(0, named=True)


def _ship(game):
    return _read(game, "sp2_unit_groups", "group_id", 1619)


def _region(game):
    return _read(game, "sp2_territories", "id", 1338)


def test_installed_bombardment_survives_passage_and_ceases_on_order(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    game, services = prepare(tmp_path)
    initial = _region(game)
    assert game.execute(ORDER).accepted
    assert not game.execute(ORDER).accepted
    assert game.state.tables["sp2_wars"].select("master_attacking", "master_defending").rows() == [(184, 114)]
    assert _ship(game)["path_node_ids"] == [4231]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(6 * 0.6)
    assert _ship(game)["status"] == 3
    assert game.execute(ActionSaveGame(PLAYER, "sailing")).accepted
    replay = start(SessionRequest(tmp_path, "sailing", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(2):
        game.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(game.state, replay.state)
        assert _region(game)["infrastructure"] == initial["infrastructure"]
    arrived = _ship(game)
    assert not arrived["path_node_ids"] and arrived["bombard_region_id"] == 1338
    points = game.state.tables["sp2_bombardment_points"].filter(pl.col("region_id") == 1338)
    assert (arrived["longitude"], arrived["latitude"]) in points.select("longitude", "latitude").rows()
    assert game.state.globals["sp2_next_bombardment_minute"] == game.state.time.total_minutes + 1440
    assert game.execute(ActionSaveGame(PLAYER, "stationed")).accepted
    stopped = start(SessionRequest(tmp_path, "stationed", PLAYER, None), services)
    peace = start(SessionRequest(tmp_path, "stationed", PLAYER, None), services)
    assert stopped.execute(SP2MilitaryAction(PLAYER, "cancel_move", 184, group_id=1619)).accepted
    assert peace.execute(SP2MilitaryAction(PLAYER, "offer_peace", 184, war_id=1)).accepted
    for branch in stopped, peace:
        assert not _ship(branch)["bombard_region_id"]
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
        branch.advance(0.6)
        assert _region(branch)["infrastructure"] == initial["infrastructure"]
        assert "sp2_next_bombardment_minute" not in branch.state.globals
    game.advance(0.6)
    replay.advance(0.6)
    _matched(game.state, replay.state)
    result = _region(game)
    assert result["infrastructure"] < initial["infrastructure"]
    assert sum(result["resource_production"]) < sum(initial["resource_production"])
    assert game.execute(ActionSaveGame(PLAYER, "firing")).accepted
    restored = start(SessionRequest(tmp_path, "firing", PLAYER, None), services)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(5):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        _matched(game.state, restored.state)
    print("OFFSHORE", initial["infrastructure"], result["infrastructure"], len(game.state.tables), "tables")


def test_foreign_fleet_chooses_one_coast_and_keeps_its_mission_after_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "12"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    # Stage the war on the server. Only the scheduled foreign planner may select a mission.
    war = SP2MilitaryAction("ai_fiscal_184", "declare_war", 184, target_country_id=12)
    assert not game.execute(war).accepted
    assert execute_military_action(game.state, war).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(16):
        game.advance(0.6)
    fleet = _read(game, "sp2_unit_groups", "group_id", 1616)
    assert fleet["bombard_region_id"] == 220 and fleet["path_node_ids"] == [3775, 4423]
    assert game.execute(ActionSaveGame(PLAYER, "foreign")).accepted
    replay = start(SessionRequest(tmp_path, "foreign", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    control = None
    for day in range(17, 34):
        game.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(game.state, replay.state)
        missions = game.state.tables["sp2_unit_groups"].filter(pl.col("bombard_region_id") > 0)
        assert missions.select("group_id", "owner_id", "bombard_region_id").rows() == [(1616, 184, 220)]
        assert bool(missions["path_node_ids"][0].len()) == (day < 28)
        if day < 28:
            assert "sp2_next_bombardment_minute" not in game.state.globals
        elif day == 28:
            assert game.state.globals["sp2_next_bombardment_minute"] == game.state.time.total_minutes + 1440
            assert game.execute(ActionSaveGame(PLAYER, "arrived")).accepted
            control = start(SessionRequest(tmp_path, "arrived", PLAYER, None), services)
            cancel = SP2MilitaryAction("ai_fiscal_184", "cancel_move", 184, group_id=1616)
            assert execute_military_action(control.state, cancel).accepted
            assert control.execute(ActionSetPaused(PLAYER, False)).accepted
        elif day == 29:
            # Infrastructure also changes in a world without bombardment.
            assert control is not None
            control.advance(0.6)
            baseline = _read(control, "sp2_territories", "id", 220)["infrastructure"]
            current = _read(game, "sp2_territories", "id", 220)["infrastructure"]
            assert current < baseline
            print("FOREIGN COAST", baseline, current, len(game.state.tables), "tables")


if __name__ == "__main__":
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
