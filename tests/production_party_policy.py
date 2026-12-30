"""Exercise all opposition parties in the installed multiparty democracies."""

from collections import Counter
from pathlib import Path
from struct import pack, unpack

import polars as pl
from sp2.domestic import DomesticAction, execute_domestic
from sp2.interactive import start
from sp2.internal_laws import InternalLawsAction, execute_laws
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def single(value):
    return unpack("<f", pack("<f", value))[0]


def test_every_opposition_party():
    install = discover_sp2_installation()
    world = build_sp2_world(install.mod_dir / "save" / "usa_day0.gss", install.root)
    countries = world.tables["sp2_countries"]
    parties = world.tables["sp2_parties"]
    totals = Counter()
    for row in countries.filter(pl.col("gvt_type") == 9).iter_rows(named=True):
        actor = row["id"]
        local = parties.filter((pl.col("country_id") == actor) & (pl.col("gvt_type") == 9))
        incumbent = local.filter("in_power")["party_id"].to_list()
        grants = {"sp2_controller_countries": {"p": actor}, "sp2_player_country_id": actor}
        for party in local.iter_rows(named=True):
            key = party["party_id"]
            game = GameState(tables=dict(world.tables), globals=dict(grants))
            order = DomesticAction("p", actor, "party_banned", True, key)
            result = execute_domestic(game, order)
            if party["in_power"] or len(local) == 2 or incumbent != [row["leader_party_id"]]:
                assert not result.accepted, (actor, key)
                assert game.tables["sp2_countries"].equals(countries)
                assert game.tables["sp2_parties"].equals(parties)
                assert "sp2_political_events" not in game.globals
                totals["incumbent" if party["in_power"] else "transition" if len(local) == 2 else "roster"] += 1
                continue
            assert result.accepted, (actor, key, result)
            assert execute_domestic(game, order).reason == "Unchanged"
            match = (pl.col("country_id") == actor) & (pl.col("party_id") == key)
            assert game.tables["sp2_parties"].filter(match)["status"].item() == 2
            assert game.tables["sp2_parties"].filter(~match).equals(parties.filter(~match))
            share = single(party["percentage"] * 0.5)
            before = countries
            for sign in (-1, 1):
                if sign == 1:
                    restored = execute_laws(game, InternalLawsAction("p", actor, (("party_banned", key, False),)))
                    assert restored.accepted, (actor, key, restored)
                after = game.tables["sp2_countries"]
                current = after.filter(pl.col("id") == actor)
                original = before.filter(pl.col("id") == actor)
                for field in ("gvt_approval", "gvt_stability"):
                    expected = min(1.0, single(single(original[field].item()) * single(1 + sign * share)))
                    assert current[field].item() == expected, (actor, key, field)
                before = after
            assert game.tables["sp2_parties"].equals(parties)
            assert game.tables["sp2_relations"].equals(world.tables["sp2_relations"])
            assert [event["kind"] for event in game.globals["sp2_political_events"]] == ["party_banned", "party_legal"]
            totals["both"] += 1
    print("Political parties", totals)
    assert totals == {"incumbent": 155, "both": 1078, "transition": 14, "roster": 4}


def test_continue_while_party_is_prohibited(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "2"), services)
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.1)
    assert live.execute(ActionSetPaused(PLAYER, True)).accepted
    assert live.execute(InternalLawsAction(PLAYER, 2, (("party_banned", 3, True),))).accepted
    assert live.execute(ActionSaveGame(PLAYER, "prohibited")).accepted
    restored = start(SessionRequest(tmp_path, "prohibited", PLAYER, None), services)
    for branch in live, restored:
        assert branch.state.time.is_paused
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(3.0)
    for _ in range(30):
        restored.advance(0.1)
    for branch in live, restored:
        parties = branch.state.tables["sp2_parties"]
        assert parties.filter((pl.col("country_id") == 2) & (pl.col("party_id") == 3))["status"].item() == 2
        assert branch.execute(DomesticAction(PLAYER, 2, "party_banned", False, 3)).accepted
        first, last = branch.state.globals["sp2_political_events"]
        assert last["minute"] - first["minute"] == 5 * 1440
    assert live.state.time == restored.state.time
    assert live.state.globals["sp2_political_events"] == restored.state.globals["sp2_political_events"]
    assert live.state.tables.keys() == restored.state.tables.keys()
    for key, table in live.state.tables.items():
        assert restored.state.tables[key].equals(table), key
    print("Party continuation", len(live.state.tables), "tables")
