"""Real globe selection and movement for a deployed fleet in the day-zero world."""

import os
import time


def _verify_markers(view, win, require):
    renderer = view.unit_renderer
    unit = renderer.get_unit("1463")
    require(unit is not None and unit.composition == (0, 0, 9, 0), ("fleet composition", unit))
    rows = renderer._unit_composition_rows(unit)
    require(tuple(row.value for row in rows) == (0, 0, 9, 0), rows)
    flags = renderer.billboards
    centers = [(flag, round(flag.screen_x), round(flag.screen_y)) for flag in flags]
    visible = [(flag, x, y) for flag, x, y in centers if 0 <= x < win.width and 0 <= y < win.height]
    missed = [flag.unit_id for flag, x, y in visible if renderer.get_unit_at(x, y) is not flag]
    print("PICK", len(visible), "centers", len(missed), "covered", missed[:5], flush=True)
    require(visible and not missed, ("covered flag centers", missed[:10]))
    obstacles = list(renderer.label_obstacles())
    # One primary selection plate is drawn before the deferred counters.
    require(view.ui.selected_unit_id == "1463" and len(obstacles) > len(flags), "missing selection")
    badges = obstacles[len(flags) + 1:]
    require(badges, "no visible strength badges")
    for index, (left, top, right, bottom) in enumerate(badges, len(flags) + 1):
        require(0 <= left < right <= win.width and 0 <= top < bottom <= win.height, "clipped counter")
        for x1, y1, x2, y2 in obstacles[:index]:
            require(x2 <= left or x1 >= right or y2 <= top or y1 >= bottom,
                    ("covered counter", left, top, right, bottom, x1, y1, x2, y2))
    print("MARKERS", len(flags), "flags", len(badges), "badges", unit.composition, flush=True)


def exercise_fleet(probe, win, require, change):
    view = win.current_view
    require(win.session.state.globals["sp2_player_country_id"] == 2, "expected Albania")

    def group():
        groups = win.session.state.tables["sp2_unit_groups"]
        return groups.filter(groups["group_id"] == 1463).row(0, named=True)

    def marker():
        ship = view.unit_renderer.get_unit("1463")
        require(ship is not None and ship.current_region_id == 0, "fleet marker unavailable")
        return round(ship.screen_x), round(ship.screen_y)

    first = group()
    view.ui.focus_point((first["longitude"] + 180) / 360, (90 - first["latitude"]) / 180)
    for _ in range(5):
        yield
    with win.imgui.scripted_input():
        view.on_mouse_motion(win.width // 2, win.height // 2, 0, 0)
        view.on_mouse_scroll(win.width // 2, win.height // 2, 0, 12)
    for _ in range(6):
        yield
    x, y = marker()
    require(40 < x < win.width - 40 and 120 < y < win.height - 55, ("offscreen", x, y))
    point = {"x": x, "y": win.height - y}
    yield from probe.dispatch("fleet.pick", op="pointer_drag", start=point, end=point, steps=1)
    require(view.ui.selected_unit_id == "1463", ("wrong marker", x, y, view.ui.selected_unit_id))
    _verify_markers(view, win, require)
    yield from probe.capture_panel(win, "FLEET_SELECTED")

    if os.getenv("OPENPOWER_NATIVE_FLEET_ATTACK") == "1":
        yield from _attack(probe, win, require, change)
        return

    def sea_click(lon, lat):
        # Pick an actual water pixel. Region zero outside the globe must never qualify.
        positions = []
        for px in range(90, win.width - 90, 12):
            for py in range(125, win.height - 65, 12):
                if view.renderer.get_region_id_at_screen_pos(px, py) != 0:
                    continue
                geo = view.renderer.get_geo_at_screen_pos(px, py)
                if geo is not None and view.unit_renderer.get_unit_at(px, py) is None:
                    distance = (geo.longitude - lon) ** 2 + (geo.latitude - lat) ** 2
                    positions.append((distance, px, py))
        require(positions, "no visible water")
        _, px, py = min(positions)
        return px, py

    px, py = sea_click(15.5, 37.0)
    click = {"x": px, "y": win.height - py}
    yield from probe.dispatch("fleet.destination", op="pointer_drag", button="right", start=click, end=click, steps=1)
    yield from probe.wait_control(win, "map.move_selected")
    yield from probe.capture_panel(win, "FLEET_MENU")
    yield from probe.request(win, "map.move_selected", "SP2MilitaryAction")
    route = group()["path_node_ids"]
    require(route and group()["region_id"] == 0 and group()["move_days_remaining"] == 4, group())
    print("NAVAL MENU", route, flush=True)
    before = len(win.session.state.journal.command_results)
    yield from probe.globe_drag(win, marker(), sea_click(9.5, 38.0), "FLEET_DRAG")
    deadline = time.monotonic() + 15
    while len(win.session.state.journal.command_results) == before:
        require(time.monotonic() < deadline, "no release receipt")
        yield
    result, = win.session.state.journal.command_results[before:]
    require(result["status"] == "executed" and result["action_type"] == "SP2MilitaryAction", result)
    row = group()
    route2 = row["path_node_ids"]
    require(route2 and route2 != route and row["move_days_remaining"] == 4, row)
    print("NAVAL DROP", route2, result["message"], flush=True)
    yield from change("fleet.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("fleet.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 45
    while group()["path_node_ids"]:
        require(time.monotonic() < deadline, ("fleet did not arrive", group()))
        yield
    yield from change("fleet.pause", "clock.toggle", "ActionSetPaused")
    graph = win.session.state.tables["sp2_regions"]
    end = graph.filter(graph["node_index"] == route2[-1]).row(0, named=True)
    row = group()
    require(end["id"] == row["region_id"] == 0 and row["status"] == 1, row)
    require(all(row[key] == end[key] for key in ("longitude", "latitude")), row)
    require(marker() != (x, y), "stale fleet projection")
    yield from probe.capture_panel(win, "FLEET_ARRIVED")
    print("NAVAL ARRIVED", row["longitude"], row["latitude"], flush=True)


def _attack(probe, win, require, change):
    view = win.current_view
    before = len(win.session.state.journal.command_results)
    regions = win.session.state.tables["sp2_territories"]
    targets = set(regions.filter(regions["military_owner_id"] == 87)["id"])
    view.ui.focus_point((15.22 + 180) / 360, (90 - 39.45) / 180)
    for _ in range(6):
        yield
    points = (
        (x, y)
        for x in range(100, win.width - 100, 5)
        for y in range(150, win.height - 90, 5)
        if view.renderer.get_region_id_at_screen_pos(x, y) in targets
        and view.renderer.get_region_id_at_screen_pos(x + 2, y + 2) in targets
        and view.unit_renderer.get_unit_at(x, y) is None
    )
    x, y = next(points, (0, 0))
    require(x, "Italy not visible")
    point = {"x": x, "y": win.height - y}
    yield from probe.dispatch("fleet.inspect", op="pointer_drag", button="right", start=point, end=point, steps=1)
    if os.getenv("OPENPOWER_NATIVE_FLEET_RESPONSE") == "1":
        yield from _response(probe, win, require, change)
        return
    yield from probe.wait_control(win, "map.open.country_more_info")
    yield from probe.dispatch("map.open.country_more_info")
    yield from probe.wait_control(win, "country_more_info.panel.close")
    yield from probe.dispatch("country_more_info.panel.close")
    for _ in range(5):
        yield
    require(view.ui.target == ("87", False), view.ui.target)
    require(view.ui.selected_unit_id == "1463", "fleet selection lost")
    require(len(win.session.state.journal.command_results) == before, "inspection sent an order")
    enemy = view.unit_renderer.get_unit("1543")
    require(enemy is not None, "Italian fleet not visible")
    x, y = round(enemy.screen_x), round(enemy.screen_y)
    require(view.unit_renderer.get_unit_at(x, y) == enemy, ("fleet not clickable", x, y))
    point = {"x": x, "y": win.height - y}
    yield from probe.dispatch("fleet.contact", op="pointer_drag", button="right", start=point, end=point, steps=1)
    yield from probe.wait_control(win, "map.attack_selected")
    yield from probe.capture_panel(win, "FLEET_ATTACK")
    yield from probe.dispatch("map.thematic")
    yield from probe.wait_control(win, "map.thematic.production")
    yield from probe.dispatch("map.thematic.production")
    yield from probe.wait_control(win, "map.thematic.production.cereals")
    yield from probe.capture_panel(win, "FLEET_SUBMENU")
    require(len(win.session.state.journal.command_results) == before, "submenu issued an order")
    # At 150% ImGui opens the resource list leftward over the root menu.
    # Complete the visible selection before reopening the fleet's commands.
    yield from probe.dispatch("map.thematic.production.cereals")
    leader = win.session.state.tables["sp2_country_resources"].sort(
        ["cereals_export_desired", "id"], descending=True
    )["id"][0]
    yield from probe.wait_control(win, f"map.legend.country.{leader}")
    require(view._overlay_key == ("production.cereals", None), "wrong production overlay")
    require(view._surface_colors == view.map_presentation.region_colors(win.session.state), "stale colors")
    require(view.ui.selected_unit_id == "1463", "map mode lost fleet selection")
    require(view.unit_renderer.get_unit_at(x, y).unit_id == "1543", "map mode changed fleet target")
    require(len(win.session.state.journal.command_results) == before, "map mode issued an order")
    yield from probe.capture_panel(win, "FLEET_CEREALS")
    yield from probe.dispatch("fleet.reopen", op="pointer_drag", button="right", start=point, end=point, steps=1)
    yield from probe.wait_control(win, "map.attack_selected")
    yield from probe.request(win, "map.attack_selected", "SP2MilitaryAction")
    receipt = win.session.state.journal.command_results[-1]
    require("Group 1463 attacking fleet 1543" in receipt["message"], receipt)
    yield from change("fleet.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("fleet.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 60
    while "sp2_combat_arenas" not in win.session.state.tables:
        require(time.monotonic() < deadline, "no sea encounter")
        yield
    yield from change("fleet.pause", "clock.toggle", "ActionSetPaused")
    arena = win.session.state.tables["sp2_combat_arenas"].row(0, named=True)
    require(arena["region_id"] == 0 and arena["fleet_ids"] == [1463, 1543], arena)
    require(win.session.state.globals["sp2_player_country_id"] == 2, "principal changed")
    yield from probe.pick_battle(win, arena["arena_id"])
    yield from probe.wait_control(win, "battle.strategy")
    yield from probe.wait_control(win, "battle.close")
    issued = len(win.session.state.journal.command_results)
    yield from probe.dispatch("battle.close")
    for _ in range(6):
        yield
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    require(not any(w["id"] == "battle.retreat" and w["visible"] for w in widgets), "battle did not close")
    require(len(win.session.state.journal.command_results) == issued, "closing battle issued an order")
    yield from probe.pick_battle(win, arena["arena_id"])
    yield from probe.capture_panel(win, "FLEET_BATTLE")
    yield from probe.request(win, "battle.retreat", "SP2MilitaryAction")
    orders = win.session.state.tables["sp2_arena_unit_positions"]
    require(orders.filter(orders["country_id"] == 2)["is_retreating"].all(), "retreat missing")
    print("NAVAL CONTACT", receipt["message"], arena, flush=True)


def _response(probe, win, require, change):
    view = win.current_view
    require(win.session.state.globals["sp2_foreign_management"], "foreign management required")
    yield from probe.wait_control(win, "map.treaty")
    yield from probe.dispatch("map.treaty")
    yield from probe.wait_control(win, "map.treaty.1")
    yield from probe.dispatch("map.treaty.1")
    yield from probe.wait_control(win, "treaty.proposal.submit")
    yield from probe.capture_panel(win, "NAVAL_DECLARATION")
    yield from probe.request(win, "treaty.proposal.submit", "SP2MilitaryAction")
    wars = win.session.state.tables["sp2_wars"]
    require(wars.select("master_attacking", "master_defending").rows() == [(2, 87)], "wrong war")
    defenders = wars["defending_side"].item().to_list()
    require(len(defenders) == 19 and {17, 32, 87}.issubset(defenders), defenders)
    view.ui.focus_point((19.4 + 180) / 360, (90 - 40.5) / 180)
    yield from change("fleet.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("fleet.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 100
    while True:
        state = win.session.state
        arenas = state.tables.get("sp2_combat_arenas")
        if arenas is not None and arenas.height == 2:
            break
        require(time.monotonic() < deadline, "two expected naval encounters did not start")
        yield
    yield from change("fleet.pause", "clock.toggle", "ActionSetPaused")
    for _ in range(6):
        yield
    state = win.session.state
    arenas = state.tables["sp2_combat_arenas"].sort("arena_id")
    require(arenas["fleet_ids"].to_list() == [[1463, 1491], [1464, 1477]], arenas["fleet_ids"].to_list())
    require(arenas.select("attacker_country_id", "defender_country_id").rows() == [(32, 2), (17, 2)],
            "coalition fleets attacked the wrong country")
    yield from probe.capture_panel(win, "NAVAL_MODAL")
    yield from probe.wait_control(win, "treaty.proposal.cancel")
    yield from probe.dispatch("treaty.proposal.cancel")
    for _ in range(5):
        yield
    markers = sorted(view.battle_renderer.last_layout, key=lambda marker: marker.battle_id)
    require(len(markers) == 2, ("missing battle marker", markers))
    _verify_markers(view, win, require)
    for marker in markers:
        left, top = marker.label_x, marker.label_y
        require(marker.label == "Battle", marker.label)
        for x1, y1, x2, y2 in view.unit_renderer.label_obstacles():
            require(x2 <= left or x1 >= left + 60 or y2 <= top or y1 >= top + 22,
                    ("covered battle label", marker.battle_id, left, top, x1, y1, x2, y2))
    yield from probe.capture_panel(win, "NAVAL_RESPONSE")
    second = markers[1]
    yield from probe.pick_battle(win, second.battle_id)
    yield from probe.capture_panel(win, "NAVAL_SECOND")
    yield from probe.request(win, "battle.retreat", "SP2MilitaryAction")
    positions = win.session.state.tables["sp2_arena_unit_positions"]
    require(set(positions["arena_id"]) == {1, 2}, "missing battle positions")
    require(positions["is_retreating"].any(), "no retreat order")
    for arena, country, retreating in positions.select("arena_id", "country_id", "is_retreating").iter_rows():
        require(retreating == (country == 2 and arena == int(second.battle_id)), "wrong recipient")
    require(win.session.state.globals["sp2_player_country_id"] == 2, "changed player")
    print("NAVAL RESPONSE", second.battle_id, arenas["fleet_ids"].to_list(), flush=True)
