"""Drag an Australian reserve ship onto an observed coastal waypoint."""

import time

import polars as pl
from sp2.systems.naval_routes import nearest_water


def exercise_imported_course(probe, win, require, change):
    def unit():
        return win.session.state.tables["sp2_units"].filter(pl.col("unit_id") == 331).row(0, named=True)

    before = len(win.session.state.journal.command_results)
    row = "unit_reserves.row.331"
    for target in ("hud.panel.mil", "military.open_reserves", row):
        yield from probe.wait_control(win, target)
        yield from probe.dispatch(target)
    yield from probe.delivery_label(win, row + ".days", "2 days")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    for key in ("unit_reserves.train", "unit_reserves.deploy_capital"):
        require([w["enabled"] for w in widgets if w["id"] == key and w["visible"]] == [False], key)
    require(len(win.session.state.journal.command_results) == before, "selection sent an order")
    yield from probe.capture_panel(win, "IMPORTED_COURSE")
    yield from change("course.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("course.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 20
    while unit()["training"] == 0:
        require(time.monotonic() < deadline, "course never finished")
        yield
    yield from change("course.pause", "clock.toggle", "ActionSetPaused")
    require(unit()["training"] == 1 and unit()["group_id"] == 1634, "incorrect grade or reserve")
    require(win.session.state.tables["sp2_training_queue"].is_empty(), "completed course still active")
    yield from probe.wait_control(win, "unit_reserves.deploy_capital")
    yield from probe.capture_panel(win, "COURSE_COMPLETE")
    yield from probe.request(win, "unit_reserves.deploy_capital", "SP2MilitaryAction")
    require(unit()["group_id"] != 1634, "deployment never left the reserve")
    print("Imported training held, completed and deployed", flush=True)


def exercise_deployment(probe, win, require):
    view = win.current_view
    session = win.session
    tables = session.state.tables
    require(session.state.globals["sp2_player_country_id"] == 9, "expected Australia")
    nodes = tables["sp2_regions"]
    shores = tables["sp2_territories"].filter(
        pl.col("country_id") == 9, pl.col("military_owner_id") == 9,
    )["id"]
    targets = nodes.filter(pl.col("id").is_in(shores.implode()))["coastal_node"].drop_nulls().unique()
    coordinates = nodes.filter(pl.col("node_index").is_in(targets.implode())).select(
        "node_index", "longitude", "latitude",
    ).rows()
    require(coordinates, "no coastal waypoints")
    view.ui.focus_point((135 + 180) / 360, (90 + 26) / 180)
    for _ in range(5):
        yield
    with win.imgui.scripted_input():
        view.on_mouse_motion(win.width // 2, win.height // 2, 0, 0)
        view.on_mouse_scroll(win.width // 2, win.height // 2, 0, 9)
    for _ in range(6):
        yield
    yield from probe.dispatch("hud.panel.mil")
    for target in ("military.open_reserves", "unit_reserves.category.naval"):
        yield from probe.wait_control(win, target)
        yield from probe.dispatch(target)
    rect = yield from probe.wait_control(win, "unit_reserves.row.9100")
    start = {"x": round(rect["x"] + 75), "y": round(rect["y"] + rect["height"] / 2)}
    before = len(session.state.journal.command_results)
    yield from probe.capture_panel(win, "FLEET_RESERVES")
    candidates = []
    for x in range(50, win.width - 50, 12):
        for y in range(120, win.height - 63, 12):
            if 245 < x < 925 and 85 < win.height - y < 560:
                continue
            if view.renderer.get_region_id_at_screen_pos(x, y) != 0:
                continue
            geo = view.renderer.get_geo_at_screen_pos(x, y)
            if geo:
                for node, lon, lat in coordinates:
                    distance = (geo.longitude - lon) ** 2 + (geo.latitude - lat) ** 2
                    candidates.append((distance, x, y, node, (geo.longitude, geo.latitude)))
    require(candidates, "no visible water")
    distance, x, y, node, geo = min(candidates)
    require(nearest_water(tables, geo) == node, ("no uncovered coastal pixel", distance, x, y, node, geo))
    end = {"x": x, "y": win.height - y}
    print("DROP POSITION", start, end, node, geo, flush=True)
    yield from probe.dispatch("ship.drop", op="pointer_drag", start=start, end=end, steps=12)
    yield from probe.capture_panel(win, "FLEET_DROP")
    deadline = time.monotonic() + 10
    while len(session.state.journal.command_results) == before:
        require(time.monotonic() < deadline, "no deployment receipt")
        yield
    results = session.state.journal.command_results[before:]
    require(len(results) == 1 and results[0]["status"] == "executed", results)
    updated = session.state.tables
    gid = updated["sp2_units"].filter(pl.col("unit_id") == 9100)["group_id"].item()
    group = updated["sp2_unit_groups"].filter(pl.col("group_id") == gid).row(0, named=True)
    require((group["owner_id"], group["status"], group["region_id"], group["deploy_node"]) == (9, 4, 0, node), group)
    print("FLEET DEPLOYMENT", gid, group["deploy_due_day"], flush=True)
