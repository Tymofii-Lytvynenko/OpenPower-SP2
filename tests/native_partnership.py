"""Follow Quick Treaty replies through Mail and the original production controls."""

import time


def exercise_partnership(probe, win, change, point, actor, other, require, *, weapons=False):
    kind = 11 if weapons else 15
    label = "WEAPONS" if weapons else "RESEARCH"
    option = f"map.treaty.{kind}"
    state = win.session.state
    before = len(state.journal.command_results)
    if not weapons:
        ranks = dict(state.tables["sp2_countries"].select("id", "economic_rank").iter_rows())
        require(ranks[other] < ranks[actor], (actor, other, ranks[other]))
    yield from probe.dispatch(
        f"{label.lower()}.context",
        op="pointer_drag",
        start=point,
        end=point,
        steps=1,
        button="right",
    )
    yield from probe.wait_control(win, "map.treaty")
    yield from probe.dispatch("map.treaty")
    yield from probe.wait_control(win, option)
    yield from probe.capture_panel(win, f"{label}_MENU")
    yield from probe.dispatch(option)
    yield from probe.wait_control(win, "treaty.proposal.submit")
    require(
        len(win.session.state.journal.command_results) == before, "unsigned proposal"
    )
    yield from probe.capture_panel(win, f"{label}_DRAFT")
    yield from probe.request(win, "treaty.proposal.submit", "SP2DiplomaticAction")
    row = win.session.state.tables["sp2_treaties"].sort("treaty_id").row(-1, named=True)
    require(row["treaty_type"] == kind and not row["is_active"], row)
    require(row["side_a_active"] == [actor] and row["side_a_pending"] == [other], row)
    yield from probe.dispatch("treaty.proposal.cancel")
    yield from change("partnership.fast", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("partnership.resume", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 30
    while True:
        require(time.monotonic() < deadline, f"No {label} reply")
        history = win.session.state.tables.get("sp2_response_history")
        if history is not None:
            selected = history.filter(
                (history["kind"] == "treaty")
                & (history["proposal_id"] == row["treaty_id"])
            )
            if selected.height:
                break
        yield
    yield from change("partnership.pause", "clock.toggle", "ActionSetPaused")
    require(selected.height == 1, selected.height)
    reply = selected.row(0, named=True)
    require(reply["responder_country"] == other and reply["outcome"] == "reject", reply)
    require(
        reply["refusal"] in (("upkeep",) if weapons else ("rank", "upkeep"))
        and reply["proposal_name"] == row["name"],
        reply,
    )
    count = len(win.session.state.journal.command_results)
    yield from probe.dispatch("hud.mail")
    key = f"mail.item.response.{reply['sequence']}.view"
    yield from probe.wait_control(win, key)
    yield from probe.capture_panel(win, f"{label}_MAIL")
    yield from probe.dispatch("partnership.read", op="click", target=key)
    yield from probe.wait_control(win, "generic_message.ok")
    yield from probe.capture_panel(win, f"{label}_REPLY")
    yield from probe.dispatch("generic_message.ok")
    require(
        len(win.session.state.journal.command_results) == count,
        "Reading sent another command",
    )
    print(label, "REPLY", reply, flush=True)


def exercise_supplier(probe, win, change, require):
    import polars as pl

    def balances():
        return dict(win.session.state.tables["sp2_countries"].select("id", "available_money").rows())

    def delivered():
        units = win.session.state.tables["sp2_units"]
        return units.filter(
            (pl.col("unit_id") > previous) & (pl.col("owner_id") == 184) & (pl.col("design_id") == 157)
        )

    initial = win.session.state
    require(initial.globals["sp2_player_country_id"] == 184, "unexpected buyer")
    ident, = initial.globals["sp2_player_proposals"]
    previous = initial.tables["sp2_units"]["unit_id"].max()
    yield from change("supplier.speed", "clock.speed.5", "ActionSetGameSpeed")
    yield from change("supplier.run", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 45
    while True:
        require(time.monotonic() < deadline, "No Canadian response")
        history = win.session.state.tables.get("sp2_response_history")
        if history is not None and ident in history["proposal_id"]:
            break
        yield
    yield from change("supplier.pause", "clock.toggle", "ActionSetPaused")
    reply = history.filter(pl.col("proposal_id") == ident)
    require(reply.select("responder_country", "outcome").rows() == [(32, "accept")], reply)
    treaty = win.session.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)
    require(treaty["is_active"].item() and set(treaty["side_a_active"].item()) == {32, 184}, treaty)
    print("SUPPLIER ACCEPTED", ident, flush=True)
    yield from probe.dispatch("hud.panel.mil")
    yield from probe.wait_control(win, "military.open_production")
    yield from probe.dispatch("military.open_production")
    yield from probe.wait_control(win, "unit_production.capacity")
    combo = yield from probe.wait_control(win, "unit_production.builder")
    yield from probe.dispatch("unit_production.builder")
    yield from probe.capture_panel(win, "SUPPLIERS")
    point = {"x": round(combo["x"] + combo["width"] / 3),
             "y": round(combo["y"] + 4.25 * combo["height"])}
    yield from probe.dispatch("select.canada", op="pointer_drag", start=point, end=point, steps=1)
    design = "unit_production.design_group.157"
    yield from probe.wait_control(win, design)
    yield from probe.dispatch(design)
    yield from probe.capture_panel(win, "CANADIAN_QUOTE")
    expected = balances()
    yield from probe.request(win, "unit_production.build", "SP2MilitaryAction")
    expected[184] -= 8375000
    expected[32] += 1675000
    require(expected == balances(), "Canadian order settlement")
    queue = win.session.state.tables["sp2_production_queue"]
    require(queue.select("builder_country_id", "destination_country_id", "design_id",
                         "priority", "production_speed").rows() == [(32, 184, 157, 3, 0)], queue)
    yield from probe.capture_panel(win, "CANADIAN_ORDER")
    yield from change("delivery.run", "clock.toggle", "ActionSetPaused")
    deadline = time.monotonic() + 150
    while delivered().is_empty():
        require(time.monotonic() < deadline, "No delivery to buyer")
        yield
    yield from change("delivery.pause", "clock.toggle", "ActionSetPaused")
    require(win.session.state.tables["sp2_production_queue"].is_empty(), "Uncleared order")
    require(delivered()["qty"].to_list() == [1], delivered())
    yield from probe.wait_control(win, "unit_production.capacity")
    yield from probe.capture_panel(win, "CANADIAN_DELIVERY")
    print("SUPPLIER DELIVERY", delivered().select("unit_id", "group_id", "qty").rows(), flush=True)
