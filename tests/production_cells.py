"""Replay cell orders against the installed day-zero world in isolated profiles."""

from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.interactive import start
from sp2.systems.sp2_covert import SP2CovertAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_all_initial_grades_resume_before_activation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    highest = game.state.tables["sp2_covert_cells"]["cell_id"].max()

    def created(session):
        return session.state.tables["sp2_covert_cells"].filter(pl.col("cell_id") > highest).sort("cell_id")

    def money():
        return game.state.tables["sp2_countries"].filter(pl.col("id") == 184)["available_money"].item()

    before = money()
    grades = [0, 1000, 2500, 10000]
    targets = [184, 2, 184, 2]
    for tier, target in zip(grades, targets, strict=True):
        receipt = game.execute(SP2CovertAction(
            PLAYER, "create_cell", 184, cell_name=f"Grade {tier}", target_country_id=target, initial_training=tier,
        ))
        assert receipt.accepted, receipt
    assert created(game)["training"].to_list() == grades
    assert money() == before - 512_000_000
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(29):
        game.advance(0.6)
    assert created(game)["actual_status"].to_list() == [1] * 4
    assert game.execute(ActionSaveGame(PLAYER, "initial")).accepted
    replay = start(SessionRequest(tmp_path, "initial", PLAYER, None), services)
    assert replay.state.time.is_paused and created(replay).equals(created(game))
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    _matched(game.state, replay.state)
    durations = [30, 60, 120, 240]
    for day in range(30, 242):
        game.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        if not any(abs(day - due) <= 1 for due in durations):
            continue
        _matched(game.state, replay.state)
        cells = created(replay)
        assert cells["actual_status"].to_list() == [4 if day >= due else 1 for due in durations]
        assert cells["creation_days"].to_list() == durations
        assert cells["training"].to_list() == cells["experience_level"].to_list() == grades
        assert cells["assigned_country"].to_list() == targets
    print("INITIAL GRADES", len(game.state.tables), "tables", grades, targets)


def test_mission_production_and_checkpoint_continuation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)

    def load(slot):
        return start(SessionRequest(tmp_path, slot, PLAYER, None), services)

    def command(op, **kwargs):
        return SP2CovertAction(PLAYER, op, 184, 12353, **kwargs)

    def days(count):
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        for _ in range(count):
            game.advance(0.6)
        assert game.execute(ActionSetPaused(PLAYER, True)).accepted

    def output(session):
        return (
            session.state.tables["sp2_country_resources"]
            .filter(pl.col("id") == 184)["cereals_export_desired"]
            .item()
        )

    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(command("deploy_cell", target_country_id=2)).accepted
    days(40)
    receipt = game.execute(
        command(
            "prepare_mission",
            target_country_id=2,
            target_sector=0,
            specific_target=0,
            mission_complexity=0,
        )
    )
    assert receipt.accepted, receipt
    days(60)
    history = game.state.tables["sp2_relation_history"]
    assert history.height == 18721 and history.width == 17
    assert history["week_0"].null_count() == 0
    assert history["week_14"].null_count() == 193
    assert game.execute(ActionSaveGame(PLAYER, "ready")).accepted
    restored = load("ready")
    before = output(game)
    for session in (game, restored):
        receipt = session.execute(command("execute_mission"))
        assert receipt.accepted, receipt
        assert session.state.globals["sp2_covert_news"][-1]["succeeded"]
        assert session.state.globals["sp2_covert_news"][-1]["effect_changed"]
        assert output(session) > before
        assert not session.execute(command("execute_mission")).accepted
    assert restored.execute(ActionSaveGame(PLAYER, "completed")).accepted
    completed = load("completed")
    for session in (restored, completed):
        for key in ("sp2_cell_order_rng", "sp2_covert_news"):
            assert session.state.globals[key] == game.state.globals[key]
        assert session.state.tables.keys() == game.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.schema == session.state.tables[name].schema, name
            assert table.equals(session.state.tables[name]), name
    print("Cereals", before, output(game), len(game.state.tables), "matching tables")


def test_group_mission_checkpoint_and_rollback(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    cells = game.state.tables["sp2_covert_cells"]
    eligible = cells.filter(
        (pl.col("owner_id") == 184) & (pl.col("actual_status") == 4) & (pl.col("assigned_country") != 2)
    )
    first, second = eligible["cell_id"].head(2).to_list()

    def group(op, **params):
        return SP2CovertAction(PLAYER, op, 184, first, additional_cell_ids=(second,), **params)

    def advance(days):
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        for _ in range(days):
            game.advance(0.6)
        assert game.execute(ActionSetPaused(PLAYER, True)).accepted

    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(group("deploy_cell", target_country_id=2)).accepted
    advance(40)
    prepare = group("prepare_mission", target_country_id=2, target_sector=0, specific_target=0, mission_complexity=0)
    assert game.execute(prepare).accepted
    advance(60)
    assert game.execute(ActionSaveGame(PLAYER, "team")).accepted
    restored = start(SessionRequest(tmp_path, "team", PLAYER, None), services)
    before = dict(restored.state.tables)
    invalid = SP2CovertAction(PLAYER, "execute_mission", 184, first, additional_cell_ids=(11559,))
    assert not restored.execute(invalid).accepted
    assert all(table.equals(restored.state.tables[k]) for k, table in before.items())
    for session in (game, restored):
        receipt = session.execute(group("execute_mission"))
        assert receipt.accepted, receipt
        reports = session.state.globals["sp2_covert_news"][-2:]
        assert [r["cell_id"] for r in reports] == [first, second]
        assert not session.execute(group("execute_mission")).accepted
    assert restored.execute(ActionSaveGame(PLAYER, "resolved")).accepted
    completed = start(SessionRequest(tmp_path, "resolved", PLAYER, None), services)
    for session in (restored, completed):
        for key in ("sp2_cell_order_rng", "sp2_covert_news"):
            assert session.state.globals[key] == game.state.globals[key]
        assert session.state.tables.keys() == game.state.tables.keys()
        for name, table in game.state.tables.items():
            assert table.equals(session.state.tables[name]), name
    print("TWO CELLS", first, second, "reports", len(reports), "tables", len(game.state.tables))
