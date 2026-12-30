"""Native cash entry, review and withdrawal through the bilateral trade windows."""

from time import monotonic

import polars as pl


def _check_totals(win, require, status, requested="$87.7M", offer=None):
    labels = {
        w["id"]: w["label"] for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if w["visible"] and w["present"]
    }
    for key, value in (("trade.balance.offered", "$-123.5M"), ("trade.balance.requested", requested),
                       ("trade.balance", status)):
        require(labels.get(key) == value, (key, labels.get(key)))
    if offer is not None:
        for side, amount in (("A", "give_cash"), ("B", "request_cash")):
            key = f"trade.deal.{offer['offer_id']}.{side}.cash"
            require(labels.get(key) == f"${offer[amount]:,.0f}", (key, labels.get(key)))


def _cash_hold(probe, win, require):
    def displayed():
        widgets = win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        label = next(
            w["label"] for w in widgets if w["id"] == "trade.offer.cash_amount" and w["present"]
        )
        return int(label.removeprefix("$").replace(",", ""))

    yield from probe.dispatch("hold.seed", op="input", target="trade.offer.cash", value="7")
    target = "trade.offer.cash.up"
    rect = yield from probe.wait_control(win, target)
    require(displayed() == 7, "missing hold seed")
    if probe.audit:
        probe.audit.start({"op": "hold", "target": target})
    io = win.imgui.io
    with win.imgui.scripted_input():
        io.add_mouse_pos_event(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
        io.add_mouse_button_event(0, True)
    try:
        deadline = monotonic() + 8
        while displayed() < 21_000_007:
            require(monotonic() < deadline, ("cash hold did not repeat", displayed()))
            yield
        require(displayed() % 1_000_000 == 7, "hold rounded whole dollars")
    finally:
        with win.imgui.scripted_input():
            io.add_mouse_button_event(0, False)
    yield
    settled = displayed()
    for _ in range(5):
        yield
    require(displayed() == settled and settled % 1_000_000 == 7, "cash repeated after release")
    if probe.audit:
        probe.audit.delivered()
    print("TRADE HOLD", settled, flush=True)
    yield from probe.dispatch("hold.reset", op="input", target="trade.offer.cash", value="0")


def exercise_trade(probe, win, require):
    before = len(win.session.state.journal.command_results)
    win.current_view.ui.open_panel("TRADE")
    yield from probe.wait_control(win, "trade.offer.cash")
    yield from _cash_hold(probe, win, require)
    yield from probe.dispatch("trade.offer.cash.up")
    yield from probe.dispatch("trade.offer.add_cash")
    give, take = 123456789, 87654321
    for side, amount in (("offer", give), ("request", take)):
        key = "trade." + side
        yield from probe.dispatch(key + ".type", op="input", target=key + ".cash", value=str(amount))
        yield from probe.wait_control(win, key + ".add_cash")
        yield from probe.capture_panel(win, "TRADE_" + side.upper())
        yield from probe.dispatch(key + ".add_cash")
    yield from probe.wait_control(win, "trade.offer.asset.1")
    yield from probe.dispatch("trade.offer.asset.1.price")
    yield from probe.dispatch("trade.offer.asset.0")
    yield from probe.dispatch("trade.offer.remove_selected")
    yield from probe.wait_control(win, "trade.send")
    _check_totals(win, require, "Bilateral offer")
    yield from probe.capture_panel(win, "TRADE_DRAFT")
    require(len(win.session.state.journal.command_results) == before, "draft sent an order")
    yield from probe.request(win, "trade.send", "TradeAction")

    def first():
        return win.session.state.tables["sp2_trade_offers"].row(0, named=True)

    offer = first()
    print("TRADE", offer, flush=True)
    require((offer["give_cash"], offer["request_cash"]) == (give, take), offer)
    require((offer["proposer"], offer["recipient"], offer["status"]) == (1, 2, "pending"), offer)
    key = f"trade.deal.{offer['offer_id']}"
    yield from probe.wait_control(win, key + ".row")
    yield from probe.dispatch(key + ".row")
    yield from probe.dispatch("trade.deal.view")
    yield from probe.wait_control(win, key + ".withdraw")
    _check_totals(win, require, "pending", offer=offer)
    yield from probe.capture_panel(win, "TRADE_REVIEW")
    yield from probe.request(win, key + ".withdraw", "TradeAction")
    require(first() == {**offer, "status": "withdrawn"}, first())
    yield from probe.wait_control(win, key + ".row")
    yield from probe.dispatch(key + ".row")
    yield from probe.dispatch("trade.deal.view")
    yield from probe.wait_control(win, "trade.balance.requested")
    _check_totals(win, require, "withdrawn", offer=offer)
    yield from probe.capture_panel(win, "TRADE_WITHDRAWN")
    require(len(win.session.state.journal.command_results) == before + 2, "duplicate trade command")


def exercise_incoming(probe, win, require, load, leave):
    for reply, status in (("accept", "accepted"), ("reject", "rejected")):
        yield from load("invitation", reply)
        state = win.session.state
        previous = len(state.journal.command_results)
        original = state.tables["sp2_trade_offers"].clone()
        countries = state.tables["sp2_countries"].clone()
        offer = original.row(1, named=True)
        ident, payer = offer["offer_id"], offer["proposer"]
        require(offer["recipient"] == 184 and offer["status"] == "pending", offer)
        yield from probe.dispatch("hud.mail")
        key = f"mail.trade.{ident}.view"
        yield from probe.wait_control(win, key)
        yield from probe.capture_panel(win, "TRADE_MAIL")
        yield from probe.dispatch(key)
        action = f"trade.deal.{ident}.{reply}"
        yield from probe.wait_control(win, action)
        _check_totals(win, require, "pending", "$123.4M", offer)
        yield from probe.capture_panel(win, "TRADE_INCOMING")
        require(len(win.session.state.journal.command_results) == previous, "view answered offer")
        yield from probe.request(win, action, "TradeAction")
        state = win.session.state
        require(len(state.journal.command_results) == previous + 1, "duplicate response")
        expected = original.with_columns(
            pl.when(pl.col("offer_id") == ident).then(pl.lit(status)).otherwise(pl.col("status")).alias("status")
        )
        require(state.tables["sp2_trade_offers"].equals(expected), "incorrect offer status")
        delta = 24689 if reply == "accept" else 0
        money = pl.col("available_money")
        result = countries.with_columns(
            pl.when(pl.col("id") == 184).then(money + delta)
            .when(pl.col("id") == payer).then(money - delta).otherwise(money).alias("available_money")
        )
        require(state.tables["sp2_countries"].equals(result), "incorrect settlement")
        yield from probe.request(win, reply + ".save", "ActionSaveGame", key="f3")
        yield from leave(reply)
        yield from load("quick", reply + ".verify")
        require(win.session.state.tables["sp2_trade_offers"].equals(expected), "offer changed after reload")
        require(win.session.state.tables["sp2_countries"].equals(result), "balances changed after reload")
        print("TRADE MAIL", payer, ident, status, delta, flush=True)
        if reply == "accept":
            yield from leave(reply + ".verified")
