"""Check every installed country against the SDK's two independent border rules."""

from pathlib import Path
from struct import pack, unpack

import polars as pl
from sp2.domestic import BORDER_FLAGS, DomesticAction, execute_domestic
from sp2.interactive import start
from sp2.internal_laws import InternalLawsAction, execute_laws
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config


def _single(value):
    return unpack("<f", pack("<f", value))[0]


def test_all_border_reactions(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    tables = game.state.tables
    countries = tables["sp2_countries"]
    pairs = tables["sp2_relations"]
    active = countries.filter("activated")["id"]
    assert len(active) > 100
    checked = 0
    blocked = []
    for actor in active:
        selected = countries.filter(pl.col("id") == actor)
        orders = tuple((field, 0, not selected[field].item()) for field in reversed(BORDER_FLAGS))
        grants = {"sp2_player_country_id": actor, "sp2_controller_countries": {PLAYER: actor}}
        batch = GameState(tables=dict(tables), globals=dict(grants))
        direct = GameState(tables=dict(tables), globals=dict(grants))
        result = execute_laws(batch, InternalLawsAction(PLAYER, actor, orders))
        if actor == 194:
            # The installed record crosses the recovery threshold but
            # has neither a recorded leader nor a party in power.
            assert selected.select("gvt_type", "leader_party_id").row(0) == (1, 0)
            assert selected["gvt_stability"].item() * 0.95 > 0.20
            assert selected["gvt_stability_expected"].item() > 0.20
            parties = tables["sp2_parties"].filter(pl.col("country_id") == actor)
            assert parties.select("party_id", "gvt_type", "in_power").rows() == [(2143, 1, False)]
            assert not result.accepted and result.reason == "Government transition unavailable"
            refused = execute_domestic(direct, DomesticAction(PLAYER, actor, "emigration_closed", True))
            assert refused == result
            for branch in (batch, direct):
                assert branch.tables["sp2_countries"].equals(countries)
                assert branch.tables["sp2_relations"].equals(pairs)
                assert "sp2_political_events" not in branch.globals
            blocked.append(actor)
            orders = (orders[0],)
            assert orders[0][0] == "immigration_closed"
            result = execute_laws(batch, InternalLawsAction(PLAYER, actor, orders))
        assert result.accepted, (actor, result)
        for field, _, value in reversed(orders):
            assert execute_domestic(direct, DomesticAction(PLAYER, actor, field, value)).accepted
        for key in ("sp2_countries", "sp2_relations"):
            assert batch.tables[key].equals(direct.tables[key]), (actor, key)
        assert batch.globals["sp2_political_events"] == direct.globals["sp2_political_events"]
        changed = batch.tables["sp2_countries"]
        others = pl.col("id") != actor
        assert changed.filter(others).equals(countries.filter(others))
        after = changed.filter(~others)
        stability = selected["gvt_stability"].item()
        if len(orders) == 2:
            factor = _single(0.95 if after["emigration_closed"].item() else 0.99)
            stability = _single(_single(stability) * factor)
        assert after["gvt_stability"].item() == stability
        affected = (pl.col("country_a") == actor) | (pl.col("country_b") == actor)
        updated = batch.tables["sp2_relations"]
        assert updated.filter(~affected).equals(pairs.filter(~affected))
        peer = pl.when(pl.col("country_a") == actor).then("country_b").otherwise("country_a")
        sample = pairs.filter(affected).with_columns(peer.alias("id")).join(
            countries.select("id", *BORDER_FLAGS), on="id", maintain_order="left",
        )
        assert sample.height == len(active) - 1
        expected = []
        for old, exit_closed, entry_closed in sample.select("relation", *BORDER_FLAGS).iter_rows():
            value = old
            comparisons = [entry_closed == orders[0][2]]
            if len(orders) == 2:
                comparisons.insert(0, exit_closed == orders[1][2])
            for same in comparisons:
                value = max(-100, min(100, _single(_single(value) + (5 if same else -5))))
            expected.append(value)
        assert updated.filter(affected)["relation"].to_list() == expected, actor
        checked += sample.height
    assert blocked == [194]
    print("Border policy", len(active), "countries", checked, "directed relationships", "recovery blocked", blocked)

    order = InternalLawsAction(PLAYER, 1, tuple(
        (field, 0, not countries.filter(pl.col("id") == 1)[field].item()) for field in BORDER_FLAGS
    ))
    assert game.execute(order).accepted
    assert game.execute(ActionSaveGame(PLAYER, "borders")).accepted
    restored = start(SessionRequest(tmp_path, "borders", PLAYER, None), services)
    assert restored.execute(order).accepted
    assert restored.state.globals["sp2_political_events"] == game.state.globals["sp2_political_events"]
    assert len(restored.state.globals["sp2_political_events"]) == 2
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
