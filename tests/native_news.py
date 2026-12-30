"""Exercise the original Event_Log rows, filters and btnGoto through native input."""

import math

import polars as pl


def inspect_report(probe, win, require, key, category, prefix, lon, lat):
    state = win.session.state
    actor = state.globals["sp2_player_country_id"]
    count = len(state.journal.command_results)
    toggle = "news.filter." + category
    group = ".".join(key.split(".")[:3]) + "."
    view = win.current_view
    selected = view.selected_territory_id
    yield from probe.dispatch("hud.news")
    yield from probe.wait_control(win, key)
    if prefix == "LAWS":
        yield from probe.wait_control(win, "news.item.constitution.2")
        yield from probe.capture_panel(win, "LAWS_FEED")
    yield from probe.dispatch(toggle)
    yield from probe.wait_control(win, toggle)
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    require(not any(w["id"].startswith(group) and w["visible"] for w in widgets), "category filter")
    yield from probe.dispatch(toggle)
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.wait_control(win, "news.goto")
    yield from probe.capture_panel(win, prefix + "_NEWS")
    yield from probe.dispatch("news.goto")
    yield from probe.wait_control(win, "hud.clock")
    camera = view.renderer.camera
    require(math.isclose(camera.pitch, math.radians(lat), abs_tol=1e-6), (camera.pitch, lat))
    require(abs(math.remainder(math.degrees(camera.yaw) + 270 + lon, 360)) < 1e-4, (camera.yaw, lon))
    require(view.selected_territory_id == selected, "news changed selection")
    require(win.session.state.globals["sp2_player_country_id"] == actor, "news changed principal")
    yield from probe.dispatch("hud.news")
    yield from probe.wait_control(win, "hud.clock")
    yield from probe.capture_panel(win, prefix + "_LOCATION")
    require(len(win.session.state.journal.command_results) == count, "news issued a command")


def exercise_constitution(probe, win, require):
    state = win.session.state
    require(state.globals["sp2_player_country_id"] == 2 and state.time.is_paused, "Albania at setup")
    cities = state.tables["sp2_cities"]
    source = cities.filter(pl.col("id") == 1357).select("longitude", "latitude").row(0)
    before = len(state.journal.command_results)
    yield from probe.dispatch("hud.panel.pol")
    yield from probe.wait_control(win, "politics.open_constitution")
    yield from probe.dispatch("politics.open_constitution")
    combo = yield from probe.wait_control(win, "constitutional_form.capital")
    yield from probe.dispatch("constitutional_form.capital")
    for _ in range(4):
        yield
    yield from probe.capture_panel(win, "CAPITAL_CHOICES")
    # Native ImGui combo options are outside bridge telemetry.
    first = {"x": round(combo["x"] + combo["width"] / 3),
             "y": round(combo["y"] + 2.25 * combo["height"])}
    yield from probe.dispatch("choose.capital", op="pointer_drag", start=first, end=first, steps=1)
    yield from probe.wait_control(win, "constitutional_form.martial_law")
    yield from probe.capture_panel(win, "CAPITAL_SELECTED")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    initial = [w["label"] for w in widgets if w["id"] == "constitutional_form.martial_law"]
    require(initial == ["Declare martial law"], initial)
    yield from probe.dispatch("constitutional_form.martial_law")
    yield from probe.wait_control(win, "constitutional_form.apply")
    yield from probe.capture_panel(win, "CAPITAL_DRAFT")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    draft = [w["label"] for w in widgets if w["id"] == "constitutional_form.martial_law"]
    require(draft == ["Lift martial law"], draft)
    require(len(win.session.state.journal.command_results) == before, "draft dispatched early")
    yield from probe.request(win, "constitutional_form.apply", "CapitalAction")
    events = win.session.state.globals["sp2_political_events"]
    require([e["kind"] for e in events] == ["martial_on", "capital"], events)
    target = events[1]["capital"]
    require(target in (3343, 3344) and events[1]["previous"] == 1357, events)
    point = cities.filter(pl.col("id") == target).select("longitude", "latitude").row(0)
    require([tuple(e["position"]) for e in events] == [source, point], events)
    yield from probe.wait_control(win, "constitutional_form.martial_law")
    yield from probe.dispatch("lift", op="click", target="constitutional_form.martial_law")
    yield from probe.wait_control(win, "constitutional_form.apply")
    yield from probe.request(win, "confirm.lift", "DomesticAction", target="constitutional_form.apply")
    events = win.session.state.globals["sp2_political_events"]
    require(len(events) == 3 and events[-1]["kind"] == "martial_off", events)
    row = win.session.state.tables["sp2_countries"].filter(pl.col("id") == 2)
    require(row["capital_id"].item() == target and row["martial_law"].item() is False, "policy state")
    yield from probe.request(win, "constitution.save", "ActionSaveGame", key="f3")
    yield from probe.dispatch("constitution.exit", op="click", target="menu.return")
    yield from probe.select_setup(win, "setup.load.quick", "quick", checkpoint=True)
    yield from probe.dispatch("setup.load_checkpoint")
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield from probe.wait_control(win, "hud.news")
    state = win.session.state
    require(state.time.is_paused and state.globals["sp2_political_events"] == events, "news restore")
    require(state.tables["sp2_countries"].filter(pl.col("id") == 2).equals(row), "policy restore")
    receipts = [r for r in state.journal.command_results if r["action_type"] in ("CapitalAction", "DomesticAction")]
    require([r["action_type"] for r in receipts] == ["CapitalAction", "DomesticAction"], receipts)
    yield from probe.dispatch("hud.mail")
    for receipt in receipts:
        yield from probe.wait_control(win, f"mail.item.command.{receipt['command_id']}.view")
    yield from probe.capture_panel(win, "CONSTITUTION_MAIL")
    yield from probe.dispatch("hud.mail")
    yield from probe.dispatch("hud.news")
    yield from probe.wait_control(win, "news.item.constitution.3")
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    visible = [w["id"] for w in widgets if w["id"].startswith("news.item.") and w["visible"]]
    require(visible == [f"news.item.constitution.{i}" for i in (3, 2, 1)], visible)
    yield from probe.dispatch("hud.news")
    for sequence, location in ((1, source), (2, point), (3, point)):
        yield from inspect_report(
            probe, win, require, f"news.item.constitution.{sequence}", "political",
            f"CONSTITUTION_{sequence}", *location,
        )
    print("CONSTITUTION", events, flush=True)


def select_law_option(probe, win, key, direction):
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.dispatch(key + ".choose", op="key", key=direction + "_arrow")
    yield from probe.dispatch(key + ".confirm", op="key", key="enter")


def select_official_language(probe, win):
    key = "identity.1.language.2.status"
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.capture_panel(win, "LANGUAGE_STATUS")
    yield from probe.dispatch(key + ".illegal", op="key", key="down_arrow")
    yield from probe.dispatch(key + ".official", op="key", key="down_arrow")
    yield from probe.dispatch(key + ".select", op="key", key="enter")


def exercise_laws(probe, win, require):
    def country():
        return win.session.state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)

    before = country()
    yield from probe.dispatch("hud.panel.pol")
    yield from probe.dispatch("politics.open_laws")
    yield from select_law_option(probe, win, "laws.value.women_suffrage", "down")
    yield from select_official_language(probe, win)
    yield from probe.wait_control(win, "laws.apply")
    require(country() == before, "law draft escaped")
    yield from probe.request(win, "laws", "InternalLawsAction", target="laws.apply")
    after = country()
    require(2 in after["official_language_ids"], "language status")
    require(after["internal_laws"][2] != before["internal_laws"][2], "suffrage")
    events = win.session.state.globals["sp2_political_events"]
    require([e["field"] for e in events] == ["language", "women_suffrage"], events)
    yield from probe.request(win, "laws.save", "ActionSaveGame", key="f3")
    yield from probe.dispatch("laws.exit", op="click", target="menu.return")
    yield from probe.select_setup(win, "setup.load.quick", "quick", checkpoint=True)
    yield from probe.dispatch("setup.load_checkpoint")
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield from probe.wait_control(win, "hud.news")
    require(win.session.state.time.is_paused and country() == after, "law restore")
    require(win.session.state.globals["sp2_political_events"] == events, "policy history restore")
    yield from inspect_report(probe, win, require, "news.item.constitution.1", "political", "LAWS", *events[0]["position"])


def exercise_party(probe, win, require):
    from struct import pack, unpack

    def single(value):
        return unpack("<f", pack("<f", value))[0]

    state = win.session.state
    require(state.globals["sp2_player_country_id"] == 2 and state.time.is_paused, "Albania at setup")
    actor = pl.col("id") == 2
    country = state.tables["sp2_countries"].filter(actor)
    original = state.tables["sp2_parties"]
    match = (pl.col("country_id") == 2) & (pl.col("party_id") == 3)
    share = original.filter(match)["percentage"].item()
    yield from probe.dispatch("hud.panel.pol")
    yield from probe.dispatch("politics.open_laws")
    for sign, status, kind in ((-1, 2, "party_banned"), (1, 1, "party_legal")):
        previous = win.session.state.tables["sp2_parties"]
        key = "laws.party.3.status"
        yield from select_law_option(probe, win, key, "down" if status == 2 else "up")
        yield from probe.wait_control(win, "laws.apply")
        require(win.session.state.tables["sp2_parties"].equals(previous), "status escaped draft")
        require(win.session.state.tables["sp2_countries"].filter(actor).equals(country), "ratings escaped draft")
        yield from probe.request(win, kind, "InternalLawsAction", target="laws.apply")
        state = win.session.state
        require(state.tables["sp2_parties"].filter(match)["status"].item() == status, kind)
        current = state.tables["sp2_countries"].filter(actor)
        for field in ("gvt_approval", "gvt_stability"):
            value = single(single(country[field].item()) * single(1 + sign * share * 0.5))
            require(current[field].item() == min(1.0, value), (kind, field))
        country = current
        events = state.globals["sp2_political_events"]
        require(events[-1]["kind"] == kind and events[-1]["party"] == 3, events)
        yield from probe.capture_panel(win, kind.upper())
    require(state.tables["sp2_parties"].equals(original), "party roster changed")
    yield from probe.request(win, "party.save", "ActionSaveGame", key="f3")
    yield from probe.dispatch("party.exit", op="click", target="menu.return")
    yield from probe.select_setup(win, "setup.load.quick", "quick", checkpoint=True)
    yield from probe.dispatch("setup.load_checkpoint")
    while type(win.current_view).__name__ != "ModuleView":
        yield
    yield from probe.wait_control(win, "hud.news")
    state = win.session.state
    require(state.time.is_paused and state.globals["sp2_political_events"] == events, "party history restore")
    require(state.tables["sp2_countries"].filter(actor).equals(country), "party ratings restore")
    require(state.tables["sp2_parties"].equals(original), "party status restore")
    yield from inspect_report(probe, win, require, "news.item.constitution.2", "political", "PARTY", *events[-1]["position"])


def exercise_election(probe, win, require):
    state = win.session.state
    history = state.tables["sp2_election_history"]
    row = history.sort("simulation_day").row(-1, named=True)
    country = row["country_id"]
    require(country != state.globals["sp2_player_country_id"], "expected a foreign election")
    key = f"news.item.election.{country}.{row['simulation_day']}"
    party = state.tables["sp2_parties"].filter(
        pl.col("country_id") == country, pl.col("party_id") == row["resulting_leader"],
    )
    require(row["winner_name_id"] == party["name_id"].item(), "wrong party")
    title = state.globals["sp2_party_labels"][str(row["winner_name_id"])]
    capital_id = state.tables["sp2_countries"].filter(pl.col("id") == country)["capital_id"].item()
    city = state.tables["sp2_cities"].filter(pl.col("id") == capital_id)
    lon, lat = city.select("longitude", "latitude").row(0)
    require((row["capital_longitude"], row["capital_latitude"]) == (lon, lat), "incorrect capital")
    yield from inspect_report(probe, win, require, key, "political", "ELECTION", lon, lat)
    require(history.equals(win.session.state.tables["sp2_election_history"]), "election records changed")
    print("PUBLIC ELECTION", country, title, flush=True)
