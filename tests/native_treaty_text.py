"""Exercise descriptions in the original proposal and treaty details frame."""


def verify_text(win, require, kind, *, details=False):
    key = "treaties.details.description" if details else "treaty.proposal.result"
    catalog = win.session.state.globals["sp2_treaty_descriptions"]
    text = catalog[str(kind)]
    snapshot = win.imgui._ui_bridge.telemetry.to_dict()
    lists = {
        region["id"][-1]: round(region["rect"]["width"])
        for region in snapshot["regions"]
        if region["visible"] and region["id"].endswith(("/frmMain/lstCountriesA", "/frmMain/lstCountriesB"))
    }
    dual = kind in {1, 2, 8, 9, 10, 12, 16, 18, 19}
    require(lists == ({"A": 141, "B": 140} if dual else {"A": 283}), ("side widths", kind, lists))
    prefix = "treaties.details." if details else "treaty.proposal."
    titles = [
        w["label"] for w in snapshot["widgets"]
        if w["id"].startswith(prefix + "side_") and w["id"].endswith(".label") and w["visible"]
    ]
    require(len(titles) == (2 if dual else 0), ("side titles", kind, titles))
    require(all(label and not label.endswith(("...", "…")) for label in titles), ("clipped", kind, titles))
    panels = [
        region["rect"] for region in snapshot["regions"]
        if region["id"].startswith(key + ".viewport/") and region["visible"]
    ]
    labels = [
        widget for widget in snapshot["widgets"]
        if widget["id"] == key and widget["visible"] and widget["present"]
    ]
    require(len(panels) == len(labels) == 1, ("missing treaty text", key, kind, panels, len(labels)))
    widget = labels[0]
    require(text and widget["label"].endswith(text), ("wrong description", kind, len(widget["label"])))
    rect = widget["rect"]
    viewport = panels[0]
    print("TREATY TEXT", kind, key, len(text), lists, rect, viewport, flush=True)
    return rect, viewport


def verify_members(win, require, sides, *, details=False):
    prefix = "treaties.details." if details else "treaty.proposal."
    widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
    labels = {w["id"]: w["label"] for w in widgets if w["visible"] and w["present"]}
    for side, cid, status in sides:
        key = f"{prefix}side_{side}.{cid}"
        name = win.session.state.globals["sp2_country_labels"][str(cid)]
        require(labels.get(key + ".code") == name.rsplit("(", 1)[-1].rstrip(")"), ("code", key))
        if status:
            require(labels.get(key + ".status") == status, ("status", key, status))


def sweep_descriptions(probe, win, require):
    before = len(win.session.state.journal.command_results)
    for kind in (7, 8, 13, 14, 15, 0, 2, 10, 11, 12, 17, 1, 9, 16, 19, 18):
        yield from probe.dispatch("treaty.proposal.type")
        yield from probe.dispatch("type.next", op="key", key="down_arrow")
        yield from probe.dispatch("type.choose", op="key", key="enter")
        for _ in range(4):
            yield
        rect, panel = verify_text(win, require, kind)
        require(abs(rect["y"] - panel["y"]) < 6, ("previous description scroll", kind))
        if kind == 8:
            yield from probe.capture_panel(win, "TREATY_AID")
            x = round(panel["x"] + panel["width"] - 8)
            y = round(panel["y"])
            yield from probe.dispatch(
                "treaty.read", op="pointer_drag", start={"x": x, "y": y + 9},
                end={"x": x, "y": y + round(panel["height"]) - 4}, steps=5,
            )
            for _ in range(5):
                yield
            end, _ = verify_text(win, require, kind)
            require(end["y"] < rect["y"], ("description did not scroll", rect, end))
            require(end["y"] + end["height"] <= y + panel["height"] + 1, "last line clipped")
            yield from probe.capture_panel(win, "TREATY_AID_END")
    require(len(win.session.state.journal.command_results) == before, "reading text submitted a treaty")
    yield from probe.dispatch("treaty.proposal.cancel")
