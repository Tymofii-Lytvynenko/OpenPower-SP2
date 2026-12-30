"""Check public market entry on a local day-zero world with an isolated profile."""

from pathlib import Path

import polars as pl
from sp2.country_labels import country_label
from sp2.interactive import start
from sp2.open_membership import review_membership
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_imported_membership_sweep_before_first_invitation(tmp_path, monkeypatch):
    """Advance only the review deadline to check the entire opening roster."""
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    game = start(SessionRequest(tmp_path, None, PLAYER, "70"), services)
    state = game.state
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    state.globals["sp2_next_membership_review"] = state.time.total_minutes
    original = state.tables["sp2_treaties"]
    agreements = original.filter(pl.col("is_active"), pl.col("treaty_type").is_in([0, 6, 7, 13]))
    assert agreements.height == 73 and agreements["side_a_active"].list.len().sum() == 2707
    ties = {
        (a, b): score for a, b, score in state.tables["sp2_relations"].select(
            "country_a", "country_b", "relation",
        ).iter_rows()
    }
    expected = set()
    departed = {70}
    for row in agreements.sort("treaty_id").iter_rows(named=True):
        assert not row["pressure_members"] and not row["side_b_active"] and not row["side_b_suspended"]
        active = set(row["side_a_active"])
        suspended = set(row["side_a_suspended"])
        for cid in sorted((active | suspended) - departed):
            if len(active) < 2:
                break
            partners = active if row["treaty_type"] == 0 else active | suspended
            scores = [ties[min(cid, other), max(cid, other)] for other in partners - {cid}]
            mean = sum(scores) / len(scores)
            if row["treaty_type"] == 0:
                leave = min(scores) < -20
            elif row["treaty_type"] == 7:
                leave = mean < -20
            else:
                leave = min(scores) < -80 or mean <= -40
            if leave:
                expected.add((row["treaty_id"], cid))
                active.discard(cid)
                suspended.discard(cid)
                departed.add(cid)
    review_membership(state)
    after = {row["treaty_id"]: row for row in state.tables["sp2_treaties"].iter_rows(named=True)}
    actual = {
        (ident, cid) for ident, members, suspended in agreements.select(
            "treaty_id", "side_a_active", "side_a_suspended",
        ).iter_rows()
        for cid in set(members + suspended) - set(after[ident]["side_a_active"] + after[ident]["side_a_suspended"])
    }
    assert actual == expected and len(actual) == 3
    assert all(after[ident]["country_costs"] is None for ident, _ in actual)
    assert all(cid != 70 for _, cid in actual)
    print("OPENING MEMBERSHIPS", agreements.height, 2707, agreements["side_a_suspended"].list.len().sum(), sorted(actual))


def test_public_market_entry_and_continuation(tmp_path, monkeypatch):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(90):
        game.advance(0.6)
    game.advance(0.5)
    assert game.state.time.total_minutes == game.state.globals["sp2_next_membership_review"]
    assert game.execute(ActionSaveGame(PLAYER, "before-entry")).accepted

    def restore():
        session = start(SessionRequest(tmp_path, "before-entry", PLAYER, None), services)
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        return session

    def members(session):
        row = session.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == 43)
        return row["side_a_active"].to_list()[0]

    branch, legacy = restore(), restore()
    del legacy.state.globals["sp2_next_membership_review"]
    original = members(game)
    for session in game, branch, legacy:
        session.advance(0.1)
    assert members(game) == members(branch) == [*original, 116]
    assert members(legacy) == original

    def indicators(session):
        return session.state.tables["sp2_countries"].filter(pl.col("id") == 116).select(
            "budget_expense_diplomacy", "resource_import_total", "resource_export_total"
        ).row(0)

    day = 91
    while day < 111:
        if indicators(game)[0] > indicators(legacy)[0] and indicators(game)[1:] != indicators(legacy)[1:]:
            break
        day += 1
        game.advance(0.6)
        legacy.advance(0.6)
        for _ in range(6):
            branch.advance(0.1)
    print(country_label(game.state, 116), day, indicators(game), indicators(legacy), len(game.state.tables))
    assert indicators(game)[0] > indicators(legacy)[0]
    assert indicators(game)[1:] != indicators(legacy)[1:]
    assert game.state.time == branch.state.time
    assert game.state.globals["sp2_next_membership_review"] == branch.state.globals["sp2_next_membership_review"]
    assert game.state.tables.keys() == branch.state.tables.keys()
    for key, table in game.state.tables.items():
        assert table.equals(branch.state.tables[key]), key
