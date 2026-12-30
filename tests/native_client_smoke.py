"""Opt-in production probe. Run in the engine root with PYTHONPATH set to it."""

import ast
import json
import logging
import math
import multiprocessing
import os
import statistics
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from main import main
from native_audit import record
from src.shared.state import GAME_EPOCH


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def player_tax(state):
    import polars as pl

    cid = state.globals["sp2_player_country_id"]
    require(cid == 1, ("wrong country", cid))
    return state.tables["sp2_countries"].filter(pl.col("id") == cid)[
        "personal_income_tax"
    ][0]


def budget_observations(state):
    import polars as pl

    countries = state.tables["sp2_countries"]
    row = countries.filter(pl.col("id") == 1).row(0, named=True)
    allocations = tuple(
        row["budget_expense_ratio_" + key]
        for key in ("education", "infra", "imf", "propaganda")
    )
    pairs = state.tables["sp2_relations"].filter(
        (pl.col("country_a") == 1) | (pl.col("country_b") == 1)
    ).sort("country_a", "country_b")
    return allocations, row["gvt_approval"], pairs["relation"].to_list()


def spending_ratios(state):
    frame = state.tables["sp2_countries"]
    keys = [key for key in frame.columns if key.startswith("budget_expense_ratio_")]
    require(len(keys) == 10, keys)
    return frame.select("id", *sorted(keys)).sort("id")


def verify_foreign_budgets(state, opening, country):
    current = spending_ratios(state)
    player = current["id"] == country
    require(current.filter(player).equals(opening.filter(player)), "player funding changed")
    stats = state.globals["sp2_fiscal_review_diagnostics"]
    require(stats["reviews"] > 0 and stats["program_fields"] > 0, stats)
    reviewed = 0
    for name, entry in state.globals["sp2_controllers"].items():
        last = entry["pilot"].get("last")
        choice = last and last["choice"]
        if not choice or choice["field"] != "program_review":
            continue
        actor = entry["config"]["country_id"]
        result = last["result"]
        require(result["accepted"] and result["player_id"] == name, result)
        require(result["actor_country_id"] == actor and actor != country, result)
        row = current.filter(current["id"] == actor).row(0, named=True)
        for key, value in choice["value"].items():
            require(abs(row[key] - value) < 1e-7, ("budget snapshot", actor, key))
        reviewed += 1
    require(reviewed > 0 and not opening.equals(current), "no visible foreign decisions")
    print("FOREIGN BUDGETS", reviewed, "fields", stats["program_fields"], flush=True)
    return current


def clock_snapshot(state):
    pending = state.globals.get("sp2_pending_minutes", 0)
    display = GAME_EPOCH + timedelta(minutes=state.time.total_minutes + pending)
    return (
        state.time.total_minutes,
        pending,
        display.strftime("%Y-%m-%d %H:%M"),
        state.time.speed_level,
        state.time.is_paused,
    )


def check_surface(view, state, *, regional=False, geographic=False, empire=False, nuclear=False):
    import numpy as np
    from src.client.renderers.map_renderer import MapRenderer

    renderer = view.renderer
    require(isinstance(renderer, MapRenderer), "missing strategic map renderer")
    textures = renderer.texture_manager
    colors = view.map_presentation.region_colors(state)
    # Read back actual GPU texels. Checking the source dictionary alone misses
    # absent raster IDs and incorrect real-to-dense lookup addressing.
    lut = np.frombuffer(textures.lookup_texture.read(), dtype=np.uint8).reshape(-1, 4)
    owners = {}
    for rid, owner in (
        state.tables["sp2_territories"].select("id", "country_id").iter_rows()
    ):
        require(rid in colors, ("missing ownership", rid))
        dense = textures.real_to_dense.get(rid)
        require(dense and dense > 0, ("unmapped region", rid))
        if geographic:
            require(lut[dense, 3] == 0, ("opaque terrain", rid))
            continue
        if empire or nuclear:
            require(tuple(lut[dense]) == colors[rid], ("bad overlay lookup", rid, lut[dense], colors[rid]))
            continue
        rgb = tuple(int(v) for v in lut[dense, :3])
        require(
            rgb == tuple(colors[rid][:3]) and lut[dense, 3], ("bad GPU lookup", rid)
        )
        previous = owners.setdefault(owner, rgb)
        if not regional:
            require(previous == rgb, ("inconsistent owner", owner))
    if nuclear:
        ranked = {142, 184, 63, 37, 183, 131}
        regions = state.tables["sp2_territories"].select("id", "country_id")
        for rid, owner in regions.iter_rows():
            require(colors[rid][3] == (200 if owner in ranked else 0), ("wrong strength alpha", rid))
        require(len(set(colors.values())) == 7, "expected six distinct ranks and terrain")
        print("GPU nuclear strength", len(colors), "territories, six ranks", flush=True)
        return
    if empire:
        require(any(color[3] == 0 for color in colors.values()), "missing neutral terrain")
        require((129, 185, 117, 200) in colors.values(), "no fully controlled region")
        require(all(color[3] in (0, 200) for color in colors.values()), "false selection glow")
        print("GPU empire", len(colors), "territories", len(set(colors.values())), "colors", flush=True)
        return
    if geographic:
        require(textures.terrain_texture is not None, "missing terrain texture")
        print("GPU geographic", len(colors), "transparent territories", flush=True)
        return
    require(len(set(owners.values())) > 1, "no political variation")
    print("GPU", len(colors), "territories", len(owners), "owners", flush=True)


def pick_target(win):
    view = win.current_view
    # Stay near the globe center, clear of navigation windows. Pointer commands use a
    # top-left origin, whereas the renderer consumes Arcade coordinates.
    for x in range(win.width // 2, win.width - 40, 9):
        for y in range(win.height // 2, win.height - 100, 9):
            region = view.renderer.get_region_id_at_screen_pos(x, y)
            if (
                region > 0
                and region in view.renderer.texture_manager.active_color_map
                and all(
                    view.renderer.get_region_id_at_screen_pos(x + dx, y + dy) == region
                    for dx, dy in ((3, 0), (-3, 0), (0, 3), (0, -3))
                )
            ):
                return region, {"x": x, "y": win.height - y}
    raise RuntimeError("No visible interactive land outside UI")


def check_release(renderer, *, replacement=None):
    require(
        renderer.program is None and renderer.sphere is None, "GL resources retained"
    )
    for name in (
        "map_texture",
        "terrain_texture",
        "lookup_texture",
        "previous_lookup_texture",
    ):
        require(
            getattr(renderer.texture_manager, name) is None, ("retained texture", name)
        )
    live = {child.pid for child in multiprocessing.active_children()}
    expected = {replacement.pid} if replacement is not None else set()
    require(live == expected, ("unexpected server processes", live, expected))


class Probe:
    def __init__(self, root, audit=None):
        self.audit = audit
        self.root = root
        self.artifacts = root / "artifacts"
        self.commands = []
        self.start = time.monotonic()
        self.steps = self.workflow()
        self.frames = []
        self.done = False
        self.previous = None

    def tick(self, dt):
        import arcade

        win = arcade.get_window()
        view = type(win.current_view).__name__
        if self.audit:
            self.audit.collect()
            bridge = getattr(getattr(win, "imgui", None), "_ui_bridge", None)
            if bridge:
                self.audit.sample(bridge.telemetry.to_dict()["widgets"])
        if self.previous != view:
            print("NATIVE", view, round(time.monotonic() - self.start, 3), flush=True)
            self.previous = view
        require(not getattr(win, "boot_error", None), getattr(win, "boot_error", None))
        require(
            time.monotonic() - self.start < 300, ("timeout", view, self.commands[-1:])
        )
        try:
            next(self.steps)
        except StopIteration:
            arcade.unschedule(self.tick)
            self.done = True
            win.on_close()
            arcade.exit()

    def dispatch(self, command_id, **kwargs):
        # The bridge deduplicates IDs across views, including after a new game.
        receipt_id = f"{len(self.commands)}.{command_id}"
        command = {
            "id": receipt_id,
            **(kwargs or {"op": "click", "target": command_id}),
        }
        self.commands.append(command)
        if self.audit:
            self.audit.start(command)
        print("ACTION", command_id, flush=True)
        (self.artifacts / "commands.json").write_text(
            json.dumps({"commands": self.commands}), encoding="utf-8"
        )
        deadline = time.monotonic() + 15
        while True:
            yield
            try:
                data = json.loads(
                    (self.artifacts / "report.json").read_text(encoding="utf-8")
                )
            except (FileNotFoundError, PermissionError, json.JSONDecodeError):
                # Windows can deny reads briefly while the bridge replaces its report.
                if time.monotonic() >= deadline:
                    raise
                continue
            for receipt in data["commands"]:
                if receipt["id"] == receipt_id:
                    require(receipt["passed"], receipt)
                    if self.audit:
                        self.audit.delivered()
                    return

    def wait_control(self, win, key):
        # Newly populated ImGui tables measure their columns on the first draw.
        # Require a stable target before issuing the single real mouse click.
        deadline = time.monotonic() + 5
        previous = None
        while time.monotonic() < deadline:
            yield
            snapshot = win.imgui._ui_bridge.telemetry.to_dict()
            targets = [
                widget["rect"]
                for widget in snapshot["widgets"]
                if widget["id"] == key and widget["present"]
                and widget["visible"] and widget["enabled"]
            ]
            if len(targets) == 1 and targets == previous:
                return targets[0]
            previous = targets
        raise AssertionError(("unstable or unavailable control", key, previous))

    def select_setup(self, win, command, expected, *, checkpoint=False, target=None):
        # A bridge click can be acknowledged before ImGui publishes the enabled
        # start button. Verify the selected value before issuing the next click.
        # Let the previous view release its pointer and settle the scrollable
        # choices before resolving a hit rectangle on this new setup view.
        yield from self.wait_control(win, target or command)
        yield from self.dispatch(command, op="click", target=target or command)
        deadline = time.monotonic() + 5
        while True:
            yield
            view = win.current_view
            value = view.selected_checkpoint if checkpoint else view.selected_country
            if value == expected:
                start = "setup.load_checkpoint" if checkpoint else "setup.new_game"
                yield from self.wait_control(win, start)
                return
            require(time.monotonic() < deadline, (command, value, expected))

    def request(self, win, command_id, action, *, target=None, key=None):
        # A bridge receipt confirms mouse input. Only a new server receipt
        # proves the requested operation was accepted.
        previous = len(win.session.state.journal.command_results)
        if key:
            yield from self.dispatch(command_id, op="key", key=key)
        else:
            yield from self.dispatch(command_id, op="click", target=target or command_id)
        deadline = time.monotonic() + 15
        while True:
            fresh = win.session.state.journal.command_results[previous:]
            result = next((r for r in fresh if not self.audit or self.audit.matches(win.session, r)), None)
            if result is not None:
                break
            require(time.monotonic() < deadline, ("missing receipt", action))
            yield
        require(
            result["action_type"] == action and result["status"] == "executed", result
        )

    def measure(self, win):
        import arcade
        import numpy as np

        original_flip = win.flip

        def sample():
            # Capture a real framebuffer before swap, outside the timing sample.
            if len(self.frames) == 20:
                image = arcade.get_image()
                visible = np.asarray(image)[180:550, 805:885, :3]
                require(visible.size and visible.std() > 3, "blank map viewport")
                if output := os.getenv("OPENPOWER_NATIVE_SCREENSHOT"):
                    image.save(output)
            original_flip()
            self.frames.append(time.perf_counter())

        win.flip = sample
        try:
            while len(self.frames) < 151:
                yield
        finally:
            win.flip = original_flip
        intervals = [
            1000 * (b - a)
            for a, b in zip(self.frames[30:150], self.frames[31:151], strict=True)
        ]
        print(
            "STEADY flip interval ms (30 warmup, 120 samples)",
            "median",
            round(statistics.median(intervals), 3),
            "p95",
            round(sorted(intervals)[113], 3),
            flush=True,
        )

    def exercise_surface(self, win):
        view = win.current_view
        check_surface(view, win.session.state)
        yield from self.wait_control(win, "hud.panel.eco")
        for panel, meter in (("pol", "politic"), ("mil", "military"), ("eco", "economic")):
            button = yield from self.wait_control(win, "hud.panel." + panel)
            reading = yield from self.wait_control(win, "hud." + meter)
            require(abs(button["x"] - reading["x"]) <= 1, (panel, button, reading))
            require(reading["y"] >= button["y"] + button["height"], (panel, button, reading))
        require(not view.ui.manager.is_visible("BUDGET"), "unexpected launch panel")
        yield from self.dispatch("budget.open", op="key", key="b")
        require(view.ui.manager.is_visible("BUDGET"), "budget shortcut")
        yield from self.dispatch("budget.hide", op="key", key="b")
        require(not view.ui.manager.is_visible("BUDGET"), "budget obscures globe")
        camera = view.renderer.camera
        before = camera.distance, camera.yaw
        # A wheel command targeting a menu widget is consumed by ImGui.
        with win.imgui.scripted_input():
            view.on_mouse_motion(835, 360, 0, 0)
        yield
        with win.imgui.scripted_input():
            view.on_mouse_scroll(835, 360, 0, 7)
        yield
        require(camera.distance < before[0], "zoom ignored")
        yield from self.dispatch(
            "map.pan",
            op="pointer_drag",
            button="right",
            start={"x": 340, "y": 320},
            end={"x": 900, "y": 470},
            steps=12,
        )
        require(camera.yaw != before[1], "pan ignored")
        require(view.selected_territory_id is None, "drag caused selection")
        yield from self.measure(win)
        rid, point = pick_target(win)
        yield from self.dispatch(
            "map.pick", op="pointer_drag", start=point, end=point, steps=1
        )
        require(
            view.selected_territory_id == rid,
            ("wrong territory", rid, view.selected_territory_id),
        )
        require(
            view.renderer.single_select_dense_id
            == view.renderer.texture_manager.real_to_dense[rid],
            "missing highlight",
        )
        print(
            "MAP",
            before,
            (camera.distance, camera.yaw),
            "picked",
            rid,
            point,
            flush=True,
        )
        baseline = view.map_presentation.region_colors(win.session.state)
        previous = baseline
        for key in (
            "approval", "hdi", "stability", "gdp", "gdp_growth", "economic_rank",
            "politic_rank", "military_rank", "relations", "population", "density",
            "balance", "geographic", "political",
        ):
            yield from self.dispatch(
                "map.context." + key, op="pointer_drag", start=point, end=point, steps=1, button="right"
            )
            yield from self.wait_control(win, "map.thematic")
            yield from self.dispatch("map.thematic." + key + ".open", op="click", target="map.thematic")
            yield from self.wait_control(win, "map.thematic." + key)
            yield from self.dispatch("map.thematic." + key)
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                yield
                colors = view.map_presentation.region_colors(win.session.state)
                if colors != previous and view._surface_colors == colors:
                    break
            else:
                raise AssertionError(("thematic map did not update", key))
            require((colors == baseline) == (key == "political"), key)
            previous = colors
            check_surface(view, win.session.state, regional=key in ("population", "density"),
                          geographic=key == "geographic")
            if key == "geographic":
                while view.renderer.texture_manager.overlay_transition_progress() < 1:
                    require(time.monotonic() < deadline, "terrain transition")
                    yield
                terrain_id, point = pick_target(win)
                yield from self.dispatch("map.terrain.pick", op="pointer_drag",
                                         start=point, end=point, steps=1)
                require(view.selected_territory_id == terrain_id, "terrain pick mismatch")
            yield from self.capture_panel(win, "MAP_" + key.upper())
            if key in ("approval", "gdp_growth"):
                countries = win.session.state.tables["sp2_countries"]
                field = "gvt_approval" if key == "approval" else "gdp_growth"
                leader = countries.filter(countries["activated"]).sort(
                    [field, "id"], descending=True
                )["id"][0]
                row = f"map.legend.country.{leader}"
                yield from self.wait_control(win, row)
                yield from self.dispatch(row)
                require(view.ui.target == (str(leader), leader == 1), "legend selection failed")
                require(win.session.state.globals["sp2_player_country_id"] == 1, "legend changed player")
        # The legend selection may have centered the globe on another country.
        rid, point = pick_target(win)
        yield from self.dispatch(
            "map.repick", op="pointer_drag", start=point, end=point, steps=1
        )
        yield from self.dispatch(
            "map.context", op="pointer_drag", start=point, end=point, steps=1, button="right"
        )
        yield from self.wait_control(win, "map.inspect")
        yield from self.dispatch("map.inspect")
        yield from self.wait_control(win, "inspector.owner")
        yield from self.capture_panel(win, "CONTROL")
        yield from self.dispatch("inspector.owner")
        territories = win.session.state.tables["sp2_territories"]
        owner = territories.filter(territories["id"] == rid)["country_id"].item()
        require(view.ui.target == (str(owner), owner == 1), "wrong inspection target")
        require(view.ui.manager.is_visible("COUNTRY_MORE_INFO"), "owner information")
        require(win.session.state.globals["sp2_player_country_id"] == 1, "inspection changed authority")
        view.ui.manager.set_visible("COUNTRY_MORE_INFO", False)
        view.ui.manager.set_visible("INSPECTOR", False)
        yield
        if owner != 1:
            yield from self.dispatch("map.return", op="click", target="hud.country")
            # The picker scrolls the inspected owner into focus on appearance.
            current = f"hud.country.option.{owner}"
            yield from self.wait_control(win, current)
            yield from self.dispatch(
                "map.scroll.home", op="scroll", target=current,
                amount=win.session.state.tables["sp2_countries"].height,
            )
            yield from self.wait_control(win, "hud.country.option.1")
            yield from self.dispatch("map.home", op="click", target="hud.country.option.1")
            require(view.ui.target == ("1", True), "failed to leave foreign inspection")

    def capture_panel(self, win, name):
        import arcade

        if directory := os.getenv("OPENPOWER_PANEL_SCREENSHOTS"):
            Path(directory).mkdir(parents=True, exist_ok=True)
            original = win.flip

            def capture():
                arcade.get_image().save(Path(directory) / f"{name}.png")
                win.flip = original
                original()

            win.flip = capture
            yield

    def exercise_panels(self, win):

        registry = Path("src/client/ui/layouts/game_panel_registry.py")
        expected = {
            item.value.value
            for item in ast.walk(ast.parse(registry.read_text(encoding="utf-8")))
            if isinstance(item, ast.keyword) and item.arg == "id"
        }
        manager = win.current_view.ui.manager
        ids = [entry.id for entry in manager.get_entries()]
        require(len(ids) == 36 and set(ids) == expected, (ids, expected))
        errors = []
        controls = {}

        class Errors(logging.Handler):
            def emit(self, record):
                errors.append(self.format(record))

        logger = logging.getLogger("src.client.ui.components.hud.panel_manager")
        handler = Errors(logging.ERROR)
        logger.addHandler(handler)
        try:
            for panel in ids:
                if self.audit:
                    background = self.audit.sample(win.imgui._ui_bridge.telemetry.to_dict()["widgets"])
                manager.set_visible(panel, True)
                yield
                require(not errors, errors[:1])
                require(manager.is_visible(panel), panel)
                yield from self.capture_panel(win, panel)
                snapshot = win.imgui._ui_bridge.telemetry.to_dict()
                require(not snapshot["errors"], snapshot["errors"][:1])
                controls[panel] = [
                    {
                        k: record.get(k)
                        for k in ("id", "type", "visible", "enabled", "rect")
                    }
                    for record in snapshot["widgets"]
                    if record["present"]
                    and not record["id"].startswith(("hud.", "menu."))
                ]
                close = self.audit.panel(panel, snapshot["widgets"], background) if self.audit else None
                clicked = close and os.getenv("OPENPOWER_NATIVE_PANELS_ONLY") == "1"
                if clicked:
                    count = len(self.audit.commands)
                    yield from self.dispatch(close)
                else:
                    manager.set_visible(panel, False)
                yield
                require(not manager.is_visible(panel), panel)
                if clicked:
                    require(len(self.audit.commands) == count, ("close sent a command", panel, close))
                    self.audit.closed[panel] = close
                print("PANEL", panel, flush=True)
        finally:
            logger.removeHandler(handler)
        if output := os.getenv("OPENPOWER_CONTROL_REPORT"):
            Path(output).write_text(json.dumps(controls, indent=2), encoding="utf-8")

    def queue_option(self, win, target, index, capture=None):
        bounds = yield from self.wait_control(win, target)
        selected = win.current_view.selected_territory_id
        yield from self.dispatch(target)
        if capture:
            yield from self.capture_panel(win, capture)
        # Template list rows suppress vertical spacing in the combo popup.
        point = {"x": round(bounds["x"] + bounds["width"] / 3),
                 "y": round(bounds["y"] + 2.25 * bounds["height"] + index * 12)}
        before = len(win.session.state.journal.command_results)
        yield from self.dispatch("queue.option." + str(index), op="pointer_drag",
                                 start=point, end=point, steps=1)
        deadline = time.monotonic() + 10
        while len(win.session.state.journal.command_results) == before:
            require(time.monotonic() < deadline, ("missing queue receipt", index, point))
            yield
        results = win.session.state.journal.command_results
        require(len(results) == before + 1 and results[-1]["action_type"] == "SP2MilitaryAction"
                and results[-1]["status"] == "executed", results[-1])
        require(win.current_view.selected_territory_id == selected, "row click leaked to map")

    def delivery_label(self, win, key, expected=None):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            yield
            labels = [
                w["label"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
                if w["id"] == key and w["present"] and w["visible"]
            ]
            if len(labels) == 1:
                value = labels[0]
                if value == expected or (expected is None and value.startswith("~") and value.endswith(" days")):
                    print("PRODUCTION ETA", key, value, flush=True)
                    return value
        raise AssertionError(("delivery estimate", key, expected, labels))

    def procurement(self, win):
        def balances():
            countries = win.session.state.tables["sp2_countries"]
            return dict(countries.select("id", "available_money").rows())

        def consent():
            countries = win.session.state.tables["sp2_countries"]
            return countries.filter(countries["id"] == 86)["accept_foreign_order"].item()

        require(win.session.state.globals["sp2_player_country_id"] == 86 and consent(), "buyer")
        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_production")
        yield from self.dispatch("military.open_production")
        policy = "unit_production.accept_foreign"
        yield from self.wait_control(win, policy)
        yield from self.request(win, policy, "SP2MilitaryAction")
        require(not consent(), "policy was not changed")
        combo = yield from self.wait_control(win, "unit_production.builder")
        yield from self.dispatch("unit_production.builder")
        yield from self.capture_panel(win, "BUILDERS")
        point = {"x": round(combo["x"] + combo["width"] / 3),
                 "y": round(combo["y"] + 3.25 * combo["height"])}
        yield from self.dispatch("select.usa", op="pointer_drag", start=point, end=point, steps=1)
        yield from self.wait_control(win, "unit_production.design_group.321")
        yield from self.dispatch("unit_production.design_group.321")
        quote = yield from self.delivery_label(win, "unit_production.eta")
        yield from self.capture_panel(win, "FOREIGN_QUOTE")
        expected = balances()
        yield from self.request(win, "unit_production.build", "SP2MilitaryAction")
        expected[86] -= 412500
        expected[184] += 82500
        require(balances() == expected, "foreign settlement")
        queue = win.session.state.tables["sp2_production_queue"]
        require(queue.select("builder_country_id", "destination_country_id", "design_id",
                             "priority", "production_speed").rows() == [(184, 86, 321, 3, 0)], queue)
        key = f"unit_production.queue.{queue['request_id'].item()}"
        yield from self.delivery_label(win, key + ".days", quote)
        yield from self.queue_option(win, key, 1, "FOREIGN_ORDER")
        expected[86] += 297000
        require(balances() == expected and win.session.state.tables["sp2_production_queue"].is_empty(),
                "buyer refund or duplicate request")
        require(not consent(), "order changed policy")
        print("FOREIGN ORDER 86 from 184, design 321, paid 412500, markup 82500, refund 297000", flush=True)

    def exercise_production(self, win):
        import polars as pl

        def stocks():
            tables = win.session.state.tables
            return (
                tables["sp2_countries"]
                .filter(pl.col("id") == 1)["available_money"]
                .item(),
                tables["sp2_territories"]
                .filter(pl.col("country_id") == 1)["population_15_65"]
                .sum(),
            )

        host = win.current_view.ui
        host.open_panel("UNIT_PRODUCTION")
        yield
        before, people = stocks()
        designs = win.session.state.tables["sp2_unit_designs"]
        shared = designs.filter(
            (pl.col("designer_id") == 0) & (pl.col("unit_type_id") == 1)
        )
        key, price = shared.select("design_id", "cost").row(0)
        require(price > 0 and designs.height == 1022, "missing BYOD design prices")
        yield from self.dispatch(f"unit_production.design_group.{key}")
        available = win.session.state.tables["sp2_countries"].filter(pl.col("id") == 1)["mili_manpower_available"].item()
        yield from self.delivery_label(win, "unit_production.available", f"{available:,}")
        before_edit = len(win.session.state.journal.command_results)
        yield from self.dispatch("quantity.invalid", op="input", target="unit_production.quantity", value="0")
        yield from self.delivery_label(win, "unit_production.total", "N/A")
        quantity = 3
        yield from self.dispatch("quantity.edit", op="input", target="unit_production.quantity", value=str(quantity))
        yield from self.delivery_label(win, "unit_production.total", f"{price * quantity:,.2f}")
        require(len(win.session.state.journal.command_results) == before_edit, "editing sent an order")
        quote = yield from self.delivery_label(win, "unit_production.eta")
        yield from self.capture_panel(win, "UNIT_PRODUCTION_QUOTE")
        yield from self.request(win, "unit_production.build", "SP2MilitaryAction")
        queue = win.session.state.tables["sp2_production_queue"]
        require(queue["design_id"].item() == key, "wrong production order")
        require(queue["qty_wanted"].item() == quantity, "wrong typed quantity")
        yield from self.delivery_label(win, "unit_production.available", f"{available - quantity:,}")
        require(
            stocks() == (before - price * quantity, people - quantity), ("build", stocks(), before, price)
        )
        target = f"unit_production.queue.{queue['request_id'].item()}"
        after = stocks()
        yield from self.delivery_label(win, target + ".days", quote)
        for option, value in ((3, 0), (0, 3)):
            yield from self.queue_option(win, target, option, "UNIT_PRODUCTION_QUEUED" if option == 3 else None)
            current = win.session.state.tables["sp2_production_queue"]
            require(current["priority"].item() == value and stocks() == after, ("priority", current))
            yield from self.delivery_label(win, target + ".days", quote if value else "N/A")
            if not value:
                yield from self.capture_panel(win, "UNIT_PRODUCTION_HELD")
        yield from self.queue_option(win, target, 4)
        require(
            win.session.state.tables["sp2_production_queue"].is_empty(), "stale order"
        )
        require(
            stocks() == (before - price * quantity + price * quantity * 0.9, people), ("cancel", stocks())
        )
        yield from self.delivery_label(win, "unit_production.available", f"{available:,}")
        print("Production and cancellation verified", key, price, flush=True)
        host.manager.set_visible("UNIT_PRODUCTION", False)
        yield

    def apply_policy(self, win, panel, prefix, launcher, action):
        # A dispatched toggle can precede publication of the editable draft.
        yield from self.wait_control(win, prefix + ".apply")
        if os.getenv("OPENPOWER_POLICY_DIRTY_APPLY") != "1":
            yield from self.request(win, prefix + ".apply", action)
            return
        yield from self.dispatch("dirty." + prefix, op="click", target=prefix + ".panel.close")
        yield from self.wait_control(win, prefix + ".close.apply")
        yield from self.request(win, prefix + ".close.apply", action)
        manager = win.current_view.ui.manager
        require(not manager.is_visible(panel) and manager.is_visible("POL"), panel)
        yield from self.dispatch("reopen." + prefix, op="click", target=launcher)
        require(manager.is_visible(panel), panel)

    def discard_policy(self, win, panel, prefix, control):
        state = win.session.state
        before = state.tables["sp2_countries"]
        receipts = len(state.journal.command_results)
        if prefix == "laws":
            from native_news import select_law_option

            yield from select_law_option(self, win, control, "up")
        else:
            yield from self.wait_control(win, control)
            yield from self.dispatch("draft." + prefix, op="click", target=control)
        yield from self.wait_control(win, prefix + ".apply")
        yield from self.dispatch(prefix + ".panel.close")
        discard = prefix + ".close.discard"
        yield from self.wait_control(win, discard)
        yield from self.capture_panel(win, panel + "_DISCARD")
        yield from self.dispatch(discard)
        manager = win.current_view.ui.manager
        require(not manager.is_visible(panel) and manager.is_visible("POL"), panel)
        require(len(win.session.state.journal.command_results) == receipts, "discard sent an order")
        require(before.equals(win.session.state.tables["sp2_countries"]), "discard changed policies")

    def exercise_borders(self, win):
        from struct import pack, unpack

        import polars as pl

        def single(value):
            return unpack("<f", pack("<f", value))[0]

        actor = pl.col("id") == 1
        state = win.session.state
        expected = state.tables["sp2_countries"]
        pairs = state.tables["sp2_relations"]
        reports = tuple(state.globals.get("sp2_political_events", ()))
        for field in ("immigration", "emigration"):
            column = field + "_closed"
            key = "migration." + field
            before = expected.filter(actor)[column].item()
            require(type(before) is bool, ("missing policy", field))
            for step, value in (("toggle", not before), ("restore", before)):
                yield from self.wait_control(win, key)
                prefix = key + "." + step
                yield from self.dispatch(prefix + ".open", op="click", target=key)
                yield from self.dispatch(prefix + ".select", op="key", key="up_arrow" if value else "down_arrow")
                yield from self.dispatch(prefix + ".confirm", op="key", key="enter")
                yield from self.wait_control(win, "laws.apply")
                state = win.session.state
                require(state.tables["sp2_countries"].equals(expected), "border draft changed country")
                require(state.tables["sp2_relations"].equals(pairs), "border draft changed diplomacy")
                require(tuple(state.globals.get("sp2_political_events", ())) == reports, "premature border report")
                yield from self.request(win, prefix, "InternalLawsAction", target="laws.apply")
                state = win.session.state
                updates = [pl.when(actor).then(value).otherwise(pl.col(column)).alias(column)]
                if field == "emigration":
                    stability = expected.filter(actor)["gvt_stability"].item()
                    new = single(single(stability) * single(0.95 if value else 0.99))
                    updates.append(pl.when(actor).then(new).otherwise(pl.col("gvt_stability"))
                                   .cast(expected.schema["gvt_stability"]).alias("gvt_stability"))
                expected = expected.with_columns(updates)
                require(state.tables["sp2_countries"].equals(expected), ("unexpected border changes", field, step))
                a, b = pl.col("country_a"), pl.col("country_b")
                other = pl.when(a == 1).then(b).otherwise(a)
                same = expected.filter(pl.col(column) == value)["id"]
                delta = pl.when(other.is_in(same.implode())).then(5).otherwise(-5)
                pairs = pairs.with_columns(
                    pl.when((a == 1) | (b == 1)).then((pl.col("relation").cast(pl.Float32) + delta).clip(-100, 100))
                    .otherwise(pl.col("relation")).cast(pairs.schema["relation"]).alias("relation")
                )
                require(state.tables["sp2_relations"].equals(pairs), ("unexpected border relations", field, step))
                events = tuple(state.globals["sp2_political_events"])
                require(len(events) == len(reports) + 1 and events[:-1] == reports, ("border history", reports, events))
                require(events[-1]["kind"] == field + ("_closed" if value else "_open"), events[-1])
                reports = events
                if step == "toggle":
                    yield from self.capture_panel(win, field.upper() + "_POLICY")

    def display_scale(self, win, stack):
        from unittest.mock import patch

        # Keep the real framebuffer and input bridge. Only emulate monitor metrics.
        if ratio := os.getenv("OPENPOWER_TEST_PIXEL_RATIO"):
            scale = float(ratio)
            physical = win.get_framebuffer_size()
            logical = tuple(round(v / scale) for v in physical)
            stack.enter_context(patch.object(win, "get_size", return_value=logical))
            stack.enter_context(patch.object(win, "get_pixel_ratio", return_value=scale))
            yield
            require(win.get_framebuffer_size() == physical, "framebuffer size changed")

    def globe_drag(self, win, start, end, name, modifier=0, cancel=False):
        import arcade

        left = arcade.MOUSE_BUTTON_LEFT
        x, y = start
        before = len(win.session.state.journal.command_results)
        with win.imgui.scripted_input():
            win.dispatch_event("on_mouse_motion", x, y, 0, 0)
        yield
        with win.imgui.scripted_input():
            win.dispatch_event("on_mouse_press", x, y, left, modifier)
        yield
        for step in (1, 2, 3):
            px, py = (round(a + (b - a) * step / 3) for a, b in zip(start, end, strict=True))
            with win.imgui.scripted_input():
                win.dispatch_event("on_mouse_drag", px, py, px-x, py-y, left, modifier)
            x, y = px, py
            yield
        if name:
            yield from self.capture_panel(win, name)
        require(len(win.session.state.journal.command_results) == before, "order before release")
        if cancel:
            for event in ("on_mouse_press", "on_mouse_release"):
                with win.imgui.scripted_input():
                    win.dispatch_event(event, x, y, arcade.MOUSE_BUTTON_RIGHT, 0)
                yield
        with win.imgui.scripted_input():
            win.dispatch_event("on_mouse_release", x, y, left, modifier)
        yield

    def box_selection(self, win, marker):
        import arcade

        view = win.current_view
        before = len(win.session.state.journal.command_results)
        x, y = round(marker.screen_x), round(marker.screen_y)
        a, b = (x - 69, y - 47), (x + 69, y + 47)
        owner = str(win.session.state.globals["sp2_player_country_id"])
        candidates = [
            u for u in view.unit_renderer.billboards if u.owner == owner
            and a[0] < u.screen_x < b[0] and a[1] < u.screen_y < b[1]
        ]
        ids = {u.unit_id for u in candidates}
        require(len(ids) > 1 and marker.unit_id in ids, ("box fixture", ids))
        yaw = view.camera.yaw
        initial = view.ui.selected_unit_ids
        yield from self.globe_drag(win, a, b, None, cancel=True)
        require(view.ui.selected_unit_ids == initial, "cancel changed selection")
        for key, start, end, modifier, expected in (
            ("BOX_SELECT", a, b, 0, ids),
            (None, b, a, arcade.key.MOD_CTRL, set()),
            ("BOX_REVERSE", b, a, arcade.key.MOD_SHIFT, ids),
        ):
            yield from self.globe_drag(win, start, end, key, modifier)
            require(view.ui.selected_unit_ids == expected, (key, expected, view.ui.selected_unit_ids))
        require(view.camera.yaw == yaw and not view.open_context, "drag panned or opened menu")
        require(len(win.session.state.journal.command_results) == before, "box sent order")
        print("BOX", sorted(ids), flush=True)
        return candidates

    def pick_stack(self, win, group_ids):
        import arcade

        yield from self.wait_control(win, "hud.country_focus")
        yield from self.dispatch("hud.country_focus")
        for _ in range(5):
            yield
        view = win.current_view
        units = view.unit_renderer
        before = len(win.session.state.journal.command_results)
        initial = view.camera.distance
        for zoom in range(3):
            if zoom:
                marker = units.get_unit(str(min(group_ids)))
                x, y = round(marker.screen_x), round(marker.screen_y)
                size = 160 if zoom == 1 else 55
                original = view.ui.selected_unit_ids
                previous = view.camera.distance
                yield from self.globe_drag(
                    win, (x-size, y-size), (x+size, y+size), f"ZOOM_BOX_{zoom}", arcade.key.MOD_ALT,
                )
                for _ in range(4):
                    yield
                require(view.camera.distance < previous, ("no box zoom", previous, view.camera.distance))
                require(view.ui.selected_unit_ids == original, "zoom changed groups")
            picked = []
            for group in sorted(group_ids):
                marker = units.get_unit(str(group))
                require(marker is not None, ("missing arrival", group))
                # Insist on an interior hit, leaving a one-pixel margin on each edge.
                points = [
                    (x, y)
                    for x in range(round(marker.screen_x-marker.width/2)+1,
                                   round(marker.screen_x+marker.width/2))
                    for y in range(round(marker.screen_y-marker.height/2)+1,
                                   round(marker.screen_y+marker.height/2))
                    if units.get_unit_at(x, y) == marker
                ]
                require(points, ("unreachable marker", group, zoom, units.billboards))
                x, y = points[len(points)//2]
                point = {"x": x, "y": win.height-y}
                yield from self.dispatch(f"stack.{zoom}.{group}", op="pointer_drag",
                                         start=point, end=point, steps=1)
                require(view.ui.selected_unit_ids == {str(group)}, ("wrong stack pick", group))
                picked.append((group, len(points)))
            yield from self.capture_panel(win, f"STACK_{zoom}")
            print("STACK", initial, view.camera.distance, picked, flush=True)
        require(len(win.session.state.journal.command_results) == before, "stack sent order")

    def extend_group_selection(self, win, first, target):
        import arcade

        view = win.current_view
        units = view.unit_renderer
        for marker in units.billboards:
            if marker.unit_id == first or marker.current_region_id in (0, target):
                continue
            for offset in (0, -0.4, 0.4):
                x = round(marker.screen_x + offset * marker.width)
                y = round(marker.screen_y)
                if units.get_unit_at(x, y) == marker:
                    break
            else:
                continue
            for key, modifier, expected in (
                ("extend", arcade.key.MOD_SHIFT, {first, marker.unit_id}),
                ("remove", arcade.key.MOD_CTRL, {first}),
                ("restore", arcade.key.MOD_CTRL, {first, marker.unit_id}),
            ):
                with win.imgui.scripted_input():
                    win.dispatch_event("on_mouse_motion", x, y, 0, 0)
                yield
                for event in ("on_mouse_press", "on_mouse_release"):
                    with win.imgui.scripted_input():
                        win.dispatch_event(event, x, y, arcade.MOUSE_BUTTON_LEFT, modifier)
                    yield
                require(view.ui.selected_unit_ids == expected, (key, view.ui.selected_unit_ids, expected))
                print("SELECTION", key, sorted(expected), flush=True)
            return marker
        raise AssertionError("no second selectable group")

    def verify_move_mail(self, win, receipts):
        from src.client.ui.layouts.template_rows import row_layout

        host = win.current_view.ui
        before = len(win.session.state.journal.command_results)
        ids = [f"mail.item.command.{r['command_id']}" for r in reversed(receipts)]
        yield from self.dispatch("hud.mail")
        template = row_layout("lstMailItem")
        rectangles = []
        for identity in ids:
            view = yield from self.wait_control(win, identity + ".view")
            delete = yield from self.wait_control(win, identity + ".delete")
            for rect, name in ((view, "btnView"), (delete, "btnDelete")):
                expected = template.component("lstMailItem/" + name).rect
                require((rect["width"], rect["height"]) == (expected.width, expected.height), rect)
            require(delete["x"] == view["x"] + view["width"] and view["y"] == delete["y"], (view, delete))
            rectangles.append(view)
        require(rectangles[1]["y"] - rectangles[0]["y"] == template.height, rectangles)
        yield from self.capture_panel(win, "MOVE_MAIL")
        yield from self.dispatch("group.mail.delete", op="click", target=ids[0] + ".delete")
        remaining = yield from self.wait_control(win, ids[1] + ".view")
        require(remaining == rectangles[0], ("wrong mail row after deletion", remaining, rectangles))
        yield from self.dispatch("group.mail.view", op="click", target=ids[1] + ".view")
        yield from self.wait_control(win, "generic_message.ok")
        yield from self.dispatch("generic_message.ok")
        require(len(win.session.state.journal.command_results) == before, "mail changed server orders")
        host.manager.set_visible("MAIL", False)
        print("MOVE MAIL", rectangles, flush=True)

    def select_group(self, win):
        view = win.current_view
        state = win.session.state
        country = state.globals["sp2_player_country_id"]
        yield from self.wait_control(win, "hud.country_focus")
        yield from self.dispatch("hud.country_focus")
        for _ in range(5):
            yield
        units = view.unit_renderer
        require(units and units.billboards, "missing deployed group projection")
        marker = next(
            (u for u in reversed(units.billboards)
             if u.owner == str(country) and u.current_region_id > 0 and 40 < u.screen_x < win.width - 40
             and 100 < u.screen_y < win.height - 60),
            None,
        )
        require(marker, "no visible player group")
        x, y = round(marker.screen_x), round(marker.screen_y)
        point = {"x": x, "y": win.height - y}
        yield from self.dispatch("group.pick", op="pointer_drag", start=point, end=point, steps=1)
        selected = view.ui.selected_unit_id
        require(selected == marker.unit_id, ("wrong group", selected, marker.unit_id))
        yield from self.capture_panel(win, "GROUP_SELECTED")
        return marker

    def globe_menus(self, win, change, managed):
        view = win.current_view
        state = win.session.state
        actor = state.globals["sp2_player_country_id"]
        before = len(state.journal.command_results)
        owners = dict(state.tables["sp2_territories"].select("id", "country_id").iter_rows())
        liberation = os.getenv("OPENPOWER_NATIVE_LIBERATION")
        if liberation:
            require(managed == (liberation != "annex") and actor == (45 if liberation == "request" else 177), "occupied fixture")
            yield from self.occupied_region(win, change, actor, liberation)
            return
        debt = os.getenv("OPENPOWER_NATIVE_DEBT_ONLY") == "1"
        withdrawal = os.getenv("OPENPOWER_NATIVE_WITHDRAWAL") == "1"
        partnership = os.getenv("OPENPOWER_NATIVE_PARTNERSHIP")
        if partnership not in (None, "", "0", "1", "weapons"):
            raise ValueError("Unknown partnership probe")
        if partnership == "0":
            partnership = None
        if partnership:
            require(managed and actor == 2, "managed treaty reply fixture")
            ranks = dict(state.tables["sp2_countries"].select("id", "economic_rank").iter_rows())
            owners = {region: cid for region, cid in owners.items() if 0 < (ranks.get(cid) or 0) < ranks[actor]}
        if withdrawal:
            require(managed and actor == 142, "withdrawal fixture")
            owners = {r: cid for r, cid in owners.items() if cid == 181}
        if debt:
            balances = dict(state.tables["sp2_countries"].select("id", "available_money").iter_rows())
            owners = {r: cid for r, cid in owners.items() if balances.get(cid, 0) < 0}
        yield from self.wait_control(win, "hud.country_focus")
        yield from self.dispatch("hud.country_focus")
        for _ in range(5):
            yield
        candidates = (
            (x, y, view.renderer.get_region_id_at_screen_pos(x, y))
            for x in range(win.width // 2 - 100, win.width // 2 + 110, 6)
            for y in range(win.height // 2 + 90, win.height // 2 - 100, -6)
        )
        x, y, region = next(
            (x, y, region) for x, y, region in candidates
            if owners.get(region) and owners[region] != actor
            and all(view.renderer.get_region_id_at_screen_pos(x + dx, y + dy) == region
                    for dx, dy in ((2, 0), (-2, 0), (0, 2), (0, -2)))
        )
        point = {"x": x, "y": win.height - y}
        if os.getenv("OPENPOWER_NATIVE_RELATIONS_ONLY") == "1":
            yield from self.dispatch(
                "relations.context", op="pointer_drag", start=point, end=point, steps=1, button="right"
            )
            yield from self.wait_control(win, "map.relations")
            yield from self.capture_panel(win, "RELATIONS_MENU")
            yield from self.dispatch("map.relations")
            yield from self.wait_control(win, "relations.country_b")
            yield from self.capture_panel(win, "RELATIONS_SERIES")
            snapshot = win.imgui._ui_bridge.telemetry.to_dict()
            charts = [r["rect"] for r in snapshot["regions"] if r["id"].startswith("relations.chart/")]
            selectors = [w["rect"] for w in snapshot["widgets"] if w["id"] in ("relations.country_a", "relations.country_b")]
            require(len(charts) == 1 and len(selectors) == 2, (charts, selectors))
            chart = charts[0]
            require((chart["width"], chart["height"]) == (259, 39), chart)
            require(all(chart["y"] >= b["y"] + b["height"] for b in selectors), (chart, selectors))
            require(len(win.session.state.journal.command_results) == before, "inspecting sent an order")
            require(win.session.state.globals["sp2_player_country_id"] == actor, "principal changed")
            history = win.session.state.tables["sp2_relation_history"]
            print("RELATION SERIES", actor, owners[region], history.shape, flush=True)
            return
        if partnership:
            from native_partnership import exercise_partnership

            yield from exercise_partnership(
                self, win, change, point, actor, owners[region], require, weapons=partnership == "weapons"
            )
            return
        if withdrawal:
            yield from self.withdrawal_request(win, change, point)
            return
        if debt:
            require(managed, "debt response requires foreign management")
            yield from self.debt_offer(win, change, point, actor, owners[region])
            return
        if os.getenv("OPENPOWER_NATIVE_WAR_OPINIONS") == "1":
            require(not managed, "bilateral test requires unmanaged countries")
            yield from self.war_opinions(win, point, actor, owners[region])
            return
        if os.getenv("OPENPOWER_NATIVE_QUICK_ORDERS") == "1":
            require(not managed, "quick order checks need a paused world without controllers")
            yield from self.quick_orders(win, point, actor, owners[region])
            return
        if os.getenv("OPENPOWER_NATIVE_STRENGTH_ONLY") == "1":
            yield from self.strength_map(win, point)
            require(len(win.session.state.journal.command_results) == before, "map sent order")
            require(win.session.state.globals["sp2_player_country_id"] == actor, "principal changed")
            return
        proposals = {}
        for parent, item, name in (
            ("map.thematic", "map.thematic.approval", "THEMATIC"),
            ("map.thematic", "map.thematic.production.cereals", "RESOURCE_MENU"),
            ("map.thematic", "map.thematic.production.market_ad", "RESOURCE_SELECTED"),
            ("map.treaty", "map.treaty.0", "QUICK_ALLIANCE"),
            ("map.treaty", "map.treaty.2", "QUICK_ACCESS"),
            ("map.treaty", "map.treaty.8", "QUICK_AID"),
            ("map.treaty", "map.treaty.6", "QUICK_TREATY"),
        ):
            yield from self.dispatch(parent + ".context", op="pointer_drag", start=point,
                                     end=point, steps=1, button="right")
            yield from self.wait_control(win, parent)
            yield from self.dispatch(parent)
            if item.startswith("map.thematic.production."):
                yield from self.wait_control(win, "map.thematic.production")
                yield from self.dispatch("map.thematic.production")
            yield from self.wait_control(win, item)
            yield from self.capture_panel(win, name)
            yield from self.dispatch(item)
            if name == "THEMATIC":
                yield from self.wait_control(win, "map.legend.country." + str(
                    state.tables["sp2_countries"].filter(
                        state.tables["sp2_countries"]["activated"]
                    ).sort(["gvt_approval", "id"], descending=True)["id"][0]
                ))
            elif item.startswith("map.thematic.production."):
                key = item.removeprefix("map.thematic.")
                volume = key.removeprefix("production.") + "_export_desired"
                leader = state.tables["sp2_country_resources"].sort(
                    [volume, "id"], descending=True
                )["id"][0]
                yield from self.wait_control(win, f"map.legend.country.{leader}")
                require(view._overlay_key == (key, None), ("wrong resource", key))
                check_surface(view, state, regional=True)
                yield from self.capture_panel(win, key.replace(".", "_").upper())
            else:
                yield from self.wait_control(win, "treaty.proposal.submit")
                kind = int(item.rsplit(".", 1)[-1])
                tag = {0: "ALLIANCE", 2: "ACCESS", 8: "AID", 6: "QUICK"}[kind]
                yield from self.capture_panel(win, tag + "_DRAFT")
                if managed and kind in (0, 2, 8):
                    require(len(win.session.state.journal.command_results) == before, "early order")
                    yield from self.dispatch("treaty.proposal.edit_participants")
                    yield from self.wait_control(win, "treaty.participants.apply")
                    yield from self.capture_panel(win, tag + "_PARTICIPANTS")
                    yield from self.dispatch("treaty.participants.apply")
                    yield from self.wait_control(win, "treaty.proposal.submit")
                    yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
                    treaties = win.session.state.tables["sp2_treaties"]
                    draft = treaties.sort("treaty_id").row(-1, named=True)
                    require(draft["treaty_type"] == kind and not draft["is_active"], draft)
                    proposals[draft["treaty_id"]] = tag
                    if kind == 0:
                        require(draft["side_a_active"] == [actor] and not draft["side_b_active"], draft)
                        require(not draft["side_b_pending"] and draft["conditions"][-1] == 1, draft)
                    else:
                        require(draft["side_b_active"] == [actor] and not draft["side_a_active"], draft)
                    require(draft["side_a_pending"] == [owners[region]], draft)
                    before += 1
                yield from self.dispatch("treaty.proposal.cancel")
        yield from self.dispatch("relations.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.relations")
        yield from self.dispatch("map.relations")
        yield from self.wait_control(win, "relations.country_b")
        yield from self.capture_panel(win, "RELATIONS")
        require(len(win.session.state.journal.command_results) == before, "unexpected order")
        require(win.session.state.globals["sp2_player_country_id"] == actor, "principal changed")
        print("GLOBE MENUS", actor, region, owners[region], flush=True)
        if not managed:
            view.ui.manager.set_visible("RELATIONS", False)
            yield from self.empire_map(win, point, owners[region])
            require(len(win.session.state.journal.command_results) == before, "empire sent order")
            require(win.session.state.globals["sp2_player_country_id"] == actor, "empire changed player")
        if managed:
            yield from change("aid.fast", "clock.speed.5", "ActionSetGameSpeed")
            yield from change("aid.resume", "clock.toggle", "ActionSetPaused")
            deadline = time.monotonic() + 30
            while (
                "sp2_response_history" not in win.session.state.tables
                or win.session.state.tables["sp2_response_history"].height < len(proposals)
            ):
                require(time.monotonic() < deadline, "no response to treaty requests")
                yield
            yield from change("aid.pause", "clock.toggle", "ActionSetPaused")
            history = win.session.state.tables["sp2_response_history"]
            require(history["proposal_id"].to_list() == list(proposals) and len(proposals) == 3, history)
            for reply in history.iter_rows(named=True):
                require(reply["kind"] == "treaty" and reply["outcome"] == "reject", reply)
                require(reply["responder_country"] == owners[region] and reply["player_country"] == actor, reply)
                print(proposals[reply["proposal_id"]], "REPLY", reply, flush=True)

    def occupied_region(self, win, change, actor, mode):
        view = win.current_view
        state = win.session.state
        graph = state.tables["sp2_regions"]
        lon, lat = graph.filter(graph["id"] == 534).select("longitude", "latitude").row(0)
        view.ui.focus_point((lon + 180) / 360, (90 - lat) / 180)
        with win.imgui.scripted_input():
            view.on_mouse_motion(win.width // 2, win.height // 2, 0, 0)
        yield
        with win.imgui.scripted_input():
            view.on_mouse_scroll(win.width // 2, win.height // 2, 0, 20)
        for _ in range(6):
            yield
        hit = view.renderer.get_region_id_at_screen_pos
        points = (
            (x, y) for x in range(win.width // 2 - 80, win.width // 2 + 80, 2)
            for y in range(win.height // 2 + 65, win.height // 2 - 65, -2)
            if hit(x, y) in (534, 535) and hit(x, y + 1) == hit(x, y - 1) == hit(x, y)
        )
        x, y = next(points)
        point = {"x": x, "y": win.height - y}
        if mode == "annex":
            yield from self.annexation(win, change, point)
            return
        key = "map.treaty.19.request" if actor == 45 else "map.treaty.19"
        before = len(state.journal.command_results)
        yield from self.dispatch("liberate.context", op="pointer_drag", start=point, end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.treaty")
        yield from self.dispatch("map.treaty")
        yield from self.wait_control(win, key)
        yield from self.capture_panel(win, "LIBERATION_MENU")
        yield from self.dispatch(key)
        yield from self.wait_control(win, "treaty.proposal.submit")
        yield from self.capture_panel(win, "LIBERATION_DRAFT")
        require(len(win.session.state.journal.command_results) == before, "unsigned offer")
        yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
        offer = win.session.state.tables["sp2_treaties"].sort("treaty_id").row(-1, named=True)
        require(offer["treaty_type"] == 19 and not offer["is_active"], offer)
        require(offer["side_a_originals"] == [177] and offer["side_b_originals"] == [45], offer)

        def control():
            regions = win.session.state.tables["sp2_territories"]
            return regions.filter(regions["id"].is_in([534, 535])).select("country_id", "military_owner_id").rows()

        require(control() == [(45, 177)] * 2, "premature transfer")
        yield from self.dispatch("treaty.proposal.cancel")
        yield from change("liberate.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("liberate.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 30
        while offer["treaty_id"] in win.session.state.tables["sp2_treaties"]["treaty_id"]:
            require(time.monotonic() < deadline, "no liberation response")
            yield
        yield from change("liberate.pause", "clock.toggle", "ActionSetPaused")
        state = win.session.state
        require(state.globals["sp2_player_country_id"] == actor, "principal changed")
        reply = state.tables["sp2_response_history"].select("proposal_id", "responder_country", "outcome").rows()
        expected = (45, "accept") if actor == 177 else (177, "reject")
        require(reply == [(offer["treaty_id"], *expected)], reply)
        require(control() == [(45, expected[0])] * 2, control())
        print("LIBERATION", actor, reply, control(), flush=True)
        yield from self.capture_panel(win, "LIBERATION_RESULT")

    def annexation(self, win, change, point):
        view = win.current_view
        before = len(win.session.state.journal.command_results)
        for cancel in (True, False):
            yield from self.dispatch("annex.context", op="pointer_drag", start=point, end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.treaty")
            yield from self.dispatch("map.treaty")
            yield from self.wait_control(win, "map.treaty.18")
            if cancel:
                yield from self.capture_panel(win, "ANNEX_MENU")
            yield from self.dispatch("map.treaty.18")
            yield from self.wait_control(win, "treaty.proposal.submit")
            if cancel:
                yield from self.capture_panel(win, "ANNEX_DRAFT")
                yield from self.dispatch("treaty.proposal.cancel")
        require(len(win.session.state.journal.command_results) == before, "unconfirmed annexation")
        yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
        state = win.session.state
        claims = state.tables["sp2_annexations"]
        require(claims.select("region_id", "status").rows() == [(534, "pending"), (535, "pending")], claims)
        require(not state.globals.get("sp2_player_proposals"), "spurious treaty invitation")
        regions = state.tables["sp2_territories"]
        require(regions.filter(regions["id"].is_in([534, 535]))["country_id"].to_list() == [45, 45], "early transfer")
        yield from self.dispatch("treaty.proposal.cancel")
        yield from self.dispatch("annex.map", op="pointer_drag", start=point, end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.thematic")
        yield from self.dispatch("map.thematic")
        yield from self.wait_control(win, "map.thematic.empire")
        yield from self.dispatch("map.thematic.empire")

        def surface(color, capture):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                yield
                if (
                    view._overlay_key == ("empire", 177) and view._surface_colors
                    and all(view._surface_colors[rid][:3] == color for rid in (534, 535))
                    and view.renderer.texture_manager.overlay_transition_progress() >= 1
                ):
                    break
            else:
                raise AssertionError(("wrong annexation map", view._overlay_key, view._surface_colors[534]))
            check_surface(view, win.session.state, empire=True)
            yield from self.capture_panel(win, capture)

        yield from surface((26, 69, 88), "ANNEX_PENDING")
        yield from change("annex.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("annex.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 185
        while "pending" in win.session.state.tables["sp2_annexations"]["status"]:
            require(time.monotonic() < deadline, ("annexation stalled", clock_snapshot(win.session.state)))
            yield
        yield from change("annex.pause", "clock.toggle", "ActionSetPaused")
        state = win.session.state
        require(state.globals["sp2_player_country_id"] == 177, "principal changed")
        require(state.tables["sp2_annexations"]["status"].to_list() == ["complete"] * 2, "incomplete transfer")
        require(state.time.total_minutes > claims["complete_after"][0], "premature annexation")
        regions = state.tables["sp2_territories"]
        require(regions.filter(regions["id"].is_in([534, 535]))["country_id"].to_list() == [177, 177], "wrong owners")
        yield from surface((129, 185, 117), "ANNEX_COMPLETE")
        print("ANNEXATION", claims.rows(), clock_snapshot(state), flush=True)

    def withdrawal_request(self, win, change, point):
        def visitor():
            groups = win.session.state.tables["sp2_unit_groups"]
            return groups.filter(groups["group_id"] == 1294).row(0, named=True)

        original = visitor()
        require(original["owner_id"] == 181 and original["region_id"] == 1854, original)
        before = len(win.session.state.journal.command_results)
        for cancel in (True, False):
            yield from self.dispatch("map.treaty.context", op="pointer_drag", start=point,
                                     end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.treaty")
            yield from self.dispatch("map.treaty")
            yield from self.wait_control(win, "map.treaty.16")
            if cancel:
                yield from self.capture_panel(win, "WITHDRAWAL_MENU")
            yield from self.dispatch("map.treaty.16")
            yield from self.wait_control(win, "treaty.proposal.submit")
            if cancel:
                yield from self.capture_panel(win, "WITHDRAWAL_DRAFT")
                yield from self.dispatch("treaty.proposal.cancel")
        require(len(win.session.state.journal.command_results) == before, "unsigned request")
        yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
        offer = win.session.state.tables["sp2_treaties"].sort("treaty_id").row(-1, named=True)
        require(offer["treaty_type"] == 16 and not offer["is_active"], offer)
        require(offer["side_a_active"] == [142] and offer["side_b_pending"] == [181], offer)
        require(visitor() == original, "visitor moved before consent")
        yield from self.dispatch("treaty.proposal.cancel")
        yield from change("withdraw.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("withdraw.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 30
        while visitor()["region_id"] != 2354:
            require(time.monotonic() < deadline, ("no return", visitor()))
            yield
        yield from change("withdraw.pause", "clock.toggle", "ActionSetPaused")
        state = win.session.state
        require(state.globals["sp2_player_country_id"] == 142, "principal changed")
        require(offer["treaty_id"] not in state.tables["sp2_treaties"]["treaty_id"], "still pending")
        reply = state.tables["sp2_response_history"].select(
            "proposal_id", "responder_country", "outcome"
        ).rows()
        require(reply == [(offer["treaty_id"], 181, "accept")], reply)
        require(visitor()["owner_id"] == 181 and not visitor()["path_waypoints"], visitor())
        print("WITHDRAWAL", reply, original["region_id"], visitor()["region_id"], flush=True)
        yield from self.capture_panel(win, "WITHDRAWAL_RETURNED")

    def debt_offer(self, win, change, point, actor, other):
        before = len(win.session.state.journal.command_results)
        proposals = {}
        for step in ("cancel", "request", "offer"):
            item = "map.treaty.9.request" if step == "request" else "map.treaty.9"
            yield from self.dispatch("map.treaty.context", op="pointer_drag", start=point,
                                     end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.treaty")
            yield from self.dispatch("map.treaty")
            yield from self.wait_control(win, item)
            if step == "cancel":
                yield from self.capture_panel(win, "DEBT_MENU")
            yield from self.dispatch(item)
            yield from self.wait_control(win, "treaty.proposal.submit")
            require(len(win.session.state.journal.command_results) == before, "unsigned debt order")
            if step != "cancel":
                yield from self.capture_panel(win, "DEBT_REQUEST" if step == "request" else "DEBT_DRAFT")
                yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
                row = win.session.state.tables["sp2_treaties"].sort("treaty_id").row(-1, named=True)
                require(row["treaty_type"] == 9 and not row["is_active"], row)
                if step == "request":
                    require(row["side_b_active"] == [actor] and row["side_a_pending"] == [other], row)
                else:
                    require(row["side_a_active"] == [actor] and row["side_b_pending"] == [other], row)
                proposals[row["treaty_id"]] = "reject" if step == "request" else "accept"
                before += 1
            yield from self.dispatch("treaty.proposal.cancel")
        yield from change("debt.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("debt.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 35
        while set(proposals).intersection(win.session.state.tables["sp2_treaties"]["treaty_id"]):
            require(time.monotonic() < deadline, "pending debt offer")
            yield
        yield from change("debt.pause", "clock.toggle", "ActionSetPaused")
        replies = [r for r in win.session.state.tables["sp2_response_history"].iter_rows(named=True)
                   if r["proposal_id"] in proposals and r["kind"] == "treaty"]
        require(len(replies) == 2 and {r["proposal_id"]: r["outcome"] for r in replies} == proposals, replies)
        require(all(r["responder_country"] == other and r["player_country"] == actor for r in replies), replies)
        require(win.session.state.globals["sp2_player_country_id"] == actor, "principal changed")
        print("DEBT SETTLED", replies, flush=True)
        yield from self.capture_panel(win, "DEBT_PAUSED")

    def strength_map(self, win, point):
        view = win.current_view
        yield from self.dispatch("strength.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.thematic")
        yield from self.dispatch("map.thematic")
        yield from self.wait_control(win, "map.thematic.nuclear")
        yield from self.capture_panel(win, "STRENGTH_MENU")
        yield from self.dispatch("map.thematic.nuclear")
        yield from self.wait_control(win, "map.legend.country.142")
        deadline = time.monotonic() + 8
        while view.renderer.texture_manager.overlay_transition_progress() < 1:
            require(time.monotonic() < deadline, "unfinished strength overlay")
            yield
        require(view._overlay_key == ("nuclear", None), view._overlay_key)
        check_surface(view, win.session.state, nuclear=True)
        prefix = "map.legend.country."
        rows = sorted(
            (w["rect"]["y"], int(w["id"].removeprefix(prefix)))
            for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
            if w["id"].startswith(prefix) and w["visible"]
        )
        require([country for _, country in rows] == [142, 184, 63, 37, 183, 131], rows)
        yield from self.capture_panel(win, "STRENGTH")
        yield from self.dispatch("map.legend.country.184")
        require(view.ui.target == ("184", False), "wrong inspected country")
        yield from self.capture_panel(win, "STRENGTH_INSPECT")

    def managed_peace(self, win, change):
        def position():
            state = win.session.state
            require(state.globals["sp2_player_country_id"] == 177, "player changed")
            war = state.tables["sp2_wars"].row(0, named=True)
            require(war["master_attacking"] == 45 and war["master_defending"] == 177, war)
            return war

        initial = position()
        require(initial["is_active"] and initial["defender_wants_peace"], initial)
        yield from self.wait_control(win, "hud.panel.mil")
        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_war_list")
        yield from self.dispatch("military.open_war_list")
        yield from self.wait_control(win, "war_list.defender.war")
        yield from self.request(win, "war_list.defender.war", "SP2MilitaryAction")
        require(not position()["defender_wants_peace"], "player position ignored")
        yield from self.wait_control(win, "war_list.defender.peace")
        yield from self.capture_panel(win, "CONTINUE_WAR")
        yield from change("peace.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 100
        while not position()["attacker_wants_peace"]:
            require(position()["is_active"] and time.monotonic() < deadline, "missing offer")
            yield
        yield from change("peace.pause", "clock.toggle", "ActionSetPaused")
        before = position()
        require(before["is_active"] and not before["defender_wants_peace"], before)
        state = win.session.state
        replies = state.tables["sp2_response_history"]
        require(replies.select("kind", "outcome", "responder_country").rows() == [("war", "offer", 45)], replies)
        require(replies["game_minute"].item() >= initial["declared_minute"] + 31 * 1440, "early offer")
        yield from self.capture_panel(win, "FOREIGN_OFFER")
        count = len(state.journal.command_results)
        yield from self.dispatch("hud.mail")
        key = f"mail.item.response.{replies['sequence'].item()}.view"
        yield from self.wait_control(win, key)
        yield from self.capture_panel(win, "PEACE_MAIL")
        yield from self.dispatch("peace.mail.read", op="click", target=key)
        yield from self.wait_control(win, "generic_message.ok")
        yield from self.capture_panel(win, "PEACE_MESSAGE")
        yield from self.dispatch("generic_message.ok")
        require(position() == before and len(win.session.state.journal.command_results) == count,
                "reading an offer changed the war")
        yield from self.dispatch("hud.mail")
        yield from self.wait_control(win, "war_list.defender.peace")
        yield from self.request(win, "war_list.defender.peace", "SP2MilitaryAction")
        final = position()
        require(not final["is_active"] and final["defender_wants_peace"] and final["attacker_wants_peace"], final)
        require(len(win.session.state.journal.command_results) == count + 1, "duplicate order")
        yield from self.capture_panel(win, "MUTUAL_PEACE")
        print("MANAGED PEACE", replies["game_minute"].item(), final, flush=True)

    def war_observer(self, win):
        for side in ("attacker", "defender"):
            yield from self.select_setup(win, "setup.load.observer", "observer", checkpoint=True)
            yield from self.dispatch("setup.load_checkpoint")
            while type(win.current_view).__name__ != "ModuleView":
                yield
            yield
            state = win.session.state
            require(state.globals["sp2_player_country_id"] == 2, "observer identity")
            require(state.time.is_paused and not state.globals.get("sp2_controllers"), "unmanaged fixture")
            original = state.tables["sp2_wars"].row(0, named=True)
            require(original["attacking_side"] == [1] and original["defending_side"] == [161], original)
            yield from self.wait_control(win, "hud.panel.mil")
            yield from self.dispatch("hud.panel.mil")
            yield from self.wait_control(win, "military.open_war_list")
            yield from self.dispatch("military.open_war_list")
            key = "war_list.join." + side
            yield from self.wait_control(win, key)
            yield from self.capture_panel(win, "JOIN_" + side.upper())
            yield from self.request(win, key, "SP2MilitaryAction")
            after = win.session.state.tables["sp2_wars"].row(0, named=True)
            require(after["attacking_side"] == ([1, 2] if side == "attacker" else [1]), after)
            require(after["defending_side"] == ([2, 161] if side == "defender" else [161]), after)
            for field in ("master_attacking", "master_defending", "attacker_wants_peace", "defender_wants_peace"):
                require(after[field] == original[field], field)
            # Let the table measure the new membership before capturing its column widths.
            yield
            yield
            yield from self.capture_panel(win, "JOINED_" + side.upper())
            controls = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
            keys = {f"war_list.{role}.{value}" for role in ("attacker", "defender")
                    for value in ("war", "peace")}
            opinions = [w for w in controls if w["visible"] and w["id"] in keys]
            require({w["id"] for w in opinions} == keys and not any(w["enabled"] for w in opinions), opinions)
            print("OBSERVER JOIN", side, after["war_id"], flush=True)
            if side == "attacker":
                renderer = win.current_view.renderer
                yield from self.dispatch("menu.return")
                check_release(renderer)
                while type(win.current_view).__name__ != "ModuleSetupView":
                    yield
                yield

    def war_opinions(self, win, point, actor, other):
        initial = win.session.state
        before = len(initial.journal.command_results)
        existing = initial.tables.get("sp2_wars")
        old = set(existing["war_id"]) if existing is not None else set()
        for attempt in ("cancel", "confirm"):
            yield from self.dispatch("war." + attempt, op="pointer_drag",
                                     start=point, end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.treaty")
            yield from self.dispatch("map.treaty")
            yield from self.wait_control(win, "map.treaty.1")
            if attempt == "cancel":
                yield from self.capture_panel(win, "WAR_MENU")
            yield from self.dispatch("map.treaty.1")
            yield from self.wait_control(win, "treaty.proposal.submit")
            require(len(win.session.state.journal.command_results) == before, "premature declaration")
            if attempt == "cancel":
                yield from self.dispatch("treaty.proposal.cancel")
        yield from self.capture_panel(win, "WAR_DRAFT")
        yield from self.request(win, "treaty.proposal.submit", "SP2MilitaryAction")
        state = win.session.state
        wars = state.tables["sp2_wars"]
        new = set(wars["war_id"]) - old
        require(len(new) == 1 and len(state.journal.command_results) == before + 1, new)
        ident = new.pop()
        war = wars.filter(wars["war_id"] == ident).row(0, named=True)
        require(war["attacking_side"] == [actor] and war["defending_side"] == [other], war)
        require(war["is_active"] and not war["attacker_wants_peace"] and war["defender_wants_peace"], war)
        require(state.globals["sp2_player_country_id"] == actor, "principal changed")
        require(set(state.tables["sp2_treaties"]["treaty_id"]) == set(initial.tables["sp2_treaties"]["treaty_id"]),
                "created a war invitation")
        yield from self.capture_panel(win, "WAR_DECLARED")
        yield from self.dispatch("treaty.proposal.cancel")
        yield from self.request(win, "war.quick", "ActionSaveGame", key="f3")
        old_view = win.current_view
        renderer = old_view.renderer
        yield from self.wait_control(win, "hud.system.load")
        yield from self.dispatch("hud.system.load")
        yield from self.wait_control(win, "load_game.slot.quick")
        yield from self.dispatch("load_game.slot.quick")
        yield from self.wait_control(win, "load_game.submit")
        yield from self.dispatch("load_game.submit")
        while win.current_view is old_view or type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        check_release(renderer, replacement=win.session.process)
        restored = win.session.state
        require(restored.time.is_paused and restored.tables["sp2_wars"].equals(wars), "lost war opinions")
        require(restored.globals["sp2_player_country_id"] == actor, "changed player on load")
        before_peace = len(restored.journal.command_results)
        yield from self.wait_control(win, "hud.panel.mil")
        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_war_list")
        yield from self.dispatch("military.open_war_list")
        key = f"war_list.select.{ident}"
        yield from self.wait_control(win, key)
        yield from self.dispatch(key)
        yield from self.wait_control(win, "war_list.attacker.peace")
        yield from self.capture_panel(win, "WAR_OPINIONS")
        yield from self.request(win, "war_list.attacker.peace", "SP2MilitaryAction")
        state = win.session.state
        wars = state.tables["sp2_wars"]
        settled = wars.filter(wars["war_id"] == ident).row(0, named=True)
        require(not settled["is_active"] and settled["attacker_wants_peace"]
                and settled["defender_wants_peace"], settled)
        require(len(state.journal.command_results) == before_peace + 1, "duplicate command")
        yield from self.capture_panel(win, "PEACE")
        print("BILATERAL WAR AND PEACE", actor, other, ident, flush=True)

    def quick_orders(self, win, point, actor, other):
        # Independent expectations for the SDK Earth menu. The target grants
        # access or aid, while an embargo takes effect without its consent.
        kinds = (0, 2, 7, 14, 8, 10, 6, 13, 17, 15, 11, 12)
        initial = win.session.state
        count = len(initial.journal.command_results)
        ids = set(initial.tables["sp2_treaties"]["treaty_id"])
        for index, kind in enumerate(kinds):
            yield from self.dispatch(f"quick.{kind}.context", op="pointer_drag",
                                     start=point, end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.treaty")
            yield from self.dispatch("map.treaty")
            key = f"map.treaty.{kind}"
            yield from self.wait_control(win, key)
            if index == 0:
                yield from self.capture_panel(win, "QUICK_MENU")
            yield from self.dispatch(key)
            yield from self.wait_control(win, "treaty.proposal.submit")
            yield from self.capture_panel(win, f"QUICK_DRAFT_{kind}")
            state = win.session.state
            require(len(state.journal.command_results) == count + index, "early or duplicate order")
            require(set(state.tables["sp2_treaties"]["treaty_id"]) == ids, "draft escaped")
            yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
            state = win.session.state
            require(state.globals["sp2_player_country_id"] == actor, "principal changed")
            treaties = state.tables["sp2_treaties"]
            new_ids = set(treaties["treaty_id"]) - ids
            require(len(new_ids) == 1 and treaties.height == len(ids) + 1, new_ids)
            treaty_id = new_ids.pop()
            ids.add(treaty_id)
            draft = treaties.filter(treaties["treaty_id"] == treaty_id).row(0, named=True)
            embargo = kind in (10, 12)
            request = kind in (2, 8)
            require(draft["treaty_type"] == kind and draft["is_private"], draft)
            require(draft["is_active"] == embargo, draft)
            require(draft["side_a_active"] == ([] if request else [actor]), draft)
            side_b = [other] if embargo else [actor] if request else []
            require(draft["side_b_active"] == side_b and not draft["side_b_pending"], draft)
            require(draft["side_a_pending"] == ([] if embargo else [other]), draft)
            if kind == 0:
                require(draft["conditions"][-1] == 1, draft)
            print("QUICK ORDER", kind, actor, other, treaty_id, "active" if embargo else "pending",
                  flush=True)
            yield from self.dispatch("treaty.proposal.cancel")
        require(len(win.session.state.journal.command_results) == count + len(kinds), "order count")

    def empire_map(self, win, point, owner):
        view = win.current_view
        yield from self.dispatch("empire.inspect", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.open.country_more_info")
        yield from self.dispatch("map.open.country_more_info")
        require(view.ui.target == (str(owner), False), "wrong Empire country")
        view.ui.manager.set_visible("COUNTRY_MORE_INFO", False)
        yield from self.dispatch("empire.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.thematic")
        yield from self.dispatch("map.thematic")
        yield from self.wait_control(win, "map.thematic.empire")
        yield from self.capture_panel(win, "EMPIRE_MENU")
        yield from self.dispatch("map.thematic.empire")

        def surface(country, capture):
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                yield
                if (
                    view._overlay_key == ("empire", country)
                    and view._surface_colors == view.map_presentation.region_colors(win.session.state)
                    and view.renderer.texture_manager.overlay_transition_progress() >= 1
                ):
                    break
            else:
                raise AssertionError(("wrong empire target", view._overlay_key, country))
            check_surface(view, win.session.state, empire=True)
            with win.imgui.scripted_input():
                win.dispatch_event("on_mouse_motion", 60, 60, 0, 0)
            for _ in range(4):
                yield
            yield from self.capture_panel(win, capture)

        yield from surface(owner, "EMPIRE")
        allies = [
            w["id"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
            if w["id"].startswith("map.legend.country.") and w["visible"] and w["present"]
            and w["id"] != f"map.legend.country.{owner}"
        ]
        require(allies, ("no visible allies", owner))
        key = allies[0]
        target = int(key.rsplit(".", 1)[-1])
        yield from self.wait_control(win, key)
        yield from self.dispatch(key)
        yield from surface(target, "EMPIRE_ALLY")
        require(view.ui.target == (str(target), target == win.session.state.globals["sp2_player_country_id"]), key)
        print("EMPIRE", owner, "inspected ally", target, flush=True)

    def attack_group(self, win, change):
        marker = yield from self.select_group(win)
        require(marker.unit_id == "7", marker)
        view = win.current_view
        state = win.session.state
        mode = os.getenv("OPENPOWER_NATIVE_ATTACK_ONLY")
        defense = mode == "defense"
        destination = {"defense": 878, "denial": 374}.get(mode)
        expected = {"7"}
        if mode == "denial" and os.getenv("OPENPOWER_NATIVE_MULTI_MOVE") == "1":
            second = yield from self.extend_group_selection(win, "7", destination)
            expected.add(second.unit_id)
        if destination:
            graph = state.tables["sp2_regions"]
            lon, lat = graph.filter(graph["id"] == destination).select("longitude", "latitude").row(0)
            view.ui.focus_point((lon + 180) / 360, (90 - lat) / 180)
        before = len(state.journal.command_results)
        with win.imgui.scripted_input():
            view.on_mouse_motion(win.width // 2, win.height // 2, 0, 0)
        yield
        with win.imgui.scripted_input():
            view.on_mouse_scroll(win.width // 2, win.height // 2, 0, 18)
        for _ in range(6):
            yield
        require(view.ui.selected_unit_ids == expected, "lost selection while zooming")
        regions = state.tables["sp2_territories"]
        targets = {destination} if destination else set(regions.filter(regions["military_owner_id"] == 62)["id"])
        points = (
            (x, y, view.renderer.get_region_id_at_screen_pos(x, y))
            for x in range(win.width // 2, win.width - 90, 4)
            for y in range(140, win.height - 80, 4)
        )
        x, y, region = next((x, y, r) for x, y, r in points if r in targets and
                           view.renderer.get_region_id_at_screen_pos(x + 2, y + 2) == r)
        point = {"x": x, "y": win.height - y}
        print("ATTACK POINT", point, region, flush=True)
        confirm = mode in ("defense", "denial", "confirm")
        for action in ("cancel", "confirm" if confirm else "inspect"):
            dragging = os.getenv("OPENPOWER_NATIVE_DRAG") == "1" and action != "inspect"
            if dragging:
                units = view.unit_renderer
                source = units.get_unit("7")
                origin = next(
                    (px, py) for offset in (0, 0.4, -0.4)
                    if units.get_unit_at(
                        px := round(source.screen_x + source.width * offset), py := round(source.screen_y)
                    ) == source
                )
                yield from self.globe_drag(win, origin, (x, y), "DRAG_NEUTRAL")
                require(len(win.session.state.journal.command_results) == before, "early attack")
            else:
                yield from self.dispatch(action + ".context", op="pointer_drag", start=point,
                                         end=point, steps=1, button="right")
            if action != "inspect":
                if not dragging:
                    yield from self.wait_control(win, "map.move_selected")
                    yield from self.dispatch(action + ".move", op="click", target="map.move_selected")
                yield from self.wait_control(win, "unit.attack.no")
                yield from self.capture_panel(win, "ATTACK_CONFIRM")
                if confirm and action == "confirm":
                    require(len(win.session.state.journal.command_results) == before, "early declaration")
                    if mode == "denial":
                        yield from self.movement_denial(win, before, expected)
                        return
                    yield from self.request(win, "unit.attack.yes", "SP2MilitaryAction")
                    break
                yield from self.dispatch("unit.attack.no")
            else:
                yield from self.wait_control(win, "map.open.country_more_info")
                yield from self.dispatch("map.open.country_more_info")
                yield from self.wait_control(win, "country_more_info.panel.close")
                yield from self.dispatch("country_more_info.panel.close")
        if defense:
            yield from self.defensive_response(win, change)
            return
        if not confirm:
            yield from self.attack_marker(win, before)
        yield from self.observe_encounter(win, change)

    def movement_denial(self, win, before, expected):
        tables = win.session.state.tables
        groups = tables["sp2_unit_groups"]
        wars = tables.get("sp2_wars")
        yield from self.dispatch("unit.attack.yes")
        yield from self.wait_control(win, "unit.movement.close")
        deadline = time.monotonic() + 5
        while len(win.session.state.journal.command_results) < before + len(expected):
            require(time.monotonic() < deadline, "missing movement reply")
            yield
        yield
        state = win.session.state
        events = state.journal.command_results[before:]
        require(len(events) == len(expected), events)
        for result in events:
            require(result["action_type"] == "SP2MilitaryAction" and result["status"] == "rejected"
                    and "No accessible overland route" in result["message"], result)
        require({result["message"].split()[1] for result in events} == expected, events)
        require(groups.equals(state.tables["sp2_unit_groups"]), "groups changed")
        if wars is None:
            require("sp2_wars" not in state.tables, "unexpected war")
        else:
            require(wars.equals(state.tables["sp2_wars"]), "wars changed")
        widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        labels = [w["label"] for w in widgets if w["id"] == "unit.movement.reasons"]
        require(len(labels) == 1 and sorted(labels[0].splitlines()) == sorted(r["message"] for r in events), labels)
        yield from self.capture_panel(win, "MOVEMENT_DENIAL")
        yield from self.dispatch("unit.movement.close")
        yield
        for _ in range(5):
            yield
            widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
            visible = [w for w in widgets if w["id"] == "unit.movement.close" and w["present"] and w["visible"]]
            require(not visible, visible)
        require(len(win.session.state.journal.command_results) == before + len(expected), "extra movement")
        print("DENIAL", labels, flush=True)

    def click_battle(self, win, observer):
        view = win.current_view
        state = win.session.state
        before = len(state.journal.command_results)
        actor = state.globals["sp2_player_country_id"]
        yield from self.wait_control(win, "hud.country_focus")
        yield from self.dispatch("hud.country_focus")
        for _ in range(6):
            yield
        yield from self.capture_panel(win, "BATTLE_CONTACT")
        layout = view.battle_renderer.last_layout
        require(len(layout) == 1, ("battle marker", layout))
        yield from self.pick_battle(win, layout[0].battle_id, observer=observer)
        yield from self.capture_panel(win, "BATTLE_OBSERVER" if observer else "BATTLE_PLAYER")
        yield from self.dispatch("battle.observer.close" if observer else "battle.close")
        require(len(win.session.state.journal.command_results) == before, "battle sent an order")
        require(win.session.state.globals["sp2_player_country_id"] == actor, "player changed")

    def pick_battle(self, win, arena_id, *, observer=False):
        view = win.current_view
        for _ in range(6):
            yield
        layout = view.battle_renderer.last_layout
        matches = [item for item in layout if item.battle_id == str(arena_id)]
        require(len(matches) == 1, ("missing battle marker", arena_id, layout))
        marker = matches[0]
        point = next(
            {"x": x, "y": y}
            for dx in (30, 50, 10, 55, 5)
            for dy in (11, 5, 17)
            if (x := round(marker.label_x + dx)) > 0 and (y := round(marker.label_y + dy)) > 0
            and not view.unit_renderer.get_unit_at(x, win.height - y)
        )
        yield from self.capture_panel(win, "BATTLE_TARGET")
        require(view._battle_at(point["x"], win.height - point["y"]) == str(arena_id), "battle hit mismatch")
        print("BATTLE PICK", arena_id, point, flush=True)
        yield from self.dispatch("battle.pick", op="pointer_drag", start=point, end=point, steps=1)
        yield from self.capture_panel(win, "BATTLE_PICKED")
        control = "battle.observer.count.defender.I" if observer else "battle.retreat"
        yield from self.wait_control(win, control)

    def third_country_recovery(self, win, change):
        state = win.session.state
        require(state.globals["sp2_player_country_id"] == 90, "unexpected player")
        require(state.tables["sp2_combat_arenas"]["is_active"].item(), "battle already settled")
        require(not state.globals.get("sp2_control_events"), "premature change of control")
        arena = state.tables["sp2_combat_arenas"].row(0, named=True)
        yield from change("relief.speed", "clock.speed.4", "ActionSetGameSpeed")
        yield from change("relief.resume", "clock.toggle", "ActionSetPaused")
        yield from self.pick_battle(win, arena["arena_id"])
        yield from self.capture_panel(win, "RELIEF_BATTLE")
        deadline = time.monotonic() + 100
        while win.session.state.tables["sp2_combat_arenas"]["is_active"].item():
            require(time.monotonic() < deadline, "relief battle did not finish")
            yield
        yield from self.wait_control(win, "battle.summary.close")
        yield from self.capture_panel(win, "RELIEF_RESULT")
        yield from self.dispatch("battle.summary.close")
        yield from change("relief.pause", "clock.toggle", "ActionSetPaused")
        state = win.session.state
        arena = state.tables["sp2_combat_arenas"].row(0, named=True)
        require(arena["winner_country_id"] == 90, arena)
        regions = state.tables["sp2_territories"]
        local = regions.filter(regions["id"] == 1090)
        require(local.select("country_id", "military_owner_id").row(0) == (66, 66), local)
        report, = state.globals["sp2_control_events"]
        require((report["region"], report["previous"], report["country"]) == (1090, 86, 66), report)
        before = len(state.journal.command_results)
        yield from self.dispatch("hud.news")
        yield from self.wait_control(win, "news.item.control.1")
        yield from self.dispatch("news.item.control.1")
        yield from self.wait_control(win, "news.goto")
        yield from self.capture_panel(win, "RELIEF_NEWS")
        view = win.current_view
        selected = view.selected_territory_id
        nodes = state.tables["sp2_regions"]
        lon, lat = nodes.filter(nodes["id"] == 1090).select("longitude", "latitude").row(0)
        yield from self.dispatch("news.goto")
        yield from self.wait_control(win, "hud.clock")
        camera = view.renderer.camera
        require(math.isclose(camera.pitch, math.radians(lat), abs_tol=1e-6), (camera.pitch, lat))
        longitude = math.remainder(math.degrees(camera.yaw) + 270 + lon, 360)
        require(abs(longitude) < 1e-4, (camera.yaw, lon))
        require(view.selected_territory_id == selected, "Go to changed the selection")
        require(win.session.state.globals["sp2_player_country_id"] == 90, "changed player")
        require(len(win.session.state.journal.command_results) == before, "inspection issued an order")
        yield from self.dispatch("hud.news")
        yield from self.wait_control(win, "hud.clock")
        yield from self.capture_panel(win, "RELIEF_REGION")
        print("FIELD RECOVERY", report, arena["winner_country_id"], flush=True)

    def defensive_response(self, win, change):
        def records():
            return win.session.state.globals.get("sp2_control_events", ())

        state = win.session.state
        receipt = state.journal.command_results[-1]
        require("Group 7 attacking region 878" in receipt["message"], receipt)
        require(state.globals.get("sp2_foreign_management") is True, "management off")
        yield from change("defense.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("defense.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 100
        while True:
            arenas = win.session.state.tables.get("sp2_combat_arenas")
            if arenas is not None and 878 in arenas["region_id"]:
                break
            require(time.monotonic() < deadline, "no land counterattack")
            yield
        state = win.session.state
        wars = state.tables["sp2_wars"]
        arena = arenas.filter(arenas["region_id"] == 878).row(0, named=True)
        require(wars.height == 1 and not wars["defender_wants_peace"].item(), wars)
        require(arena["region_id"] == 878 and arena["attacker_countries"] == [70]
                and arena["defender_countries"] == [2] and arena["is_active"], arena)
        require([(r["region"], r["country"]) for r in records()] == [(878, 2)], records())
        yield from self.capture_panel(win, "MIXED_BATTLES")
        yield from self.pick_battle(win, arena["arena_id"])
        yield from self.capture_panel(win, "COUNTERATTACK")
        yield from self.request(win, "battle.retreat", "SP2MilitaryAction")
        positions = win.session.state.tables["sp2_arena_unit_positions"]
        expected = (positions["arena_id"] == arena["arena_id"]) & (positions["country_id"] == 2)
        require(positions["arena_id"].n_unique() == 3, "expected three battles")
        require(expected.any() and (positions["is_retreating"] == expected).all(), "wrong retreat")
        deadline = time.monotonic() + 90
        while len(records()) < 2:
            require(time.monotonic() < deadline, "control did not return")
            yield
        yield from self.wait_control(win, "battle.summary.close")
        yield from self.capture_panel(win, "DEFENSE_SUMMARY")
        yield from self.dispatch("battle.summary.close")
        yield from change("defense.stop", "clock.toggle", "ActionSetPaused")
        state = win.session.state
        settled = state.tables["sp2_combat_arenas"]
        result = settled.filter(settled["arena_id"] == arena["arena_id"])
        require(result["winner_country_id"].item() == 70, "wrong victor")
        require([(r["region"], r["country"]) for r in records()] == [(878, 2), (878, 70)], records())
        before = len(state.journal.command_results)
        yield from self.dispatch("hud.news")
        key = "news.item.control.2"
        yield from self.wait_control(win, key)
        yield from self.dispatch(key)
        yield from self.wait_control(win, "news.goto")
        yield from self.capture_panel(win, "DEFENSE_EVENTS")
        yield from self.dispatch("news.goto")
        require(win.session.state.globals["sp2_player_country_id"] == 2, "changed player")
        require(len(win.session.state.journal.command_results) == before, "inspection issued an order")
        print("FIELD DEFENSE", records(), arena, flush=True)

    def attack_marker(self, win, before):
        view = win.current_view
        require(view.ui.target == ("62", False), "wrong inspection target")
        require(len(win.session.state.journal.command_results) == before, "unsolicited war")
        require(view.ui.selected_unit_id == "7", "inspection replaced selection")
        for _ in range(4):
            yield
        units = view.unit_renderer
        enemy = next((u for u in units.billboards if u.unit_id == "419"), None)
        require(enemy, ("not visible", [(u.unit_id, u.screen_x, u.screen_y) for u in units.billboards]))
        x, y = round(enemy.screen_x), round(enemy.screen_y)
        require(units.get_unit_at(x, y) == enemy, ("not clickable", x, y))
        point = {"x": x, "y": win.height - y}
        yield from self.dispatch("attack.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.attack_selected")
        yield from self.capture_panel(win, "ATTACK_MENU")
        yield from self.request(win, "map.attack_selected", "SP2MilitaryAction")

    def observe_encounter(self, win, change):
        receipt = win.session.state.journal.command_results[-1]
        require("Group 7 attacking region 1370" in receipt["message"], receipt)
        wars = win.session.state.tables["sp2_wars"]
        require(wars.select("master_attacking", "master_defending").rows() == [(2, 62)], wars)
        require(win.session.state.globals["sp2_player_country_id"] == 2, "authority changed")
        yield from change("attack.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("attack.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 60
        while "sp2_combat_arenas" not in win.session.state.tables:
            require(time.monotonic() < deadline, "no encounter")
            yield
        live = os.getenv("OPENPOWER_NATIVE_BATTLE_LIVE") == "1"
        if not live:
            yield from change("attack.pause", "clock.toggle", "ActionSetPaused")
        tables = win.session.state.tables
        arena = tables["sp2_combat_arenas"].row(0, named=True)
        require(arena["region_id"] == 1370 and arena["rounds_resolved"] > 0, arena)
        require(tables["sp2_arena_unit_positions"].height > 0, "missing combat positions")
        print("ATTACK", receipt["message"], arena, flush=True)
        yield from self.pick_battle(win, arena["arena_id"])
        yield from self.capture_panel(win, "BATTLE")
        yield from self.request(win, "battle.posture.2.1", "SP2MilitaryAction")
        positions = win.session.state.tables["sp2_arena_unit_positions"]
        infantry = positions.filter((positions["country_id"] == 2) & (positions["unit_type_id"] == 1))
        require(infantry["action"].item() == "defending", infantry)
        previous = len(win.session.state.journal.command_results)
        yield from self.dispatch("battle.strategy")
        yield from self.capture_panel(win, "STRATEGIES")
        yield from self.dispatch("strategy.next", op="key", key="down_arrow")
        yield from self.dispatch("strategy.apply", op="key", key="enter")
        deadline = time.monotonic() + 15
        while len(win.session.state.journal.command_results) == previous:
            require(time.monotonic() < deadline, "missing strategy receipt")
            yield
        result = win.session.state.journal.command_results[previous]
        require(result["status"] == "executed" and "Full Assault" in result["message"], result)
        positions = win.session.state.tables["sp2_arena_unit_positions"]
        actor = positions.filter(positions["country_id"] == 2)
        require((actor["action"] == "attacking").all(), actor)
        print("BATTLE STRATEGY", result["message"], flush=True)
        yield from self.request(win, "battle.retreat", "SP2MilitaryAction")
        positions = win.session.state.tables["sp2_arena_unit_positions"]
        require(positions.filter(positions["country_id"] == 2)["is_retreating"].all(), positions)
        require(not positions.filter(positions["country_id"] == 62)["is_retreating"].any(), positions)
        yield from self.capture_panel(win, "WITHDRAWING")
        print("BATTLE RETREAT", win.session.state.journal.command_results[-1]["message"], flush=True)
        if not live:
            yield from self.dispatch("battle.close")
            return
        deadline = time.monotonic() + 110
        while win.session.state.tables["sp2_combat_arenas"]["is_active"].item():
            require(time.monotonic() < deadline, "withdrawal did not settle")
            yield
        yield from self.wait_control(win, "battle.summary.close")
        yield from self.capture_panel(win, "BATTLE_SUMMARY")
        settled = win.session.state.tables["sp2_combat_arenas"].row(0, named=True)
        require(settled["winner_country_id"] == 62, settled)
        for side in ("attacker", "defender"):
            require(sum(settled[side + "_losses"]) == settled["casualties_" + side], settled)
        print("BATTLE SUMMARY", settled, flush=True)
        yield from self.dispatch("battle.summary.close")
        yield from change("battle.pause", "clock.toggle", "ActionSetPaused")

    def ctrl_pick(self, win, key):
        import arcade

        rect = yield from self.wait_control(win, key)
        px = round(rect["x"] + rect["width"] / 2)
        py = win.height - round(rect["y"] + rect["height"] / 2)
        with win.imgui.scripted_input():
            win.dispatch_event("on_mouse_motion", px, py, 0, 0)
            win.dispatch_event("on_key_press", arcade.key.LCTRL, arcade.key.MOD_CTRL)
        yield
        for event in ("on_mouse_press", "on_mouse_release"):
            with win.imgui.scripted_input():
                win.dispatch_event(event, px, py, arcade.MOUSE_BUTTON_LEFT, arcade.key.MOD_CTRL)
            yield
        with win.imgui.scripted_input():
            win.dispatch_event("on_key_release", arcade.key.LCTRL, 0)
        yield

    def group_orders(self, win):
        import arcade

        marker = yield from self.select_group(win)
        require(marker.unit_id == "7", marker)
        x, y = round(marker.screen_x), round(marker.screen_y)
        before = len(win.session.state.journal.command_results)
        # Deliver two real pointer releases together. Slow GPU frames must
        # not stretch the input interval beyond the double-click threshold.
        deadline = time.monotonic() + 0.4
        while time.monotonic() < deadline:
            yield
        with win.imgui.scripted_input():
            for _ in range(2):
                for event in ("on_mouse_press", "on_mouse_release"):
                    win.dispatch_event(event, x, y, arcade.MOUSE_BUTTON_LEFT, 0)
        prefix = "unit_list.view_design."
        yield from self.wait_control(win, prefix + "41")
        yield from self.capture_panel(win, "DOUBLE_CLICK")
        session = win.session

        yield from self.dispatch(prefix + "41")
        yield from self.ctrl_pick(win, prefix + "44")
        yield from self.ctrl_pick(win, prefix + "41")
        yield from self.ctrl_pick(win, prefix + "41")
        yield from self.dispatch("unit_list.sort.qty")
        yield from self.wait_control(win, "unit_list.sell")
        yield from self.capture_panel(win, "CTRL_SORT")
        require(len(session.state.journal.command_results) == before, "selection sent commands")

        def pair(action):
            start = len(session.state.journal.command_results)
            yield from self.dispatch("unit_list." + action)
            timeout = time.monotonic() + 12
            while len(session.state.journal.command_results) < start + 2:
                require(time.monotonic() < timeout, (action, session.state.journal.command_results[start:]))
                yield
            results = session.state.journal.command_results[start:]
            require(len(results) == 2 and all(
                r["action_type"] == "SP2MilitaryAction" and r["status"] == "executed"
                for r in results
            ), results)
            with win.imgui.scripted_input():
                win.dispatch_event("on_mouse_motion", 60, 60, 0, 0)
            for _ in range(3):
                yield
            print("PAIR", action, [r["message"] for r in results], flush=True)

        def ids(key):
            table = session.state.tables.get(key)
            return set(table["unit_id"]) if table is not None and table.height else set()

        opening = ids("sp2_selling_units")
        wanted = {41, 44}
        yield from pair("sell")
        require(ids("sp2_selling_units") == opening | wanted, "wrong listed units")
        yield from self.capture_panel(win, "AFTER_SALE")
        yield from self.dispatch("unit_list.panel.close")
        yield from self.dispatch("list.country", op="key", key="l")
        yield from self.wait_control(win, "unit_list.sort.forsale")
        # The previous quantity click left descending order. Toggle twice
        # to bring the two listings to the top of the country roster.
        for _ in range(2):
            yield from self.dispatch("unit_list.sort.forsale")
        yield from self.wait_control(win, prefix + "41")
        yield from self.dispatch(prefix + "41")
        yield from self.ctrl_pick(win, prefix + "44")
        yield from self.capture_panel(win, "CTRL_UNLIST")
        yield from pair("sell")
        require(ids("sp2_selling_units") == opening, "listings not removed")
        mode = os.getenv("OPENPOWER_NATIVE_GROUP_ORDERS")
        if mode in ("reserve", "deploy", "stack"):
            yield from self.dispatch("unit_list.panel.close")
            yield from self.reserve_orders(win, mode)
            return
        queued = ids("sp2_training_queue")
        if mode == "mixed":
            yield from self.wait_control(win, prefix + "32")
            yield from self.dispatch(prefix + "32")
            yield from self.ctrl_pick(win, prefix + "41")
            wanted = {32, 41}
        yield from self.wait_control(win, "unit_list.train")
        start = len(session.state.journal.command_results)
        units = session.state.tables["sp2_units"]
        chosen = units.filter(units["unit_id"].is_in(sorted(wanted)))
        cost = sum(qty * (500, 1500, 4000)[level] for qty, level in chosen.select("qty", "training").iter_rows())
        duration = max((30, 60, 120)[level] for level in chosen["training"])

        def cash():
            countries = session.state.tables["sp2_countries"]
            return countries.filter(countries["id"] == 2)["available_money"].item()

        opening_cash = cash()
        yield from self.dispatch("unit_list.train")
        yield from self.wait_control(win, "unit_list.training.cancel")
        yield from self.capture_panel(win, "TRAINING_QUESTION")
        labels = {
            w["id"]: w["label"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
            if w["present"] and w["visible"] and w["id"].startswith("unit_list.training.")
        }
        require(labels.get("unit_list.training.days") == f"Up to {duration} days", labels)
        require(labels.get("unit_list.training.cost") == f"${cost:,.0f}", labels)
        yield from self.dispatch("unit_list.training.cancel")
        yield from self.wait_control(win, "unit_list.train")
        require(len(session.state.journal.command_results) == start and ids("sp2_training_queue") == queued
                and cash() == opening_cash, "cancelled training mutated the world")
        yield from self.dispatch("unit_list.train")
        yield from self.wait_control(win, "unit_list.training.ok")
        yield from self.request(win, "unit_list.training.ok", "SP2MilitaryAction")
        require(len(session.state.journal.command_results) == start + 1, "duplicate training receipt")
        require(abs(opening_cash - cash() - cost) < 0.001, "training price changed")
        print("TRAINING QUESTION", cost, duration, sorted(wanted), flush=True)
        require(ids("sp2_training_queue") == queued | wanted, "wrong trainees")
        yield from self.capture_panel(win, "CTRL_TRAIN")
        before_disband = ids("sp2_units")
        yield from self.wait_control(win, "unit_list.disband")
        yield from pair("disband")
        require(ids("sp2_units") == before_disband - wanted, "wrong units disbanded")
        require(ids("sp2_training_queue") == queued, "stale training orders")
        yield from self.capture_panel(win, "CTRL_DISBAND")
        yield from self.dispatch("unit_list.panel.close")
        print("MULTI GROUP 7", sorted(wanted), flush=True)

    def reserve_orders(self, win, mode):
        session = win.session

        def groups():
            return dict(session.state.tables["sp2_units"].select("unit_id", "group_id").iter_rows())

        def statuses():
            return dict(session.state.tables["sp2_unit_groups"].select("group_id", "status").iter_rows())

        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_reserves")
        yield from self.dispatch("military.open_reserves")
        row = "unit_reserves.row."
        if mode == "stack":
            def quantities():
                return dict(session.state.tables["sp2_units"].select("unit_id", "qty").iter_rows())

            original = quantities()
            uid = max((41, 44), key=original.__getitem__)
            require(original[uid] > 1, ("no divisible stack", original[41], original[44]))
            yield from self.wait_control(win, row + str(uid))
            yield from self.dispatch(row + str(uid))
            yield from self.wait_control(win, "unit_reserves.split")
            yield from self.request(win, "unit_reserves.split", "SP2MilitaryAction")
            updated = quantities()
            added = updated.keys() - original.keys()
            require(len(added) == 1, ("stack creation", added))
            new = added.pop()
            require(groups()[new] == groups()[uid], "split left reserve")
            require(updated[new] == original[uid] // 2 and updated[uid] + updated[new] == original[uid], "split quantity")
            print("RESERVE SPLIT", uid, original[uid], updated[uid], updated[new], flush=True)
            return
        yield from self.wait_control(win, row + "41")
        yield from self.dispatch(row + "41")
        yield from self.ctrl_pick(win, row + "44")
        initial = groups()
        require(initial[41] == initial[44] and statuses()[initial[41]] == 10, "reserve")
        count = len(session.state.journal.command_results)
        yield from self.wait_control(win, "unit_reserves.train")
        yield from self.dispatch("unit_reserves.train")
        yield from self.wait_control(win, "unit_reserves.training.cancel")
        yield from self.capture_panel(win, "RESERVE_QUOTE")
        yield from self.dispatch("unit_reserves.training.cancel")
        yield from self.wait_control(win, "unit_reserves.train")
        require(len(session.state.journal.command_results) == count, "cancel posted an order")
        if mode == "reserve":
            yield from self.ctrl_pick(win, row + "44")
            yield from self.dispatch("unit_reserves.train")
            yield from self.wait_control(win, "unit_reserves.training.ok")
            yield from self.request(win, "unit_reserves.training.ok", "SP2MilitaryAction")
            yield from self.wait_control(win, row + "41.days")
            yield from self.ctrl_pick(win, row + "44")
            yield from self.capture_panel(win, "RESERVE_TRAINING")
        yield from self.wait_control(win, "unit_reserves.deploy_capital")
        yield from self.dispatch("unit_reserves.deploy_capital")
        deadline = time.monotonic() + 12
        while len(session.state.journal.command_results) < count + 2:
            require(time.monotonic() < deadline, "missing reserve receipt")
            yield
        results = session.state.journal.command_results[count:]
        require(len(results) == 2 and all(
            r["action_type"] == "SP2MilitaryAction" and r["status"] == "executed" for r in results
        ), results)
        deployed = {44} if mode == "reserve" else {41, 44}
        final = groups()
        require({i for i in initial if initial[i] != final[i]} == deployed, "unexpected deployment")
        require(all(statuses()[final[i]] == 4 for i in deployed), "missing deployment status")
        if mode == "reserve":
            queue = session.state.tables["sp2_training_queue"]
            require(41 in queue["unit_id"] and 44 not in queue["unit_id"], "training leak")
        yield from self.capture_panel(win, "RESERVE_DEPLOYMENT")
        print("RESERVE ORDERS", mode, sorted(deployed), [r["message"] for r in results], flush=True)

    def split_group(self, win):
        marker = yield from self.select_group(win)
        require(marker.unit_id == "7", marker)
        point = {"x": round(marker.screen_x), "y": win.height - round(marker.screen_y)}
        session = win.session
        previous = len(session.state.journal.command_results)
        groups = session.state.tables["sp2_unit_groups"]
        units = session.state.tables["sp2_units"]
        original = units.filter(units["unit_id"] == 41).row(0, named=True)
        require(original["qty"] == 12 and original["group_id"] == 7, original)

        def click(key):
            yield from self.wait_control(win, key)
            yield from self.dispatch(key)

        def menu(tag):
            yield from self.dispatch(tag + ".context", op="pointer_drag", start=point,
                                     end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.deselect")

        yield from menu("deselect")
        yield from self.capture_panel(win, "GROUP_MENU")
        yield from click("map.deselect")
        yield
        ui = win.current_view.ui
        require(not ui.selected_unit_ids and ui.selected_unit_id is None, "still selected")
        yield from self.dispatch("group.reselect", op="pointer_drag", start=point,
                                 end=point, steps=1)
        yield from menu("split.cancel")
        yield from click("map.split")
        yield from click("split.equal")
        yield from self.wait_control(win, "split.apply")
        yield from self.capture_panel(win, "SPLIT_EQUAL")
        yield from click("split.group.close")
        yield from menu("split.manual")
        yield from click("map.split")
        yield from click("split.original.41")
        yield from click("split.right")
        yield from click("split.more")
        yield from self.capture_panel(win, "SPLIT_QUANTITY")
        yield from click("split.quantity.close")
        yield from click("split.new.41")
        yield from click("split.left")
        yield from click("split.quantity.close")
        yield from self.wait_control(win, "split.apply")
        yield from self.capture_panel(win, "SPLIT_MANUAL")
        require(len(session.state.journal.command_results) == previous, "premature split")
        yield from self.request(win, "split.apply", "SP2MilitaryAction")
        require(len(session.state.journal.command_results) == previous + 1, "duplicate split")
        current = session.state.tables
        added = current["sp2_unit_groups"].join(groups, on="group_id", how="anti")
        require(added.height == 1 and added["status"].item() == 1, added)
        new_id = added["group_id"].item()
        roster = current["sp2_units"]
        new = roster.filter(roster["group_id"] == new_id).row(0, named=True)
        kept = roster.filter(roster["unit_id"] == 41).row(0, named=True)
        require((kept["qty"], new["qty"]) == (9, 3), (kept, new))
        require(new["hp"] + kept["hp"] == original["hp"], (kept, new))
        for _ in range(4):
            yield
        visible = {b.unit_id for b in win.current_view.unit_renderer.billboards}
        require({"7", str(new_id)} <= visible, "split marker missing")
        yield from self.capture_panel(win, "SPLIT_RESULT")
        print("SPLIT", new_id, "12 -> 9 + 3", new["hp"], "HP detached", flush=True)
        renderer = win.current_view.unit_renderer
        detached = renderer.get_unit(str(new_id))
        for offset in (0, -0.4, 0.4):
            x = round(detached.screen_x + offset * detached.width)
            y = round(detached.screen_y)
            if renderer.get_unit_at(x, y) == detached:
                break
        else:
            raise AssertionError("detached marker obscured")
        point = {"x": x, "y": win.height - y}
        yield from self.dispatch("split.pick", op="pointer_drag", start=point, end=point, steps=1)
        require(ui.selected_unit_ids == {str(new_id)}, "cannot select detached group")
        yield from self.capture_panel(win, "SPLIT_SELECTED")
        return detached

    def status_group(self, win, change):
        marker = yield from self.select_group(win)
        require(marker.unit_id == "7", marker)
        point = {"x": round(marker.screen_x), "y": win.height - round(marker.screen_y)}

        def group():
            groups = win.session.state.tables["sp2_unit_groups"]
            return groups.filter(groups["group_id"] == 7).row(0, named=True)

        def issue(tag, capture=None):
            yield from self.dispatch("status.context", op="pointer_drag", start=point,
                                     end=point, steps=1, button="right")
            yield from self.wait_control(win, "map.status")
            require(win.current_view._context_unit_id == "7", "wrong status marker")
            yield from self.dispatch("map.status")
            key = "map.status." + tag + "_group"
            yield from self.wait_control(win, key)
            if capture:
                yield from self.capture_panel(win, capture)
            yield from self.request(win, key, "SP2MilitaryAction")
            receipt = win.session.state.journal.command_results[-1]
            require("Group 7:" in receipt["message"], receipt)
            print("STATUS", receipt["message"], flush=True)

        opening = group()
        require(opening["status"] == 0, opening)
        yield from issue("ready", "STATUS_MENU")
        require(group()["readiness_days"] == 4 and group()["status"] == 0, group())
        before = len(win.session.state.journal.command_results)
        yield from self.dispatch("list.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.view_units")
        yield from self.dispatch("map.view_units")
        units = win.session.state.tables["sp2_units"]
        own = units.filter(units["owner_id"] == opening["owner_id"])
        members = set(own.filter(own["group_id"] == 7)["unit_id"])
        outsiders = set(own["unit_id"]) - members
        prefix = "unit_list.view_design."
        yield from self.wait_control(win, prefix + str(min(members)))
        def displayed():
            return [
                int(w["id"].removeprefix(prefix))
                for w in sorted(
                    (w for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
                     if w["id"].startswith(prefix) and w["present"] and w["visible"]),
                    key=lambda w: w["rect"]["y"],
                )
            ]
        visible = displayed()
        require(set(visible) == members, ("wrong group rows", visible, members))
        yield from self.capture_panel(win, "GROUP_UNITS")
        yield from self.dispatch("unit_list.sort.qty")
        yield from self.wait_control(win, prefix + str(min(members)))
        quantities = dict(own.select("unit_id", "qty").iter_rows())
        ranked = displayed()
        require(ranked == sorted(members, key=quantities.get, reverse=True), ranked)
        yield from self.capture_panel(win, "GROUP_SORTED")
        combo = yield from self.wait_control(win, "unit_list.filter")
        yield from self.dispatch("unit_list.filter")
        for _ in range(4):
            yield
        yield from self.capture_panel(win, "GROUP_TYPES")
        # ImGui draws combo choices in a separate popup, outside bridge telemetry.
        infantry = {"x": round(combo["x"] + combo["width"] / 3),
                    "y": round(combo["y"] + 3.25 * combo["height"])}
        yield from self.dispatch("filter.infantry", op="pointer_drag",
                                 start=infantry, end=infantry, steps=1)
        for _ in range(5):
            yield
        designs = win.session.state.tables["sp2_unit_designs"]
        personnel = set(designs.filter(designs["display_type_id"] == 1)["design_id"])
        by_id = dict(own.select("unit_id", "design_id").iter_rows())
        expected = [uid for uid in ranked if by_id[uid] in personnel]
        yield from self.capture_panel(win, "GROUP_FILTERED")
        require(displayed() == expected, ("filter", combo, infantry, displayed(), expected))
        yield from self.dispatch(prefix + str(expected[0]))
        yield from self.capture_panel(win, "GROUP_ROW")
        yield from self.dispatch("unit_list.panel.close")
        yield from self.dispatch("list.shortcut", op="key", key="l")
        yield from self.wait_control(win, "unit_list.sort.type")
        require(outsiders.intersection(displayed()), ("L kept group filter", displayed()))
        yield from self.dispatch("list.shortcut.close", op="key", key="l")
        require(not win.current_view.ui.manager.is_visible("UNIT_LIST"), "L did not hide list")
        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_unit_list")
        yield from self.capture_panel(win, "MIL_FORCES")
        yield from self.dispatch("military.open_unit_list")
        yield from self.wait_control(win, "unit_list.sort.type")
        others = outsiders.intersection(displayed())
        require(others, ("no other group", displayed()))
        yield from self.capture_panel(win, "COUNTRY_UNITS")
        yield from self.dispatch("unit_list.panel.close")
        yield from self.dispatch("military.panel.close")
        require(len(win.session.state.journal.command_results) == before, "list sent an order")
        print("LIST group 7", visible, "by qty", ranked, "country rows", sorted(others), flush=True)
        yield from issue("park", "STATUS_CANCEL")
        require(group()["readiness_target"] is None and group()["status"] == 0, group())
        yield from issue("fortify")
        require(group()["readiness_days"] == 6 and group()["status"] == 0, group())
        yield from change("status.fast", "clock.speed.4", "ActionSetGameSpeed")
        yield from change("status.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 50
        seen_ready = False
        while group()["status"] != 2:
            require(time.monotonic() < deadline, ("fortification timed out", group()))
            seen_ready |= group()["status"] == 1
            yield
        yield from change("status.pause", "clock.toggle", "ActionSetPaused")
        require(seen_ready and group()["readiness_days"] is None, "missing ready stage")
        for key in ("region_id", "owner_id", "latitude", "longitude"):
            require(group()[key] == opening[key], ("moved while fortifying", key))
        print("STATUS group 7 parked -> ready -> fortified", flush=True)

    def merge_group(self, win, change):
        first = yield from self.select_group(win)
        view = win.current_view
        units = view.unit_renderer
        marker = next(u for u in units.billboards if u.unit_id == "6")
        require(first.unit_id == "7", first)
        for offset in (0, -0.4, 0.4):
            x = round(marker.screen_x + offset * marker.width)
            y = round(marker.screen_y)
            if units.get_unit_at(x, y) == marker:
                break
        else:
            raise AssertionError("target marker obscured")
        point = {"x": x, "y": win.height - y}
        yield from self.dispatch("group.meeting", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.merge_selected")
        require(view._context_unit_id == "6" and view.ui.selected_unit_id == "7", "wrong merge selection")
        yield from self.capture_panel(win, "GROUP_MERGE")
        before = win.session.state.tables["sp2_units"]
        ids = before.filter(before["group_id"].is_in([6, 7]))["unit_id"].sort()
        yield from self.request(win, "map.merge_selected", "SP2MilitaryAction")
        result = win.session.state.journal.command_results[-1]
        require("Group 7 to merge with group 6" in result["message"], result)
        groups = win.session.state.tables["sp2_unit_groups"]
        pending = groups.filter(groups["group_id"] == 7).row(0, named=True)
        require(pending["action_at_dest"] == 2 and pending["status"] == 0, pending)
        require(pending["path_waypoints"][-1] == marker.current_region_id, pending)
        require(before.equals(win.session.state.tables["sp2_units"]), "premature transfer")
        yield from change("merge.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("merge.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 50
        while 7 in win.session.state.tables["sp2_unit_groups"]["group_id"] or view.ui.selected_unit_id:
            require(time.monotonic() < deadline, ("missing merged snapshot", pending))
            yield
        yield from change("merge.pause", "clock.toggle", "ActionSetPaused")
        after = win.session.state.tables["sp2_units"]
        require(7 not in after["group_id"] and not view.ui.selected_unit_ids, "stale group")
        require(after.filter(after["group_id"] == 6)["unit_id"].sort().equals(ids), "lost roster")
        print("MERGE", pending["path_waypoints"], len(ids), result["message"], flush=True)

    def move_group(self, win):
        drag = os.getenv("OPENPOWER_NATIVE_DRAG") == "1"
        if drag:
            view = win.current_view
            yaw = view.camera.yaw
            yield from self.dispatch("drag.pan", op="pointer_drag", button="right",
                                     start={"x": 410, "y": 320}, end={"x": 520, "y": 380}, steps=6)
            require(view.camera.yaw != yaw and not view.open_context, "right pan")
        if os.getenv("OPENPOWER_NATIVE_SPLIT_MOVE") == "1":
            marker = yield from self.split_group(win)
        else:
            marker = yield from self.select_group(win)
        selected = marker.unit_id
        view = win.current_view
        state = win.session.state
        country = state.globals["sp2_player_country_id"]
        regions = state.tables["sp2_territories"]
        owned = set(regions.filter(regions["country_id"] == country)["id"])
        x, y = round(marker.screen_x), round(marker.screen_y)
        target = None
        for radius in range(22, 0, -1):
            for px in range(x - radius, x + radius + 1):
                for py in (y + radius, y - radius):
                    rid = view.renderer.get_region_id_at_screen_pos(px, py)
                    if rid in owned and rid != marker.current_region_id:
                        target = {"x": px, "y": win.height - py}
                        break
                if target:
                    break
            if target:
                break
        require(target, ("no owned destination", x, y, marker.current_region_id))
        markers = [marker]
        if drag:
            candidates = yield from self.box_selection(win, marker)
            markers = [m for m in candidates if m.current_region_id not in (0, rid)]
            require(len(markers) > 1, ("box requires two moving groups", candidates, rid))
        elif os.environ.get("OPENPOWER_NATIVE_MULTI_MOVE") == "1":
            markers.append((yield from self.extend_group_selection(win, selected, rid)))
        previous = len(win.session.state.journal.command_results)
        if drag:
            destination = (target["x"], win.height - target["y"])
            yield from self.globe_drag(win, (x, y), destination, None, cancel=True)
            require(len(win.session.state.journal.command_results) == previous, "cancel sent move")
            yield from self.globe_drag(win, (x, y), destination, "DRAG_MOVE")
        else:
            yield from self.dispatch("group.destination", op="pointer_drag", start=target,
                                     end=target, steps=1, button="right")
            yield from self.wait_control(win, "map.move_selected")
            yield from self.capture_panel(win, "GROUP_CONTEXT")
            yield from self.request(win, "map.move_selected", "SP2MilitaryAction")
        deadline = time.monotonic() + 15
        while len(win.session.state.journal.command_results) < previous + len(markers):
            require(time.monotonic() < deadline, "missing group receipt")
            yield
        receipts = win.session.state.journal.command_results[previous:]
        require(len(receipts) == len(markers), receipts)
        require(all(r["action_type"] == "SP2MilitaryAction" and r["status"] == "executed" for r in receipts), receipts)
        for group, result in zip(sorted(int(m.unit_id) for m in markers), receipts, strict=True):
            require(f"Group {group} to region {rid}" in result["message"], result)
        groups = win.session.state.tables["sp2_unit_groups"]
        orders = {}
        for marker in markers:
            group = int(marker.unit_id)
            moving = groups.filter(groups["group_id"] == group).row(0, named=True)
            require(moving["region_id"] == marker.current_region_id, "premature arrival")
            route = moving["path_waypoints"]
            require(moving["status"] in (0, 3) and route and route[-1] == rid, moving)
            delay = int(moving["move_days_remaining"]) if moving["status"] == 0 else 0
            if marker.readiness_status == "parked":
                government = state.tables["sp2_countries"]
                kind = government.filter(government["id"] == country)["gvt_type"].item()
                require(delay == (2 if kind == 5 else 4), moving)
            require(len(route) == len(moving["path_node_ids"]) == moving["waypoint_count"], moving)
            print("GROUP", group, marker.current_region_id, route, "ready after", delay, flush=True)
            orders[group] = route, (moving["longitude"], moving["latitude"]), delay, marker.current_region_id
        if len(orders) > 1:
            yield from self.verify_move_mail(win, receipts)
        return orders

    def exercise_economic_event(self, win, change):
        yield from change("events.fast", "clock.speed.5", "ActionSetGameSpeed")
        yield from change("events.resume", "clock.toggle", "ActionSetPaused")
        deadline = time.monotonic() + 100
        while not win.session.state.globals.get("sp2_economic_events"):
            require(time.monotonic() < deadline, ("no economic event", clock_snapshot(win.session.state)))
            yield
        yield from change("events.pause", "clock.toggle", "ActionSetPaused")
        event = win.session.state.globals["sp2_economic_events"][-1]
        key = f"news.item.economy.{event['hour']}.{event['region']}"
        view = win.current_view
        actor = win.session.state.globals["sp2_player_country_id"]
        before = len(win.session.state.journal.command_results)
        yield from self.dispatch("hud.news")
        yield from self.wait_control(win, key)
        yield from self.dispatch(key)
        yield from self.capture_panel(win, "EVENT_LOG")
        camera = view.renderer.camera
        yaw = camera.yaw
        yield from self.dispatch("news.goto")
        for _ in range(20):
            yield
        require(yaw != camera.yaw, "Go to event left the camera unchanged")
        require(win.session.state.globals["sp2_player_country_id"] == actor, "event changed player")
        require(len(win.session.state.journal.command_results) == before, "event inspection sent an order")
        yield from self.capture_panel(win, "EVENT_LOCATION")
        print("ECONOMIC EVENT", event, "camera", yaw, camera.yaw, flush=True)

    def growth_map(self, win, opening):
        view = win.current_view
        state = win.session.state
        countries = state.tables["sp2_countries"]
        rates = countries.select("id", "gdp_growth").sort("id")
        changed = (rates["gdp_growth"] != opening["gdp_growth"]).sum()
        require(changed > 0, "no country refreshed its GDP growth")
        active = countries.filter(countries["activated"] & (countries["gdp_growth"] != -1))
        leader = active.sort(["gdp_growth", "id"], descending=True)["id"][0]
        _, point = pick_target(win)
        yield from self.dispatch("growth.context", op="pointer_drag", start=point,
                                 end=point, steps=1, button="right")
        yield from self.wait_control(win, "map.thematic")
        yield from self.dispatch("map.thematic")
        yield from self.wait_control(win, "map.thematic.gdp_growth")
        yield from self.capture_panel(win, "GROWTH_MENU")
        yield from self.dispatch("map.thematic.gdp_growth")
        yield from self.wait_control(win, f"map.legend.country.{leader}")
        require(view._overlay_key == ("gdp_growth", None), "wrong GDP overlay")
        check_surface(view, state)
        yield from self.capture_panel(win, "GROWTH_LIVE")
        print("GDP GROWTH", changed, "changed, leader", leader, flush=True)
        return rates

    def opening_market(self, win):
        def lot():
            units = win.session.state.tables["sp2_units"]
            row = units.filter(units["unit_id"] == 331)
            return row["owner_id"].item(), row["qty"].item()

        require(lot() == (9, 484), lot())
        before = len(win.session.state.journal.command_results)
        yield from self.dispatch("hud.panel.mil")
        yield from self.wait_control(win, "military.open_market")
        yield from self.dispatch("military.open_market")
        yield from self.wait_control(win, "unit_market.listing.331")
        yield from self.dispatch("unit_market.listing.331")
        yield from self.wait_control(win, "unit_market.quantity")
        yield from self.dispatch("market.oversized", op="input", target="unit_market.quantity", value="485")
        yield from self.delivery_label(win, "unit_market.total_price", "N/A")
        yield from self.dispatch("market.edit", op="input", target="unit_market.quantity", value="3")
        yield from self.wait_control(win, "unit_market.buy")
        yield from self.capture_panel(win, "OPENING_MARKET")
        require(len(win.session.state.journal.command_results) == before, "selection sent a command")
        yield from self.request(win, "unit_market.buy", "SP2MilitaryAction")
        timeout = time.monotonic() + 10
        while lot() != (9, 481):
            require(time.monotonic() < timeout, ("market snapshot", lot()))
            yield
        require(len(win.session.state.journal.command_results) == before + 1, "duplicate purchase")
        yield from self.capture_panel(win, "MARKET_PURCHASE")
        print("MARKET PURCHASE", lot(), flush=True)

    def exercise_free_play(self, win):
        def clock():
            return clock_snapshot(win.session.state)

        def change(key, target, action):
            yield from self.wait_control(win, "hud.clock")
            yield from self.dispatch(key + ".menu", op="click", target="hud.clock")
            yield from self.wait_control(win, target)
            if key == "free.fast":
                yield from self.capture_panel(win, "FREE_PLAY_CLOCK")
            yield from self.request(win, key, action, target=target)

        initial = clock()
        state = win.session.state
        require(state.globals.get("sp2_mode") == "free_play" and initial[-1], initial)
        country = state.globals["sp2_player_country_id"]
        managed = os.getenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT") == "1"
        controllers = state.globals.get("sp2_controllers", {})
        require(bool(controllers) == managed, "unexpected foreign management")
        require(all(entry["config"]["country_id"] != country for entry in controllers.values()), "player adviser enabled")
        if os.getenv("OPENPOWER_NATIVE_PASSAGE") in ("managed", "distant"):
            from native_land_exit import observe_passage

            yield from observe_passage(self, win, require, change, distant=os.getenv("OPENPOWER_NATIVE_PASSAGE") == "distant")
            return
        if os.getenv("OPENPOWER_NATIVE_PASSAGE") in ("1", "war"):
            from native_land_exit import exercise_passage

            yield from exercise_passage(self, win, require, change, attack=os.getenv("OPENPOWER_NATIVE_PASSAGE") == "war")
            return
        if os.getenv("OPENPOWER_NATIVE_WITHDRAWAL") == "guest":
            from native_land_exit import exercise_exit

            yield from exercise_exit(self, win, require, change)
            return
        if os.getenv("OPENPOWER_NATIVE_MARKET_STOCK") == "1":
            yield from self.opening_market(win)
            return
        if os.getenv("OPENPOWER_NATIVE_IMPORTS") == "1":
            from native_market import exercise_imports

            yield from exercise_imports(self, win, require, change)
            return
        if os.getenv("OPENPOWER_NATIVE_OFFSHORE") == "1":
            from native_offshore import exercise_offshore

            yield from exercise_offshore(self, win, require, change)
            return
        if os.getenv("OPENPOWER_NATIVE_OPTIONS") == "1":
            from native_options import exercise_options

            yield from exercise_options(self, win, require, clock, change)
            return
        if os.getenv("OPENPOWER_NATIVE_DEPLOY") == "strategic":
            from native_strategic_reserve import exercise_inventory

            yield from exercise_inventory(self, win, require, change, check_release)
            return
        if os.getenv("OPENPOWER_NATIVE_DEPLOY") == "activity":
            from native_deploy import exercise_imported_course

            yield from exercise_imported_course(self, win, require, change)
            return
        if os.getenv("OPENPOWER_NATIVE_DEPLOY") == "1":
            from native_deploy import exercise_deployment

            yield from exercise_deployment(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_FLEET") == "1":
            from native_fleet import exercise_fleet

            yield from exercise_fleet(self, win, require, change)
            return
        if os.getenv("OPENPOWER_NATIVE_EMBARGO") == "1":
            require(managed and country == 1, "expected a managed new world")
            yield from self.exercise_treaty(win, embargo=True)
            yield from change("embargo.fast", "clock.speed.5", "ActionSetGameSpeed")
            yield from change("embargo.resume", "clock.toggle", "ActionSetPaused")
            deadline = time.monotonic() + 25
            while "sp2_response_history" not in win.session.state.tables:
                require(time.monotonic() < deadline, "no embargo response")
                yield
            yield from change("embargo.pause", "clock.toggle", "ActionSetPaused")
            history = win.session.state.tables["sp2_response_history"]
            require(history.height == 1, history)
            reply = history.row(0, named=True)
            require(reply["kind"] == "treaty" and reply["responder_country"] == 2, reply)
            require(reply["outcome"] == "reject" and reply["refusal"] == "target_relations", reply)
            treaties = win.session.state.tables["sp2_treaties"]
            row = treaties.filter(treaties["treaty_id"] == reply["proposal_id"]).row(0, named=True)
            require(row["side_a_active"] == [1] and row["side_b_active"] == [3], row)
            require(not row["side_a_pending"] and row["is_active"], row)
            yield from self.dispatch("hud.mail")
            button = f"mail.item.response.{reply['sequence']}.view"
            yield from self.wait_control(win, button)
            yield from self.capture_panel(win, "EMBARGO_MAIL")
            yield from self.dispatch(button)
            yield from self.capture_panel(win, "EMBARGO_REASON")
            require(win.session.state.tables["sp2_response_history"].equals(history), "mail mutated history")
            print("EMBARGO REPLY", reply, flush=True)
            return
        if os.getenv("OPENPOWER_NATIVE_RELIEF") == "1":
            observer = os.getenv("OPENPOWER_NATIVE_BATTLE_OBSERVER") == "1"
            if not observer and os.getenv("OPENPOWER_NATIVE_DRAG") == "1":
                yield from self.pick_stack(win, (617, 682, 684))
            yield from self.click_battle(win, observer)
            if not observer:
                yield from self.third_country_recovery(win, change)
            return
        if os.getenv("OPENPOWER_NATIVE_PEACE") == "declaration":
            from native_conflict import exercise_declaration

            yield from exercise_declaration(self, win, change, require)
            return
        if os.getenv("OPENPOWER_NATIVE_PEACE") == "1":
            yield from self.managed_peace(win, change)
            return
        if os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "party":
            from native_news import exercise_party

            yield from exercise_party(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "constitution":
            from native_news import exercise_constitution

            yield from exercise_constitution(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "election":
            from native_news import exercise_election

            yield from exercise_election(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "1":
            yield from self.exercise_economic_event(win, change)
            return
        if os.getenv("OPENPOWER_NATIVE_ATTACK_ONLY") in ("1", "confirm", "defense", "denial"):
            yield from self.attack_group(win, change)
            return
        if os.getenv("OPENPOWER_NATIVE_FACTORY") == "design":
            from native_design import exercise_design

            yield from exercise_design(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_FACTORY") == "domestic":
            yield from self.exercise_production(win)
            return
        if os.getenv("OPENPOWER_NATIVE_FACTORY") == "imported":
            from native_market import exercise_saved_orders

            yield from exercise_saved_orders(self, win, require)
            return
        if os.getenv("OPENPOWER_NATIVE_FACTORY") == "partner":
            from native_partnership import exercise_supplier

            yield from exercise_supplier(self, win, change, require)
            return
        if os.getenv("OPENPOWER_NATIVE_FACTORY") == "1":
            yield from self.procurement(win)
            return
        if os.getenv("OPENPOWER_NATIVE_MENUS_ONLY") == "1":
            yield from self.globe_menus(win, change, managed)
            return
        if os.getenv("OPENPOWER_NATIVE_MERGE_ONLY") == "1":
            yield from self.merge_group(win, change)
            return
        if os.getenv("OPENPOWER_NATIVE_GROUP_ORDERS") in ("1", "mixed", "reserve", "deploy", "stack"):
            yield from self.group_orders(win)
            return
        if os.getenv("OPENPOWER_NATIVE_STATUS_ONLY") == "1":
            yield from self.status_group(win, change)
            return
        opening_budget = spending_ratios(state) if managed else None
        opening_growth = state.tables["sp2_countries"].select("id", "gdp_growth").sort("id")
        orders = yield from self.move_group(win)
        days = max(len(route) + delay for route, _, delay, _ in orders.values())
        selected = win.current_view.selected_territory_id
        yield from change("free.fast", "clock.speed.4", "ActionSetGameSpeed")
        require(clock() == (*initial[:3], 4, True), clock())
        yield from change("free.resume", "clock.toggle", "ActionSetPaused")
        require(not clock()[-1], clock())
        deadline = time.monotonic() + 30 + 3 * days
        observed = set()
        while clock()[0] < initial[0] + 1440 * days:
            require(time.monotonic() < deadline, ("day not committed", clock()))
            completed = (clock()[0] - initial[0]) // 1440
            if completed and completed not in observed:
                groups = win.session.state.tables["sp2_unit_groups"]
                for group, (route, position, delay, origin) in orders.items():
                    progress = groups.filter(groups["group_id"] == group).row(0, named=True)
                    legs = max(0, completed - delay)
                    if not legs:
                        require(progress["region_id"] == origin, progress)
                        require((progress["longitude"], progress["latitude"]) == position, progress)
                        require(progress["status"] == (0 if completed < delay else 3), progress)
                    else:
                        require(progress["region_id"] == route[min(legs, len(route)) - 1], progress)
                    require(progress["path_waypoints"] == route[legs:], progress)
                observed.add(completed)
            yield
        require(observed == set(range(1, days)), ("missing movement snapshot", observed))
        yield from change("free.slow", "clock.speed.1", "ActionSetGameSpeed")
        require(clock()[3:] == (1, False), clock())
        # A fast day can roll over while the popup opens. Pause well inside
        # a day so the checkpoint always exercises the pending-minute path.
        deadline = time.monotonic() + 20
        while not 30 <= clock()[1] <= 1200:
            require(time.monotonic() < deadline, ("partial day unavailable", clock()))
            yield
        yield from change("free.pause", "clock.toggle", "ActionSetPaused")
        stopped = clock()
        require(stopped[-1] and 0 < stopped[1] < 1440, stopped)
        require(win.current_view.selected_territory_id == selected, "clock click reached map")
        groups = win.session.state.tables["sp2_unit_groups"]
        arrivals = groups.filter(groups["group_id"].is_in(list(orders)))
        for group, (route, position, _, _) in orders.items():
            arrived = arrivals.filter(arrivals["group_id"] == group).row(0, named=True)
            require(arrived["region_id"] == route[-1] and arrived["status"] == 1, arrived)
            require((arrived["longitude"], arrived["latitude"]) != position, "stale position")
            require(not arrived["path_waypoints"] and not arrived["waypoint_count"], arrived)
            require(not arrived["path_node_ids"] and arrived["move_city_id"] is None, arrived)
        history = win.session.state.tables["sp2_player_history"]
        stopped_controllers = win.session.state.globals.get("sp2_controllers", {})
        if managed:
            stopped_budget = verify_foreign_budgets(win.session.state, opening_budget, country)
        require(history.height >= 2, "closed history did not sample committed days")
        growth = yield from self.growth_map(win, opening_growth)
        yield from self.request(win, "free.save", "ActionSaveGame", key="f3")
        require(clock() == stopped, "pause leaked time")
        renderer = win.current_view.renderer
        yield from self.dispatch("free.exit", op="click", target="menu.return")
        check_release(renderer)
        yield from self.select_setup(
            win, "setup.load.quick.free", "quick", checkpoint=True, target="setup.load.quick"
        )
        yield from self.dispatch("free.load", op="click", target="setup.load_checkpoint")
        while type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        require(clock() == stopped, ("free play restore", clock(), stopped))
        groups = win.session.state.tables["sp2_unit_groups"]
        require(groups.filter(groups["group_id"].is_in(list(orders))).equals(arrivals), "group restore")
        require(history.equals(win.session.state.tables["sp2_player_history"]), "history restore")
        require(growth.equals(win.session.state.tables["sp2_countries"].select(
            "id", "gdp_growth").sort("id")), "setup GDP growth restore")
        require(win.session.state.globals.get("sp2_controllers", {}) == stopped_controllers, "administration restore")
        if managed:
            require(spending_ratios(win.session.state).equals(stopped_budget), "setup budget restore")
        require(win.session.state.globals["sp2_player_country_id"] == country, "wrong owner")
        # sp2_client.cpp VK_F4 toggles Load_Saved_Game during single-player play.
        yield from change("reload.speed", "clock.speed.4", "ActionSetGameSpeed")
        require(clock()[3:] == (4, True), "in-game reload precondition")
        old_view = win.current_view
        old_renderer = old_view.renderer
        old_pid = win.session.process.pid
        yield from self.wait_control(win, "hud.system.load")
        yield from self.dispatch("hud.system.load")
        yield from self.wait_control(win, "load_game.slot.quick")
        yield from self.dispatch("load_game.slot.quick")
        yield from self.wait_control(win, "load_game.submit")
        yield from self.capture_panel(win, "LOAD_SAVED_GAME")
        yield from self.dispatch("load_game.submit")
        while win.current_view is old_view or type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        require(old_pid != win.session.process.pid, "server was not replaced")
        check_release(old_renderer, replacement=win.session.process)
        require(clock() == stopped, ("in-game restore", clock(), stopped))
        groups = win.session.state.tables["sp2_unit_groups"]
        require(groups.filter(groups["group_id"].is_in(list(orders))).equals(arrivals), "in-game group restore")
        if os.getenv("OPENPOWER_NATIVE_SPLIT_MOVE") == "1":
            retained = groups.filter(groups["group_id"] == 7).row(0, named=True)
            require(retained["region_id"] == 53 and retained["status"] == 0, retained)
            units = win.session.state.tables["sp2_units"]
            require(units.filter(units["group_id"].is_in(list(orders)))["qty"].item() == 3, "detachment")
            require(units.filter(units["unit_id"] == 41)["qty"].item() == 9, "source stack")
        require(history.equals(win.session.state.tables["sp2_player_history"]), "in-game history restore")
        require(growth.equals(win.session.state.tables["sp2_countries"].select(
            "id", "gdp_growth").sort("id")), "in-game GDP growth restore")
        require(win.session.state.globals["sp2_player_country_id"] == country, "wrong in-game owner")
        if managed:
            require(spending_ratios(win.session.state).equals(stopped_budget), "in-game budget restore")
            require(win.session.state.globals["sp2_controllers"] == stopped_controllers, "in-game administration restore")
        if os.getenv("OPENPOWER_NATIVE_DRAG") == "1":
            yield from self.pick_stack(win, orders)
        print("FREE PLAY", initial, stopped, "foreign", len(stopped_controllers), flush=True)

    def exercise_funding(self, win):
        import polars as pl

        before = budget_observations(win.session.state)
        rates, support, relations = before
        actor = win.session.state.tables["sp2_countries"].filter(pl.col("id") == 1)
        hierarchy = actor["ai_hierarchical_distance"].item()
        gender = actor["ai_male_female"].item()
        for key in ("infra", "edu", "propaganda", "imf"):
            yield from self.dispatch(f"budget.allocation.budget_{key}_ratio")
        require(budget_observations(win.session.state) == before, "draft changed authority")
        yield from self.request(
            win, "budget.apply.allocations", "BudgetAction", target="budget.apply"
        )
        after = budget_observations(win.session.state)
        applied, approval, updated = after
        require(applied == (0.5,) * 4 and applied != rates, ("allocations", rates, applied))
        # Check the SDK order independently of the production command handler.
        education = 0.5 + (min(1.0, (1.0 - hierarchy) / 0.75) + 1.0 - gender) / 2
        expected = min(1.0, support * (1 + (0.5 - rates[0]) * 0.25 * education))
        expected = min(1.0, expected * (1 + (0.5 - rates[1]) * 0.25))
        require(abs(approval - expected) < 1e-6, ("budget approval", approval, expected))
        require(relations and len(updated) == len(relations), "missing budget pairs")
        for old, new in zip(relations, updated, strict=True):
            intermediate = max(-100, min(100, old + 15 * (0.5 - rates[2])))
            projected = max(-100, min(100, intermediate - 15 * (0.5 - rates[3])))
            require(abs(new - projected) < 2e-5, ("budget relations", old, new, projected))
        print("BUDGET", rates, applied, support, approval, "pairs", len(updated), flush=True)
        return after

    def named_checkpoints(self, win):
        root = self.root / "sp2" / "saves"
        name = "Київ 01"
        initial = clock_snapshot(win.session.state)
        yield from self.wait_control(win, "hud.system.save")
        yield from self.request(win, "quick.keyboard", "ActionSaveGame", key="f3")
        quick = (root / "quick" / "meta.json").read_bytes()
        yield from self.dispatch("hud.clock")
        yield from self.wait_control(win, "clock.speed.2")
        yield from self.request(win, "clock.speed.2", "ActionSetGameSpeed")
        second = clock_snapshot(win.session.state)
        require(second[-2:] == (2, True) and second != initial, second)
        yield from self.dispatch("hud.system.save")
        yield from self.wait_control(win, "save_game.name")
        yield from self.dispatch("write.name", op="input", target="save_game.name", value=name)
        yield from self.wait_control(win, "save_game.submit")
        yield from self.capture_panel(win, "SAVE_GAME")
        yield from self.request(win, "save_game.submit", "ActionSaveGame")
        path = root / name / "meta.json"
        saved = path.read_bytes()
        yield from self.wait_control(win, "hud.system.save")
        yield from self.dispatch("slot.clock", op="click", target="hud.clock")
        yield from self.wait_control(win, "clock.speed.4")
        yield from self.request(win, "clock.speed.4", "ActionSetGameSpeed")
        fourth = clock_snapshot(win.session.state)
        require(fourth[-2:] == (4, True), fourth)
        count = len(win.session.state.journal.command_results)
        yield from self.dispatch("overwrite.open", op="click", target="hud.system.save")
        row = "save_game.slot." + name
        yield from self.wait_control(win, row)
        yield from self.dispatch("existing.slot", op="click", target=row)
        yield from self.wait_control(win, "save_game.submit")
        yield from self.dispatch("overwrite.ask", op="click", target="save_game.submit")
        yield from self.wait_control(win, "save_game.cancel_overwrite")
        yield from self.capture_panel(win, "SAVE_CONFIRM")
        yield from self.dispatch("save_game.cancel_overwrite")
        require(path.read_bytes() == saved, "cancel overwrote named slot")
        require(len(win.session.state.journal.command_results) == count, "cancel sent an order")
        yield from self.wait_control(win, "save_game.submit")
        yield from self.dispatch("overwrite.again", op="click", target="save_game.submit")
        yield from self.wait_control(win, "save_game.confirm_overwrite")
        yield from self.request(win, "save_game.confirm_overwrite", "ActionSaveGame")
        require((root / "quick" / "meta.json").read_bytes() == quick, "quick changed")
        yield from self.dispatch("reset.clock", op="click", target="hud.clock")
        yield from self.wait_control(win, "clock.speed.1")
        yield from self.request(win, "clock.speed.1", "ActionSetGameSpeed")
        for slot, expected in ((name, fourth), ("quick", initial)):
            old = win.current_view
            renderer = old.renderer
            yield from self.wait_control(win, "hud.system.load")
            yield from self.dispatch("load." + slot, op="click", target="hud.system.load")
            row = "load_game.slot." + slot
            yield from self.wait_control(win, row)
            yield from self.dispatch("select." + slot, op="click", target=row)
            yield from self.wait_control(win, "load_game.submit")
            yield from self.capture_panel(win, "LOAD_" + str(expected[-2]))
            yield from self.dispatch("restore." + slot, op="click", target="load_game.submit")
            while win.current_view is old or type(win.current_view).__name__ != "ModuleView":
                yield
            yield
            check_release(renderer, replacement=win.session.process)
            actual = clock_snapshot(win.session.state)
            require(actual == expected, ("wrong slot", actual, expected))
            print("NAMED CHECKPOINT", expected[-2:], flush=True)

    def increase_production(self, win):
        import polars as pl

        def values():
            tables = win.session.state.tables
            own = pl.col("id") == 1
            return (
                tables["sp2_country_resources"].filter(own)["cereals_export_desired"].item(),
                tables["sp2_countries"].filter(own)["available_money"].item(),
                tables["sp2_country_resources"].filter(own)["cereals_market_share"].item(),
            )

        key = "resources.increase_production"
        opening, cash, share = values()
        own = pl.col("id") == 1
        initial = win.session.state.tables["sp2_country_resources"].filter(own).row(0, named=True)
        before = len(win.session.state.journal.command_results)
        yield from self.dispatch("hud.panel.eco")
        yield from self.dispatch("economy.resources_btn")
        yield from self.wait_control(win, key)
        yield from self.wait_control(win, "resources.market_availability")
        yield from self.wait_control(win, "resources.market_share")
        stock = win.session.state.globals["sp2_market_availability"]
        require(len(stock) == 27 and stock["cereals"] >= 0, stock)
        print("MARKET AVAILABILITY", stock["cereals"], flush=True)
        yield from self.capture_panel(win, "RESOURCES_BEFORE")
        yield from self.dispatch(key)
        for percent in (1, 2, 5, 10, 25):
            yield from self.wait_control(win, f"{key}.{percent}")
            yield from self.dispatch(f"{key}.{percent}")
        yield from self.dispatch(key + ".dialog.close")
        yield from self.wait_control(win, key)
        require(values() == (opening, cash, share), "quote changed the economy on close")
        yield from self.dispatch(key)
        yield from self.wait_control(win, key + ".5")
        yield from self.dispatch(key + ".5")
        yield from self.wait_control(win, key + ".apply")
        yield from self.capture_panel(win, "INCREASE")
        require(len(win.session.state.journal.command_results) == before, "early order")
        yield from self.request(win, key + ".apply", "ProductionIncreaseAction")
        yield from self.wait_control(win, key)
        increased, balance, new_share = values()
        require(win.session.state.globals["sp2_market_availability"] == stock, "premature market refresh")
        tables = win.session.state.tables
        current = tables["sp2_country_resources"].filter(own).row(0, named=True)
        requested = current["cereals_import_order"]
        require(0 < requested < initial["cereals_import_order"], "stale cereal request")
        require(requested == current["cereals_import_desired"] - increased, "wrong cereal request")
        require(current["cereals_import"] == initial["cereals_import"], "premature fill")
        total = tables["sp2_countries"].filter(own)["gdp_value_base"].item()
        production = sum(value for k, value in current.items() if k.endswith("_export_desired"))
        require(abs(total - production) < 0.01, ("stale base GDP", total, production))
        print("CEREALS ORDER", initial["cereals_import_order"], requested, total, flush=True)
        print("CEREALS SHARE", share, new_share, flush=True)
        require(new_share > share, (share, new_share))
        require(abs(increased - opening * 1.05) < 0.0001, (opening, increased))
        require(balance == cash - round(opening * 5 / 100, 2), (cash, balance))
        require(len(win.session.state.journal.command_results) == before + 1, "duplicate charge")
        yield from self.capture_panel(win, "RESOURCES_AFTER")
        print("PRODUCTION INCREASE", opening, increased, cash, balance, flush=True)

    def check_rate_fields(self, win):
        from src.client.ui.layouts.template_layout import TemplateLayoutSession, get_template_layout

        name = "Economic_Health_Window"
        template = get_template_layout(name)
        layout = TemplateLayoutSession(template, (0, 0), (template.width, template.height))
        exit_rect = layout.rect_for(name + "/frmTitle/btnExit")
        close = yield from self.wait_control(win, "economic_health.panel.close")
        for key, slot in (
            ("tax", "frmGdp/frmTax"),
            ("interest", "frmInflation/frmInterest"),
        ):
            expected = layout.rect_for(f"{name}/frmInner/{slot}/edtText")
            actual = yield from self.wait_control(win, f"economic_health.{key}.value")
            require(
                actual == {
                    "x": close["x"] - exit_rect.x + expected.x,
                    "y": close["y"] - exit_rect.y + expected.y,
                    "width": expected.width,
                    "height": expected.height,
                },
                (key, actual, expected),
            )
            print("EDITOR", key, actual, flush=True)

    def exercise_treaty(self, win, *, embargo=False):
        from native_treaty_text import sweep_descriptions, verify_members, verify_text

        host = win.current_view.ui
        if embargo:
            yield from self.dispatch("hud.panel.pol")
            yield from self.wait_control(win, "politics.open_treaties")
            yield from self.dispatch("politics.open_treaties")
        else:
            host.open_panel("TREATIES")
        yield from self.wait_control(win, "treaties.new_treaty")
        yield from self.dispatch("treaties.new_treaty")
        yield from self.wait_control(win, "treaty.proposal.type")
        yield from self.capture_panel(win, "TREATY_START")
        yield from self.dispatch("treaty.proposal.type")
        yield from self.capture_panel(win, "TREATY_TYPES")
        for _ in range(9 if embargo else 1):
            yield from self.dispatch("type.next", op="key", key="down_arrow")
        yield from self.dispatch("type.choose", op="key", key="enter")
        yield from self.capture_panel(win, "TREATY_KIND")
        verify_text(win, require, 10 if embargo else 6)
        if os.getenv("OPENPOWER_NATIVE_TREATY_TEXT") == "1" and not embargo:
            yield from sweep_descriptions(self, win, require)
            return
        yield from self.dispatch(
            "treaty.proposal.title", op="input", target="treaty.proposal.title",
            value="Joint embargo" if embargo else "Economic cooperation"
        )
        yield from self.wait_control(win, "treaty.proposal.edit_participants")
        yield from self.dispatch("treaty.proposal.edit_participants")
        yield from self.wait_control(win, "treaty.participants.available.2")
        yield from self.capture_panel(win, "PARTICIPANTS")
        yield from self.dispatch("treaty.participants.available.2")
        yield from self.dispatch("treaty.participants.add_a")
        if embargo:
            yield from self.wait_control(win, "treaty.participants.available.3")
            yield from self.dispatch("treaty.participants.available.3")
            yield from self.dispatch("treaty.participants.add_b")
            yield from self.capture_panel(win, "EMBARGO_PARTIES")
        yield from self.dispatch("treaty.participants.apply")
        yield from self.wait_control(win, "treaty.proposal.submit")
        yield from self.capture_panel(win, "TREATY_READY")
        expected = [("a", 1, ""), ("a", 2, "")]
        if embargo:
            expected.append(("b", 3, ""))
        verify_members(win, require, expected)
        yield from self.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
        treaties = win.session.state.tables["sp2_treaties"]
        draft = treaties.sort("treaty_id").row(-1, named=True)
        require(draft["treaty_type"] == (10 if embargo else 6) and draft["is_private"], draft)
        require(draft["name"] == ("Joint embargo" if embargo else "Economic cooperation"), draft["name"])
        require(draft["side_a_active"] == [1] and draft["side_a_pending"] == [2], draft)
        require(draft["side_b_active"] == ([3] if embargo else []) and draft["is_active"] == embargo, draft)
        yield from self.capture_panel(win, "TREATY_SENT")
        verify_text(win, require, 10 if embargo else 6)
        yield from self.dispatch("treaty.proposal.cancel")
        host.manager.set_visible("TREATIES", False)
        yield

    def workflow(self):
        import arcade
        import polars as pl

        win = arcade.get_window()
        while type(win.current_view).__name__ != "ModuleSetupView":
            yield
        yield
        if os.getenv("OPENPOWER_NATIVE_SETUP_ONLY") == "1":
            from native_free_play_setup import exercise_setup

            yield from exercise_setup(self, win, require, check_release)
            self.last_renderer = win.current_view.renderer
            return
        if invitation := os.getenv("OPENPOWER_NATIVE_INVITATION"):
            from native_invitation import exercise_invitation

            with ExitStack() as stack:
                yield from self.display_scale(win, stack)
                yield from exercise_invitation(self, win, require, check_release, scenario=invitation)
            self.last_renderer = win.current_view.renderer
            return
        if os.getenv("OPENPOWER_NATIVE_WAR_OBSERVER") == "1":
            yield from self.war_observer(win)
            self.last_renderer = win.current_view.renderer
            return
        if os.getenv("OPENPOWER_NATIVE_MOVEMENT_ONLY") == "1":
            if os.getenv("OPENPOWER_NATIVE_PASSAGE") in ("managed", "distant"):
                yield from self.select_setup(win, "setup.load.channel", "channel", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_PASSAGE") in ("1", "war"):
                from native_market import select_country

                yield from select_country(self, win, require, "183", "PASSAGE_SETUP")
            elif os.getenv("OPENPOWER_NATIVE_IMPORTS") == "1":
                from native_market import select_importer

                yield from select_importer(self, win, require)
            elif os.getenv("OPENPOWER_NATIVE_OFFSHORE") == "1":
                yield from self.select_setup(win, "setup.load.offshore", "offshore", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_DEPLOY") == "strategic":
                from native_market import select_country

                yield from select_country(self, win, require, "184", "STRATEGIC_SETUP")
            elif os.getenv("OPENPOWER_NATIVE_FACTORY") == "imported":
                from native_market import select_country

                yield from select_country(self, win, require, "9", "SAVED_ORDERS_SETUP")
            elif os.getenv("OPENPOWER_NATIVE_DEPLOY") in ("1", "activity"):
                from native_market import select_country

                yield from select_country(self, win, require, "9", "FLEET_SETUP")
            elif os.getenv("OPENPOWER_NATIVE_FACTORY") == "design":
                from native_market import select_country

                yield from select_country(self, win, require, "7", "DESIGN_SETUP")
            elif os.getenv("OPENPOWER_NATIVE_FACTORY") == "domestic":
                yield from self.select_setup(win, "setup.country.1", "1")
                yield from self.dispatch("setup.new_game")
            elif os.getenv("OPENPOWER_NATIVE_FACTORY") in ("1", "partner"):
                yield from self.select_setup(win, "setup.load.procurement", "procurement", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_RELIEF") == "1":
                yield from self.select_setup(win, "setup.load.relief", "relief", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "election":
                yield from self.select_setup(win, "setup.load.elections", "elections", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_PEACE") in ("1", "declaration"):
                yield from self.select_setup(win, "setup.load.peace", "peace", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_LIBERATION"):
                yield from self.select_setup(win, "setup.load.occupied", "occupied", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            elif os.getenv("OPENPOWER_NATIVE_WITHDRAWAL") in ("1", "guest"):
                yield from self.select_setup(win, "setup.load.visitor", "visitor", checkpoint=True)
                yield from self.dispatch("setup.load_checkpoint")
            else:
                yield from self.select_setup(win, "setup.country.2", "2")
                yield from self.dispatch("setup.new_game")
            while type(win.current_view).__name__ != "ModuleView":
                yield
            yield
            with ExitStack() as stack:
                yield from self.display_scale(win, stack)
                yield from self.exercise_free_play(win)
            self.last_renderer = win.current_view.renderer
            return
        roster = os.getenv("OPENPOWER_NATIVE_ROSTER_ONLY") == "1"
        if os.getenv("OPENPOWER_NATIVE_CELL_MAIL") == "1":
            yield from self.select_setup(win, "setup.load.incidents", "incidents", checkpoint=True)
            yield from self.dispatch("setup.load_checkpoint")
        elif roster:
            from native_market import select_country

            yield from select_country(self, win, require, "184", "ROSTER_SETUP")
        else:
            yield from self.select_setup(win, "setup.country.1", "1")
            yield from self.dispatch("setup.new_game")
        while type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        if size := os.getenv("OPENPOWER_NATIVE_SIZE"):
            width, height = map(int, size.split("x"))
            win.set_size(width, height)
            yield
        with ExitStack() as stack:
            yield from self.display_scale(win, stack)
            print(
                "DISPLAY",
                win.get_size(),
                win.get_framebuffer_size(),
                win.get_pixel_ratio(),
                flush=True,
            )
            if os.getenv("OPENPOWER_NATIVE_CELL_MAIL") == "1":
                from native_cells import exercise_cell_mail

                yield from exercise_cell_mail(self, win, require)
                self.last_renderer = win.current_view.renderer
                return
            if roster:
                from native_roster import exercise_roster

                yield from exercise_roster(self, win, require)
                self.last_renderer = win.current_view.renderer
                return
            initial = player_tax(win.session.state)
            renderer = win.current_view.renderer
            if os.getenv("OPENPOWER_NATIVE_PRESENTATION_ONLY") == "1":
                from native_presentation import exercise_presentation

                yield from exercise_presentation(self, win, require)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_FEEDBACK_ONLY") == "1":
                from native_free_play_ui import exercise_feedback

                yield from exercise_feedback(self, win, require, pick_target)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_PANELS_ONLY") == "1":
                yield from self.exercise_panels(win)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_TRADE_ONLY") == "1":
                from native_trade import exercise_trade

                yield from exercise_trade(self, win, require)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_EMBARGO") == "1":
                yield from self.exercise_free_play(win)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_CELLS_ONLY") == "1":
                from native_cells import exercise_cells

                yield from exercise_cells(self, win, require, check_release)
                self.last_renderer = win.current_view.renderer
                return
            if os.getenv("OPENPOWER_NATIVE_SLOTS_ONLY") == "1":
                yield from self.named_checkpoints(win)
                self.last_renderer = win.current_view.renderer
                return
            if os.getenv("OPENPOWER_NATIVE_INCREASE_ONLY") == "1":
                yield from self.increase_production(win)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_RATES_ONLY") == "1":
                yield from self.dispatch("hud.panel.eco")
                yield from self.dispatch("economy.budget_btn")
                yield from self.capture_panel(win, "BUDGET_BEFORE_TAX")
                yield from self.dispatch("budget.navigate.income-tax")
                yield from self.check_rate_fields(win)
                yield from self.capture_panel(win, "ECONOMIC_HEALTH")
                yield from self.dispatch("economic_health.tax.up")
                yield from self.dispatch("economic_health.interest.up")
                require(player_tax(win.session.state) == initial, "tax draft escaped")
                yield from self.request(win, "economic_health.apply", "BudgetAction")
                require(abs(player_tax(win.session.state) - initial - 0.001) < 1e-6, "tax step")
                yield from self.dispatch("economic_health.panel.close")
                require(win.current_view.ui.manager.is_visible("BUDGET"), "budget lost")
                yield from self.capture_panel(win, "BUDGET_AFTER_TAX")
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "laws":
                from native_news import exercise_laws

                yield from exercise_laws(self, win, require)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_BORDERS_ONLY") == "1":
                yield from self.dispatch("hud.panel.pol")
                yield from self.dispatch("politics.open_laws")
                yield from self.exercise_borders(win)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_TREATY_ONLY") == "1":
                yield from self.exercise_treaty(win)
                self.last_renderer = renderer
                return
            if os.getenv("OPENPOWER_NATIVE_TREATY_PARTICIPANTS_ONLY") == "1":
                from native_treaty_participants import exercise_participants

                yield from exercise_participants(self, win, require)
                self.last_renderer = renderer
                return
            yield from self.exercise_surface(win)
            yield from self.exercise_panels(win)
            host = win.current_view.ui
            yield from self.dispatch("hud.country")
            yield from self.dispatch("hud.country.option.2")
            require(host.target == ("2", False), host.target)
            yield from self.dispatch("hud.more_info")
            require(host.manager.is_visible("COUNTRY_MORE_INFO"), "country info")
            host.manager.set_visible("COUNTRY_MORE_INFO", False)
            yield from self.dispatch("choose.own", op="click", target="hud.country")
            yield from self.dispatch("hud.country.option.1")
            require(host.target == ("1", True), host.target)
            equipment_id = 14
            for pillar, action, destination in (
                ("POL", "politics.open_laws", "INTERNAL_LAWS"),
                ("MIL", "military.open_unit_list", "UNIT_LIST"),
                ("DEM", "demographics.open_migration", "INTERNAL_LAWS"),
            ):
                yield from self.dispatch("hud.panel." + pillar.lower())
                require(host.manager.is_visible(pillar), pillar)
                if pillar == "POL":
                    yield from self.dispatch("politics.open_constitution")
                    yield from self.wait_control(win, "constitutional_form.martial_law")
                    yield from self.capture_panel(win, "ELECTION")
                    yield from self.dispatch("constitutional_form.martial_law")
                    yield from self.apply_policy(
                        win, "CONSTITUTIONAL_FORM", "constitutional_form",
                        "politics.open_constitution", "DomesticAction",
                    )
                    country = win.session.state.tables["sp2_countries"].filter(pl.col("id") == 1)
                    require(country["martial_law"].item(), "martial law not applied")
                    yield from self.discard_policy(
                        win, "CONSTITUTIONAL_FORM", "constitutional_form",
                        "constitutional_form.martial_law",
                    )
                yield from self.dispatch(action)
                require(host.manager.is_visible(destination), destination)
                if destination == "INTERNAL_LAWS" and pillar == "POL":
                    from native_news import select_law_option, select_official_language

                    earlier = tuple(win.session.state.globals.get("sp2_political_events", ()))
                    yield from select_law_option(self, win, "laws.value.women_suffrage", "down")
                    yield from select_official_language(self, win)
                    yield from self.apply_policy(
                        win, destination, "laws", action, "InternalLawsAction"
                    )
                    policies = (
                        win.session.state.tables["sp2_countries"]
                        .filter(pl.col("id") == 1)
                        .row(0, named=True)
                    )
                    require(
                        not policies["internal_laws"][2]
                        and 2 in policies["official_language_ids"],
                        "policy batch not reflected",
                    )
                    reports = tuple(win.session.state.globals["sp2_political_events"])
                    require(
                        reports[:-2] == earlier
                        and [(e["field"], e["new"]) for e in reports[-2:]] == [
                            ("language", "official"), ("women_suffrage", False),
                        ],
                        ("policy batch reports", reports),
                    )
                    yield from self.capture_panel(win, "LAWS_APPLIED")
                    yield from self.dispatch("laws.open_politics")
                    yield from self.wait_control(win, "political_overview.form")
                    yield from self.capture_panel(win, "POLICY_OVERVIEW")
                    yield from self.dispatch("political_overview.form")
                    require(host.manager.is_visible("CONSTITUTIONAL_FORM"), "overview form")
                    host.manager.set_visible("CONSTITUTIONAL_FORM", False)
                    host.manager.set_visible("POLITICAL_OVERVIEW", False)
                    yield
                    yield from self.discard_policy(
                        win, destination, "laws", "laws.value.women_suffrage"
                    )
                if destination == "INTERNAL_LAWS" and pillar == "DEM":
                    yield from self.exercise_borders(win)
                if destination == "UNIT_LIST":
                    yield from self.dispatch(f"unit_list.view_design.{equipment_id}")
                    yield from self.request(win, "unit_list.sell", "SP2MilitaryAction")
                    require(
                        equipment_id in win.session.state.tables["sp2_selling_units"]["unit_id"],
                        "missing listing",
                    )
                    yield from self.request(
                        win,
                        "unit_list.unlist",
                        "SP2MilitaryAction",
                        target="unit_list.sell",
                    )
                    require(
                        equipment_id
                        not in win.session.state.tables["sp2_selling_units"]["unit_id"],
                        "stale listing",
                    )
                    yield from self.request(
                        win, "unit_list.disband", "SP2MilitaryAction"
                    )
                    require(
                        equipment_id not in win.session.state.tables["sp2_units"]["unit_id"],
                        "stale disbanded unit",
                    )
                host.manager.set_visible(destination, False)
                host.manager.set_visible(pillar, False)
                yield
            host.open_panel("TRADE")
            yield
            yield from self.dispatch("trade.offer.cash.up")
            yield from self.dispatch("trade.offer.add_cash")
            yield from self.request(win, "trade.send", "TradeAction")
            offer = win.session.state.tables["sp2_trade_offers"].row(0, named=True)
            require(
                offer["proposer"] == 1
                and offer["recipient"] == 2
                and offer["give_cash"] == 1_000_000,
                offer,
            )
            host.manager.set_visible("TRADE", False)
            yield
            host.open_panel("RESOURCES")
            yield
            yield from self.dispatch("resources.policy.global_tax_modifier.increment")
            yield from self.request(win, "resources.apply", "ResourcePolicyAction")
            host.manager.set_visible("RESOURCES", False)
            yield
            yield from self.exercise_production(win)
            host.open_panel("UNIT_RESEARCH")
            yield

            def funding():
                return (
                    win.session.state.tables["sp2_country_research"]
                    .filter(pl.col("id") == 1)
                    .select(
                        "budget_ground", "budget_air", "budget_naval", "budget_nuclear"
                    )
                    .row(0)
                )

            baseline = funding()
            yield from self.dispatch("unit_research.funding.ground")
            yield from self.request(win, "unit_research.apply", "ResearchAction")
            require(
                funding() != baseline and abs(sum(funding()) - sum(baseline)) < 0.01,
                ("funding", funding()),
            )
            yield from self.dispatch("unit_research.tab.progress")
            yield from self.capture_panel(win, "RESEARCH_PROGRESS")
            yield from self.dispatch("unit_research.tab.funding")
            yield from self.capture_panel(win, "RESEARCH_FUNDING")
            host.manager.set_visible("UNIT_RESEARCH", False)
            yield
            research_after = funding()
            host.open_panel("UNIT_RESERVES")
            yield
            yield from self.dispatch("unit_reserves.row.17")
            yield from self.request(
                win, "unit_reserves.deploy_capital", "SP2MilitaryAction"
            )
            tables = win.session.state.tables
            group = (
                tables["sp2_units"].filter(pl.col("unit_id") == 17)["group_id"].item()
            )
            moved = (
                tables["sp2_unit_groups"]
                .filter(pl.col("group_id") == group)
                .row(0, named=True)
            )
            require(
                moved["region_id"] == 14 and moved["status"] == 4,
                "deployment to capital",
            )
            host.manager.set_visible("UNIT_RESERVES", False)
            yield
            host.open_panel("COVERT_OPS")
            yield
            before = win.session.state.tables["sp2_covert_cells"].height
            yield from self.dispatch("covert_ops.open_cell_creation")
            from native_cells import enter_cell_name

            yield from enter_cell_name(self, win, require)
            yield from self.capture_panel(win, "CELL_CREATION")
            yield from self.request(
                win, "covert.cell_creation.submit", "SP2CovertAction"
            )
            require(
                win.session.state.tables["sp2_covert_cells"].height == before + 1,
                "missing created cell",
            )
            yield from self.dispatch("covert_ops.cell.11559")
            yield from self.dispatch("covert_ops.open_cell_training")
            yield from self.capture_panel(win, "CELL_TRAINING")
            yield from self.request(
                win, "covert.cell_training.submit", "SP2CovertAction"
            )
            require(
                win.session.state.tables["sp2_covert_cells"]
                .filter(pl.col("cell_id") == 11559)["actual_status"]
                .item()
                == 5,
                "cell not training",
            )
            host.manager.set_visible("COVERT_OPS", False)
            yield
            host.open_panel("MIL")
            yield
            yield from self.request(
                win, "military.open_missile_research", "SP2MilitaryAction"
            )
            require(
                win.session.state.tables["sp2_countries"]
                .filter(pl.col("id") == 1)["amds_level"]
                .item()
                > 0,
                "AMDS did not start",
            )
            host.manager.set_visible("MIL", False)
            yield
            host.open_panel("STRATEGIC_WARFARE")
            yield
            yield from self.dispatch("strategic.planner.open")
            yield from self.capture_panel(win, "TARGET")
            yield from self.dispatch("strategic.target.return")
            host.manager.set_visible("STRATEGIC_WARFARE", False)
            yield
            yield from self.exercise_treaty(win)
            yield from self.dispatch("hud.system.help")
            yield from self.wait_control(win, "help.tutorial.military")
            yield from self.capture_panel(win, "GLOBE_CONTROLS")
            yield from self.dispatch("help.tutorial.interface")
            yield from self.capture_panel(win, "GUIDE")
            yield from self.dispatch("game.tutorial.next")
            yield from self.dispatch("game.tutorial.previous")
            yield from self.dispatch("game.tutorial.close")
            host.manager.set_visible("TOOLTIP_HELP", False)
            yield from self.dispatch("info.reopen", op="click", target="hud.more_info")
            yield from self.capture_panel(win, "COUNTRY_MORE_INFO")
            yield from self.dispatch("country_more_info.panel.close")
            require(not host.manager.is_visible("COUNTRY_MORE_INFO"), "country still open")
            yield from self.dispatch("hud.history")
            yield from self.wait_control(win, "history.indicator")
            yield from self.capture_panel(win, "HISTORY_POPULATION")
            yield from self.dispatch("history.indicator")
            yield from self.capture_panel(win, "HISTORY_VALUES")
            yield from self.dispatch("dismiss.history.values", op="key", key="escape")
            host.manager.set_visible("HISTORY", False)
            paused = clock_snapshot(win.session.state)
            require(paused[-1], "free play not paused")
            yield from self.request(win, "mail.save.quick", "ActionSaveGame", key="f3")
            yield from self.dispatch("hud.mail")
            command = win.session.state.journal.command_results[-1]["command_id"]
            yield from self.wait_control(win, f"mail.item.command.{command}.view")
            yield from self.capture_panel(win, "MAIL_ROWS")
            yield from self.dispatch(
                "mail.view", op="click", target=f"mail.item.command.{command}.view"
            )
            yield from self.wait_control(win, "generic_message.ok")
            yield from self.capture_panel(win, "RECEIPT")
            yield from self.dispatch("generic_message.ok")
            host.manager.set_visible("MAIL", False)
            yield
            yield from self.dispatch("hud.news")
            yield from self.dispatch("news.filter.economic")
            yield from self.capture_panel(win, "EVENT_LOG_FILTERED")
            yield from self.dispatch("news.filter.economic")
            host.manager.set_visible("NEWS_LOG", False)
            yield
            yield from self.dispatch("hud.panel.eco")
            require(win.current_view.ui.manager.is_visible("ECO"), "toggle bar failed")
            yield from self.dispatch("eco.hide", op="click", target="hud.panel.eco")
            yield from self.dispatch("eco.reopen", op="click", target="hud.panel.eco")
            require(win.current_view.ui.manager.is_visible("ECO"), "economy missing")
            yield from self.dispatch("economy.health_btn")
            yield from self.check_rate_fields(win)
            def interest():
                countries = win.session.state.tables["sp2_countries"]
                return countries.filter(pl.col("id") == 1)["interest_level"].item()

            original_rate = interest()
            original_tax = player_tax(win.session.state)
            yield from self.dispatch("economic_health.interest.up")
            yield from self.dispatch("economic_health.tax.up")
            require(interest() == original_rate, "interest draft escaped")
            require(player_tax(win.session.state) == original_tax, "tax draft escaped")
            yield from self.request(win, "economic_health.apply", "BudgetAction")
            saved_rate = interest()
            require(abs(saved_rate - original_rate - 0.001) < 1e-6, "wrong rate")
            require(
                abs(player_tax(win.session.state) - original_tax - 0.001) < 1e-6,
                "tax and interest did not settle together",
            )
            yield from self.capture_panel(win, "ECONOMIC_HEALTH")
            host.manager.set_visible("ECONOMIC_HEALTH", False)
            yield
            require(
                not host.manager.is_visible("ECONOMIC_HEALTH"),
                "health obscures budget link",
            )
            yield from self.dispatch("economy.budget_btn")
            require(
                win.current_view.ui.manager.is_visible("BUDGET"),
                "HUD navigation failed",
            )
            if output := os.getenv("OPENPOWER_BUDGET_SCREENSHOT"):
                original_flip = win.flip

                def capture():
                    arcade.get_image().save(output)
                    win.flip = original_flip
                    original_flip()

                win.flip = capture
                yield
        yield
        def fiscal_snapshot():
            return (
                win.session.state.tables["sp2_countries"]
                .filter(pl.col("id") == 1)
                .select(
                    "personal_income_tax", "budget_revenue_tax", "gvt_approval",
                    "available_money", "gdp_value", "human_development",
                )
                .row(0)
            )

        tax_before = fiscal_snapshot()
        yield from self.dispatch("budget.navigate.income-tax")
        require(host.manager.is_visible("ECONOMIC_HEALTH"), "missing tax editor")
        yield from self.dispatch("budget.tax.up", op="click", target="economic_health.tax.up")
        require(fiscal_snapshot() == tax_before, "tax draft changed the ledger")
        yield from self.request(
            win, "budget.tax.apply", "DomesticAction", target="economic_health.apply"
        )
        saved = player_tax(win.session.state)
        require(abs(saved - tax_before[0] - 0.001) < 1e-6, "wrong tax step")
        tax_after = fiscal_snapshot()
        old, _, approval, balance, gdp, hdi = tax_before
        shock = (old - saved) * (0.5 if old > saved else 1.75)
        expected_approval = min(1.0, max(0.0, approval * (1.0 + shock)))
        require(abs(tax_after[1] - gdp * hdi * saved / 4.0) < 0.01, "stale tax estimate")
        require(abs(tax_after[2] - expected_approval) < 1e-6, "wrong approval change")
        require(tax_after[3] == balance, "tax posted cash before settlement")
        yield from self.dispatch("economic_health.panel.close")
        require(host.manager.is_visible("BUDGET"), "tax editor closed budget")

        applied = yield from self.exercise_funding(win)
        after_budget = fiscal_snapshot()
        require(
            after_budget == (*tax_after[:2], applied[1], *tax_after[3:]),
            "budget changed tax or posted cash before settlement",
        )
        yield from self.request(
            win, "budget.checkpoint", "ActionSaveGame", key="f3"
        )
        require(
            clock_snapshot(win.session.state) == paused, "clock advanced while paused"
        )
        results = win.session.state.journal.command_results[-2:]
        require(all(r["status"] == "executed" for r in results), results)
        require(
            (self.root / "sp2" / "saves" / "quick" / "meta.json").is_file(),
            "missing checkpoint",
        )
        print("SAVED", initial, saved, flush=True)
        yield from self.dispatch("menu.return")
        require(win.session is None, "menu retains server")
        check_release(renderer)
        yield from self.select_setup(win, "setup.load.quick", "quick", checkpoint=True)
        yield from self.dispatch("setup.load_checkpoint")
        while type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        require(win.current_view.renderer is not renderer, "reused disposed renderer")
        require(win.current_view.selected_territory_id is None, "stale selection")
        require(player_tax(win.session.state) == saved, "wrong checkpoint")
        require(fiscal_snapshot() == after_budget, "lost tax or approval effects on reload")
        restored = (
            win.session.state.tables["sp2_countries"]
            .filter(pl.col("id") == 1)
            .row(0, named=True)
        )
        require(
            not restored["internal_laws"][2] and 2 in restored["official_language_ids"],
            "lost internal laws",
        )
        require(restored["martial_law"], "lost martial law")
        require(interest() == saved_rate, "lost interest rate")
        require(funding() == research_after, "lost research allocations")
        loaded = win.session.state.tables
        require(loaded["sp2_trade_offers"].row(0, named=True) == offer, "lost offer")
        require(loaded["sp2_covert_cells"].height == before + 1, "lost cell")
        require(
            loaded["sp2_units"].filter(pl.col("unit_id") == 17)["group_id"].item()
            == group,
            "lost deployment",
        )
        require(restored["amds_level"] > 0, "lost strategic defense")
        require(
            equipment_id not in loaded["sp2_units"]["unit_id"],
            f"disbanded unit {equipment_id} returned after reload",
        )
        require(budget_observations(win.session.state) == applied, "wrong restored budget effects")
        require(clock_snapshot(win.session.state) == paused, "wrong restored clock")
        check_surface(win.current_view, win.session.state)
        yield from self.dispatch("menu.return.again", op="click", target="menu.return")
        require(win.session is None, "second server still attached")
        yield from self.select_setup(win, "setup.country.2", "2")
        yield from self.dispatch(
            "setup.new_game.again", op="click", target="setup.new_game"
        )
        while type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        require(
            win.session.state.globals["sp2_player_country_id"] == 2,
            "stale principal country",
        )
        require(
            win.current_view.selected_territory_id is None,
            "stale selection after replacement",
        )
        require(
            not win.current_view.ui.manager.is_visible("ECO"), "stale economy panel"
        )
        print("RESTORED", saved, paused, flush=True)
        with ExitStack() as stack:
            yield from self.display_scale(win, stack)
            yield from self.exercise_free_play(win)
        self.last_renderer = win.current_view.renderer


def run(audit=None):
    from importlib.util import find_spec

    import arcade

    require(find_spec("base") is None, "Base is installed on this path")

    with TemporaryDirectory() as folder:
        os.environ["OPENPOWER_USER_DATA_DIR"] = folder
        if os.getenv("OPENPOWER_NATIVE_DEPLOY") == "activity":
            from production_unit_activity import pending_copy

            require(os.getenv("OPENPOWER_NATIVE_MOVEMENT_ONLY") == "1", "Use the isolated deployment path")
            os.environ["OPENPOWER_SP2_SAVE"] = str(pending_copy(Path(folder)))
        invitation = os.getenv("OPENPOWER_NATIVE_INVITATION")
        require(invitation in (None, "", "1", "development", "economic", "defense", "alliance", "pressure",
                               "trade", "regions", "technology", "departure", "aid", "aid_offer", "aid_group",
                               "aid_departure"),
                "Unknown invitation test")
        withdrawal = os.getenv("OPENPOWER_NATIVE_WITHDRAWAL") in ("1", "guest") or bool(invitation)
        liberation = os.getenv("OPENPOWER_NATIVE_LIBERATION")
        peace = os.getenv("OPENPOWER_NATIVE_PEACE") in ("1", "declaration")
        relief = os.getenv("OPENPOWER_NATIVE_RELIEF") == "1"
        factory = os.getenv("OPENPOWER_NATIVE_FACTORY")
        if factory:
            require(factory in ("1", "domestic", "partner", "design", "imported")
                    and os.getenv("OPENPOWER_NATIVE_MOVEMENT_ONLY") == "1",
                    "Use OPENPOWER_NATIVE_FACTORY=1, partner, domestic, imported or design with OPENPOWER_NATIVE_MOVEMENT_ONLY=1")
        if factory == "imported":
            from sp2_importer.discovery import discover_sp2_installation

            path = discover_sp2_installation().mod_dir / "save" / "usa_day_375_approx.gss"
            os.environ["OPENPOWER_SP2_SAVE"] = str(path)
        procurement = factory in ("1", "partner")
        offshore = os.getenv("OPENPOWER_NATIVE_OFFSHORE") == "1"
        election = os.getenv("OPENPOWER_NATIVE_EVENTS_ONLY") == "election"
        channel = os.getenv("OPENPOWER_NATIVE_PASSAGE") in ("managed", "distant")
        cell_mail = os.getenv("OPENPOWER_NATIVE_CELL_MAIL") == "1"
        if cell_mail or channel or election or offshore or procurement or relief or liberation or withdrawal or peace or os.getenv("OPENPOWER_NATIVE_WAR_OBSERVER") == "1":
            # World setup stays in a separate server process outside the graphical client.
            repo = Path(__file__).resolve().parents[1]
            paths = (os.environ["PYTHONPATH"], str(repo), str(repo / "modules"))
            fixture = "production_withdrawal.py" if withdrawal else "war_observer_fixture.py"
            if offshore:
                fixture = "production_offshore.py"
            if invitation in ("alliance", "departure"):
                fixture = "production_alliance.py"
            if invitation in ("trade", "regions", "technology"):
                fixture = "production_trade_mail.py"
            if invitation == "defense":
                fixture = "production_defense_access.py"
            if invitation == "development":
                fixture = "production_development.py"
            if invitation == "economic":
                fixture = "production_economic_cooperation.py"
            if invitation in ("aid", "aid_offer", "aid_group", "aid_departure"):
                fixture = "production_foreign_aid.py"
            if procurement:
                fixture = "production_procurement.py"
            if liberation:
                fixture = "production_liberation.py"
            if peace:
                fixture = "production_conflict.py" if os.getenv("OPENPOWER_NATIVE_PEACE") == "declaration" else "production_peace.py"
            if relief:
                fixture = "production_relief.py"
            if election:
                fixture = "production_election_news.py"
            if channel:
                fixture = "production_land_objectives.py"
            if cell_mail:
                fixture = "production_cell_mail.py"
            subprocess.run(
                [sys.executable, str(repo / "tests" / fixture)],
                check=True, env={**os.environ, "PYTHONPATH": os.pathsep.join(paths)},
            )
        probe = Probe(Path(folder), audit)
        os.environ["OPENPOWER_UI_ARTIFACTS"] = str(probe.artifacts)
        os.environ["OPENPOWER_TEST_ISOLATE_INPUT"] = "1"
        os.environ.pop("OPENPOWER_SP2_RESUME", None)
        os.environ.pop("OPENPOWER_SP2_COUNTRY_ID", None)
        arcade.schedule(probe.tick, 0.2)
        try:
            require(main([]) == 0 and probe.done, "native run interrupted")
        finally:
            arcade.unschedule(probe.tick)
            if not probe.done:
                arcade.get_window().on_close()
        check_release(probe.last_renderer)
        forbidden = [
            k
            for k in sys.modules
            if k == "base"
            or k.startswith(
                (
                    "modules.base",
                    "base.",
                    "src.client.ui.layouts.game_layout",
                    "src.client.views.game_view",
                    "src.client.ui.panels.budget_panel",
                )
            )
        ]
        require(not forbidden, forbidden)
        print("NATIVE PASS", flush=True)


if __name__ == "__main__":
    with record(os.getenv("OPENPOWER_NATIVE_AUDIT")) as audit:
        run(audit)
