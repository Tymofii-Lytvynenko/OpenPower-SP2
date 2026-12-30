"""Select a fleet and order offshore bombardment through the existing globe menu."""

import time


def exercise_offshore(probe, win, require, change):
    view = win.current_view
    require(win.session.state.globals["sp2_player_country_id"] == 184, "wrong principal")

    def ship():
        groups = win.session.state.tables["sp2_unit_groups"]
        return groups.filter(groups["group_id"] == 1619).row(0, named=True)

    def infrastructure():
        territories = win.session.state.tables["sp2_territories"]
        return territories.filter(territories["id"] == 1338)["infrastructure"].item()

    def focus(lon, lat):
        view.ui.focus_point((lon + 180) / 360, (90 - lat) / 180)
        for _ in range(6):
            yield

    before = infrastructure()
    yield from focus(ship()["longitude"], ship()["latitude"])
    with win.imgui.scripted_input():
        view.on_mouse_motion(win.width // 2, win.height // 2, 0, 0)
        view.on_mouse_scroll(win.width // 2, win.height // 2, 0, 12)
    for _ in range(6):
        yield
    marker = view.unit_renderer.get_unit("1619")
    require(marker is not None, "fleet not visible")
    click = {"x": round(marker.screen_x), "y": win.height - round(marker.screen_y)}
    yield from probe.dispatch("offshore.pick", op="pointer_drag", start=click, end=click, steps=1)
    require(view.ui.selected_unit_id == "1619", ("fleet selection", view.ui.selected_unit_id))
    regions = win.session.state.tables["sp2_regions"]
    lon, lat = regions.filter(regions["id"] == 1338).select("longitude", "latitude").row(0)
    yield from focus(lon, lat)
    pixels = [
        ((x - win.width // 2) ** 2 + (y - win.height // 2) ** 2, x, y)
        for x in range(145, win.width - 145, 6) for y in range(130, win.height - 90, 6)
        if view.renderer.get_region_id_at_screen_pos(x, y) == 1338 and view.unit_renderer.get_unit_at(x, y) is None
    ]
    require(pixels, "target region not visible")
    _, x, y = min(pixels)
    click = {"x": x, "y": win.height - y}
    previous = len(win.session.state.journal.command_results)
    yield from probe.dispatch("offshore.menu", op="pointer_drag", button="right", start=click, end=click, steps=1)
    yield from probe.wait_control(win, "map.bombard_region")
    yield from probe.capture_panel(win, "OFFSHORE_MENU")
    require(len(win.session.state.journal.command_results) == previous, "menu issued an order")
    yield from probe.request(win, "map.bombard_region", "SP2MilitaryAction")
    journal = win.session.state.journal.command_results
    require(len(journal) == previous + 1, "multiple fleet orders")
    require(ship()["bombard_region_id"] == 1338 and ship()["path_node_ids"] == [4231], ship())
    require(infrastructure() == before, "premature damage")
    print("OFFSHORE RECEIPT", journal[-1]["message"], flush=True)
    yield from change("offshore.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("offshore.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 45
    while infrastructure() == before:
        require(time.monotonic() < deadline, ("no coastal settlement", ship()))
        yield
    yield from change("offshore.pause", "clock.toggle", "ActionSetPaused")
    require(not ship()["path_node_ids"] and ship()["bombard_region_id"] == 1338, ship())
    require(infrastructure() < before, "unobserved bombardment")
    print("OFFSHORE SETTLEMENT", before, infrastructure(), flush=True)
