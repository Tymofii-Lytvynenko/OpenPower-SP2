"""Stage an authorized visit before player selection, then request the visitor's return."""

import os
from pathlib import Path

import polars as pl
from sp2.country_management import ManageForeignCountries, configure
from sp2.interactive import start
from sp2.session_host import SP2HeadlessSession
from sp2.systems.military_withdrawal import presence
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_movement import advance_group_movements, order_group_movement
from sp2.treaty_responses import review_treaty_invitations
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def group(state):
    return state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 1294).row(0, named=True)


def prepare(profile: Path, *, pending: bool = False, observer: bool = False, guest: bool = False):
    if (profile / "sp2").exists():
        raise FileExistsError("Withdrawal requires an unused test profile")
    installation = discover_sp2_installation()
    state = build_sp2_world(installation.mod_dir / "save" / "usa_day0.gss", installation.root)
    invitation = execute_diplomatic_action(
        state, SP2DiplomaticAction("player", "create_treaty", 181, target_country_id=142, treaty_type=2)
    )
    assert invitation.accepted, invitation
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    if pending or observer:
        if observer:
            for country in (87, 32):
                result = execute_diplomatic_action(
                    state, SP2DiplomaticAction("player", "sponsor_treaty", country, treaty_id=invitation.treaty_id)
                )
                assert result.accepted, result
        session = SP2HeadlessSession.create(
            state, player_country_id=184 if observer else 142, player_id=PLAYER, services=services
        )
        state.time.is_paused = True
        session.save(profile / "sp2", "invitation")
        return services
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("player", "join_treaty", 142, treaty_id=invitation.treaty_id)
    ).accepted
    assert order_group_movement(state, 181, 1294, 1854)[0]
    advance_group_movements(state, 5.0)
    assert group(state)["region_id"] == 1854
    assert presence(state.tables, 142, 181) == {1294: True}
    session = SP2HeadlessSession.create(state, player_country_id=181 if guest else 142, player_id=PLAYER, services=services)
    state.time.is_paused = True
    if not guest:
        assert configure(state, ManageForeignCountries(PLAYER, True)).accepted
    session.save(profile / "sp2", "visitor")
    return services


def test_guest_can_end_access_and_order_a_return_after_restore(tmp_path):
    services = prepare(tmp_path, guest=True)
    game = start(SessionRequest(tmp_path, "visitor", PLAYER, None), services)
    treaty, = [r for r in game.state.tables["sp2_treaties"].iter_rows(named=True)
               if r["treaty_type"] == 2 and r["side_a_active"] == [181] and r["side_b_active"] == [142]]
    assert game.execute(SP2DiplomaticAction(PLAYER, "leave_treaty", 181, treaty_id=treaty["treaty_id"])).accepted
    remaining = game.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == treaty["treaty_id"])
    assert remaining.select("is_active", "side_a_active", "side_b_active").rows() == [(False, [], [142])]
    assert group(game.state)["region_id"] == 1854
    assert game.execute(SP2MilitaryAction(
        PLAYER, "move_unit_group", 181, group_id=1294, target_region_id=2354,
    )).accepted
    assert group(game.state)["return_from"] == 142
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.3)
    assert game.state.globals["sp2_pending_minutes"] == 720
    assert game.execute(ActionSaveGame(PLAYER, "going_home")).accepted
    resumed = start(SessionRequest(tmp_path, "going_home", PLAYER, None), services)
    assert resumed.state.time.is_paused and group(resumed.state) == group(game.state)
    assert resumed.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(9):
        game.advance(0.1)
    resumed.advance(0.9)
    for session in game, resumed:
        assert session.state.globals["sp2_controller_countries"] == {PLAYER: 181}
        arrived = group(session.state)
        assert arrived["region_id"] == 2354 and not arrived["return_from"] and not arrived["path_waypoints"]
        assert not session.execute(SP2MilitaryAction(
            PLAYER, "move_unit_group", 181, group_id=1294, target_region_id=1854,
        )).accepted
    assert game.state.time == resumed.state.time
    assert game.state.tables.keys() == resumed.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(resumed.state.tables[name]), name
    print("Guest exit 1854 to 2354", len(game.state.tables), "matching tables")


def test_return_to_nearest_accessible_region(tmp_path):
    services = prepare(tmp_path)
    game = start(SessionRequest(tmp_path, "visitor", PLAYER, None), services)
    offer = SP2DiplomaticAction(PLAYER, "create_treaty", 142, target_country_id=181, treaty_type=16)
    assert game.execute(offer).accepted
    ident, = game.state.globals["sp2_player_proposals"]
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "invited")).accepted
    restored = start(SessionRequest(tmp_path, "invited", PLAYER, None), services)
    review_treaty_invitations(restored.state)
    moving = group(restored.state)
    assert moving["region_id"] == 1854 and moving["withdraw_from"] == 142
    assert moving["path_waypoints"] and moving["move_region_id"] != 1854
    assert restored.execute(ActionSaveGame(PLAYER, "returning")).accepted
    returning = start(SessionRequest(tmp_path, "returning", PLAYER, None), services)
    assert group(returning.state) == moving
    for session in (game, returning):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(1 + len(moving["path_waypoints"])):
        game.advance(0.6)
        for _ in range(6):
            returning.advance(0.1)
    for state in (game.state, returning.state):
        assert state.globals["sp2_player_country_id"] == 142
        assert not presence(state.tables, 142, 181)
        assert group(state)["region_id"] == 2354 and group(state)["owner_id"] == 181
        assert not group(state)["withdraw_from"] and not group(state)["path_waypoints"]
        assert ident not in state.tables["sp2_treaties"]["treaty_id"]
        assert state.tables["sp2_response_history"].select(
            "proposal_id", "responder_country", "outcome"
        ).rows() == [(ident, 181, "accept")]
        units = state.tables["sp2_units"]
        assert units["unit_id"].n_unique() == units.height
    assert game.state.time == returning.state.time
    assert game.state.tables.keys() == returning.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(returning.state.tables[name]), name
    print("Return", moving["path_waypoints"], len(game.state.tables), "matching tables")


if __name__ == "__main__":
    scenario = os.getenv("OPENPOWER_NATIVE_INVITATION")
    prepare(
        Path(os.environ["OPENPOWER_USER_DATA_DIR"]), pending=scenario == "1", observer=scenario == "pressure",
        guest=os.getenv("OPENPOWER_NATIVE_WITHDRAWAL") == "guest",
    )
