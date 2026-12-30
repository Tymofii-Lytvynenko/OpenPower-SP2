"""Opt-in, isolated input checks for the Free Play UI."""


def exercise_feedback(probe, win, require, pick_target):
    view = win.current_view
    manager = view.ui.manager
    actor = win.session.state.globals["sp2_player_country_id"]

    def click(key):
        yield from probe.wait_control(win, key)
        yield from probe.dispatch(key)

    def visible(key):
        return any(
            w["id"] == key and w["visible"] and w["present"]
            for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        )

    def close(panel):
        require(not win.imgui._ui_bridge.telemetry.to_dict()["errors"], panel)
        manager.set_visible(panel, False)
        yield

    manager.set_visible("OBJECTIVES", True)
    yield from click("objectives.tab.goals")
    yield from click("objectives.tab.description")
    yield
    require(visible("objectives.progress.0"), "Missing player observations")
    yield from probe.capture_panel(win, "PROGRESS")
    yield from close("OBJECTIVES")

    manager.set_visible("ADVISOR_SETTINGS", True)
    yield from click("advisor.settings.economy.confirmations")
    yield from probe.request(win, "advisor.settings.apply", "AdvisorSettingsAction")
    settings = win.session.state.globals["sp2_advisor_settings"]
    require(settings["economy"] == "confirmation", settings)
    yield
    yield from probe.capture_panel(win, "ADVISOR_RESULT")
    yield from click("advisor.settings.economy.manual")
    yield from probe.request(win, "advisor.settings.apply", "AdvisorSettingsAction")
    require(win.session.state.globals["sp2_advisor_settings"]["economy"] == "manual", "manual mode")
    yield from close("ADVISOR_SETTINGS")

    before = len(win.session.state.journal.command_results)
    manager.set_visible("UNIT_DESIGN", True)
    yield
    yield
    rows = [
        w["id"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if w["visible"] and w["id"].startswith("unit_design.catalog.")
    ]
    require(len(rows) >= 2, rows)
    for row in rows[:2]:
        yield from click(row)
    yield
    require(visible("unit_design.preview.line.2"), "Missing design comparison")
    yield from probe.capture_panel(win, "COMPARISON")
    yield from click("unit_design.tab.statistics")
    yield from close("UNIT_DESIGN")

    manager.set_visible("BATTLE_OVERVIEW", True)
    yield from probe.wait_control(win, "battle.close")
    yield from probe.capture_panel(win, "EMPTY_BATTLES")
    yield from click("battle.close")
    require(not manager.is_visible("BATTLE_OVERVIEW"), "Battle picker did not close")

    # The default camera can face open ocean. Start over land for the picking probe.
    view.ui.focus_point(0.55, 0.25)
    yield
    yield
    for action in ("map.center.region", "map.center.home", "map.open.console"):
        _, point = pick_target(win)
        yield from probe.dispatch(action + ".pick", op="pointer_drag", start=point, end=point, steps=1)
        target = view.ui.target
        camera = view.renderer.camera
        previous = (camera.yaw, camera.pitch)
        yield from probe.dispatch(
            action + ".menu", op="pointer_drag", start=point, end=point, steps=1, button="right"
        )
        yield from click(action)
        yield
        if action.startswith("map.center."):
            require(previous != (camera.yaw, camera.pitch), ("Camera did not move", action))
        require(view.ui.target == target, "Camera changed inspected country")
    require(manager.is_visible("CONSOLE"), "Missing command log")
    yield from probe.capture_panel(win, "COMMANDS")
    yield from click("console.rejected")
    yield from click("console.tables")
    yield from click("console.recent")
    yield from close("CONSOLE")
    require(win.session.state.globals["sp2_player_country_id"] == actor, "Changed player")
    require(len(win.session.state.journal.command_results) == before, "Unexpected gameplay command")
    print("FREE PLAY FEEDBACK PASS", flush=True)
