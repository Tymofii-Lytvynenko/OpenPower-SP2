"""Native player design, confirmation, selection and production from a fresh game."""



def exercise_design(probe, win, require):
    key = "unit_design.create."
    before = win.session.state.tables["sp2_unit_designs"]
    receipts = len(win.session.state.journal.command_results)
    yield from probe.dispatch("hud.panel.mil")
    for target in ("military.open_design", key + "open", key + "cancel", key + "open"):
        yield from probe.wait_control(win, target)
        yield from probe.dispatch(target)
    yield from probe.wait_control(win, key + "name")
    yield from probe.capture_panel(win, "DESIGN_EMPTY")
    yield from probe.dispatch("enter.name", op="input", target=key + "name", value="Andes 01")
    for field in ("speed_and_maneuverability", "sensors", "gun_range", "gun_precision", "gun_damage", "armor"):
        yield from probe.wait_control(win, key + field)
        yield from probe.dispatch(key + field)
    yield from probe.wait_control(win, key + "confirm")
    labels = {
        w["id"]: w["label"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if w["present"] and w["visible"] and w["id"].startswith(key)
    }
    require(labels[key + "cost"] == "$1,101,500", labels)
    require(labels[key + "armor.level"] == "2/2", labels)
    yield from probe.capture_panel(win, "DESIGN_READY")
    require(len(win.session.state.journal.command_results) == receipts, "draft changed the simulation")
    yield from probe.request(win, key + "confirm", "SP2MilitaryAction")
    yield from probe.wait_control(win, key + "open")
    catalogue = win.session.state.tables["sp2_unit_designs"]
    require(catalogue.height == before.height + 1, "duplicate or missing design")
    new = catalogue.join(before, on="design_id", how="anti").row(0, named=True)
    require((new["designer_id"], new["unit_type_id"], new["name"]) == (7, 2, "Andes 01"), new)
    require(new["cost"] == 1_101_500 and new["armor"] == 2, new)
    yield from probe.capture_panel(win, "DESIGN_REGISTERED")
    yield from probe.dispatch("unit_design.panel.close")
    yield from probe.wait_control(win, "military.open_production")
    yield from probe.dispatch("military.open_production")
    yield from probe.wait_control(win, "unit_production.build")
    yield from probe.capture_panel(win, "DESIGN_PRODUCTION")
    yield from probe.request(win, "unit_production.build", "SP2MilitaryAction")
    queue = win.session.state.tables["sp2_production_queue"]
    require(queue["design_id"].to_list() == [new["design_id"]], queue)
    require(len(win.session.state.journal.command_results) == receipts + 2, "unexpected extra request")
    print("PLAYER DESIGN", new, flush=True)
