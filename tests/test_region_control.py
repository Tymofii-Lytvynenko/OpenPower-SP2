"""Control requires consent for the exact holdings displayed in Treaty Details."""

from dataclasses import replace
from types import SimpleNamespace

import polars as pl
import pytest
from sp2.capital import REGION_CAPITAL
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.region_control import change_control, occupied
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from sp2.treaty_responses import _liberation_response
from test_globe_diplomacy import setup_menu
from test_land_attack import attack, border
from test_land_routes import group
from test_military_withdrawal import visiting
from test_politics_panels import _frame

OFFER = SP2DiplomaticAction("ai", "create_treaty", 2, target_country_id=1, treaty_type=19, region_ids=(1, 3))
ACCEPT = SP2DiplomaticAction("me", "join_treaty", 1)


@pytest.mark.parametrize("requesting", [True, False])
def test_return_all_without_moving_groups_or_annexing(requesting):
    state = visiting()
    offer = SP2DiplomaticAction(
        "me", "create_treaty", 1, side="B", side_a_invitees=(2,), treaty_type=19, region_ids=(1, 3)
    ) if requesting else OFFER
    accept = SP2DiplomaticAction("ai", "join_treaty", 2) if requesting else ACCEPT
    before = dict(state.tables)
    assert execute_diplomatic_action(state, offer).accepted
    assert not execute_diplomatic_action(state, offer).accepted
    assert state.tables["sp2_treaties"]["is_private"].item()
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])
    assert execute_diplomatic_action(state, accept).accepted
    assert state.tables["sp2_territories"]["military_owner_id"].to_list() == [1, 1, 1, 2, 2]
    assert state.tables["sp2_territories"]["country_id"].equals(before["sp2_territories"]["country_id"])
    assert state.tables["sp2_unit_groups"].equals(before["sp2_unit_groups"])
    assert state.tables["sp2_relations"]["relation"].to_list() == [99, -86, 7]
    assert state.tables["sp2_treaties"].is_empty()
    assert state.globals["sp2_region_offers"] == {}
    assert not execute_diplomatic_action(state, accept).accepted
    change_control(state, [(1, 2), (3, 2)])
    assert execute_diplomatic_action(state, offer).treaty_id == 1
    assert not execute_diplomatic_action(state, accept).accepted


@pytest.mark.parametrize("change", ["more", "less", "battle", "relations", "consent", "duplicate", "incomplete"])
def test_stale_invitation_cannot_change_world(change):
    state = visiting()
    assert execute_diplomatic_action(state, OFFER).accepted
    if change == "more":
        change_control(state, [(2, 2)])
    elif change == "less":
        change_control(state, [(1, 1)])
    elif change == "battle":
        state.tables["sp2_combat_arenas"] = pl.DataFrame({"is_active": [True], "region_id": [3]})
    elif change == "relations":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].clear()
    elif change == "incomplete":
        state.tables["sp2_world_meta"] = pl.DataFrame({"id": [1]})
    elif change == "duplicate":
        table = state.tables["sp2_territories"]
        state.tables["sp2_territories"] = pl.concat([table, table.head(1)])
    else:
        state.globals.pop("sp2_region_offers")
    before = dict(state.tables)
    assert not execute_diplomatic_action(state, ACCEPT).accepted
    assert all(state.tables[k].equals(v) for k, v in before.items())
    assert execute_diplomatic_action(state, replace(ACCEPT, action_type="leave_treaty")).accepted
    assert state.tables["sp2_treaties"].is_empty()


@pytest.mark.parametrize("params", [
    {"region_ids": ()}, {"region_ids": (1,)}, {"region_ids": (True, 3)},
    {"side": "B"}, {"side_a_invitees": (1,)}, {"conditions": (1,)},
    {"treaty_type": 9}, {"target_country_id": 2},
])
def test_invalid_sides_regions_and_conditions(params):
    state = visiting()
    assert not execute_diplomatic_action(state, replace(OFFER, **params)).accepted
    assert not state.globals.get("sp2_region_offers")


@pytest.mark.parametrize(("choice", "owner", "holder", "invitee"), [
    ("map.treaty.19", 2, 1, 2),
    ("map.treaty.19.request", 1, 2, 2),
    ("map.treaty.19.request", 2, 3, 3),
])
def test_globe_request_uses_clicked_controller_and_offer_uses_owner(choice, owner, holder, invitee):
    state, frame = setup_menu(choice)
    if holder == 3:
        countries = state.tables["sp2_countries"]
        state.tables["sp2_countries"] = pl.concat([
            countries, countries.tail(1).with_columns(pl.lit(3, dtype=pl.Int64).alias("id")),
        ])
    frame = replace(frame, selected_region_id=10)
    state.tables["sp2_territories"] = pl.DataFrame({
        "id": [10, 11], "country_id": [owner, 1], "military_owner_id": [holder, holder],
    })
    proposal = Proposal()
    diplomacy_menu(state, frame, owner, Relations(), proposal)
    frame.open_panel.assert_called_once_with("NEW_TREATY")
    frame.net_client.send_action.assert_not_called()
    if owner == 1:
        assert frame.ui.submenu.call_args.args[1] == ((choice, "Request liberation"),)
        frame.ui.menu_item.assert_not_called()
    confirm = _frame("treaty.proposal.submit")
    assert proposal.render(state, confirm)
    action = confirm.net_client.send_action.call_args.args[0]
    assert action.treaty_type == 19 and action.is_private
    if holder == 1:
        assert action.side == "A" and action.target_country_id == invitee
    else:
        assert action.side == "B" and action.side_a_invitees == (invitee,)
    assert list(action.region_ids) == occupied(state.tables, holder, 1 if holder != 1 else owner)


@pytest.mark.parametrize(("relation", "values", "answer"), [
    (-41, None, "leave_treaty"), (81, None, "join_treaty"), (80, None, None),
    (0, {1: 1, 2: 2}, "leave_treaty"), (-40, {1: 2, 2: 2}, "join_treaty"),
])
def test_controller_consent(relation, values, answer):
    context = SimpleNamespace(country_id=2, relations_by_partner={1: relation})
    row = {"side_b_pending": [], "side_a_pending": [2], "side_b_active": [1]}
    assert _liberation_response(context, row, pl.DataFrame(), values) == answer


def test_liberation_does_not_redirect_a_pending_attack_to_a_third_country():
    state = border()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("id") == 2).then(3).otherwise(pl.col("country_id")).alias("country_id")
    )
    assert execute_military_action(state, attack()).accepted
    change_control(state, [(2, 3)])
    assert advance_group_movements(state, 2) == 0
    assert group(state)["region_id"] == 1 and not group(state)["path_waypoints"]
    assert state.tables["sp2_territories"]["military_owner_id"][1] == 3


def test_population_capital_supply_and_manual_orders_follow_control_only_once():
    state = visiting()
    state.tables["sp2_countries"] = pl.DataFrame({
        "id": [1, 2], "population": [100, 100], "pop_political_control": [50, 100],
        "capital_id": [22, 44], "gvt_stability": [1.0, 1.0], "production_factor": [2.0, 1.0],
        "resource_production_total": [100.0, 100.0],
    })
    state.tables["sp2_cities"] = pl.DataFrame({
        "id": [11, 12, 22], "region_id": [1, 1, 2], "population": [4, 9, 10],
        "longitude": [10.0, 11.0, 12.0], "latitude": [0.0] * 3,
    })
    volumes = [25, 50, 25, 50, 50]
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("population_15", volumes), pl.lit(0).alias("population_15_65"), pl.lit(0).alias("population_65"),
        pl.Series("resource_production", [[float(v)] * len(SP2_RESOURCE_PREFIXES) for v in volumes]),
    )
    ledger = {"id": [1, 2]}
    for prefix in SP2_RESOURCE_PREFIXES:
        for key, value in {
            "_export_desired": 100.0, "_import_desired": 60.0, "_export_order": 40.0,
            "_import_order": 10.0, "_meet_consumption": False, "_gvt_ctrl": prefix == "cereals",
            "_market_share": 0.5, "_export": 7.0,
        }.items():
            ledger[prefix + key] = [value, value]
    state.tables["sp2_country_resources"] = pl.DataFrame(ledger)
    change_control(state, [(2, 2)])
    assert state.tables["sp2_countries"]["capital_id"][0] == REGION_CAPITAL
    assert state.tables["sp2_countries"]["pop_political_control"][0] == 0
    change_control(state, [(1, 1), (2, 1), (3, 1)])
    countries = state.tables["sp2_countries"]
    assert countries["capital_id"][0] == 12
    assert countries["gvt_stability"][0] == pytest.approx(0.95**2)
    assert countries["pop_political_control"][0] == 100
    assert countries["resource_production_total"][0] == 200 * len(SP2_RESOURCE_PREFIXES)
    updated = state.tables["sp2_country_resources"].row(0, named=True)
    assert updated["cereals_export_desired"] == 200
    assert updated["cereals_import_desired"] == 60
    assert updated["cereals_export_order"] == 40 * 0.5 * 1.25 * 1.5 * 1.25
    assert updated["cereals_import_order"] == 10 * 0.5 * 1.25 * 1.5 * 1.25
    assert updated["cereals_export"] == 7
    assert updated["cereals_market_share"] == pytest.approx(200 / 301)
    assert updated["veg_fruits_export_order"] == 140
    assert updated["veg_fruits_import_order"] == 0
    change_control(state, [(1, 2)])
    assert state.tables["sp2_countries"]["capital_id"][0] == 22
