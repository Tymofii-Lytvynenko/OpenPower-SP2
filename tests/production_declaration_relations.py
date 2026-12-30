"""Explicit installed-world check of every observer and every declaring country."""

from collections import defaultdict
from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.systems.declaration_relations import apply_declaration
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_declaration_relations import reference
from test_session_lifecycle import _config


def test_installed_observer_matrix_and_reload(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    state = game.state
    level = state.globals["sp2_ai_aggressiveness"]
    countries = state.tables["sp2_countries"]
    active = countries.filter("activated").sort("id")
    ids = active["id"].to_list()
    ranks = dict(active.select("id", "economic_rank").iter_rows())
    leaders = dict(active.select("id", "leader_party_id").iter_rows())
    parties = state.tables["sp2_parties"].select("country_id", "party_id", "political_ideology")
    beliefs = {cid: ideology for cid, pid, ideology in parties.iter_rows() if leaders.get(cid) == pid}
    groups = defaultdict(set)
    for cid, group in state.tables["sp2_territories"].select("country_id", "geo_group_id").iter_rows():
        groups[cid].add(group)
    alliances = defaultdict(set)
    for treaty in state.tables["sp2_treaties"].iter_rows(named=True):
        if treaty["is_active"] and treaty["treaty_type"] == 0:
            members = treaty["side_a_active"]
            for cid in members:
                alliances[cid].update(members)
    initial = state.tables["sp2_relations"]
    ties = {}
    for a, b, value in initial.select("country_a", "country_b", "relation").iter_rows():
        ties[a, b] = ties[b, a] = value
    assert len(ids) == 194 and len(ties) == len(ids) * (len(ids) - 1)
    assert len(beliefs) >= len(ids) - 1
    measured = skipped = changed = 0
    for index, actor in enumerate(ids):
        target = ids[(index + 1) % len(ids)]
        state.update_table("sp2_relations", initial)
        apply_declaration(state, actor, target, [actor])
        after = state.tables["sp2_relations"]
        assert after.drop("relation").equals(initial.drop("relation"))
        touched = (pl.col("country_a") == actor) | (pl.col("country_b") == actor)
        assert after.filter(~touched).equals(initial.filter(~touched))
        for a, b, actual in after.filter(touched).select("country_a", "country_b", "relation").iter_rows():
            third = a if b == actor else b
            previous = ties[actor, third]
            if third == target or third not in beliefs:
                assert actual == previous
                skipped += third != target
                continue
            expected = reference(
                previous, ties[third, target], ties[actor, target], ranks[third], ranks[target],
                beliefs[third], countries.height, third in alliances[target],
                bool(groups[target] & groups[third]), level,
            )
            assert actual == expected, (actor, target, third, actual, expected)
            measured += 1
            changed += actual != previous
    assert measured + skipped == len(ids) * (len(ids) - 2)
    assert changed > 0
    print("DECLARATIONS", len(ids), "measured", measured, "unknown leader", skipped, "changed", changed, flush=True)

    state.update_table("sp2_relations", initial)
    target = next(cid for cid in ids if cid != 1 and cid not in alliances[1])
    assert game.execute(SP2MilitaryAction(PLAYER, "declare_war", 1, target)).accepted
    final = state.tables["sp2_relations"]
    assert final.filter(final["relation"] != initial["relation"]).height > 1
    assert game.execute(ActionSaveGame(PLAYER, "observer")).accepted
    loaded = start(SessionRequest(tmp_path, "observer", PLAYER, None), services)
    assert loaded.state.tables["sp2_relations"].equals(final)
    assert loaded.state.tables["sp2_wars"].equals(state.tables["sp2_wars"])
