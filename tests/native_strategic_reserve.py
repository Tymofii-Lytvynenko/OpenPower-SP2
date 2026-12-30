"""Production, delivery and reserve conversion using a fresh isolated game."""

import time

import polars as pl


def exercise_inventory(probe, win, require, change, check_release):
    session = win.session
    host = win.current_view.ui
    require(session.state.globals["sp2_player_country_id"] == 184, "wrong country")
    initial = session.state.tables["sp2_missiles"]
    own = pl.col("country_id") == 184
    count = initial.filter(own)["quantity"].sum()
    host.open_panel("UNIT_PRODUCTION")
    for button in ("unit_production.category.strategic", "unit_production.design_group.1116"):
        yield from probe.wait_control(win, button)
        yield from probe.dispatch(button)
    quote = yield from probe.delivery_label(win, "unit_production.eta")
    yield from probe.capture_panel(win, "STRATEGIC_ORDER")
    yield from probe.request(win, "unit_production.build", "SP2MilitaryAction")
    queue = session.state.tables["sp2_production_queue"]
    require(queue.select("design_id", "qty_wanted").rows() == [(1116, 1)], queue)
    host.manager.set_visible("UNIT_PRODUCTION", False)
    yield from change("inventory.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("inventory.run", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 140
    while session.state.tables["sp2_production_queue"].height:
        require(time.monotonic() < deadline, "strategic production never completed")
        yield
    yield from change("inventory.pause", "clock.toggle", "ActionSetPaused")
    tables = session.state.tables
    require(initial.equals(tables["sp2_missiles"]), "delivery skipped the reserve")
    unit = tables["sp2_units"].filter(pl.col("owner_id") == 184, pl.col("design_id") == 1116)
    uid = unit["unit_id"].item()
    require(unit["qty"].item() == 1, unit)
    groups = tables["sp2_unit_groups"]
    host.open_panel("UNIT_RESERVES")
    for button in ("unit_reserves.category.strategic", f"unit_reserves.row.{uid}"):
        yield from probe.wait_control(win, button)
        yield from probe.dispatch(button)
    yield from probe.wait_control(win, "unit_reserves.deploy_capital")
    yield from probe.capture_panel(win, "STRATEGIC_RESERVE")
    yield from probe.request(win, "unit_reserves.deploy_capital", "SP2MilitaryAction")
    tables = session.state.tables
    require(uid not in tables["sp2_units"]["unit_id"], "reserve still present")
    require(tables["sp2_unit_groups"].height == groups.height, "unexpected deployment group")
    inventory = tables["sp2_missiles"]
    require(inventory.filter(own)["quantity"].sum() == count + 1, "missing stock")
    require(inventory.select(initial.columns).head(initial.height).equals(initial), "prior inventory changed")
    host.manager.set_visible("UNIT_RESERVES", False)
    host.open_panel("STRATEGIC_WARFARE")
    yield from probe.wait_control(win, "strategic.planner.open")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    values = [w["label"] for w in widgets if w["id"] == "strategic.inventory.quantity" and w["visible"]]
    require(values == [str(count + 1)], values)
    yield from probe.capture_panel(win, "STRATEGIC_STOCK")
    yield from probe.request(win, "inventory.save", "ActionSaveGame", key="f3")
    renderer = win.current_view.renderer
    yield from probe.dispatch("inventory.exit", op="key", key="f10")
    require(win.session is None, "server still attached")
    check_release(renderer)
    yield from probe.select_setup(win, "inventory.select", "quick", checkpoint=True, target="setup.load.quick")
    yield from probe.dispatch("inventory.restore", op="click", target="setup.load_checkpoint")
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield
    loaded = win.session.state
    require(loaded.time.is_paused and loaded.globals["sp2_player_country_id"] == 184, "invalid restore")
    for table in ("sp2_missiles", "sp2_units", "sp2_unit_groups", "sp2_countries", "sp2_production_queue"):
        require(tables[table].equals(loaded.tables[table]), "inventory restore changed " + table)
    print("STRATEGIC RESERVE", quote, "unit", uid, "inventory", count, count + 1, flush=True)
