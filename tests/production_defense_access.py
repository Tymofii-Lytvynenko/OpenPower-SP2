"""A staged declaration and a player intervention cause an unscripted passage offer."""

import os
from collections import Counter
from pathlib import Path

import polars as pl
from production_intervention import _matched
from sp2.defense_access import review_defense_access
from sp2.interactive import start
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.treaty_access import TREATY_MILITARY_ACCESS
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_player_notices import notices
from test_session_lifecycle import _config


def _access(game, allowed):
    tables = game.state.tables
    for a, b in ((184, 12), (12, 184)):
        assert can_enter_territory(a, b, tables["sp2_treaties"], tables["sp2_wars"]) == (allowed, False)


def _offers(game):
    return game.state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_MILITARY_ACCESS, pl.col("side_a_active").list.contains(12),
    )


def prepare(profile: Path):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    declare = SP2MilitaryAction("ai_fiscal_70", "declare_war", 70, target_country_id=12)
    assert not game.execute(declare).accepted
    assert execute_military_action(game.state, declare).accepted
    assert game.execute(SP2MilitaryAction(PLAYER, "join_defenders", 184, war_id=1)).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.5)
    _access(game, False)
    assert _offers(game).is_empty()
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert 12 in dict(game.state.globals["sp2_scheduled_countries"])
    assert game.state.globals["sp2_defense_access_offers"] == {"1": [184]}
    row, = _offers(game).iter_rows(named=True)
    assert row["side_b_pending"] == [184] and not row["is_active"] and row["is_private"]
    assert row["conditions"] == [0, 0, 0, 0, 0, 1]
    ident = row["treaty_id"]
    assert any(n.key == f"treaty.{ident}" for n in notices(game.state, PLAYER))
    _access(game, False)
    assert game.execute(ActionSaveGame(PLAYER, "invitation")).accepted
    return game, services, ident


def test_co_defender_controls_passage_across_reload(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    original, services, ident = prepare(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    replay, refused = (start(SessionRequest(tmp_path, "invitation", PLAYER, None), services) for _ in range(2))
    for game in original, replay, refused:
        assert game.state.time.is_paused
        assert "ai_fiscal_184" not in game.state.globals["sp2_controllers"]
        assert game.state.globals["sp2_defense_access_offers"] == {"1": [184]}
        _access(game, False)
        reply = "leave_treaty" if game is refused else "join_treaty"
        assert game.execute(SP2DiplomaticAction(PLAYER, reply, 184, treaty_id=ident)).accepted
        _access(game, game is not refused)
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 32):
        original.advance(0.6)
        refused.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        _matched(original.state, replay.state)
        _access(original, True)
        _access(refused, False)
        assert _offers(refused).filter(pl.col("side_b_pending").list.contains(184)).is_empty()
        if 12 in dict(refused.state.globals["sp2_scheduled_countries"]):
            break
    assert 12 in dict(refused.state.globals["sp2_scheduled_countries"])
    assert refused.state.tables["sp2_wars"].filter(pl.col("war_id") == 1)["is_active"].item()
    print("DEFENSE ACCESS", ident, day, len(original.state.tables), "matching tables")


def test_all_defending_principals(tmp_path, monkeypatch):
    """Stage each host separately with the player and its preferred free foreign partner."""
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    tables = game.state.tables
    rank = dict(tables["sp2_countries"].filter("activated").select("id", "military_rank").rows())
    anarchy = set(tables["sp2_countries"].filter(pl.col("gvt_type") == 1)["id"])
    foreign = sorted(set(rank) - {184})
    assert len(foreign) == 193
    ties = {}
    for a, b, score in tables["sp2_relations"].select("country_a", "country_b", "relation").iter_rows():
        ties[a, b] = ties[b, a] = score
    counts = Counter()
    for host in foreign:
        def eligible(guest, host=host):
            return (
                rank[host] > rank[guest] > 0 and ties[host, guest] > 0
                and not can_enter_territory(guest, host, tables["sp2_treaties"], None)[0]
            )

        partners = [other for other in foreign if other != host and eligible(other)]
        guests = [184]
        if partners:
            guests.append(max(partners, key=lambda other: ties[host, other]))
        enemy = next(cid for cid in foreign if cid != host and cid not in guests)
        state = GameState()
        state.restore_checkpoint(game.state.create_checkpoint())
        state.globals["sp2_scheduled_countries"] = [(host, state.time.total_minutes / 1440)]
        state.update_table("sp2_wars", pl.DataFrame({
            "war_id": [1], "is_active": [True], "declared_minute": [0],
            "master_attacking": [enemy], "master_defending": [host],
            "attacking_side": [[enemy]], "defending_side": [[host, *guests]],
            "attacker_wants_peace": [False], "defender_wants_peace": [True],
        }))
        review_defense_access(state)
        expected = [] if host in anarchy else sorted(cid for cid in guests if eligible(cid))
        assert state.globals.get("sp2_defense_access_offers", {}).get("1", []) == expected, host
        treaties = state.tables["sp2_treaties"]
        new = treaties.filter(~pl.col("treaty_id").is_in(tables["sp2_treaties"]["treaty_id"].implode()))
        prompts = [r for r in new.iter_rows(named=True) if r["side_b_pending"] == [184]]
        assert len(prompts) == int(184 in expected)
        counts["pending" if 184 in expected else "no_prompt"] += 1
        for guest in expected:
            veto = any(
                ties[guest, third] > 40 and ties[host, third] < -80
                for third in rank if third not in (host, guest)
            )
            consent = guest != 184 and ties[guest, host] >= 40 and not veto
            if guest != 184:
                counts["agreed" if consent else "declined"] += 1
            for a, b in ((host, guest), (guest, host)):
                assert can_enter_territory(a, b, treaties, state.tables["sp2_wars"]) == (consent, False), (a, b)
        review_defense_access(state)
        assert state.tables["sp2_treaties"].equals(treaties)
    print("DEFENDING PRINCIPALS", dict(counts))
    assert all(counts[key] for key in ("agreed", "declined", "pending", "no_prompt"))


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
