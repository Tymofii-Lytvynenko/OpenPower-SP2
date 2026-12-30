"""Native cereal taxation and supply from the Resources window."""

import math
import time
from ctypes import c_float


def select_importer(probe, win, require):
    yield from select_country(probe, win, require, "12", "IMPORT_SETUP")


def select_country(probe, win, require, country, capture):
    target = f"setup.country.{country}"
    yield from probe.wait_control(win, "setup.country.2")
    for step in range(32):
        widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        rows = [w["id"] for w in widgets if w["id"].startswith("setup.country.")
                and w["present"] and w["visible"] and w["enabled"]]
        require(rows, "empty country picker")
        # Partially clipped edge rows can register without a clickable center.
        if target in rows[1:-1]:
            yield from probe.capture_panel(win, capture)
            yield from probe.select_setup(win, target, country)
            yield from probe.dispatch("setup.new_game")
            return
        middle = rows[len(rows) // 2]
        distance = int(country) - int(middle.rsplit(".", 1)[1])
        lines = max(1, min(32, abs(distance) // 3))
        yield from probe.dispatch(
            f"market.scroll.{step}", op="scroll", target=middle, amount=-lines if distance > 0 else lines,
        )
        for _ in range(8):
            yield
    raise AssertionError((f"country {country} not reached", rows))


def exercise_saved_orders(probe, win, require):
    def queue():
        return win.session.state.tables["sp2_production_queue"].sort("request_id")

    def reserve():
        countries = win.session.state.tables["sp2_countries"]
        return countries.filter(countries["id"] == 9)["mili_manpower_available"].item()

    initial = queue()
    require(initial["qty_wanted"].to_list() == [32_044, 13_601], "missing imported work")
    require(win.session.state.time.is_paused and reserve() == 3_140_476, "unexpected enrollment debit")
    before = len(win.session.state.journal.command_results)
    for target in ("hud.panel.mil", "military.open_production"):
        yield from probe.wait_control(win, target)
        yield from probe.dispatch(target)
    own = "unit_production.queue.1"
    yield from probe.delivery_label(win, own + ".days", "~138 days")
    visible = {w["id"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"] if w["visible"]}
    require("unit_production.queue.2" not in visible, "foreign factory order visible")
    require(len(win.session.state.journal.command_results) == before, "inspection sent an order")
    yield from probe.capture_panel(win, "IMPORTED_PRODUCTION")
    yield from probe.queue_option(win, own, 3)
    yield from probe.delivery_label(win, own + ".days", "N/A")
    require(queue()["priority"].to_list() == [0, 2] and reserve() == 3_140_476, "hold changed stock")
    yield from probe.queue_option(win, own, 4)
    require(queue().equals(initial.tail(1)), "other factory order changed")
    require(reserve() == 3_140_476 + 32_044, "wrong release on cancellation")
    print("Imported order inspected, held and cancelled with one reserve credit", flush=True)


def exercise_imports(probe, win, require, change):
    def own():
        ledger = win.session.state.tables["sp2_country_resources"]
        return ledger.filter(ledger["id"] == 12).row(0, named=True)

    original = own()
    require(not original["cereals_gvt_ctrl"], "expected private cereal market")
    yield from probe.dispatch("hud.panel.eco")
    yield from probe.wait_control(win, "economy.resources_btn")
    yield from probe.dispatch("economy.resources_btn")
    yield from probe.wait_control(win, "resources.policy.tax.increment")
    yield from probe.dispatch("resources.policy.tax.increment")
    yield from probe.wait_control(win, "resources.apply")
    require(own() == original, "draft changed the ledger")
    yield from probe.request(win, "resources.apply", "ResourcePolicyAction")
    updated = own()
    rate = updated["cereals_taxes"]
    require(math.isclose(rate, original["cereals_taxes"] + 0.01, abs_tol=1e-7), rate)
    require(updated["cereals_import"] == original["cereals_import"], "premature settlement")
    yield from probe.capture_panel(win, "IMPORT_TAX")
    yield from change("market.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("market.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 70
    while "cereals_import_gross" not in win.session.state.tables["sp2_country_resources"]:
        require(time.monotonic() < deadline, "first market did not clear")
        yield
    first = own()
    yield from change("market.pause", "clock.toggle", "ActionSetPaused")
    row = own()
    gross, credit = row["cereals_import_gross"], row["cereals_import"]
    require(gross > 0 and credit > 0 and credit != gross, ("missing credit", gross, credit))
    require(row["cereals_export"] == 0, "unexpected cereal export")
    requested = row["cereals_import_order"]
    require(requested != original["cereals_import_order"], "stale automatic request")
    # The country can refresh its request while the native pause travels to the server.
    net = row["cereals_import_desired"] - row["cereals_export_desired"]
    require(requested == net and row["cereals_export_order"] == 0, ("wrong request", requested, net))
    require((gross, credit) == (first["cereals_import_gross"], first["cereals_import"]), "fill changed")
    require(math.isclose(credit, gross * (1 - c_float(rate).value), rel_tol=0, abs_tol=0.01), ("tax credit", gross, credit, rate))
    yield from probe.wait_control(win, "resources.actual_trade")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    trade, = [w for w in widgets if w["id"] == "resources.actual_trade" and w["present"]]
    expected = f"${-credit / 1e6:.1f}M"
    require(expected == trade["label"], ("wrong actual trade", gross, credit, expected, trade))
    require(win.session.state.globals["sp2_player_country_id"] == 12, "principal changed")
    yield from probe.capture_panel(win, "IMPORT_CREDIT")
    print("IMPORT CREDIT", rate, requested, gross, credit, trade["label"], flush=True)
