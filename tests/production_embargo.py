"""Compare the same pending market wrap with and without seller restrictions."""

from math import fsum
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_EMBARGO,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.treaty_access import active_embargoes
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_embargo_at_first_market_and_partial_day_reload(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    original = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    initial = original.state.globals["sp2_market_availability"]
    assert set(initial) == set(SP2_RESOURCE_PREFIXES)
    countries = original.state.tables["sp2_countries"]
    active = countries.filter(pl.col("activated"))["id"]
    ledger = original.state.tables["sp2_country_resources"].filter(pl.col("id").is_in(active.implode()))
    for prefix in SP2_RESOURCE_PREFIXES:
        fields = [prefix + suffix for suffix in ("_export_desired", "_import_desired", "_export")]
        expected = fsum(max(0.0, amount - (used + sold)) for amount, used, sold in ledger.select(fields).iter_rows())
        assert initial[prefix] == pytest.approx(expected, rel=1e-12, abs=0.01)
    assert original.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert original.execute(ActionSetPaused(PLAYER, False)).accepted
    # The imported clock starts at day 0.228, just under sixteen days before settlement.
    for _ in range(15):
        original.advance(0.6)
    original.advance(0.5)
    assert original.execute(ActionSetPaused(PLAYER, True)).accepted

    def restore(slot):
        game = start(SessionRequest(tmp_path, slot, PLAYER, None), services)
        assert game.state.time.is_paused and game.state.globals["sp2_pending_minutes"] == 1200
        return game

    def indicators(session):
        return session.state.tables["sp2_countries"].filter(pl.col("id") == 81).select(
            "resource_import_total", "budget_revenue_exports", "available_money"
        ).row(0)

    assert original.state.globals["sp2_market_availability"] == initial
    before = indicators(original)
    assert original.execute(ActionSaveGame(PLAYER, "open")).accepted
    order = SP2DiplomaticAction(
        PLAYER, "create_treaty", 184, treaty_type=TREATY_ECONOMIC_EMBARGO,
        target_country_id=81, name="Market restriction",
    )
    result = original.execute(order)
    assert result.accepted, result
    assert indicators(original) == before
    agreement = original.state.tables["sp2_treaties"].filter(pl.col("name") == order.name).row(0, named=True)
    assert agreement["is_active"] and agreement["side_a_active"] == [184] and agreement["side_b_active"] == [81]
    assert original.execute(ActionSaveGame(PLAYER, "closed")).accepted
    replay, lifted, control = restore("closed"), restore("closed"), restore("open")
    assert lifted.execute(SP2DiplomaticAction(
        PLAYER, "terminate_treaty", 184, treaty_id=agreement["treaty_id"]
    )).accepted
    for game in original, replay, lifted, control:
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
        game.advance(0.1)
        resources = game.state.tables["sp2_country_resources"]
        for prefix in SP2_RESOURCE_PREFIXES:
            assert resources[prefix + "_export"].sum() == pytest.approx(
                resources[prefix + "_import_gross"].sum(), rel=1e-12, abs=0.01
            )
    print("IND imports, annual trade revenue, treasury", indicators(control), indicators(original))
    assert indicators(control)[2] != before[2]
    assert indicators(original)[0] < indicators(control)[0]
    assert indicators(original)[1] != indicators(control)[1]
    assert indicators(original)[2] != indicators(control)[2]
    availability = original.state.globals["sp2_market_availability"]
    assert availability != initial
    assert availability == replay.state.globals["sp2_market_availability"]
    assert control.state.globals["sp2_market_availability"] == lifted.state.globals["sp2_market_availability"]
    print("Cereals availability", initial["cereals"], availability["cereals"])
    assert control.state.tables["sp2_country_resources"].equals(lifted.state.tables["sp2_country_resources"])
    for _ in range(6):
        replay.advance(0.1)
    original.advance(0.6)
    assert original.state.time == replay.state.time
    assert original.state.tables.keys() == replay.state.tables.keys()
    for key, frame in original.state.tables.items():
        assert frame.equals(replay.state.tables[key]), key
    print("Exact replay", len(original.state.tables), "tables")


@pytest.mark.parametrize(("kind", "player", "partner", "reason"), [
    (TREATY_ECONOMIC_EMBARGO, 184, 142, "target_relations"),
    (TREATY_WEAPON_TRADE_EMBARGO, 86, 94, "upkeep"),
])
def test_managed_embargo_responses_and_restored_market(tmp_path, monkeypatch, kind, player, partner, reason):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, str(player)), services)

    def restrictions(session):
        return active_embargoes(session.state.tables["sp2_treaties"], kind)

    previous = restrictions(game)
    assert (partner, 1) not in previous and (2, 1) not in previous
    result = game.execute(SP2DiplomaticAction(
        PLAYER, "create_treaty", player, treaty_type=kind,
        side_a_invitees=(2, partner), side_b_invitees=(1,), name="Joint embargo",
    ))
    assert result.accepted, result
    ident, = game.state.globals["sp2_player_proposals"]
    assert restrictions(game) == previous | {(player, 1)}
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.5)
    assert game.state.globals["sp2_pending_minutes"] == 1200
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "embargo-offer")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "embargo-offer", PLAYER, None), services)
    for session in (game, restored):
        assert session.state.time.is_paused
        assert f"ai_fiscal_{player}" not in session.state.globals["sp2_controllers"]
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        session.advance(0.1)
        assert not session.state.globals["sp2_player_proposals"]
        replies = session.state.tables["sp2_response_history"]
        assert replies.select("proposal_id", "responder_country", "outcome", "refusal").rows() == [
            (ident, 2, "reject", reason), (ident, partner, "accept", None),
        ]
        assert restrictions(session) == previous | {(player, 1), (partner, 1)}
    # Cross the first market wrap with different advance partitions.
    for _ in range(15):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    assert game.state.tables["sp2_response_history"].height == 2
    assert game.state.globals["sp2_market_availability"] == restored.state.globals["sp2_market_availability"]
    print("Managed embargo", kind, ident, "two replies,", len(game.state.tables), "matching tables at day 16")
