"""Globe bombardment menu selection and receipt behavior."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
from sp2.map_bombardment import MapBombardment
from test_group_split import setup_world
from test_sp2_pillars import ui_frame


def setup(monkeypatch):
    state = setup_world()
    state.globals.update(sp2_player_id="me", sp2_player_country_id=1)
    state.tables["sp2_territories"] = pl.DataFrame({"id": [10, 11], "country_id": [2, 1]})
    frame = replace(ui_frame("2"), selected_unit_id="4", selected_unit_ids=frozenset({"4", "5"}), show_message=Mock())
    frame.ui.menu_item.return_value = True
    frame.net_client.send_action.side_effect = ["one", "two"]
    monkeypatch.setattr("sp2.map_bombardment.capable_fleets", lambda tables, actor: {4, 5, 6})
    monkeypatch.setattr("sp2.map_bombardment.offshore_points", lambda tables, region: ((1.0, 2.0),))
    return state, frame


def test_selected_fleets_and_receipt(monkeypatch):
    state, frame = setup(monkeypatch)
    menu = MapBombardment()
    menu.menu(state, frame, 10)
    orders = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert [order.group_id for order in orders] == [4, 5]
    assert all(order.action_type == "bombard_region" and order.target_country_id == 2 and order.target_region_id == 10 for order in orders)
    frame.ui.menu_item.assert_called_once_with("Bombard region", test_id="map.bombard_region")
    state.journal.command_results.append({"command_id": "one", "status": "rejected", "message": "Control changed"})
    menu.render(state, frame)
    frame.show_message.assert_called_once_with("Bombard region", "Fleet 4: Control changed")
    assert menu.pending == {"two": 5}


def test_fallback_and_guards(monkeypatch):
    state, frame = setup(monkeypatch)
    monkeypatch.setattr("sp2.map_bombardment.capable_fleets", lambda tables, actor: {6})
    menu = MapBombardment()
    menu.menu(state, frame, 10)
    assert frame.net_client.send_action.call_args.args[0].group_id == 6
    frame.net_client.send_action.reset_mock()
    menu.menu(state, replace(frame, net_client=Mock(player_id="other")), 10)
    menu.menu(state, frame, 11)
    monkeypatch.setattr("sp2.map_bombardment.offshore_points", lambda tables, region: ())
    menu.menu(state, frame, 10)
    frame.net_client.send_action.assert_not_called()
