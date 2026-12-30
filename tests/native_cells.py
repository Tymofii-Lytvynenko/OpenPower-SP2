"""Production Covert Actions workflow using only real window controls."""

import os
import time


def exercise_cell_mail(probe, win, require):
    from native_news import inspect_report

    state = win.session.state
    require(state.time.is_paused and state.globals["sp2_player_country_id"] == 131, "player checkpoint")
    event, = state.globals["sp2_cell_events"]
    require(event["country"] == 131 and event["other"] == 81, event)
    count = len(state.journal.command_results)
    ready = state.tables["sp2_covert_cells"]
    minute = ready.filter(ready["cell_id"] == 12094)["prepared_minute"].item()
    key = f"mail.ready.12094.{minute}.view"
    yield from probe.dispatch("hud.mail")
    yield from probe.wait_control(win, key)
    yield from probe.wait_control(win, "mail.item.incident.1.view")
    yield from probe.capture_panel(win, "CELL_MAIL")
    yield from probe.dispatch("mail.item.incident.1.view")
    yield from probe.wait_control(win, "covert.received.outcome")
    yield from probe.wait_control(win, "covert.received.dialog.close")
    yield from probe.capture_panel(win, "CELL_INBOUND")
    yield from probe.dispatch("covert.received.dialog.close")
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.wait_control(win, "covert_ops.selected_cell")
    yield from probe.wait_control(win, "covert_ops.execute_mission")
    yield from probe.capture_panel(win, "CELL_FROM_MAIL")
    yield from probe.dispatch("covert_ops.panel.close")
    yield from probe.wait_control(win, "hud.news")
    yield from inspect_report(probe, win, require, "news.item.operation.1", "political", "INCIDENT", *event["position"])
    require(len(win.session.state.journal.command_results) == count, "mail issued an order")
    require(ready.equals(win.session.state.tables["sp2_covert_cells"]), "mail changed cells")
    print("CELL MAIL", minute, event["minute"], event["position"], flush=True)


def enter_cell_name(probe, win, require):
    key = "covert.cell_creation."
    yield from probe.wait_control(win, key + "name")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    submit = [w for w in widgets if w["id"] == key + "submit"]
    require(len(submit) == 1 and not submit[0]["enabled"], "empty cell name must block submission")
    yield from probe.dispatch("cell.name", op="input", target=key + "name", value="Aurora")
    yield from probe.wait_control(win, key + "submit")


def exercise_cells(probe, win, require, check_release):
    key = "covert_ops.cell.11559"
    group = os.getenv("OPENPOWER_NATIVE_CELL_GROUP")
    members = [11559]
    if group == "2":
        table = win.session.state.tables["sp2_covert_cells"]
        same = table.filter(
            (table["owner_id"] == 1) & (table["assigned_country"] == 1) & (table["actual_status"] == 4)
        )
        members.append(next(cid for cid in same["cell_id"] if cid != 11559))

    def cell(cid=11559):
        rows = win.session.state.tables["sp2_covert_cells"]
        selected = rows.filter(rows["cell_id"] == cid)
        return selected.row(0, named=True) if selected.height else None

    def open_panel():
        win.current_view.ui.open_panel("COVERT_OPS")
        yield from probe.wait_control(win, key)
        yield from probe.dispatch(key)
        yield
        for cid in members[1:]:
            yield from probe.ctrl_pick(win, f"covert_ops.cell.{cid}")

    def mission():
        yield from probe.wait_control(win, "covert_ops.open_new_mission")
        yield from probe.dispatch("covert_ops.open_new_mission")
        yield from probe.wait_control(win, "covert.mission.submit")
        yield from probe.capture_panel(win, "NEW_MISSION")
        yield from probe.request(win, "covert.mission.submit", "SP2CovertAction")
        row = cell()
        require(row["actual_status"] == 7 and row["state_days_remaining"] == 60, row)
        yield from probe.wait_control(win, "covert_ops.cancel_mission")

    def clock(control, action):
        yield from probe.dispatch("hud.clock")
        yield from probe.wait_control(win, control)
        yield from probe.request(win, control, action)

    def advance_until(status, cid=11559):
        if win.session.state.time.speed_level != 5:
            yield from clock("clock.speed.5", "ActionSetGameSpeed")
        yield from clock("clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + max(90, 30 + cell(cid)["state_days_remaining"])
        while True:
            table = win.session.state.tables["sp2_covert_cells"]
            current = table.filter(table["cell_id"] == cid)["actual_status"].item()
            if current == status:
                break
            require(time.monotonic() < deadline, ("timer", cid, current))
            yield
        yield from clock("clock.toggle", "ActionSetPaused")

    yield from open_panel()
    if group == "1":
        before = len(win.session.state.journal.command_results)
        yield from probe.dispatch("covert_ops.open_cell_creation")
        yield from enter_cell_name(probe, win, require)
        grade = "covert.cell_creation.training_level"
        combo = yield from probe.wait_control(win, grade)
        yield from probe.dispatch(grade)
        for _ in range(4):
            yield
        yield from probe.capture_panel(win, "CELL_GRADES")
        veteran = {
            "x": round(combo["x"] + combo["width"] / 3),
            "y": round(combo["y"] + 4.25 * combo["height"]),
        }
        yield from probe.dispatch("grade.veteran", op="pointer_drag", start=veteran, end=veteran, steps=1)
        yield from probe.wait_control(win, "covert.cell_creation.setup_cost")
        yield from probe.capture_panel(win, "CELL_VETERAN")
        require(len(win.session.state.journal.command_results) == before, "draft sent an order")
        countries = win.session.state.tables["sp2_countries"]
        balance = countries.filter(countries["id"] == 1)["available_money"].item()
        yield from probe.request(win, "covert.cell_creation.submit", "SP2CovertAction")
        fresh = win.session.state.tables["sp2_covert_cells"]["cell_id"].max()
        created = cell(fresh)
        require(created["name"] == "Aurora" and created["training"] == 2500, created)
        require(created["experience_level"] == 2500 and created["actual_status"] == 1, created)
        require(created["creation_days"] == created["state_days_remaining"] == 120, created)
        countries = win.session.state.tables["sp2_countries"]
        require(countries.filter(countries["id"] == 1)["available_money"].item() == balance - 110_000_000,
                "wrong setup cost")
        yield from advance_until(4, fresh)
        require(cell(fresh)["training"] == 2500, cell(fresh))
        yield from probe.wait_control(win, key)
        yield from probe.dispatch(key)
        before = len(win.session.state.journal.command_results)
        yield from probe.ctrl_pick(win, f"covert_ops.cell.{fresh}")
        require(len(win.session.state.journal.command_results) == before, "selection sent an order")
        yield from mission()
        rows = win.session.state.tables["sp2_covert_cells"]
        require(rows.filter(rows["cell_id"] == fresh)["actual_status"].item() == 7, "second cell idle")
        yield from probe.request(win, "covert_ops.cancel_mission", "SP2CovertAction")
        rows = win.session.state.tables["sp2_covert_cells"]
        selected = rows.filter(rows["cell_id"].is_in([11559, fresh]))
        require(selected["actual_status"].to_list() == [4, 4], selected)
        before = len(win.session.state.journal.command_results)
        yield from probe.wait_control(win, "covert_ops.open_cell_training")
        yield from probe.dispatch("covert_ops.open_cell_training")
        yield from probe.wait_control(win, "covert.cell_training.submit")
        yield from probe.capture_panel(win, "CELL_GROUP")
        require(len(win.session.state.journal.command_results) == before, "selection sent an order")
        yield from probe.request(win, "covert.cell_training.submit", "SP2CovertAction")
        rows = win.session.state.tables["sp2_covert_cells"]
        selected = rows.filter(rows["cell_id"].is_in([11559, fresh]))
        require(selected["actual_status"].to_list() == [5, 5], selected)
        require(cell(fresh)["target_training"] == 10000, cell(fresh))
        require(len(win.session.state.journal.command_results) == before + 1, "duplicate receipt")
        print("CELL GROUP", selected.select("cell_id", "training", "target_training").rows(), flush=True)
        return
    yield from mission()
    yield from probe.request(win, "covert_ops.cancel_mission", "SP2CovertAction")
    require(cell()["actual_status"] == 4, cell())
    yield from probe.capture_panel(win, "CELLS")
    target = key + ".country"
    combo = yield from probe.wait_control(win, target)
    before = len(win.session.state.journal.command_results)
    yield from probe.dispatch(target)
    for _ in range(3):
        yield
    yield from probe.capture_panel(win, "CELL_COUNTRIES")
    point = {
        "x": round(combo["x"] + combo["width"] / 3),
        "y": round(combo["y"] + 3.25 * combo["height"]),
    }
    yield from probe.dispatch(
        "cells.change", op="pointer_drag", start=point, end=point, steps=1
    )
    deadline = time.monotonic() + 8
    while len(win.session.state.journal.command_results) == before:
        require(time.monotonic() < deadline, ("no assignment", combo, cell()))
        yield
    receipt = win.session.state.journal.command_results[before]
    require(
        receipt["status"] == "executed" and receipt["action_type"] == "SP2CovertAction",
        receipt,
    )
    require(cell()["actual_status"] == 6 and cell()["assigned_country"] != 1, cell())
    rows = win.session.state.tables["sp2_covert_cells"]
    deployed = rows.filter(rows["cell_id"].is_in(members))
    require(deployed["assigned_country"].to_list() == [cell()["assigned_country"]] * len(members), deployed)
    yield from advance_until(4)
    yield from mission()
    yield from probe.capture_panel(win, "CELL_PREPARING")
    prepared = win.session.state.tables["sp2_covert_cells"].clone()
    yield from probe.request(win, "cells.save", "ActionSaveGame", key="f3")
    renderer = win.current_view.renderer
    yield from probe.dispatch("cells.leave", op="key", key="f10")
    check_release(renderer)
    yield from probe.select_setup(
        win, "cells.quick", "quick", checkpoint=True, target="setup.load.quick"
    )
    yield from probe.dispatch("setup.load_checkpoint")
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield
    require(win.session.state.time.is_paused, "load resumed")
    require(
        prepared.equals(win.session.state.tables["sp2_covert_cells"]),
        "lost preparation",
    )
    yield from open_panel()
    yield from advance_until(8)
    yield from probe.wait_control(win, "covert_ops.execute_mission")
    yield from probe.capture_panel(win, "CELL_READY")
    yield from probe.request(win, "covert_ops.execute_mission", "SP2CovertAction")
    require(cell() is None or cell()["actual_status"] == 4, cell())
    reports = win.session.state.globals["sp2_covert_news"][-len(members):]
    require([r["cell_id"] for r in reports] == members, reports)
    for index, report in enumerate(reports):
        require(report["target_country_id"] != 1, report)
        yield from probe.wait_control(win, "covert.outcome.Result")
        yield from probe.capture_panel(win, "CELL_RESULT" if not index else "CELL_RESULT_2")
        print("MISSION", report, flush=True)
        if index + 1 < len(reports):
            yield from probe.dispatch("covert.outcome.dialog.close")
            yield
