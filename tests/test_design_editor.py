"""Original design window restrictions, player intent and asynchronous catalogue updates."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.design_editor import DesignEditor
from sp2.design_rules import design_limits, design_types
from sp2.military_orders import order_blocker
from sp2.military_ui_units import Design, DesignSelection
from sp2.research_orders import research_record
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_sp2_pillars import ui_frame
from test_sp2_production_research_market import _base_military_state

from sp2_importer.design_prices import DESIGN_FIELDS

# Public SDK characteristic order. One complete minimum per design family.
MINIMUM = {
    2: "111110000001", 3: "111110000001", 4: "110001111001", 5: "111110000001",
    6: "111110000001", 7: "111111111011", 8: "111110000011", 9: "110001111011",
    10: "111111111011", 11: "111111111011", 12: "110001111011",
    13: "111110000011", 14: "111110000011", 15: "111110000011", 16: "111110000011",
    17: "110001111011", 18: "110001111011", 19: "110001100011", 20: "000000111000",
}


def state_for_design():
    state = _base_military_state()
    state.globals["sp2_player_country_id"] = 1
    state.tables["sp2_unit_type_defs"] = pl.DataFrame({
        "id": range(1, 21), "category": [0] + [1] * 5 + [2, 2, 3, 2, 2, 2] + [3] * 7 + [4],
    })
    state.tables["sp2_country_research"] = pl.DataFrame([research_record(1, (2.9,) * 125)])
    return state


def design(kind):
    return SP2MilitaryAction(
        "player", "create_design", 1, unit_type_id=kind, design_name="Model",
        design_specs=dict(zip(DESIGN_FIELDS, map(int, MINIMUM[kind]), strict=True)),
    )


@pytest.mark.parametrize("kind", MINIMUM)
def test_minimum_design_and_each_required_or_locked_level(kind):
    state = state_for_design()
    action = design(kind)
    assert order_blocker(state.tables, action) is None
    for name, level in action.design_specs.items():
        for invalid in ([0, 3] if level else [3]):
            assert order_blocker(state.tables, replace(action, design_specs={**action.design_specs, name: invalid}))
    assert execute_military_action(state, action).accepted
    row = state.tables["sp2_unit_designs"].tail(1).row(0, named=True)
    assert row["unit_type_id"] == kind and row["designer_id"] == 1
    assert all(row[name] == value for name, value in action.design_specs.items())


@pytest.mark.parametrize("kind", [3, 13, 14, 15, 16])
def test_one_complete_armament_group_is_enough(kind):
    tables = state_for_design().tables
    action = design(kind)
    alternative = design(4 if kind == 3 else 17).design_specs
    assert order_blocker(tables, replace(action, design_specs=alternative)) is None
    assert order_blocker(tables, replace(action, design_specs={**alternative, "missile_payload": 0}))


def test_reject_unavailable_or_malformed_design_orders():
    tables = state_for_design().tables
    action = design(2)
    assert set(design_types(tables, True)) == MINIMUM.keys()
    assert order_blocker(tables, design(20), nuclear=False)
    for changes in (
        {"qty": 2}, {"design_id": 1}, {"unit_type_id": 1}, {"unit_type_id": 21},
        {"design_name": " "}, {"design_name": "x" * 31}, {"design_name": "a\nb"},
        {"design_specs": None}, {"design_specs": {"armor": 1}},
        *({"design_specs": {**action.design_specs, key: value}} for key, value in (
            ("armor", True), ("armor", 1.5), ("stealth", 1), ("countermeasures", 1),
            ("missile_damage", 1), ("unknown", 0),
        )),
    ):
        assert order_blocker(tables, replace(action, **changes))
    research = tables["sp2_country_research"]
    for bad in (
        research.clear(), research.drop("max_ground_speed"), pl.concat([research, research]),
        *(research.with_columns(pl.lit(value).alias("max_ground_speed")) for value in (None, float("nan"), -1, 11)),
    ):
        tables["sp2_country_research"] = bad
        assert order_blocker(tables, action)
    del tables["sp2_country_research"]
    assert order_blocker(tables, action)


def test_catalog_compares_distinct_selections_and_counts_only_local_inventory():
    state = state_for_design()
    state.tables["sp2_units"] = pl.DataFrame({
        "owner_id": [1, 1, 2, 1], "design_id": [1, 1, 1, 2], "qty": [4, 7, 99, 3],
    })
    panel = Design(DesignSelection())
    frame = ui_frame("1")
    slots = frame.ui.slots.return_value
    frame.ui.table.side_effect = [0, 1, 1]
    for _ in range(3):
        slots.text_at.reset_mock()
        panel.render(state, frame, slots)
    lines = [call.args[1] for call in slots.text_at.call_args_list]
    assert "In inventory   11" in lines
    assert "Cost vs Base Tank   -195,000" in lines
    frame.net_client.send_action.assert_not_called()


def test_foreign_catalog_never_opens_an_editor_or_sends_a_command():
    state = state_for_design()
    panel = Design(DesignSelection())
    frame = replace(ui_frame("2", "unit_design.create.open"), is_own_country=False)
    slots = frame.ui.slots.return_value
    panel.render(state, frame, slots)
    assert slots.button.call_args.kwargs["enabled"] is False
    assert panel.editor is None
    frame.net_client.send_action.assert_not_called()


def test_editor_rechecks_research_and_clears_levels_on_type_change():
    state = state_for_design()
    action = design(2)
    editor = DesignEditor(1, 2, "Model", action.design_specs.copy())
    frame = ui_frame(click="unit_design.create.confirm")
    frame.ui.input_text.return_value = (False, "")
    slots = frame.ui.slots.return_value
    slots.meter_slider.return_value = (False, 0)
    slots.combo_at.return_value = (True, 2)
    editor.render(state, frame)
    assert editor.kind == 4 and not any(editor.specs.values())
    frame.net_client.send_action.assert_not_called()
    assert design_limits(state.tables, 1, 4, 1)["gun_damage"] == 0
    slots.combo_at.return_value = (False, 2)
    editor.specs = design(4).design_specs.copy()
    editor.render(state, frame)
    editor.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.append({"command_id": "ticket", "status": "rejected", "message": "Locked"})
    assert editor.receive(state) is None
    assert not editor.closed and editor.message == "Locked" and not editor.pending


@pytest.mark.parametrize("receipt_first", [True, False])
def test_new_selection_requires_both_commit_and_matching_receipt(receipt_first):
    state = state_for_design()
    action = design(2)
    assert execute_military_action(state, action).accepted
    first = state.tables["sp2_unit_designs"]["design_id"].max()
    editor = DesignEditor(1, 2, "Model", action.design_specs.copy(), pending="ticket", previous_id=first)
    state.journal.command_results.append({"command_id": "unrelated", "status": "executed"})
    receipt = {"command_id": "ticket", "status": "executed"}
    if receipt_first:
        state.journal.command_results.append(receipt)
    else:
        assert execute_military_action(state, action).accepted
    assert editor.receive(state) is None and not editor.closed
    if receipt_first:
        assert execute_military_action(state, action).accepted
    else:
        state.journal.command_results.append(receipt)
    assert editor.receive(state) == first + 1 and editor.closed
