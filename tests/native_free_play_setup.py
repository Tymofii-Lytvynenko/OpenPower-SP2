"""Ordinary new game, paused administration controls and checkpoint isolation."""

import os
import time
from contextlib import ExitStack


def exercise_setup(probe, win, require, check_release):
    from sp2.advisors import current_advisor_settings

    require(
        not os.getenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT"),
        "Expected normal launch defaults",
    )
    with ExitStack() as stack:
        width, height = map(
            int, os.getenv("OPENPOWER_NATIVE_SIZE", "1280x720").split("x")
        )
        win.set_size(width, height)
        yield
        yield from probe.display_scale(win, stack)
        yield from _run(probe, win, require, check_release, current_advisor_settings)


def _wait_for_module_view(win):
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield


def _run(probe, win, require, check_release, settings):
    def widgets():
        snapshot = win.imgui._ui_bridge.telemetry.to_dict()
        require(not snapshot["errors"], snapshot["errors"])
        return {
            item["id"]: item
            for item in snapshot["widgets"]
            if item["present"] and item["visible"]
        }

    def check_controls(*keys):
        controls = widgets()
        w, h = win.get_size()
        for key in keys:
            require(
                key in controls, ("Missing setup control", key, list(controls)[:12])
            )
            rect = controls[key]["rect"]
            require(
                0 <= rect["x"] < rect["x"] + rect["width"] <= w
                and 0 <= rect["y"] < rect["y"] + rect["height"] <= h,
                (key, rect, w, h),
            )

    def assert_roster(enabled):
        state = win.session.state
        data = state.globals
        require(state.time.is_paused, "Expected a paused world")
        require(data["sp2_player_country_id"] == country, "Lost selected country")
        require(data.get("sp2_foreign_management", False) is enabled, "Wrong AI mode")
        require(set(settings(data).values()) == {"manual"}, "Advisers changed")
        grants = data["sp2_controller_countries"]
        player = data["sp2_player_id"]
        controllers = set(data.get("sp2_controllers", {}))
        require(
            player not in controllers and grants[player] == country,
            "Player grant changed",
        )
        require(set(grants) == controllers | {player}, "Unexpected principals")
        expected = active if enabled else {country}
        require(
            set(grants.values()) == expected and len(grants) == len(expected),
            ("Unexpected country grants", len(grants), len(expected)),
        )

    def clock(key, action):
        yield from probe.wait_control(win, "hud.clock")
        yield from probe.dispatch("hud.clock")
        yield from probe.wait_control(win, key)
        if not win.session.state.time.is_paused:
            require(
                "clock.management" not in widgets(), "Running world exposed AI change"
            )
        yield from probe.request(win, key, action)
        yield

    yield from probe.wait_control(win, "setup.filter")
    check_controls(
        "setup.filter", "setup.new_option", "setup.new_game", "setup.load_checkpoint"
    )
    require(not widgets()["setup.new_game"]["enabled"], "Selection is required")
    require("ON" in widgets()["setup.new_option"]["label"], "AI must default to on")
    countries = win.current_view.choices
    active = {int(value) for value, _ in countries}
    country = next(int(value) for value, label in countries if "(UKR)" in label)
    yield from probe.dispatch(
        "setup.search", op="input", target="setup.filter", value="ukr"
    )
    target = f"setup.country.{country}"
    yield from probe.select_setup(win, target, str(country))
    require(
        [key for key in widgets() if key.startswith("setup.country.")] == [target],
        "Expected only Ukraine after filtering",
    )
    yield from probe.dispatch("setup.new_option")
    yield
    require(
        "OFF" in widgets()["setup.new_option"]["label"],
        "Missing manual toggle feedback",
    )
    yield from probe.dispatch("setup.new_option")
    yield
    require(
        "ON" in widgets()["setup.new_option"]["label"], "Missing AI toggle feedback"
    )
    yield from probe.dispatch("setup.new_game")
    yield from _wait_for_module_view(win)
    assert_roster(True)
    yield from clock("clock.management", "ManageForeignCountries")
    assert_roster(False)
    yield from clock("clock.management", "ManageForeignCountries")
    assert_roster(True)

    def reviews():
        roster = win.session.state.globals["sp2_controllers"]
        return {name: entry["pilot"]["reviews"] for name, entry in roster.items()}

    before = reviews()
    yield from clock("clock.speed.4", "ActionSetGameSpeed")
    yield from clock("clock.toggle", "ActionSetPaused")
    require(not win.session.state.time.is_paused, "Resume failed")
    deadline = time.monotonic() + 60
    while reviews() == before:
        require(time.monotonic() < deadline, "No foreign budget review after resume")
        yield
    yield from clock("clock.toggle", "ActionSetPaused")
    assert_roster(True)
    saved_reviews = reviews()
    saved_time = win.session.state.time.total_minutes
    require(sum(saved_reviews.values()) > sum(before.values()), "No AI activity")
    yield from probe.request(win, "setup.save", "ActionSaveGame", key="f3")
    renderer = win.current_view.renderer
    yield from probe.dispatch("menu.return")
    require(win.session is None, "Previous session retained")
    check_release(renderer)
    yield from probe.select_setup(win, "setup.load.quick", "quick", checkpoint=True)
    require("ON" in widgets()["setup.new_option"]["label"], "New game default changed")
    yield from probe.dispatch("setup.load_checkpoint")
    yield from _wait_for_module_view(win)
    assert_roster(True)
    require(reviews() == saved_reviews, "Controller review history changed on load")
    require(win.session.state.time.total_minutes == saved_time, "Lost clock progress")
    print("RESTORED REVIEWS", sum(saved_reviews.values()), saved_time, flush=True)
    print("FREE PLAY SETUP PASS", win.get_size(), country, len(active) - 1, flush=True)
