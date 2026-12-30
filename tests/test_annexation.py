"""Unilateral declarations, pending Empire colors and authoritative transfers."""

from dataclasses import replace
from struct import pack

import polars as pl
import pytest
from sp2.map_modes import _empire
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.service_records import _feed
from sp2.systems.annexation import (
    TABLE,
    candidates,
    imported_claims,
    pending_regions,
    settle,
)
from sp2.systems.region_control import change_control
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from test_globe_diplomacy import setup_menu
from test_military_withdrawal import visiting
from test_player_notices import notices
from test_politics_panels import _frame
from test_region_control import ACCEPT, OFFER

from sp2_importer.military_save_decoder import parse_annexations

ORDER = SP2DiplomaticAction("ai", "annex_regions", 2, target_country_id=1, treaty_type=18, region_ids=(1, 3))


def occupied_world():
    state = visiting()
    state.tables["sp2_countries"] = pl.DataFrame({
        "id": [1, 2, 3], "population": [300, 200, 10], "pop_political_control": [100, 200, 10],
        "gvt_type": [9, 9, 9], "activated": [True] * 3, "mili_manpower_available": [110, 40, 2],
    })
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.lit(10).alias("population_15"), pl.lit(80).alias("population_15_65"),
        pl.lit(10).alias("population_65"), pl.col("country_id").alias("original_owner_id"),
    )
    state.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 3, 1], "country_b": [2, 2, 3], "relation": [-45.0, 20.0, 40.0],
    })
    state.globals["sp2_player_country_id"] = 2
    state.globals["sp2_player_id"] = "player"
    return state


def test_declaration_and_resolution_are_separate_and_idempotent():
    state = occupied_world()
    state.globals["sp2_pending_minutes"] = 73
    initial = dict(state.tables)
    assert execute_diplomatic_action(state, ORDER).accepted
    assert state.tables["sp2_relations"]["relation"].to_list() == [-45, -10, 40]
    assert state.tables["sp2_territories"].equals(initial["sp2_territories"])
    assert state.tables["sp2_countries"].equals(initial["sp2_countries"])
    assert "sp2_treaties" not in state.tables
    assert _empire(state, 2)[0][1] == (26, 69, 88, 200)
    assert _empire(state, 1)[0][1] == (68, 5, 5, 200)
    assert {n.region for n in notices(state)} == {1, 3}
    assert not notices(state, "observer")
    assert not execute_diplomatic_action(state, ORDER).accepted
    assert state.tables["sp2_relations"]["relation"].to_list() == [-45, -10, 40]
    state.time.total_minutes += 180 * 1440 + 73
    state.globals["sp2_pending_minutes"] = 0
    settle(state)
    assert pending_regions(state.tables) == {1, 3}
    assert not state.globals.get("sp2_political_events")
    state.time.total_minutes += 1
    settle(state)
    assert state.tables[TABLE]["status"].to_list() == ["complete"] * 2
    assert state.tables["sp2_territories"]["country_id"].to_list() == [2, 1, 2, 2, 2]
    assert state.tables["sp2_territories"]["original_owner_id"].to_list() == [1, 1, 1, 2, 2]
    assert _empire(state, 2)[0][3] == (129, 185, 117, 200)
    assert state.tables["sp2_countries"]["population"].to_list() == [100, 400, 10]
    assert state.tables["sp2_countries"]["mili_manpower_available"].to_list() == [0, 150, 2]
    assert state.tables["sp2_unit_groups"].equals(initial["sp2_unit_groups"])
    assert {n.subject for n in notices(state)} == {"Annexed"}
    frame = _frame()
    for actor in ("player", "observer"):
        frame.net_client.player_id = actor
        visible = _feed(state, frame, set())
        assert [(n.region, n.country) for n in visible] == [(3, 2), (1, 2)]
        assert all(n.subject == "Territory acquired" for n in visible)
        assert not _feed(state, frame, {"political"})
    done = dict(state.tables)
    settle(state)
    assert len(state.globals["sp2_political_events"]) == 2
    assert not execute_diplomatic_action(state, ORDER).accepted
    assert all(state.tables[key].equals(table) for key, table in done.items())


@pytest.mark.parametrize("changes", [
    {"player_id": "me"}, {"target_country_id": 2}, {"target_country_id": 3}, {"side": "B"},
    {"side_b_invitees": (3,)}, {"conditions": (1,)}, {"region_ids": ()}, {"region_ids": (1,)},
    {"region_ids": (True, 3)}, {"region_ids": (3, 1)}, {"region_ids": (1, 1)},
    {"action_type": "create_treaty"}, {"treaty_type": 19}, {"treaty_id": 4},
])
def test_scope_or_authority_mismatch_cannot_create_claims(changes):
    state = occupied_world()
    before = dict(state.tables)
    assert not execute_diplomatic_action(state, replace(ORDER, **changes)).accepted
    assert TABLE not in state.tables
    assert all(state.tables[key].equals(table) for key, table in before.items())


@pytest.mark.parametrize("problem", [
    "battle", "last", "inactive", "missing", "duplicate", "anarchy", "cohort", "reserve", "region",
])
def test_unavailable_annexations_are_atomic(problem):
    state = occupied_world()
    if problem == "cohort":
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.lit(None, dtype=pl.Int64).alias("population_65")
        )
    elif problem == "region":
        regions = state.tables["sp2_territories"]
        state.tables["sp2_territories"] = regions.with_columns(pl.Series("id", [1, 2, 3, 1, 5]))
    elif problem == "reserve":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(-1).alias("mili_manpower_available")
        )
    elif problem == "battle":
        state.tables["sp2_combat_arenas"] = pl.DataFrame({"region_id": [1], "is_active": [True]})
    elif problem == "last":
        change_control(state, [(2, 2)])
    elif problem in ("missing", "duplicate"):
        pairs = state.tables["sp2_relations"]
        state.tables["sp2_relations"] = pairs.head(2) if problem == "missing" else pl.concat([pairs, pairs.tail(1)])
    elif problem == "anarchy":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(1).alias("gvt_type"))
    else:
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns((pl.col("id") != 1).alias("activated"))
    before = dict(state.tables)
    command = replace(ORDER, region_ids=(1, 2, 3)) if problem == "last" else ORDER
    assert not execute_diplomatic_action(state, command).accepted
    assert TABLE not in state.tables
    assert all(state.tables[key].equals(table) for key, table in before.items())


def test_liberation_cancels_both_claims_and_recapture_cannot_restore_them():
    state = occupied_world()
    assert execute_diplomatic_action(state, ORDER).accepted
    assert execute_diplomatic_action(state, OFFER).accepted
    assert execute_diplomatic_action(state, ACCEPT).accepted
    assert not pending_regions(state.tables)
    assert state.tables[TABLE]["status"].to_list() == ["cancelled", "cancelled"]
    assert {n.subject for n in notices(state)} == {"Annexation cancelled"}
    change_control(state, [(1, 2), (3, 2)])
    state.time.total_minutes += 181 * 1440
    settle(state)
    assert state.tables["sp2_territories"]["country_id"].to_list() == [1, 1, 1, 2, 2]


def test_new_claim_never_extends_an_older_clock_and_battle_defers_transfer():
    state = occupied_world()
    assert execute_diplomatic_action(state, ORDER).accepted
    change_control(state, [(1, 1), (1, 2)])
    assert pending_regions(state.tables) == {3}
    state.time.total_minutes += 1440
    assert candidates(state.tables, 2, 1) == ([1], "")
    assert execute_diplomatic_action(state, replace(ORDER, region_ids=(1,))).accepted
    assert state.tables[TABLE]["complete_after"][0] - state.tables[TABLE]["complete_after"][1] == 1440
    state.time.total_minutes += 180 * 1440
    state.tables["sp2_combat_arenas"] = pl.DataFrame({"region_id": [3], "is_active": [True]})
    settle(state)
    assert pending_regions(state.tables) == {1, 3}
    state.tables["sp2_combat_arenas"] = state.tables["sp2_combat_arenas"].clear()
    settle(state)
    assert pending_regions(state.tables) == {1}


def test_quick_treaty_opens_existing_editor_and_requires_explicit_confirmation():
    state, frame = setup_menu("map.treaty.18")
    frame = replace(frame, selected_region_id=1)
    world = occupied_world()
    state.tables.update(world.tables)
    state.globals["sp2_player_country_id"] = 2
    frame = replace(frame, target_tag="2", is_own_country=True)
    proposal = Proposal()
    diplomacy_menu(state, frame, 1, Relations(), proposal)
    frame.open_panel.assert_called_once_with("NEW_TREATY")
    frame.net_client.send_action.assert_not_called()
    actions = [key for key, _ in frame.ui.submenu.call_args.args[1]]
    assert actions.index("map.treaty.18") + 1 == actions.index("map.treaty.19")
    confirm = replace(_frame("treaty.proposal.submit"), target_tag="2", is_own_country=True)
    assert proposal.render(state, confirm)
    command = confirm.net_client.send_action.call_args.args[0]
    assert command.treaty_type == 18 and command.action_type == "annex_regions"
    assert command.target_country_id == 1 and command.region_ids == (1, 3) and command.conditions is None


def test_synthetic_gss_map_binds_absolute_deadline_without_start_time_or_double_penalty():
    state = occupied_world()
    payload = b"header" + bytes([0, 1, 1, 1]) + pack("<IIIId", 1, 3, 2, 3, 12.125)
    records = parse_annexations(payload, 6, 3, 5)
    assert records == {3: (2, 12.125)}
    regions = state.tables["sp2_territories"]
    with pytest.raises(ValueError):
        imported_claims(regions, {3: (1, 12.125)})
    state.tables[TABLE] = imported_claims(regions, records)
    assert state.tables[TABLE]["started_at"].item() is None
    state.time.total_minutes = 12 * 1440 + 180
    pairs = state.tables["sp2_relations"]
    settle(state)
    assert pending_regions(state.tables) == {3}
    state.time.total_minutes += 1
    settle(state)
    assert not pending_regions(state.tables)
    assert state.tables["sp2_relations"].equals(pairs)
    assert state.tables["sp2_territories"]["country_id"].to_list() == [1, 1, 2, 2, 2]


@pytest.mark.parametrize("data", [
    pack("<I", 6),
    pack("<IIIId", 1, 1, 2, 3, 12.0),
    pack("<IIIId", 1, 3, 0, 3, 12.0),
    pack("<IIIId", 1, 3, 2, 3, float("inf")),
    pack("<IIIId", 1, 3, 2, 3, -1.0),
    pack("<I", 2) + pack("<IIId", 3, 2, 3, 12.0) * 2,
    pack("<IIII", 1, 3, 2, 3),
])
def test_corrupt_gss_claim_fails_closed(data):
    with pytest.raises(ValueError):
        parse_annexations(bytes(4) + data, 0, 3, 5)


def test_ally_penalty_uses_observer_and_floor():
    state = occupied_world()
    state.tables["sp2_treaties"] = pl.DataFrame({
        "treaty_id": [1], "treaty_type": [0], "is_active": [True], "side_a_active": [[1, 3]],
        "side_b_active": [[]],
    })
    assert execute_diplomatic_action(state, ORDER).accepted
    assert state.tables["sp2_relations"]["relation"].to_list() == [-45.0, -25.0, 40.0]
    state = occupied_world()
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.Series("relation", [-45.0, -75.0, 90.0])
    )
    assert execute_diplomatic_action(state, ORDER).accepted
    assert state.tables["sp2_relations"]["relation"].to_list() == [-45.0, -100.0, 90.0]
