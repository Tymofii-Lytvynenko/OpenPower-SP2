"""Accept, persist and offer acquired levels through the installed technology selectors."""

import polars as pl


def _choose(probe, win, key):
    yield from probe.wait_control(win, key)
    yield from probe.dispatch(key)
    yield from probe.dispatch(key + ".next", op="key", key="down_arrow")
    yield from probe.dispatch(key + ".apply", op="key", key="enter")


def _verify_labels(win, require, expected):
    rows = {
        item["id"]: item["label"] for item in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if item["present"] and item["visible"] and item["id"].endswith(".name") and item["id"].startswith("trade.")
    }
    require(rows == expected, ("technology rows", rows))


def exercise_technology(probe, win, require, load, leave):
    yield from load("invitation", "tech")
    original = win.session.state.tables["sp2_country_research"].clone()
    accounts = win.session.state.tables["sp2_countries"].clone()
    before = len(win.session.state.journal.command_results)
    yield from probe.dispatch("hud.mail")
    yield from probe.wait_control(win, "mail.trade.1.view")
    yield from probe.dispatch("mail.trade.1.view")
    yield from probe.wait_control(win, "trade.deal.1.accept")
    _verify_labels(win, require, {
        "trade.deal.1.A.asset.0.name": "Ground Gun Range L2 (est.)",
        "trade.deal.1.A.asset.1.name": "Air Gun Precision L3 (est.)",
        "trade.deal.1.A.asset.2.name": "Nuclear Missile Range L4 (est.)",
    })
    yield from probe.capture_panel(win, "TECH_RECEIVE")
    require(len(win.session.state.journal.command_results) == before, "inspection answered offer")
    yield from probe.request(win, "trade.deal.1.accept", "TradeAction")
    expected = original.with_columns(
        pl.when(pl.col("id") == 1).then(value).otherwise(pl.col(field)).alias(field)
        for field, value in (
            ("max_ground_gunrange", 2.0), ("max_air_gunprecision", 3.0), ("max_nuclear_missilerange", 4.0),
        )
    )
    tables = win.session.state.tables
    require(expected.equals(tables["sp2_country_research"]), "unexpected research changes")
    require(accounts.equals(tables["sp2_countries"]), "reference cost moved cash")
    require(tables["sp2_trade_offers"]["status"].item() == "accepted", "not accepted")
    yield from probe.request(win, "tech.save", "ActionSaveGame", key="f3")
    yield from leave("tech")
    yield from load("quick", "tech.restore")
    require(expected.equals(win.session.state.tables["sp2_country_research"]), "level lost on restore")
    print("TECH TRANSFER", expected.shape, "research table matched", flush=True)

    win.current_view.ui.open_panel("TRADE")
    yield from probe.wait_control(win, "trade.asset_category")
    yield from probe.dispatch("trade.asset_category")
    yield from probe.wait_control(win, "trade.category.technology")
    yield from probe.dispatch("trade.category.technology")
    add = "trade.offer.add_technology"
    yield from probe.wait_control(win, add)
    yield from probe.dispatch(add)
    yield from _choose(probe, win, "trade.offer.technology_level")
    yield from probe.wait_control(win, add)
    yield from probe.dispatch(add)
    yield from _choose(probe, win, "trade.offer.technology_type")
    yield from _choose(probe, win, "trade.offer.technology")
    yield from probe.wait_control(win, add)
    yield from probe.dispatch(add)
    yield from probe.wait_control(win, "trade.send")
    _verify_labels(win, require, {
        "trade.offer.asset.0.name": "Ground Gun Range L2 (est.)",
        "trade.offer.asset.1.name": "Air Gun Precision L1 (est.)",
    })
    yield from probe.capture_panel(win, "TECH_DRAFT")
    yield from probe.request(win, "trade.send", "TradeAction")
    tables = win.session.state.tables
    offer = tables["sp2_trade_offers"].row(-1, named=True)
    require((offer["proposer"], offer["recipient"], offer["status"]) == (1, 2, "pending"), offer)
    require(offer["give_technologies"] == [[1, 0, 2], [2, 1, 1]] and not offer["request_technologies"], offer)
    require(offer["give_cash"] == offer["request_cash"] == 0, offer)
    require(expected.equals(tables["sp2_country_research"]), "proposal changed research")
    print("TECH DRAFT", offer, flush=True)
