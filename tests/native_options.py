"""Options_Window through real controls, settings persistence and a server receipt."""

import json
import time

from src.client.services.game_settings_service import GameSettingsService


def exercise_options(probe, win, require, clock, change):
    initial = clock()
    country = win.session.state.globals["sp2_player_country_id"]
    original = win.session.state.globals["sp2_ai_aggressiveness"]
    target = 0.75 if original < 0.6 else 0.25
    controllers = win.session.state.globals.get("sp2_controllers", {})
    grants = dict(win.session.state.globals["sp2_controller_countries"])
    view = win.current_view
    scheduler = view._autosave
    require(scheduler is not None and not win.settings.settings.autosave_enabled, "unexpected settings profile")
    start = scheduler._last_completed
    now = [start]
    scheduler._clock = lambda: now[0]
    root = win.game_config.user_data_dir
    before = len(win.session.state.journal.command_results)

    def open_settings():
        point = {"x": win.width // 2, "y": win.height // 2}
        yield from probe.dispatch("options.menu", op="pointer_drag", start=point, end=point, steps=1, button="right")
        yield from probe.wait_control(win, "map.open.settings")
        yield from probe.dispatch("map.open.settings")
        yield from probe.wait_control(win, "options.source.profile.autosave")

    def edit_profile(name):
        yield from probe.dispatch("options.name", op="input", target="options.source.profile.player_name", value=name)
        bounds = yield from probe.wait_control(win, "options.source.profile.ai")
        point = {"x": round(bounds["x"] + target * bounds["width"]),
                 "y": round(bounds["y"] + bounds["height"] / 2)}
        yield from probe.dispatch("options.level", op="pointer_drag", start=point, end=point, steps=1)

    yield from open_settings()
    yield from edit_profile("Discard")
    yield from probe.dispatch("options.source.profile.autosave")
    yield from probe.wait_control(win, "options.source.profile.incremental")
    yield from probe.capture_panel(win, "OPTIONS_DRAFT")
    yield from probe.dispatch("options.invalid", op="input", target="options.source.profile.filename", value="quick")
    yield from probe.dispatch("settings.apply")
    yield from probe.wait_control(win, "options.source.profile.filename.error")
    require(not win.settings.settings.autosave_enabled, "reserved slot accepted")
    yield from probe.dispatch("settings.cancel")
    require(not win.settings.settings.autosave_enabled, "cancel committed draft")
    require(not win.settings.settings.player_name, "canceled name was committed")
    require(win.session.state.globals["sp2_ai_aggressiveness"] == original, "draft reached server")
    yield from open_settings()
    yield from edit_profile("Player One")
    yield from probe.dispatch("options.source.profile.autosave")
    yield from probe.wait_control(win, "options.source.profile.incremental")
    yield from probe.dispatch("options.source.profile.incremental")
    yield from probe.dispatch("settings.options.tab.graphics")
    yield from probe.capture_panel(win, "OPTIONS_GRAPHICS")
    yield from probe.dispatch("settings.options.tab.sound")
    yield from probe.capture_panel(win, "OPTIONS_SOUND")
    yield from probe.dispatch("settings.options.tab.profile")
    yield from probe.wait_control(win, "options.source.profile.incremental")
    yield from probe.capture_panel(win, "OPTIONS_PROFILE")
    require(len(win.session.state.journal.command_results) == before, "draft sent an order")
    yield from probe.request(win, "settings.apply", "ChangeAIAggressiveness")
    before += 1
    level = win.session.state.globals["sp2_ai_aggressiveness"]
    require(abs(level - target) < 0.012, (level, target))
    require(win.session.state.globals.get("sp2_controllers", {}) == controllers, "controller roster changed")
    require(win.session.state.globals["sp2_controller_countries"] == grants, "profile changed player grant")
    saved = GameSettingsService.from_path(root / "settings.json").settings
    require(saved.player_name == "Player One", saved.player_name)
    require(json.loads((root / "sp2" / "ai_options.json").read_bytes())["sp2_ai_aggressiveness"] == level, level)
    print("NATIVE PROFILE", original, level, saved.player_name, len(controllers), flush=True)
    require(saved.autosave_enabled and saved.autosave_incremental, saved)
    require(len(win.session.state.journal.command_results) == before, "premature autosave")
    now[0] = start + saved.autosave_interval_minutes * 60 + 1
    deadline = time.monotonic() + 20
    while len(win.session.state.journal.command_results) == before or scheduler._pending_id:
        require(time.monotonic() < deadline, "no autosave confirmation")
        yield
    results = win.session.state.journal.command_results[before:]
    require(len(results) == 1 and results[0]["status"] == "executed", results)
    slots = root / "sp2" / "saves"
    name = saved.autosave_name + "0000"
    metadata = json.loads((slots / name / "meta.json").read_bytes())
    require(metadata["globals"]["checkpoint_display"]["automatic"] is True, "missing autosave origin")
    require(not (slots / "quick").exists(), "overwrote F3")
    require(GameSettingsService.from_path(root / "settings.json").settings.autosave_counter == 1, "lost counter")
    yield from open_settings()
    yield from probe.dispatch("options.source.profile.autosave")
    yield from probe.dispatch("settings.panel.close")
    require(win.settings.settings.autosave_enabled, "closing settings committed draft")
    speed = 4 if initial[3] != 4 else 2
    yield from change("options.speed", f"clock.speed.{speed}", "ActionSetGameSpeed")
    require(clock()[3:] == (speed, True), clock())
    previous_pid = win.session.process.pid
    yield from probe.wait_control(win, "hud.system.load")
    yield from probe.dispatch("hud.system.load")
    row = "load_game.slot." + name
    yield from probe.wait_control(win, row)
    yield from probe.dispatch(row)
    yield from probe.wait_control(win, "load_game.submit")
    yield from probe.capture_panel(win, "OPTIONS_RESTORE")
    yield from probe.dispatch("load_game.submit")
    deadline = time.monotonic() + 45
    while win.current_view is view or type(win.current_view).__name__ != "ModuleView":
        require(time.monotonic() < deadline, "autosave did not load")
        yield
    yield
    require(previous_pid != win.session.process.pid, "old server still running")
    require(clock() == initial, (clock(), initial))
    require(win.session.state.globals["sp2_player_country_id"] == country, "changed player")
    require(win.current_view._autosave is not scheduler, "stale autosave timer")
    require(win.settings.settings.autosave_counter == 1, "counter reset on load")
    require(win.session.state.globals["sp2_ai_aggressiveness"] == level, "lost AI level")
    require(win.settings.settings.player_name == "Player One", "lost player name")
    print("NATIVE AUTOSAVE", name, results[0]["status"], "restored", clock(), flush=True)
