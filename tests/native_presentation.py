"""Exercise client-only presentation preferences in the smoke probe's temporary profile."""

from itertools import combinations

from src.client.services.game_settings_service import GameSettingsService


def check_layout(telemetry, panel, keys, viewport, require):
    def edges(item):
        r = item["rect"]
        return r["x"], r["y"], r["x"] + r["width"], r["y"] + r["height"]

    def contains(outer, inner):
        return (outer[0] <= inner[0] < inner[2] <= outer[2]
                and outer[1] <= inner[1] < inner[3] <= outer[3])

    regions = [r for r in telemetry["regions"] if r["id"] == panel and r["visible"]]
    require(len(regions) == 1, ("Missing panel", panel))
    bounds = edges(regions[0])
    require(contains((0, 0, *viewport), bounds), ("Offscreen panel", panel, bounds, viewport))
    widgets = {w["id"]: w for w in telemetry["widgets"] if w["present"] and w["visible"]}
    boxes = {}
    for key in keys:
        require(key in widgets, ("Missing widget", key))
        widget = widgets[key]
        box = edges(widget)
        require(contains(bounds, box), ("Outside panel", key, box, bounds))
        require(not widget["label"].rstrip().endswith(("...", "…")), ("Clipped", key, widget["label"]))
        boxes[key] = box
    for (a, first), (b, second) in combinations(boxes.items(), 2):
        dx = min(first[2], second[2]) - max(first[0], second[0])
        dy = min(first[3], second[3]) - max(first[1], second[1])
        require(dx <= 0 or dy <= 0, ("Overlapping widgets", a, b, first, second))


def check_objectives(win, code, current, require):
    from sp2.map_text import translate

    keys = ["objectives.header.scenario", "objectives.header.country",
            "objectives.tab.description", "objectives.tab.goals", "objectives.tab.tips"]
    lines = sorted(k for k in current if k.startswith("objectives.description.text"))
    keys.extend(lines)
    keys.extend(f"objectives.progress.{i}" for i in range(6))
    check_layout(win.imgui._ui_bridge.telemetry.to_dict(), "objectives.panel", keys, win.get_size(), require)
    actual = " ".join(current[key] for key in lines)
    expected = translate(code, "Free play has no preset victory conditions.")
    require(actual == expected, ("Incomplete description", code, actual, expected))
    require(current["objectives.header.scenario"] == translate(code, "Free play"), ("Scenario", code))


def exercise_presentation(probe, win, require):
    view, service = win.current_view, win.settings
    require({option.code for option in service.language_options} == {"en", "fr", "de", "es", "it", "uk"},
            "Unexpected UI languages")
    require(all(option.code != "ru" for option in service.geo_language_options), "Excluded geo language")
    legacy = win.game_config.user_data_dir / "legacy-language-test.json"
    legacy.write_text('{"language_code":"ru","geo_language_code":"ru"}', encoding="utf-8")
    fallback = GameSettingsService.from_path(legacy).settings
    require(fallback.language_code == fallback.geo_language_code == "en", "Invalid locale fallback")
    original = win.session.state
    player = original.globals["sp2_player_country_id"]
    native_names = dict(original.globals["sp2_country_labels"])
    count = len(original.journal.command_results)

    def labels():
        telemetry = win.imgui._ui_bridge.telemetry.to_dict()
        require(not telemetry["errors"], telemetry["errors"])
        return {w["id"]: w["label"] for w in telemetry["widgets"] if w["visible"]}

    def click(key):
        yield from probe.wait_control(win, key)
        yield from probe.dispatch(key)
        yield

    def menu():
        center = {"x": win.width // 2, "y": win.height // 2}
        yield from probe.dispatch("globe.context", op="pointer_drag", start=center, end=center,
                                  steps=1, button="right")
        yield from probe.wait_control(win, "map.thematic")

    view.ui.focus_point(0.55, 0.25)
    yield
    yield
    initial = view._resolve_globe_time(original)
    require(initial is not None, "Missing globe clock")
    yield from probe.capture_panel(win, "GLOBE")
    service.set_reduce_motion(True)
    yield
    yield
    require(view._resolve_globe_time(original) is None, "Motion disabled")
    service.set_reduce_motion(False)
    view.ui.manager.set_visible("OBJECTIVES", True)
    for code in ("en", "fr", "de", "es", "it", "uk"):
        for options, choose in (
            (service.language_options, service.set_language_by_index),
            (service.geo_language_options, service.set_geo_language_by_index),
        ):
            choose(next(i for i, option in enumerate(options) if option.code == code))
        yield
        yield
        current = labels()
        check_objectives(win, code, current, require)
        require(current.get("objectives.header.country"), "Missing country label")
        require(view.ui.preferences.language_code == code, "Stale language")
        yield from probe.capture_panel(win, "LANG_" + code)
        print("LOCALE", code, "PASS", flush=True)
    saved = GameSettingsService.from_path(win.game_config.user_data_dir / "settings.json").settings
    require(saved.language_code == saved.geo_language_code == "uk", "Preferences lost")
    yield from click("objectives.tab.goals")
    yield from click("objectives.tab.description")
    view.ui.manager.set_visible("OBJECTIVES", False)
    yield
    yield from menu()
    yield from click("map.thematic")
    yield from probe.wait_control(win, "map.thematic.approval")
    require(labels().get("map.thematic.approval") == "Підтримка уряду", "Untranslated menu")
    yield from probe.capture_panel(win, "THEMATIC_UK")
    yield from click("map.thematic.approval")
    require(view._resolve_globe_time(original) is None, "Statistical overlay affected by lighting")
    for _ in range(12):
        yield
        if "map.legend.header.rank" in labels():
            break
    yield from probe.capture_panel(win, "LEGEND_UK")
    current = labels()
    rank, high = current.get("map.legend.header.rank"), current.get("map.legend.key.high")
    require(rank == "РАНГ", ("Unexpected rank label", rank))
    require(high == "ВИС.", ("Unexpected scale label", high))
    check_layout(win.imgui._ui_bridge.telemetry.to_dict(), "map.legend.panel",
                 ["map.legend.title", "map.legend.header.rank", "map.legend.header.country",
                  "map.legend.header.relations", "map.legend.key.high", "map.legend.key.low"],
                 win.get_size(), require)
    yield from menu()
    yield from click("map.thematic")
    yield from click("map.thematic.geographic")
    require(view._resolve_globe_time(original) == initial, "Globe clock did not return")
    yield from probe.capture_panel(win, "GEOGRAPHIC")
    state = win.session.state
    require(state.globals["sp2_player_country_id"] == player, "Principal changed")
    require(state.globals["sp2_country_labels"] == native_names, "Changed authoritative labels")
    require(len(state.journal.command_results) == count, "Presentation sent a gameplay command")
    require(state.time.is_paused, "Expected paused start")
    for action in ("resume", "pause"):
        yield from click("hud.clock")
        yield from probe.wait_control(win, "clock.toggle")
        yield from probe.request(win, "presentation." + action, "ActionSetPaused", target="clock.toggle")
        if action == "resume":
            for _ in range(240):
                if view._resolve_globe_time(win.session.state) > initial:
                    break
                yield
    stopped = view._resolve_globe_time(win.session.state)
    require(win.session.state.time.is_paused and stopped > initial, "Clock did not advance")
    yield
    yield
    require(view._resolve_globe_time(win.session.state) == stopped, "Clock drift on pause")
    yield from probe.capture_panel(win, "GEOGRAPHIC_LATER")
    print("PRESENTATION PASS", initial, stopped, flush=True)
