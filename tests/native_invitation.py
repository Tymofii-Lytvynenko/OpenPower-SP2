"""Exercise replies and foreign departures from isolated diplomatic checkpoints."""

import time

from native_treaty_text import verify_members, verify_text

_ECONOMIC_AID = 8


def exercise_invitation(probe, win, require, check_release, *, scenario):
    player, sponsor, kind = {
        "1": (142, 181, 2),
        "pressure": (184, 181, 2),
        "trade": (184, None, None),
        "regions": (1, None, None),
        "technology": (1, None, None),
        "defense": (184, 12, 2),
        "alliance": (184, 183, 0),
        "departure": (70, 177, 0),
        "development": (184, 94, 13),
        "economic": (184, 104, 6),
        "aid": (40, 39, _ECONOMIC_AID),
        "aid_offer": (39, 40, _ECONOMIC_AID),
        "aid_group": (40, 39, _ECONOMIC_AID),
        "aid_departure": (39, 40, _ECONOMIC_AID),
    }[scenario]
    partnership = kind in (0, 6, 13)
    aid_request = scenario in ("aid", "aid_group")
    player_side = "a" if partnership or aid_request else "b"
    sponsor_side = "b" if aid_request else "a"
    active_members = [(sponsor_side, sponsor, "active")]
    if scenario == "aid_group":
        active_members.append(("a", 23, "active"))
    side = "side_" + player_side + "_pending"

    def load(name, prefix):
        yield from probe.select_setup(
            win, prefix + ".select", name, checkpoint=True, target="setup.load." + name
        )
        yield from probe.dispatch(prefix + ".load", op="click", target="setup.load_checkpoint")
        while type(win.current_view).__name__ != "ModuleView":
            yield
        yield
        state = win.session.state
        require(state.globals["sp2_player_country_id"] == player, "wrong player")
        controllers = state.globals.get("sp2_controllers", {})
        managed = partnership or scenario in ("defense", "aid", "aid_offer", "aid_group", "aid_departure")
        require(bool(controllers) == managed, "unexpected management setting")
        require(all(entry["config"]["country_id"] != player for entry in controllers.values()), "player adviser")
        require(state.time.is_paused, "restore resumed")

    def leave(prefix):
        renderer = win.current_view.renderer
        yield from probe.dispatch(prefix + ".exit", op="key", key="f10")
        require(win.session is None, "server still attached")
        check_release(renderer)

    def treaties():
        return win.session.state.tables["sp2_treaties"]

    if scenario in ("departure", "aid_departure"):
        aid = scenario == "aid_departure"
        slot = "aid-signed" if aid else "allied"
        yield from load(slot, slot)
        ident = 1
        if aid:
            pending = treaties().filter(
                (treaties()["treaty_type"] == kind)
                & (treaties()["side_a_originals"] == [sponsor])
                & (treaties()["side_b_originals"] == [player])
            )
            ident = pending["treaty_id"].item()

        def agreement():
            return treaties().filter(treaties()["treaty_id"] == ident).row(0, named=True)

        def toggle(label):
            yield from probe.wait_control(win, "hud.clock")
            yield from probe.dispatch(label + ".menu", op="click", target="hud.clock")
            yield from probe.wait_control(win, "clock.toggle")
            yield from probe.request(win, label, "ActionSetPaused", target="clock.toggle")

        prior = agreement()
        recipients = prior["side_b_active"] if aid else prior["side_a_active"]
        require(prior["is_active"] and player in recipients and sponsor in prior["side_a_active"],
                "agreement missing on load")
        yield from toggle("departure.resume")
        deadline = time.monotonic() + 45
        while sponsor in agreement()["side_a_active"]:
            require(time.monotonic() < deadline, "partner never left")
            yield
        yield from toggle("departure.pause")
        state = win.session.state
        row = agreement()
        if aid:
            require(not row["is_active"] and row["side_b_active"] == [player], "recipient left on its own")
        else:
            require(player in row["side_a_active"] and 184 in row["side_a_active"], "remaining alliance lost")
        history = state.tables["sp2_response_history"]
        departures = history.filter(history["outcome"] == "withdraw")
        if not aid:
            aid_ids = set(treaties().filter(treaties()["treaty_type"] == _ECONOMIC_AID)["treaty_id"])
            ordinary_ids = [tid for tid in departures["proposal_id"] if tid not in aid_ids]
            require(ordinary_ids == [1, 48, 65], ("missing or duplicate membership notice", ordinary_ids))
        item, = departures.filter(departures["proposal_id"] == ident).iter_rows(named=True)
        require(item["responder_country"] == sponsor, item)
        count = len(state.journal.command_results)
        yield from probe.dispatch("hud.mail")
        key = f"mail.item.response.{item['sequence']}.view"
        for page in range(history.height):
            yield
            rows = sorted(
                (w for w in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
                 if w["id"].startswith("mail.") and w["id"].endswith(".view")
                 and w["present"] and w["visible"] and w["enabled"]),
                key=lambda w: w["rect"]["y"],
            )
            if any(w["id"] == key for w in rows):
                break
            if rows:
                yield from probe.dispatch(
                    f"departure.mail.page.{page}", op="scroll", target=rows[len(rows) // 2]["id"], amount=-3,
                )
        yield from probe.wait_control(win, key)
        yield from probe.capture_panel(win, "AID_MAIL" if aid else "ALLIANCE_MAIL")
        yield from probe.dispatch("departure.read", op="click", target=key)
        yield from probe.wait_control(win, "generic_message.ok")
        yield from probe.capture_panel(win, "AID_EXIT" if aid else "ALLIANCE_EXIT")
        yield from probe.dispatch("generic_message.ok")
        require(len(win.session.state.journal.command_results) == count, "reading mail sent a command")
        after = treaties().clone()
        yield from probe.request(win, "departure.save", "ActionSaveGame", key="f3")
        yield from leave("departure")
        yield from load("quick", "departure.verify")
        require(after.equals(treaties()), "agreement changed on reload")
        require(history.equals(win.session.state.tables["sp2_response_history"]), "mail changed on reload")
        print("AID EXIT" if aid else "ALLIANCE EXIT", sponsor, ident, "after reload", flush=True)
        return

    if scenario == "technology":
        from native_trade_technology import exercise_technology

        yield from exercise_technology(probe, win, require, load, leave)
        return

    if scenario == "regions":
        from native_trade_regions import exercise_regions

        yield from exercise_regions(probe, win, require, load, leave)
        return

    if scenario == "trade":
        from native_trade import exercise_incoming

        yield from exercise_incoming(probe, win, require, load, leave)
        return

    if scenario == "pressure":
        from native_pressure import exercise_pressure

        yield from exercise_pressure(probe, win, require, load, leave, treaties)
        return

    replies = ("accept", "withdraw", "reject") if scenario in ("economic", "alliance") else ("accept", "reject")
    for reply in replies:
        yield from load("invitation", reply)
        before = treaties().clone()
        row, = [r for r in before.iter_rows(named=True) if r[side] == [player] and r["treaty_type"] == kind]
        prior = {s: [cid for side_name, cid, _ in active_members if side_name == s] for s in ("a", "b")}
        require(all(row[f"side_{s}_active"] == members for s, members in prior.items()), row)
        require(row["is_active"] == bool(prior["a"] and prior["b"]), row)
        ident = row["treaty_id"]
        previous = len(win.session.state.journal.command_results)
        yield from probe.dispatch(reply + ".mail", op="click", target="hud.mail")
        key = f"mail.treaty.{ident}.view"
        yield from probe.wait_control(win, key)
        yield from probe.capture_panel(win, "INVITATION_" + reply.upper())
        yield from probe.dispatch(reply + ".view", op="click", target=key)
        button = "treaties.details." + ("accept" if reply == "withdraw" else reply)
        yield from probe.wait_control(win, button)
        yield from probe.capture_panel(win, "DETAILS_" + reply.upper())
        verify_text(win, require, kind, details=True)
        verify_members(
            win, require, [*active_members, (player_side, player, "pending")],
            details=True,
        )
        require(len(win.session.state.journal.command_results) == previous, "View sent a command")
        require(before.equals(treaties()), "View changed membership")
        yield from probe.request(win, button, "SP2DiplomaticAction")
        require(len(win.session.state.journal.command_results) == previous + 1, "duplicate response")
        after = treaties().clone()
        row = after.filter(after["treaty_id"] == ident).row(0, named=True)
        joined = [player] if reply != "reject" else []
        require(not row["side_a_pending"] and not row["side_b_pending"], row)
        for member_side in ("a", "b"):
            expected = prior[member_side].copy()
            if player_side == member_side:
                expected.extend(joined)
            require(row[f"side_{member_side}_active"] == expected, row)
        require(row["is_active"] == (reply != "reject" or scenario == "aid_group"), row)
        if reply == "withdraw":
            button = "treaties.details.leave"
            yield from probe.wait_control(win, button)
            yield from probe.capture_panel(win, "DETAILS_MEMBER")
            yield from probe.request(win, button, "SP2DiplomaticAction")
            require(len(win.session.state.journal.command_results) == previous + 2, "duplicate withdrawal")
            after = treaties().clone()
            row = after.filter(after["treaty_id"] == ident).row(0, named=True)
            require(row["side_a_active"] == [sponsor] and not row["is_active"], row)
            require(not row["side_a_pending"] and not row["side_a_suspended"], row)
        require(
            before.filter(before["treaty_id"] != ident).equals(after.filter(after["treaty_id"] != ident)),
            "another proposal was changed",
        )
        yield from probe.request(win, reply + ".save", "ActionSaveGame", key="f3")
        yield from leave(reply)
        yield from load("quick", reply + ".verify")
        require(after.equals(treaties()), "response changed after reloading")
        print("INVITATION", reply, ident, row["is_active"], flush=True)
        if reply != "reject":
            yield from leave(reply + ".verified")
