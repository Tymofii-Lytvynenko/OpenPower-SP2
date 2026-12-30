"""Exercise the full day-zero US roster through the native input bridge."""

from time import monotonic
from unittest.mock import patch

import polars as pl


def double_click_interval(key, releases):
    if [hit for hit, _ in releases] != [key, key]:
        raise AssertionError(("row hit", key, releases))
    interval = releases[1][1] - releases[0][1]
    if not 0 <= interval < 0.4:
        raise AssertionError(("input outside double-click interval", key, interval))
    return interval


def exercise_roster(probe, win, require):
    from src.client.ui.core.template_widgets import TemplateWidgets, imgui

    state = win.session.state
    before = len(state.journal.command_results)
    owner = state.globals["sp2_player_country_id"]
    units = state.tables["sp2_units"].filter(pl.col("owner_id") == owner)
    expected = set(units["unit_id"])
    listed = expected.intersection(state.tables["sp2_selling_units"]["unit_id"])
    require(owner == 184 and len(expected) > 300 and listed, (owner, len(expected)))
    prefix = "unit_list.view_design."
    designs = {
        uid: (name, kind) for uid, name, kind in units.join(
            state.tables["sp2_unit_designs"].select("design_id", "name", "display_type_id"),
            on="design_id", validate="m:1",
        ).select("unit_id", "name", "display_type_id").iter_rows()
    }
    require(designs.keys() == expected, "missing roster design")
    measured = set()
    problems = set()
    original = TemplateWidgets.text_at
    button = TemplateWidgets.button_at
    releases = []

    def track(slots, slot, label, test_id, **kwargs):
        clicked = button(slots, slot, label, test_id, **kwargs)
        if clicked and test_id.startswith(prefix):
            releases.append((test_id, monotonic()))
        return clicked

    draw = imgui.text_colored
    rendered = None

    def capture(color, text, *args, **kwargs):
        nonlocal rendered
        rendered = text
        return draw(color, text, *args, **kwargs)

    def observe(slots, slot, value, **kwargs):
        original(slots, slot, value, **kwargs)
        if slots.root != "frmUnitListItem":
            return
        # A label fitted to its template slot can still be under the native scrollbar.
        right = imgui.get_item_rect_max().x
        limit = imgui.get_window_draw_list().get_clip_rect_max().x
        if right > limit:
            problems.add((slot, value, right, limit))
        measured.add((slot, value))
        if value != rendered:
            problems.add((slot, value, rendered))

    def visible():
        return [w for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
                if w["present"] and w["visible"]]

    inspected = set()
    intervals = []

    def inspect(uid):
        name, kind = designs[uid]
        key = prefix + str(uid)
        rect = yield from probe.wait_control(win, key)
        releases.clear()
        probe.audit.start({"op": "double_click", "target": key})
        # Two separate bridge commands insert idle frames between releases.
        # Let ImGui drain one real gesture in its normal event queue instead.
        with win.imgui.scripted_input():
            io = win.imgui.io
            io.add_mouse_pos_event(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
            for _ in range(2):
                io.add_mouse_button_event(0, True)
                io.add_mouse_button_event(0, False)
        deadline = monotonic() + 5
        while len(releases) < 2 and monotonic() < deadline:
            yield
        interval = double_click_interval(key, releases)
        intervals.append(interval)
        probe.audit.delivered()
        yield
        selected = next(w["label"] for w in visible() if w["id"] == "unit_list.selected")
        require(selected.startswith(f"#{uid} "), (selected, uid))
        opened = win.current_view.ui.manager.is_visible("UNIT_DESIGN")
        require(opened == (kind != 1), ("unexpected design visibility", uid, kind, opened, interval))
        if opened:
            shown = next(w["label"] for w in visible() if w["id"] == "unit_design.detail.selected")
            require(shown == name, ("wrong design", uid, shown, name))
            yield from probe.dispatch("unit_design.panel.close")
            yield
            require(not win.current_view.ui.manager.is_visible("UNIT_DESIGN"), "design still open")
        inspected.add(uid)

    seen = set()
    with (
        patch.object(TemplateWidgets, "text_at", observe),
        patch.object(TemplateWidgets, "button_at", track),
        patch.object(imgui, "text_colored", capture),
    ):
        yield from probe.dispatch("list.country", op="key", key="l")
        yield from probe.wait_control(win, "unit_list.sort.qty")
        yield from probe.capture_panel(win, "ROSTER_FIRST")
        for page in range(len(expected)):
            rows = sorted((w for w in visible() if w["id"].startswith(prefix)), key=lambda w: w["rect"]["y"])
            require(len(rows) > 2, ("missing roster", page))
            # Edge rows can be partially clipped. Count them only at the two ends.
            page_ids = [int(w["id"].removeprefix(prefix)) for w in rows]
            require(set(page_ids) <= expected, page_ids)
            if probe.audit:
                candidates = [uid for uid in page_ids[1:-1] if uid not in seen]
                for personnel in (True, False):
                    matches = [uid for uid in candidates if (designs[uid][1] == 1) == personnel]
                    if matches:
                        yield from inspect(matches[len(matches) // 2])
            previous = len(seen)
            seen.update(page_ids[1:-1])
            if page == 0:
                seen.add(page_ids[0])
            if expected - seen == {page_ids[-1]}:
                seen.add(page_ids[-1])
                break
            require(len(seen) > previous, ("scroll stalled", page, len(seen), page_ids))
            yield from probe.dispatch(
                f"roster.page.{page}", op="scroll", target=rows[len(rows) // 2]["id"], amount=-3,
            )
            for _ in range(3):
                yield
        require(seen == expected, ("missing units", expected - seen))
        require(any(sample[0] == "picSell" for sample in measured), "sale badge absent")
        require(not problems, ("clipped cells", list(problems)[:8]))
        yield from probe.dispatch(rows[-1]["id"])
        yield from probe.wait_control(win, "unit_list.disband")
        selected = next(w["label"] for w in visible() if w["id"] == "unit_list.selected")
        require(selected.startswith(f"#{page_ids[-1]} "), (selected, page_ids[-1]))
        yield from probe.capture_panel(win, "ROSTER_LAST")
        yield from probe.dispatch("unit_list.panel.close")
    require(len(win.session.state.journal.command_results) == before, "roster inspection issued orders")
    if probe.audit:
        require({designs[uid][1] == 1 for uid in inspected} == {True, False}, "missing roster branch")
        print("ROSTER DESIGNS", len(inspected), "across", page + 1, "pages", "max seconds", max(intervals))
    print("ROSTER", owner, len(seen), "units", len(listed), "listed", len(measured), "samples", selected)
