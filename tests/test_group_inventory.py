"""The SDK's earth and country shortcuts share Unit_List_Window_New."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.client_presentation import build_ui
from sp2.map_groups import activate_group
from sp2.military_ui_units import DesignSelection, Inventory, _inventory
from sp2.unit_list import _upkeep
from test_map_groups import deployed_world
from test_sp2_pillars import snapshot, ui_frame


def session():
    state = snapshot()
    state.globals["sp2_player_id"] = "me"
    state.tables["sp2_unit_groups"] = deployed_world().tables["sp2_unit_groups"]
    features = build_ui(Mock())
    panels = {p.id: p.factory() for feature in features for p in feature.panels}
    return state, features[0].context_actions, panels


def marker(*ids):
    frame = replace(
        ui_frame("2"),
        is_own_country=False,
        selected_unit_id=ids[-1],
        selected_unit_ids=frozenset(ids),
        context_unit_id=ids[-1],
        select_target=Mock(),
    )
    frame.ui.submenu.return_value = None
    frame.ui.menu_item.side_effect = lambda _, *, test_id: test_id == "map.view_units"
    return frame


def rows(state, panel, frame=None):
    frame = frame or ui_frame()
    assert panel.render(state, frame)
    if not frame.ui.row_list.called:
        return ()
    return frame.ui.row_list.call_args.args[2]


@pytest.mark.parametrize("visible", [False, True])
def test_deselect_clears_all_markers_and_closes_only_an_open_list(visible):
    state, menu, _ = session()
    frame = replace(
        marker("1", "2"), clear_unit_selection=Mock(),
        panel_visible=Mock(return_value=visible), toggle_panel=Mock(),
    )
    frame.ui.menu_item.side_effect = lambda _, *, test_id: test_id == "map.deselect"
    menu(state, frame)
    frame.clear_unit_selection.assert_called_once_with()
    frame.panel_visible.assert_called_once_with("UNIT_LIST")
    if visible:
        frame.toggle_panel.assert_called_once_with("UNIT_LIST")
    else:
        frame.toggle_panel.assert_not_called()
    frame.net_client.send_action.assert_not_called()
    frame.select_target.assert_not_called()


@pytest.mark.parametrize("entry", ["MIL", "BUDGET"])
def test_group_filter_does_not_escape_into_country_entry_points(entry):
    state, menu, panels = session()
    frame = marker("2")
    menu(state, frame)
    frame.select_target.assert_called_once_with("1", True)
    frame.open_panel.assert_called_once_with("UNIT_LIST")
    frame.net_client.send_action.assert_not_called()
    listing = panels["UNIT_LIST"]
    assert rows(state, listing) == ("unit_list.view_design.2",)
    click = (
        "military.open_unit_list"
        if entry == "MIL"
        else "budget.navigate.fixed-military-upkeep"
    )
    country = ui_frame(click=click)
    if entry == "MIL":
        panels[entry].render(state, country)
    else:
        budget = panels[entry]
        budget._navigation(country, budget.reset_unit_list)
    country.open_panel.assert_called_once_with("UNIT_LIST")
    assert rows(state, listing) == (
        "unit_list.view_design.1",
        "unit_list.view_design.2",
    )


def test_sorted_selection_resets_the_old_order_target_and_tracks_the_live_roster():
    state, menu, panels = session()
    menu(state, marker("2"))
    listing = panels["UNIT_LIST"]
    previous = ui_frame(unit_click="unit_list.view_design.2")
    rows(state, listing, previous)
    menu(state, marker("1", "2"))
    frame = ui_frame(click="unit_list.sell")
    assert rows(state, listing, frame) == ("unit_list.view_design.1",)
    frame.net_client.send_action.assert_not_called()
    state.tables["sp2_units"] = state.tables["sp2_units"].filter(
        pl.col("group_id") != 1
    )
    assert rows(state, listing) == ()


@pytest.mark.parametrize("selection", [("3",), ("999",), ("1", "3")])
def test_unavailable_group_cannot_open_a_country_inventory(selection):
    state, menu, _ = session()
    frame = marker(*selection)
    menu(state, frame)
    frame.open_panel.assert_not_called()
    frame.select_target.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_group_request_is_local_to_one_session():
    state, menu, panels = session()
    other, _, foreign = session()
    menu(state, marker("2"))
    assert len(rows(state, panels["UNIT_LIST"])) == 1
    assert len(rows(other, foreign["UNIT_LIST"])) == 2


def test_open_roster_follows_a_new_selection_but_not_a_stale_one():
    inventory = Inventory(DesignSelection())
    first = replace(ui_frame(), selected_unit_ids=frozenset({"10"}))
    inventory.follow_selection(first)
    opened = replace(first, panel_visible=lambda key: key == "UNIT_LIST")
    inventory.follow_selection(opened)
    assert inventory.group_id is None
    both = replace(opened, selected_unit_ids=frozenset({"10", "2"}))
    inventory.follow_selection(both)
    assert inventory.group_id == 2
    inventory.selected = 55
    inventory.pending = {"receipt": 55}
    inventory.follow_selection(opened)
    assert inventory.group_id == 10 and inventory.selected is None
    assert inventory.pending == {"receipt": 55}
    inventory.follow_selection(first)
    assert inventory.group_id is None


def priced_world():
    state, _, panels = session()
    state.globals["sp2_unit_type_labels"] = {"1": "Infantry", "9": "Air defense"}
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("display_type_id", [1, 9]),
        pl.Series("unit_type", [0, 0]),
        pl.Series("cost", [500.0, 600.0]),
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.75).alias("human_development")
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [0, 1, 1])
    )
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [2]})
    return state, panels["UNIT_LIST"]


@pytest.mark.parametrize(
    "key,first",
    [
        ("type", 1),
        ("name", 1),
        ("qty", 1),
        ("training", 1),
        ("upkeep", 1),
        ("value", 2),
        ("status", 2),
        ("forsale", 2),
    ],
)
def test_sdk_headers_toggle_direction_and_keep_unit_ids(key, first):
    state, listing = priced_world()
    frame = ui_frame(click="unit_list.sort." + key)
    desc = rows(state, listing, frame)
    assert desc == tuple(f"unit_list.view_design.{i}" for i in (first, 3 - first))
    assert rows(state, listing, frame) == desc[::-1]
    frame.net_client.send_action.assert_not_called()


def test_type_selection_uses_design_type_and_never_sends_hidden_row():
    state, listing = priced_world()
    frame = ui_frame(unit_click="unit_list.view_design.1")
    assert rows(state, listing, frame)[0] == "unit_list.view_design.2"
    selector = ui_frame(click="unit_list.train")
    combo = selector.ui.slots.return_value.combo_at
    combo.return_value = True, 2
    assert rows(state, listing, selector) == ("unit_list.view_design.2",)
    assert combo.call_args.args[3] == ("All", "Infantry", "Air defense")
    selector.net_client.send_action.assert_not_called()
    combo.return_value = True, 0
    assert len(rows(state, listing, selector)) == 2
    selector.net_client.send_action.assert_not_called()


def test_list_keeps_sale_badge_and_complete_quotes_inside_the_source_columns():
    state, listing = priced_world()
    state.globals["sp2_unit_type_labels"]["9"] = "Ballistic missile submarine"
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("cost", [500.0, 6_609_999_872.0]),
        pl.Series("name", ["Infantry", "An exceptionally long test name"]),
    )
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(10).alias("status")
    )
    frame = ui_frame()
    frame.ui.row_list.side_effect = None
    keys = rows(state, listing, frame)
    anchor, layout, _, draw = frame.ui.row_list.call_args.args
    frame.ui.adjust_layout.assert_called_once_with(anchor, width=766)
    assert layout.width == 753
    item = Mock()
    item.button_at.return_value = False
    draw(keys.index("unit_list.view_design.2"), item)
    cells = {call.args[0]: (call.args[1], call.kwargs) for call in item.text_at.call_args_list}
    assert cells["picSell"][0] == "$"
    assert cells["txtValue"][0] == "6,609,999,872"
    assert cells["txtStatus"][0] == "Ready to deploy"
    for column in ("txtStatus", "txtValue", "txtName", "txtType"):
        assert cells[column][1]["fallback_font_sizes"] == (11, 10, 9, 8)
    assert cells["txtQty"][1]["font_size"] == 12
    assert cells["txtName"][0] in item.button_at.call_args.kwargs["tooltip"]
    frame.net_client.send_action.assert_not_called()


def test_row_quote_uses_saved_type_cost_and_sale_precedes_training():
    state, _ = priced_world()
    army = _inventory(state, 1)
    owner = state.tables["sp2_countries"].row(0, named=True)
    assert _upkeep(army[0], owner, False, False) == 20000.0
    assert _upkeep(army[0], owner, False, True) == 50000.0
    assert _upkeep(army[0], owner, True, True) == 2000.0
    assert _upkeep(army[1], owner, False, False) == 3600.0
    assert _upkeep(army[0], {}, False, False) is None
    assert _upkeep(dict(army[0], cost=None), owner, False, False) is None


@pytest.mark.parametrize("uid", [1, 2])
def test_double_click_opens_only_the_equipment_design_after_sorting(monkeypatch, uid):
    state, listing = priced_world()
    monkeypatch.setattr("sp2.military_ui_units.monotonic", lambda: 10.0)
    frame = ui_frame(unit_click=f"unit_list.view_design.{uid}")
    rows(state, listing, frame)
    frame.open_panel.assert_not_called()
    rows(state, listing, frame)
    if uid == 1:
        frame.open_panel.assert_not_called()
    else:
        frame.open_panel.assert_called_once_with("UNIT_DESIGN")
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize(
    "uid,selection,principal,opens",
    [
        ("2", ("2",), "me", True),
        ("3", ("3",), "me", False),
        ("2", ("1",), "me", False),
        ("2", ("2",), "other", False),
        ("999", ("999",), "me", False),
    ],
)
def test_marker_activation_rechecks_ownership_and_current_selection(
    uid, selection, principal, opens
):
    state, _, _ = session()
    frame = replace(marker(*selection), activated_unit_id=uid)
    frame.net_client.player_id = principal
    view = Mock()
    activate_group(state, frame, view)
    if opens:
        view.assert_called_once_with(int(uid))
        frame.select_target.assert_called_once_with("1", True)
        frame.open_panel.assert_called_once_with("UNIT_LIST")
    else:
        view.assert_not_called()
        frame.select_target.assert_not_called()
        frame.open_panel.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def pick(state, panel, uid, *, ctrl=False):
    frame = replace(ui_frame(unit_click=f"unit_list.view_design.{uid}"), ctrl_down=ctrl)
    rows(state, panel, frame)
    frame.net_client.send_action.assert_not_called()
    frame.open_panel.assert_not_called()


def test_multi_sale_holds_the_buttons_until_every_receipt_and_reports_partial_failure():
    state, listing = priced_world()
    del state.tables["sp2_selling_units"]
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.lit(9).alias("display_type_id")
    )
    pick(state, listing, 1)
    pick(state, listing, 2, ctrl=True)
    pick(state, listing, 1, ctrl=True)
    pick(state, listing, 1, ctrl=True)
    rows(state, listing, ui_frame(click="unit_list.sort.qty"))
    sender = ui_frame(click="unit_list.sell")
    sender.net_client.send_action.side_effect = ["second", "first"]
    rows(state, listing, sender)
    orders = [call.args[0] for call in sender.net_client.send_action.call_args_list]
    assert [(a.unit_id, a.action_type, a.actor_country_id) for a in orders] == [
        (2, "sell_unit", 1),
        (1, "sell_unit", 1),
    ]
    state.journal.command_results.extend(
        [
            {
                "command_id": "first",
                "status": "rejected",
                "message": "Already training",
            },
            {"command_id": "elsewhere", "status": "executed"},
        ]
    )
    blocked = ui_frame(click="unit_list.sell")
    rows(state, listing, blocked)
    rows(state, listing, blocked)
    blocked.net_client.send_action.assert_not_called()
    state.journal.command_results.append({"command_id": "second", "status": "executed"})
    completed = ui_frame()
    rows(state, listing, completed)
    feedback = completed.ui.slots.return_value.text_at.call_args
    assert feedback.args[1] == "Executed 1/2 · #1 Already training"
    assert feedback.kwargs["tooltip"] == feedback.args[1]


def test_training_confirmation_uses_total_cost_longest_course_and_one_order():
    state, listing = priced_world()
    del state.tables["sp2_selling_units"]
    pick(state, listing, 2)
    pick(state, listing, 1, ctrl=True)
    for answer in ("cancel", "ok"):
        ask = ui_frame(click="unit_list.train")
        rows(state, listing, ask)
        ask.net_client.send_action.assert_not_called()
        assert ask.ui.window.call_args.kwargs["layout_template"] == "Generic_Question_Window"
        text = ask.ui.slots.return_value.text_at
        text.assert_any_call("lblMessage", "$616,000", font_size=14, offset=(2, 54), test_id="unit_list.training.cost")
        text.assert_any_call("lblMessage", "Up to 60 days", font_size=14, offset=(2, 30), test_id="unit_list.training.days")
        reply = ui_frame(click="unit_list.training." + answer)
        rows(state, listing, reply)
        if answer == "cancel":
            reply.net_client.send_action.assert_not_called()
        else:
            reply.net_client.send_action.assert_called_once()
            order = reply.net_client.send_action.call_args.args[0]
            assert order.training_units == ((2, 2, 32, 0), (1, 1, 400, 1))
            assert (order.action_type, order.actor_country_id, order.unit_id) == ("train_unit", 1, 2)
    repeated = ui_frame(click="unit_list.training.ok")
    rows(state, listing, repeated)
    repeated.net_client.send_action.assert_not_called()


def test_training_confirmation_expires_when_selected_quantity_changes():
    state, listing = priced_world()
    pick(state, listing, 1)
    rows(state, listing, ui_frame(click="unit_list.train"))
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns((pl.col("qty") + 1).alias("qty"))
    reply = ui_frame(click="unit_list.training.ok")
    rows(state, listing, reply)
    reply.net_client.send_action.assert_not_called()
    assert "Selection changed" in reply.ui.slots.return_value.text_at.call_args.args[1]


@pytest.mark.parametrize("reason", ["listed", "elite", "training"])
def test_ineligible_member_blocks_training_of_the_selection(reason):
    state, listing = priced_world()
    if reason != "listed":
        del state.tables["sp2_selling_units"]
        if reason == "elite":
            state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
                pl.Series("training", [3, 0, 1])
            )
        else:
            state.tables["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    pick(state, listing, 1)
    pick(state, listing, 2, ctrl=True)
    sender = ui_frame(click="unit_list.train")
    rows(state, listing, sender)
    sender.net_client.send_action.assert_not_called()
    assert sender.ui.window.call_count == 1


def test_sell_filters_infantry_and_plain_click_replaces_a_multi_selection():
    state, listing = priced_world()
    pick(state, listing, 1)
    sender = ui_frame(click="unit_list.sell")
    rows(state, listing, sender)
    sender.net_client.send_action.assert_not_called()
    pick(state, listing, 2, ctrl=True)
    pick(state, listing, 1)
    rows(state, listing, sender)
    sender.net_client.send_action.assert_not_called()
    pick(state, listing, 2, ctrl=True)
    rows(state, listing, sender)
    sender.net_client.send_action.assert_called_once()
    assert sender.net_client.send_action.call_args.args[0].unit_id == 2
    assert sender.net_client.send_action.call_args.args[0].action_type == "sell_unit"
