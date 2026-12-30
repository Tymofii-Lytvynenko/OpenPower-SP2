"""Exercise land orders across a closed border and between islands on the globe."""

import time

import polars as pl


def exercise_exit(probe, win, require, change):
    view = win.current_view

    def visitor():
        groups = win.session.state.tables["sp2_unit_groups"]
        return groups.filter(pl.col("group_id") == 1294).row(0, named=True)

    def treaties():
        return win.session.state.tables["sp2_treaties"]

    def visible(prefix):
        return [w["id"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
                if w["present"] and w["visible"] and w["id"].startswith(prefix)]

    start = visitor()
    require(start["region_id"] == 1854 and start["owner_id"] == 181, start)
    treaty, = [r for r in treaties().iter_rows(named=True)
               if r["treaty_type"] == 2 and r["side_a_active"] == [181] and r["side_b_active"] == [142]]
    ident = treaty["treaty_id"]
    yield from probe.dispatch("hud.panel.pol")
    yield from probe.wait_control(win, "politics.open_treaties")
    yield from probe.dispatch("politics.open_treaties")
    yield from probe.wait_control(win, "treaties.new_treaty")
    rows = visible("treaties.active.")
    require(rows, visible("treaties."))
    yield from probe.dispatch("active.end", op="scroll", target=rows[len(rows) // 2], amount=-150)
    key = f"treaties.active.{ident}"
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.wait_control(win, "treaties.view_selected")
    yield from probe.dispatch("treaties.view_selected")
    yield from probe.wait_control(win, "treaties.details.leave")
    yield from probe.capture_panel(win, "ACCESS_AGREEMENT")
    yield from probe.request(win, "treaties.details.leave", "SP2DiplomaticAction")
    require(treaties().filter(pl.col("treaty_id") == ident).select(
        "is_active", "side_a_active", "side_b_active",
    ).rows() == [(False, [], [142])], "access still active")
    require(visitor() == start, "departure changed position before an order")
    yield from probe.dispatch("treaties.details.close")
    yield from probe.dispatch("treaties.panel.close")
    if view.ui.manager.is_visible("POL"):
        yield from probe.dispatch("hud.panel.pol")

    yield from _move(probe, win, require, start, 2354, "GUEST_HOME")
    moving = visitor()
    require(moving["return_from"] == 142 and moving["path_waypoints"] == [2354], moving)
    yield from _travel(change, require, visitor, 2354)
    require(win.session.state.globals["sp2_player_country_id"] == 181, "principal changed")
    require(not visitor()["return_from"] and not visitor()["path_waypoints"], visitor())
    print("GUEST RETURN", ident, 1294, start["region_id"], visitor()["region_id"], flush=True)


def exercise_passage(probe, win, require, change, *, attack=False):
    def group():
        groups = win.session.state.tables["sp2_unit_groups"]
        return groups.filter(pl.col("group_id") == 1323).row(0, named=True)

    start = group()
    require(start["region_id"] == 800 and start["owner_id"] == 183, start)
    region = 1032 if attack else 801
    yield from _move(probe, win, require, start, region, "PASSAGE_MOVE", attack=attack)
    route = group()
    require(route["path_waypoints"] == [803, 0, region] and route["move_days_remaining"] == 4, route)
    if attack:
        require(route["attack_country_id"] == 85 and route["wartime_passage"], route)
    yield from _travel(change, require, group, region)
    require(win.session.state.globals["sp2_player_country_id"] == 183, "principal changed")
    require(not group()["path_waypoints"] and not group().get("wartime_passage"), group())
    if attack:
        arenas = win.session.state.tables["sp2_combat_arenas"]
        require(arenas.filter(pl.col("region_id") == region, pl.col("attacker_country_id") == 183,
                              pl.col("defender_country_id") == 85).height == 1, arenas)
    else:
        require(group()["status"] == 1, group())
    yield from probe.capture_panel(win, "PASSAGE_ARRIVED")
    print("PASSAGE", 1323, start["region_id"], route["path_node_ids"], group()["region_id"], flush=True)


def observe_passage(probe, win, require, change, *, distant=False):
    view = win.current_view
    actor, player = (89, 124) if distant else (183, 85)

    def groups():
        return win.session.state.tables["sp2_unit_groups"]

    def crossings():
        table = groups()
        if "wartime_passage" not in table:
            return []
        return table.filter(pl.col("owner_id") == actor, pl.col("wartime_passage"))["group_id"].sort().to_list()

    require(win.session.state.globals["sp2_player_country_id"] == player, "unexpected player")
    require(not crossings(), "fixture must start before the foreign turn")
    if distant:
        fleet = groups().filter(pl.col("group_id") == 1545).row(0, named=True)
        require(fleet["path_node_ids"] == [4969, 6034] and fleet["attack_country_id"] == player, fleet)
    lon, lat = (174.7, -41.0) if distant else (-6.25, 53.33)
    view.ui.focus_point((180 + lon) / 360, (90 - lat) / 180)
    for _ in range(4):
        yield
    x, y = win.width // 2, win.height // 2
    with win.imgui.scripted_input():
        view.on_mouse_motion(x, y, 0, 0)
    yield
    with win.imgui.scripted_input():
        view.on_mouse_scroll(x, y, 0, 20)
    if not distant:
        yield from change("channel.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("channel.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + (120 if distant else 65)
    while not crossings():
        require(time.monotonic() < deadline, "no scheduled crossing")
        yield
    if distant:
        fleet = groups().filter(pl.col("group_id") == 1545).row(0, named=True)
        site = win.session.state.tables["sp2_regions"].filter(pl.col("node_index") == 6034)
        require((fleet["longitude"], fleet["latitude"]) == site.select("longitude", "latitude").row(0), fleet)
        require(not fleet["path_node_ids"] and 668 in crossings(), crossings())
    else:
        require(crossings() == [1330, 1334, 1341], crossings())
        fleet = groups().filter(pl.col("group_id").is_in([1614, 1615])).sort("group_id")
        require(fleet["bombard_region_id"].to_list() == [0, 1032], fleet)
    require(not groups().filter(pl.col("owner_id") == player)["path_waypoints"].list.len().sum(), "player moved")
    yield from probe.capture_panel(win, "DISTANT_SUPPORT" if distant else "CHANNEL_SUPPORT")
    while crossings():
        require(time.monotonic() < deadline, "crossings did not finish")
        yield
    yield from change("channel.pause", "clock.toggle", "ActionSetPaused")
    state = win.session.state
    require(state.globals["sp2_player_country_id"] == player, "player changed")
    require(f"ai_fiscal_{player}" not in state.globals["sp2_controller_countries"], "player delegated")
    arenas = state.tables["sp2_combat_arenas"]
    if distant:
        require(1587 in arenas["region_id"], arenas)
        require(groups().filter(pl.col("group_id") == 668)["region_id"].item() == 1587, "landing failed")
        yield from probe.capture_panel(win, "DISTANT_LANDING")
        print("DISTANT LANDING", arenas["region_id"].to_list(), "player", player, flush=True)
        return
    require({1032, 1033} <= set(arenas["region_id"]), arenas)
    require(groups().filter(pl.col("group_id") == 1341)["region_id"].item() == 1033, "landing failed")
    yield from probe.capture_panel(win, "CHANNEL_LANDING")
    print("CHANNEL LANDING", arenas["region_id"].to_list(), "player", 85, flush=True)


def _move(probe, win, require, start, region, capture, *, attack=False):
    view = win.current_view
    selected = str(start["group_id"])
    view.ui.focus_point((start["longitude"] + 180) / 360, (90 - start["latitude"]) / 180)
    for _ in range(4):
        yield
    units = view.unit_renderer
    marker = units.get_unit(selected)
    require(marker is not None, "guest marker missing")
    point = {"x": round(marker.screen_x), "y": win.height - round(marker.screen_y)}
    yield from probe.dispatch("guest.pick", op="pointer_drag", start=point, end=point, steps=1)
    require(view.ui.selected_unit_ids == {selected}, view.ui.selected_unit_ids)
    graph = win.session.state.tables["sp2_regions"]
    lon, lat = graph.filter(graph["id"] == region).select("longitude", "latitude").row(0)
    view.ui.focus_point((lon + 180) / 360, (90 - lat) / 180)
    x, y = win.width // 2, win.height // 2
    with win.imgui.scripted_input():
        view.on_mouse_motion(x, y, 0, 0)
    yield
    with win.imgui.scripted_input():
        view.on_mouse_scroll(x, y, 0, 20)
    for _ in range(6):
        yield
    require(view.ui.selected_unit_ids == {selected}, view.ui.selected_unit_ids)
    hit = view.renderer.get_region_id_at_screen_pos
    target = next((
        {"x": px, "y": win.height - py}
        for px in range(x - 80, x + 80, 2)
        for py in range(y + 65, y - 65, -2)
        if hit(px, py) == region and units.get_unit_at(px, py) is None
        and hit(px + 1, py + 1) == hit(px - 1, py - 1) == region
    ), None)
    require(target, ("no home territory", x, y))
    yield from probe.dispatch("guest.home", op="pointer_drag", start=target, end=target, steps=1, button="right")
    yield from probe.wait_control(win, "map.move_selected")
    yield from probe.capture_panel(win, capture)
    if attack:
        before = win.session.state.tables.get("sp2_wars")
        yield from probe.dispatch("map.move_selected")
        yield from probe.wait_control(win, "unit.attack.yes")
        yield from probe.capture_panel(win, "PASSAGE_CONFIRM")
        current = win.session.state.tables.get("sp2_wars")
        require(before is current or before is not None and before.equals(current), "declaration before consent")
        yield from probe.request(win, "unit.attack.yes", "SP2MilitaryAction")
    else:
        yield from probe.request(win, "map.move_selected", "SP2MilitaryAction")


def _travel(change, require, visitor, region):
    yield from change("guest.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("guest.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 30
    while visitor()["region_id"] != region:
        require(time.monotonic() < deadline, ("guest still abroad", visitor()))
        yield
    yield from change("guest.pause", "clock.toggle", "ActionSetPaused")
