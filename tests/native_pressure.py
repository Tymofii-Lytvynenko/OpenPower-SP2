"""Real third-party sponsorship and withdrawal from an installed access offer."""

import polars as pl
from native_treaty_text import verify_members, verify_text


def _shares(state):
    prices = state.tables["sp2_unit_designs"].select("design_id", "cost")
    units = state.tables["sp2_units"].filter(pl.col("qty") > 0)
    priced = units.join(prices, on="design_id", validate="m:1")
    assert priced.height == units.height
    values = priced.group_by("owner_id").agg((pl.col("qty") * pl.col("cost")).sum().alias("value"))
    total = max(1.0, values["value"].sum())
    return {country: amount / total for country, amount in values.iter_rows()}


def _visible(win, require, ids, shares):
    labels = {
        w["id"]: w["label"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if w["visible"] and w["present"]
    }
    total = labels["treaties.details.pressure.value"]
    require(total == f"{sum(shares[cid] for cid in ids):.1%}", ("pressure total", ids, total))
    codes = win.session.state.globals["sp2_country_labels"]
    for cid in ids:
        key = f"treaties.pressure.{cid}"
        require(labels[key + ".code"] == codes[str(cid)].rsplit("(", 1)[-1].rstrip(")"), key)
        require(labels[key + ".value"] == f"{shares[cid]:.1%}", ("pressure share", cid))
    require(sum(key.startswith("treaties.pressure.") and key.endswith(".code") for key in labels) == len(ids),
            "stale pressure row")
    eligible = [value for key, value in labels.items() if key.startswith("treaties.eligible.")]
    require(len(eligible) >= 5 and eligible == sorted(eligible), ("eligible order", eligible))
    print("PRESSURE", ids, total, "eligible in view", len(eligible), flush=True)


def _read_eligible(probe, win, require):
    def displayed():
        widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        return [
            (w["id"], w["label"]) for w in widgets
            if w["visible"] and w["present"] and w["id"].startswith("treaties.eligible.")
        ]

    regions = win.imgui._ui_bridge.telemetry.to_dict()["regions"]
    panel, = [
        r["rect"] for r in regions if r["visible"] and r["id"].endswith("/frmEligibleCountries/lstEligibleCountries")
    ]
    first = displayed()
    x = round(panel["x"] + panel["width"] - 8)
    top = round(panel["y"]) + 5
    bottom = round(panel["y"] + panel["height"]) - 3
    yield from probe.dispatch(
        "pressure.eligible.end", op="pointer_drag", start={"x": x, "y": top},
        end={"x": x, "y": bottom}, steps=7,
    )
    for _ in range(5):
        yield
    last = displayed()
    require(last and first[-1][1] < last[0][1], ("scroll did not reach a later page", first, last))
    yield from probe.capture_panel(win, "PRESSURE_LAST")
    print("ELIGIBLE", first[0], last[-1], flush=True)


def exercise_pressure(probe, win, require, load, leave, treaties):
    yield from load("invitation", "pressure")
    print("DISPLAY", win.get_size(), win.get_framebuffer_size(), win.get_pixel_ratio(), flush=True)
    original = treaties().clone()
    row, = [r for r in original.iter_rows(named=True) if r["side_b_pending"] == [142] and r["treaty_type"] == 2]
    ident = row["treaty_id"]
    require(row["side_a_active"] == [181] and row["pressure_members"] == [32, 87], "incorrect fixture")
    shares = _shares(win.session.state)

    def check(ids):
        current = treaties()
        require(current.drop("pressure_members").equals(original.drop("pressure_members")), "membership changed")
        require(current.filter(pl.col("treaty_id") != ident).equals(original.filter(pl.col("treaty_id") != ident)),
                "changed unrelated treaty")
        require(current.filter(pl.col("treaty_id") == ident)["pressure_members"].item().to_list() == ids, ids)
        _visible(win, require, ids, shares)

    for collective, expected, name in (([32, 87], [32, 87, 184], "SPONSOR"), ([32, 87, 184], [32, 87], "WITHDRAW")):
        before = len(win.session.state.journal.command_results)
        yield from probe.dispatch("hud.panel.pol")
        yield from probe.wait_control(win, "politics.open_treaties")
        yield from probe.dispatch("politics.open_treaties")
        target = f"treaties.pending.{ident}"
        yield from probe.wait_control(win, target)
        yield from probe.dispatch(target)
        yield from probe.wait_control(win, "treaties.view_selected")
        yield from probe.dispatch("treaties.view_selected")
        yield from probe.wait_control(win, "treaties.details.sponsor")
        verify_text(win, require, 2, details=True)
        verify_members(win, require, [("a", 181, "active"), ("b", 142, "pending")], details=True)
        check(collective)
        if name == "SPONSOR":
            yield from _read_eligible(probe, win, require)
        require(len(win.session.state.journal.command_results) == before, "inspection submitted a command")
        yield from probe.request(win, "treaties.details.sponsor", "SP2DiplomaticAction")
        for _ in range(5):
            yield
        require(len(win.session.state.journal.command_results) == before + 1, "duplicate pressure action")
        check(expected)
        yield from probe.capture_panel(win, "PRESSURE_" + name)
        yield from probe.dispatch("treaties.details.close")
        saved = treaties().clone()
        yield from probe.request(win, name + ".save", "ActionSaveGame", key="f3")
        yield from leave(name)
        yield from load("quick", name)
        require(treaties().equals(saved), "sponsorship changed on reload")
    require(treaties().equals(original), "withdrawal did not restore the original treaty")
