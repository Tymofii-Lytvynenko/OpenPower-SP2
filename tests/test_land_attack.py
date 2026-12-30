"""Land attacks bind neutral entry and visible markers to the server controller."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.battle_map import battle_markers
from sp2.map_groups import AttackConfirmation, deployed_groups, move_selected
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from src.shared.ui_sdk import UnitDrop
from test_group_merge import meeting
from test_land_routes import group, set_access
from test_player_movement import order
from test_sp2_pillars import ui_frame

from sp2_importer.combat_data_parser import (
    parse_combat_efficiency_text,
    parse_unit_type_characteristics,
)


def border():
    state = meeting()
    state.globals.update(sp2_player_id="me", sp2_player_country_id=1)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [1, 2, 1, 1, 2])
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("region_id", [1, 1, 2]),
        pl.Series("longitude", [179.0, 179.0, -178.75]),
    )
    return state


def attack(**changes):
    return replace(order(attack_country_id=2, attack_group_id=3), **changes)


@pytest.mark.parametrize("reverse", [False, True])
def test_first_contact_stays_at_the_landing_after_lower_id_reinforces(reverse):
    state = border()
    if reverse:
        state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].reverse()
    assert execute_military_action(state, attack(group_id=2)).accepted
    assert advance_group_movements(state, 2) == 2
    initial = battle_markers(state).select("anchor_longitude", "anchor_latitude")
    assert initial.rows() == [(-178.75, 0.0)]
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 2) == 2
    assert group(state)["longitude"] == -179.0
    assert battle_markers(state).select(initial.columns).equals(initial)
    arena = state.tables["sp2_combat_arenas"]
    assert arena.select("longitude", "latitude").rows() == initial.rows()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].filter(pl.col("group_id") != 2)
    assert battle_markers(state).select(initial.columns).equals(initial)


def test_regional_contact_uses_both_positions_across_the_date_line():
    state = border()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(179.0).alias("longitude"),
        pl.Series("latitude", [0.0, 0.0, 0.5]),
    )
    assert execute_military_action(state, order(attack_country_id=2)).accepted
    assert advance_group_movements(state, 2) == 2
    assert group(state)["longitude"] == -179.0
    arena = state.tables["sp2_combat_arenas"]
    assert arena.select("longitude", "latitude").rows() == [(-180.0, 0.25)]
    assert battle_markers(state).select("anchor_longitude", "anchor_latitude").rows() == [(-180.0, 0.25)]


def test_foreign_marker_follows_inspection_and_war_but_never_authority():
    state = border()
    assert deployed_groups(state)["id"].to_list() == ["1", "2"]
    assert deployed_groups(state, 2)["id"].to_list() == ["1", "2", "3"]
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="1",
        context_unit_id="3",
        selected_region_id=None,
    )
    frame.ui.menu_item.return_value = True
    move_selected(state, frame, 2)
    frame.ui.menu_item.assert_called_once_with("Attack", test_id="map.attack_selected")
    frame.net_client.send_action.assert_called_once_with(attack())
    frame.net_client.send_action.reset_mock()
    move_selected(state, replace(frame, selected_unit_id="3", selected_region_id=1), 2)
    frame.net_client.send_action.assert_not_called()
    assert order_blocker(state.tables, attack()) is None
    result = execute_military_action(state, attack())
    assert result.accepted and result.war_id == 1
    assert deployed_groups(state)["id"].to_list() == ["1", "2", "3"]
    assert group(state)["action_at_dest"] == 1
    assert advance_group_movements(state, 2) == 2
    assert group(state)["status"] == 5 and group(state)["longitude"] == -178.75
    assert group(state)["action_at_dest"] == 0 and not group(state)["attack_country_id"]
    assert state.tables["sp2_combat_arenas"]["is_active"].item()
    assert state.tables["sp2_territories"]["military_owner_id"][1] == 2


def test_shared_access_exposes_group_without_attack():
    state = border()
    set_access(state)
    assert deployed_groups(state)["id"].to_list() == ["1", "2", "3"]
    frame = replace(
        ui_frame(), selected_unit_id="1", context_unit_id="3", selected_region_id=None
    )
    move_selected(state, frame, 2)
    frame.ui.menu_item.assert_not_called()
    assert order_blocker(state.tables, attack())
    assert not execute_military_action(state, attack()).accepted


@pytest.mark.parametrize("drag", [False, True])
@pytest.mark.parametrize("confirm", [True, False])
def test_neutral_entry_keeps_pending_orders_local_until_explicit_decision(confirm, drag):
    state = border()
    prompt = AttackConfirmation()
    frame = replace(
        ui_frame(click="unit.attack.yes" if confirm else "unit.attack.no"),
        selected_unit_id="1",
        selected_unit_ids=frozenset(("1", "2")),
        selected_region_id=1 if drag else 2,
        context_unit_id="3" if drag else None,
        unit_drop=UnitDrop(frozenset(("1", "2")), 2) if drag else None,
    )
    frame.ui.menu_item.return_value = True
    move_selected(state, frame, confirmation=prompt)
    if drag:
        frame.ui.menu_item.assert_not_called()
    assert len(prompt.orders) == 2
    frame.net_client.send_action.assert_not_called()
    prompt.render(state, replace(frame, selected_region_id=4))
    assert not prompt.orders
    assert (
        frame.ui.window.call_args.kwargs["layout_template"] == "Unit_Attack_Confirm_Window"
    )
    assert frame.net_client.send_action.call_count == (2 if confirm else 0)
    for call in frame.net_client.send_action.call_args_list:
        action = call.args[0]
        assert (
            action.target_region_id == 2
            and action.attack_country_id == 2
            and not action.attack_group_id
        )
        assert execute_military_action(state, action).accepted
    if confirm:
        assert state.tables["sp2_wars"].height == 1
    else:
        assert "sp2_wars" not in state.tables


@pytest.mark.parametrize(
    "changes",
    [
        {"attack_group_id": 1},
        {"attack_group_id": 999},
        {"attack_country_id": 0},
        {"group_id": 3},
        {"merge_with_group_id": 2},
        {"attack_group_id": True},
        {"attack_country_id": 1},
        {"target_region_id": 4},
        {"target_country_id": 2},
        {"action_type": "cancel_move"},
        {"travel_days": 0.01},
        {"player_id": "foreign"},
    ],
)
def test_forged_or_stale_attack_is_atomic(changes):
    state = border()
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    assert not execute_military_action(state, attack(**changes)).accepted
    assert before.keys() == state.tables.keys()
    assert all(state.tables[k].equals(v) for k, v in before.items())
    assert revisions == state._table_revisions


def test_disconnected_target_rolls_back_the_whole_declaration():
    state = border()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [179.0, 179.0, 160.0])
    )
    before = dict(state.tables)
    assert order_blocker(state.tables, attack()) is None
    result = execute_military_action(state, attack())
    assert not result.accepted and "route" in result.reason
    assert before.keys() == state.tables.keys()
    assert all(state.tables[k].equals(v) for k, v in before.items())


@pytest.mark.parametrize(("status", "days"), [(0, 0), (1, 0), (1, 1)])
def test_peace_revokes_the_order_before_another_declaration(status, days):
    state = border()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [status, 1, 1])
    )
    assert execute_military_action(state, attack()).accepted
    if days:
        assert advance_group_movements(state, days) == 1
    origin = group(state)["region_id"]
    assert execute_military_action(state, SP2MilitaryAction("me", "offer_peace", 1, war_id=1)).accepted
    stopped = group(state)
    assert stopped["region_id"] == stopped["move_region_id"] == origin
    assert stopped["status"] == status and stopped["move_days_remaining"] == 0
    assert stopped["path_waypoints"] == stopped["path_node_ids"] == []
    assert stopped["attack_country_id"] == stopped["action_at_dest"] == stopped["waypoint_count"] == 0
    assert stopped["attack_longitude"] is stopped["attack_latitude"] is None
    assert execute_military_action(state, SP2MilitaryAction("me", "declare_war", 1, 2)).accepted
    assert advance_group_movements(state, 8) == 0
    assert group(state) == stopped and "sp2_combat_arenas" not in state.tables


def test_only_settlement_of_the_last_opposing_war_cancels_the_route():
    state = border()
    assert execute_military_action(state, attack()).accepted
    moving = state.tables["sp2_unit_groups"]
    wars = state.tables["sp2_wars"]
    second = wars.with_columns(pl.lit(2, dtype=wars.schema["war_id"]).alias("war_id"))
    state.tables["sp2_wars"] = pl.concat([wars, second])
    offer = SP2MilitaryAction("me", "offer_peace", 1, war_id=1)
    assert execute_military_action(state, offer).accepted
    assert state.tables["sp2_unit_groups"].equals(moving)
    assert execute_military_action(state, replace(offer, war_id=2)).accepted
    assert not group(state)["path_waypoints"]


def test_offer_preserves_routes_until_both_coalitions_agree():
    state = border()
    assert execute_military_action(state, attack()).accepted
    wars = state.tables["sp2_wars"]
    state.tables["sp2_wars"] = wars.with_columns(
        pl.lit(False).alias("defender_wants_peace"),
        pl.Series("defending_side", [[2, 3]]),
    )
    groups = state.tables["sp2_unit_groups"]
    rows = groups.to_dicts()
    rows[1] = dict(rows[0], group_id=2, attack_country_id=3)
    rows[2] = dict(rows[0], group_id=3, owner_id=2, attack_country_id=1, region_id=2, move_region_id=1)
    moving = pl.DataFrame(rows, schema=groups.schema)
    state.tables["sp2_unit_groups"] = moving
    offer = SP2MilitaryAction("me", "offer_peace", 1, war_id=1)
    assert execute_military_action(state, offer).accepted
    assert state.tables["sp2_unit_groups"].equals(moving)
    state.globals["sp2_controller_countries"]["defender"] = 2
    assert execute_military_action(state, SP2MilitaryAction("defender", "offer_peace", 2, war_id=1)).accepted
    stopped = state.tables["sp2_unit_groups"]
    assert stopped["attack_country_id"].to_list() == [0, 0, 0]
    assert stopped["path_waypoints"].to_list() == [[], [], []]
    assert stopped["region_id"].equals(moving["region_id"])


def test_failed_peace_publication_rolls_back_route_and_war(monkeypatch):
    state = border()
    assert execute_military_action(state, attack()).accepted
    before = dict(state.tables)
    revisions = dict(state._table_revisions)

    def fail(*args, **kwargs):
        assert not group(state)["path_waypoints"]
        raise RuntimeError("publication failed")

    monkeypatch.setattr("sp2.systems.sp2_military.publish_war_news", fail)
    with pytest.raises(RuntimeError, match="publication failed"):
        execute_military_action(state, SP2MilitaryAction("me", "offer_peace", 1, war_id=1))
    assert before.keys() == state.tables.keys()
    assert all(state.tables[key].equals(table) for key, table in before.items())
    assert revisions == state._table_revisions


def test_peace_cancels_attack_even_if_access_is_later_granted():
    state = border()
    assert execute_military_action(state, attack()).accepted
    state.tables["sp2_wars"] = state.tables["sp2_wars"].clear()
    set_access(state)
    assert advance_group_movements(state, 2) == 0
    assert group(state)["region_id"] == 1 and group(state)["action_at_dest"] == 0


def test_production_tables_reject_truncation_before_padding(tmp_path):
    with pytest.raises(ValueError, match="matrix"):
        parse_combat_efficiency_text(
            "Gun Efficiency\n1 2\nMissile Efficiency\n1", strict=True
        )
    file = tmp_path / "types.xml"
    file.write_text("<root><UnitType><Type>1</Type></UnitType></root>")
    with pytest.raises(ValueError, match="characteristic"):
        parse_unit_type_characteristics(file, strict=True)


@pytest.mark.parametrize("selection", [("1",), ("1", "3"), ("1", "999")])
def test_drop_does_not_retarget_after_selection_change_or_invalid_member(selection):
    state = border()
    prompt = AttackConfirmation()
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="1",
        selected_unit_ids=frozenset(selection),
        unit_drop=UnitDrop(frozenset(("1", "2") if len(selection) == 1 else selection), 2),
    )
    move_selected(state, frame, 2, prompt)
    frame.net_client.send_action.assert_not_called()
    frame.ui.menu_item.assert_not_called()
    assert not prompt.orders


def test_drop_reuses_authorized_region_order_and_ignores_another_pending_confirmation():
    state = border()
    prompt = AttackConfirmation()
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="1",
        selected_unit_ids=frozenset(("1", "2")),
        selected_region_id=2,
        context_unit_id="3",
        unit_drop=UnitDrop(frozenset(("1", "2")), 3),
    )
    move_selected(state, frame, 2, prompt)
    frame.ui.menu_item.assert_not_called()
    orders = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert orders == [order(group_id=gid, target_region_id=3) for gid in (1, 2)]
    assert all(execute_military_action(state, action).accepted for action in orders)
    frame.net_client.send_action.reset_mock()
    prompt.orders = (attack(),)
    move_selected(state, frame, 2, prompt)
    assert prompt.orders == (attack(),)
    frame.net_client.send_action.assert_not_called()
