"""Two occupied regions in the installed day-zero world, without a staged conflict."""

import os
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.region_control import occupied
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.treaty_responses import review_treaty_invitations
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


@pytest.mark.parametrize("actor", [177, 45])
def test_cyprus(tmp_path, monkeypatch, actor):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, str(actor)), services)
    before = dict(game.state.tables)
    assert occupied(before, 177, 45) == [534, 535]
    offer = SP2DiplomaticAction(
        PLAYER, "create_treaty", actor, treaty_type=19, region_ids=(534, 535),
        side="A" if actor == 177 else "B", target_country_id=45 if actor == 177 else 0,
        side_a_invitees=() if actor == 177 else (177,),
    )
    result = game.execute(offer)
    assert result.accepted, result
    ident, = game.state.globals["sp2_player_proposals"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "proposed")).accepted
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "proposed", PLAYER, None), services)
    assert restored.state.globals["sp2_region_offers"] == {str(ident): [534, 535]}
    assert restored.state.tables["sp2_territories"].equals(before["sp2_territories"])
    review_treaty_invitations(restored.state)
    after = restored.state.tables
    history = after["sp2_response_history"].select("proposal_id", "responder_country", "outcome")
    print("Liberation", actor, history.rows())
    assert history.rows() == [(ident, 45, "accept") if actor == 177 else (ident, 177, "reject")]
    assert after["sp2_territories"]["country_id"].equals(before["sp2_territories"]["country_id"])
    for name in ("sp2_units", "sp2_unit_groups", "sp2_cities"):
        assert after[name].equals(before[name])
    if actor == 177:
        assert not occupied(after, 177, 45)
        assert occupied(after, 86, 66) == [1090]
        country = after["sp2_countries"].filter(pl.col("id") == 45).row(0, named=True)
        assert country["population"] == country["pop_political_control"] == 762885
        assert country["capital_id"] == 962
        assert country["gvt_stability"] == 1.0
        pair = (pl.col("country_a") == 45) & (pl.col("country_b") == 177)
        assert after["sp2_relations"].filter(pair)["relation"].item() == pytest.approx(
            before["sp2_relations"].filter(pair)["relation"].item() + 4.0
        )
    else:
        for name in ("sp2_countries", "sp2_relations", "sp2_country_resources", "sp2_territories"):
            assert after[name].equals(before[name]), name
    assert restored.execute(ActionSaveGame(PLAYER, "resolved")).accepted
    resolved = start(SessionRequest(tmp_path, "resolved", PLAYER, None), services)
    for session in (game, resolved):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(16):
        game.advance(0.6)
        for _ in range(6):
            resolved.advance(0.1)
    assert game.state.time == resolved.state.time
    assert game.state.tables.keys() == resolved.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(resolved.state.tables[name]), name
    print("Liberation", actor, "day 16", len(game.state.tables), "matching tables")


if __name__ == "__main__":
    root = Path(os.environ["OPENPOWER_USER_DATA_DIR"])
    services = headless_services(_config(Path(__file__).resolve().parents[1], root))
    country = "45" if os.environ["OPENPOWER_NATIVE_LIBERATION"] == "request" else "177"
    session = start(SessionRequest(root, None, PLAYER, country), services)
    assert session.execute(ActionSaveGame(PLAYER, "occupied")).accepted
