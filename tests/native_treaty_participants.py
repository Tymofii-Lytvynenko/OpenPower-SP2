"""Check a scrolled treaty draft through real input without submitting orders."""

from native_treaty_text import verify_members, verify_text

_PREFIX = "treaty.participants."


def _widgets(win):
    return {
        widget["id"]: widget
        for widget in win.imgui._ui_bridge.telemetry.to_dict()["widgets"]
        if widget["present"] and widget["visible"]
    }


def _available(win):
    prefix = _PREFIX + "available."
    return sorted(
        (w for key, w in _widgets(win).items() if key.startswith(prefix) and w["enabled"]),
        key=lambda w: w["rect"]["y"],
    )


def _move(probe, win, source, cid, action, destination):
    source_key = f"{_PREFIX}{source}.{cid}"
    yield from probe.wait_control(win, source_key)
    yield from probe.dispatch(source_key)
    yield from probe.wait_control(win, _PREFIX + action)
    yield from probe.dispatch(_PREFIX + action)
    yield from probe.wait_control(win, f"{_PREFIX}{destination}.{cid}")


def exercise_participants(probe, win, require):
    state = win.session.state
    sponsor = state.globals["sp2_player_country_id"]
    expected = set(state.tables["sp2_countries"].filter("activated")["id"]) - {sponsor}
    journal_length = len(state.journal.command_results)
    treaties = state.tables["sp2_treaties"]
    host = win.current_view.ui
    host.open_panel("TREATIES")
    yield from probe.wait_control(win, "treaties.new_treaty")
    yield from probe.dispatch("treaties.new_treaty")
    yield from probe.wait_control(win, "treaty.proposal.type")
    yield from probe.dispatch("treaty.proposal.type")
    for _ in range(3):
        yield from probe.dispatch("aid.next", op="key", key="down_arrow")
    yield from probe.dispatch("aid.choose", op="key", key="enter")
    yield from probe.wait_control(win, "treaty.proposal.edit_participants")
    verify_text(win, require, 8)
    yield from probe.dispatch("treaty.proposal.edit_participants")
    yield from probe.wait_control(win, _PREFIX + "apply")

    seen = set()
    for page in range(len(expected)):
        rows = _available(win)
        require(len(rows) > 2, ("missing participant list", page))
        ids = [int(row["id"].rsplit(".", 1)[1]) for row in rows]
        require(len(set(ids)) == len(ids) and set(ids) <= expected, ("invalid rows", ids))
        new = set(ids) - seen
        seen.update(ids)
        middle = rows[len(rows) // 2]["id"]
        if seen == expected:
            break
        require(new, ("stalled participants", len(seen), len(expected)))
        yield from probe.dispatch(f"participants.page.{page}", op="scroll", target=middle, amount=-4)
        for _ in range(3):
            yield
    require(seen == expected, ("missing participants", expected - seen))
    cid = int(middle.rsplit(".", 1)[1])

    for source, action, destination in (
        ("available", "add_a", "side_a"),
        ("side_a", "move_a_to_b", "side_b"),
        ("side_b", "move_b_to_a", "side_a"),
        ("side_a", "remove_a", "available"),
        ("available", "add_b", "side_b"),
    ):
        yield from _move(probe, win, source, cid, action, destination)
    yield from probe.dispatch(_PREFIX + "apply")
    yield from probe.wait_control(win, "treaty.proposal.submit")
    verify_members(win, require, [("a", sponsor, ""), ("b", cid, "")])

    yield from probe.dispatch("treaty.proposal.edit_participants")
    yield from probe.wait_control(win, f"{_PREFIX}side_b.{cid}")
    yield from probe.dispatch(f"{_PREFIX}side_b.{cid}")
    yield from probe.wait_control(win, _PREFIX + "remove_b")
    yield from probe.dispatch(_PREFIX + "remove_b")
    yield from probe.wait_control(win, _PREFIX + "apply")
    yield from probe.dispatch(_PREFIX + "apply")
    yield from probe.wait_control(win, "treaty.proposal.edit_participants")
    widgets = _widgets(win)
    require(not widgets["treaty.proposal.submit"]["enabled"], "empty draft can be submitted")
    require(
        f"treaty.proposal.side_b.{cid}.code" not in widgets,
        "deleted invitee returned to the proposal",
    )
    verify_members(win, require, [("a", sponsor, "")])
    yield from probe.dispatch("treaty.proposal.cancel")
    require(len(win.session.state.journal.command_results) == journal_length, "editing sent orders")
    require(win.session.state.tables["sp2_treaties"].equals(treaties), "editing changed treaties")
    print("TREATY PARTICIPANTS", len(seen), "countries", page + 1, "pages", "six directions", flush=True)
