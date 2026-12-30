"""Authored pillar paths, targets and SP2 read models without a display."""

from contextlib import nullcontext
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2 import military_panels, pillars
from sp2.systems.sp2_military import execute_military_action
from src.shared.state import GameState
from src.shared.ui_sdk import Frame


def snapshot():
    return SimpleNamespace(
        journal=SimpleNamespace(command_results=[]),
        globals={"sp2_player_country_id": 1},
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "gvt_type": [9, 6],
                    "gvt_approval": [0.7, 0.4],
                    "human_development": [0.68, 0.71],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "country_id": [1, 1, 2],
                    "population_15": [12, 8, 99],
                    "population_15_65": [67, 3, 99],
                    "population_65": [5, 5, 99],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2, 3],
                    "owner_id": [1, 1, 2],
                    "group_id": [1, 2, 3],
                    "qty": [400, 32, 100],
                    "design_id": [1, 2, 1],
                    "training": [1, 0, 0],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1, 2],
                    "name": ["Personnel", "ASW"],
                    "unit_type": [1, 9],
                    "designer_id": [1, 1],
                }
            ),
        },
    )


def ui_frame(target="", click="", unit_click=None):
    ui = Mock()
    ui.window.side_effect = lambda *a, **kw: nullcontext(True)
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    ui.input_text.return_value = (False, "")
    ui.button.side_effect = lambda *a, **kw: kw["test_id"] == click
    slots = ui.slots.return_value
    slots.button.side_effect = slots.button_at.side_effect = (
        lambda slot, label, test_id, **kw: test_id == click
    )
    slots.combo_at.return_value = (False, 0)
    slots.toggle.return_value = (False, False)
    ui.table.return_value = None
    def draw_rows(anchor, layout, identities, draw):
        for index, key in enumerate(identities):
            item = Mock()
            item.button_at.return_value = key == unit_click
            draw(index, item)

    ui.row_list.side_effect = draw_rows
    commands = Mock(player_id="me")
    commands.send_action.return_value = "ticket"
    return Frame(ui, commands, Mock(), target, True, has_panel=lambda pid: True)


@pytest.mark.parametrize(
    ("panel", "test_id", "destination"),
    (
        ("POL", "politics.open_laws", "INTERNAL_LAWS"),
        ("POL", "politics.open_treaties", "TREATIES"),
        ("MIL", "military.open_unit_list", "UNIT_LIST"),
        ("MIL", "military.open_reserves", "UNIT_RESERVES"),
        ("DEM", "demographics.open_budget", "BUDGET"),
    ),
)
def test_authored_navigation(panel, test_id, destination):
    frame = ui_frame(click=test_id)
    contract = next(p for p in pillars.panels() if p.id == panel)
    assert contract.factory().render(snapshot(), frame)
    frame.open_panel.assert_called_once_with(destination)
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("target", ["1", "2"])
def test_conventional_forces_use_the_authored_list_and_deployment_buttons(target):
    frame = ui_frame(target, "military.open_unit_list")
    assert pillars.MilitaryPanel().render(snapshot(), frame)
    slots = frame.ui.slots.return_value
    root = "frmConventionalWarfare/"
    expected = {
        root + "btnConventionalForcesMore": "military.open_unit_list",
        root + "btnDeploy": "military.open_reserves",
    }
    calls = [call for call in slots.button.call_args_list if call.args[0] in expected]
    assert len(calls) == 2
    assert {call.args[0]: call.args[2] for call in calls} == expected
    assert all(call.kwargs["enabled"] == (target == "1") for call in calls)
    assert not any(call.args[0] in expected for call in slots.button_at.call_args_list)
    if target == "1":
        frame.open_panel.assert_called_once_with("UNIT_LIST")
    else:
        frame.open_panel.assert_not_called()


def test_foreign_selection_and_ownership():
    frame = ui_frame("2", "politics.open_laws")
    assert pillars.PoliticsPanel().render(snapshot(), frame)
    frame.ui.slots.return_value.text.assert_any_call(
        "frmConstitutionalForm/txtValue", "Monarchy"
    )
    frame.ui.slots.return_value.text.assert_any_call("frmApproval/txtValue", "40%")
    frame.open_panel.assert_not_called()


def test_demographic_aggregation_and_hdi():
    frame = ui_frame()
    assert pillars.DemographicsPanel().render(snapshot(), frame)
    assert frame.ui.right_align_text.call_args.args[0] == "100"
    assert [c.args[:2] for c in frame.ui.meter.call_args_list] == [
        ("Youth: 20", 20),
        ("Working: 70", 70),
        ("Elderly: 10", 10),
        ("HDI Score: 0.68", 68),
    ]


def test_save_design_type_is_separate_from_legacy_simulation_field():
    import struct

    from sp2_importer.military_save_decoder import (
        parse_unit_designs_semantic,
        unit_designs_to_polars,
    )

    payload = bytearray(32)
    payload[5], payload[28] = 3, 9
    data = struct.pack("<II", 17, 0) + payload
    designs, end, _ = parse_unit_designs_semantic(data, 0, 1)
    assert end == len(data)
    assert unit_designs_to_polars(designs).select(
        "design_id", "unit_type", "display_type_id"
    ).row(0) == (17, 3, 9)


def test_branch_totals_and_unknown_design_class():
    state = snapshot()
    strengths, counts = pillars._forces(state, 1)
    assert strengths == {"LAND": 400, "NAVAL": 32}
    assert counts == {"LAND": 1, "NAVAL": 1}
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.lit(0).alias("unit_type")
    )
    assert pillars._forces(state, 1) is None
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("display_type_id", [1, 9])
    )
    assert pillars._forces(state, 1) == (strengths, counts)


def military_windows():
    return {p.id: p.factory() for p in military_panels.panels()}


def test_military_windows():
    windows = military_windows()
    assert set(windows) == {
        "UNIT_LIST",
        "UNIT_RESERVES",
        "UNIT_PRODUCTION",
        "UNIT_RESEARCH",
        "UNIT_DESIGN",
        "UNIT_MARKET",
        "COVERT_OPS",
        "WAR_LIST",
        "BATTLE_OVERVIEW",
        "STRATEGIC_WARFARE",
    }
    for key, panel in windows.items():
        frame = ui_frame()
        assert panel.render(snapshot(), frame)
        window = frame.ui.window.call_args.kwargs
        assert window["test_id"] == key.lower() + ".panel"
        frame.ui.slots.assert_called_once_with(window["layout_template"])
        frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize(
    ("action", "test_id"),
    (("train_unit", "unit_list.train"), ("sell_unit", "unit_list.sell")),
)
def test_unit_order_and_receipt(action, test_id):
    panel = military_windows()["UNIT_LIST"]
    state = snapshot()
    frame = ui_frame(click=test_id, unit_click="unit_list.view_design.1")
    assert panel.render(state, frame)
    assert frame.ui.row_list.call_args.args[2] == (
        "unit_list.view_design.1",
        "unit_list.view_design.2",
    )
    if action == "train_unit":
        frame.net_client.send_action.assert_not_called()
        frame = ui_frame(click="unit_list.training.ok")
        assert panel.render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert (
        order.action_type,
        order.player_id,
        order.actor_country_id,
        order.unit_id,
    ) == (action, "me", 1, 1)
    frame.ui.row_list.side_effect = None
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    state.journal.command_results.extend(
        (
            {"command_id": "ticket", "status": "rejected", "message": "Unauthorized"},
            {"command_id": "other", "status": "executed", "message": "Ignored"},
        )
    )
    received = ui_frame()
    assert panel.render(state, received)
    received.ui.slots.return_value.text_at.assert_any_call(
        "frmInner/frmList/frmAccuracy",
        "Unauthorized",
        tooltip="Unauthorized",
        test_id="unit_list.feedback",
    )
    assert state.tables["sp2_units"]["training"][0] == 1


def test_foreign_unit_information_restricted():
    frame = ui_frame("2", "unit_list.sell", unit_click="unit_list.view_design.1")
    for key, panel in military_windows().items():
        if key not in ("WAR_LIST", "BATTLE_OVERVIEW"):
            assert panel.render(snapshot(), frame)
    frame.ui.row_list.assert_not_called()
    frame.net_client.send_action.assert_not_called()


def test_reserve_training_and_design_inspection(monkeypatch):
    state = snapshot()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 2, 3],
            "owner_id": [1, 1, 2],
            "status": [0, 10, 10],
            "region_id": [0, 0, 0],
        }
    )
    windows = military_windows()
    frame = ui_frame(click="unit_reserves.train", unit_click="unit_reserves.row.2")
    monkeypatch.setattr("sp2.military_ui_units.monotonic", lambda: 10.0)
    assert windows["UNIT_RESERVES"].render(state, frame)
    assert frame.ui.row_list.call_args.args[2] == ("unit_reserves.row.2",)
    frame.net_client.send_action.assert_not_called()
    frame.open_panel.assert_not_called()
    answer = ui_frame(click="unit_reserves.training.ok")
    assert windows["UNIT_RESERVES"].render(state, answer)
    assert answer.net_client.send_action.call_args.args[0].unit_id == 2
    assert windows["UNIT_RESERVES"].render(state, frame)
    frame.open_panel.assert_called_once_with("UNIT_DESIGN")
    assert windows["UNIT_DESIGN"].render(state, frame)
    frame.ui.slots.return_value.text_at.assert_any_call(
        "frmInner/frmUnitInfo/cboUnitName", "ASW", test_id="unit_design.detail.selected"
    )
    assert military_windows()["UNIT_DESIGN"].render(state, frame)
    frame.ui.slots.return_value.text_at.assert_any_call(
        "frmInner/frmUnitInfo/cboUnitName",
        "Select a design",
        test_id="unit_design.detail.selected",
    )


def test_market_unlist_only_own_unit():
    state = snapshot()
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [2, 3]})
    frame = ui_frame(click="unit_market.unlist")
    frame.ui.table.return_value = 1
    market = military_windows()["UNIT_MARKET"]
    assert market.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    frame.ui.table.return_value = 0
    assert market.render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert (order.action_type, order.unit_id) == ("sell_unit", 2)


def test_selected_war_sides():
    state = snapshot()
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "war_id": [20],
            "master_attacking": [1],
            "master_defending": [2],
            "attacking_side": [[1, 3]],
            "defending_side": [[2]],
            "is_active": [True],
        }
    )
    frame = ui_frame()
    frame.ui.table.return_value = 0
    assert military_windows()["WAR_LIST"].render(state, frame)
    assert frame.ui.table.call_args_list[1].args[2] == (("Country 1",), ("Country 3",))
    assert frame.ui.table.call_args_list[2].args[2] == (("Country 2",),)


def test_market_actions_round_trip_with_authoritative_handler():
    source = snapshot()
    state = GameState(tables=source.tables)
    state.tables["sp2_unit_groups"] = pl.DataFrame({
        "group_id": [1, 2, 3, 4], "owner_id": [1, 1, 2, 1],
        "status": [0, 0, 0, 10], "region_id": [1, 1, 3, 0],
    })
    state.globals.update(source.globals, sp2_controller_countries={"me": 1, "ai": 2})
    inventory = military_windows()
    listing = ui_frame(click="unit_list.sell", unit_click="unit_list.view_design.2")
    assert inventory["UNIT_LIST"].render(state, listing)
    intent = listing.net_client.send_action.call_args.args[0]
    assert "sp2_selling_units" not in state.tables
    for forged in (
        replace(intent, player_id="ai"),
        replace(intent, actor_country_id=2),
        replace(intent, unit_id=3),
    ):
        assert not execute_military_action(state, forged).accepted
        assert "sp2_selling_units" not in state.tables
    assert execute_military_action(state, intent).accepted
    assert state.tables["sp2_units"]["group_id"].to_list() == [1, 4, 3]
    assert 2 not in state.tables["sp2_unit_groups"]["group_id"]
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [2]
    cancellation = ui_frame(click="unit_market.unlist")
    cancellation.ui.table.return_value = 0
    assert inventory["UNIT_MARKET"].render(state, cancellation)
    assert cancellation.ui.table.call_args.args[2] == (("32  ASW",),)
    cancellation.ui.slots.return_value.text_at.assert_any_call(
        "frmBorder/frmInner/frmDesignList/edtUnitName", "Country 1",
        offset=(3, 1), font_size=14, test_id="unit_market.seller",
    )
    cancel = cancellation.net_client.send_action.call_args.args[0]
    assert execute_military_action(state, cancel).accepted
    assert state.tables["sp2_selling_units"].is_empty()


def test_target_planner_drilldowns_are_local_and_never_launch():
    from sp2.strategic_dialogs import TargetPlanner

    state = snapshot()
    state.tables["sp2_territories"] = pl.DataFrame({"id": [5, 7], "country_id": [1, 2]})
    plan = TargetPlanner(phase="country")
    frame = ui_frame()
    slots = frame.ui.slots.return_value
    slots.combo_at.side_effect = lambda *args: (
        (True, 2) if args[-1] == "strategic.target.country_choice" else (False, 0)
    )
    plan.render(state, frame)
    assert plan.phase == "multiple"
    for click, phase in (
        ("strategic.multiple.missiles", "missiles"),
        ("strategic.missiles.confirm", "multiple"),
    ):
        current = ui_frame(click=click)
        plan.render(state, current)
        assert plan.phase == phase
        current.net_client.send_action.assert_not_called()
    plan.phase = "select"
    plan.render(state, replace(frame, selected_region_id=5))
    assert plan.phase == "select"
    plan.render(state, replace(frame, selected_region_id=7))
    assert (plan.phase, plan.country, plan.region) == ("country", 2, 7)
    frame.net_client.send_action.assert_not_called()

@pytest.mark.parametrize("missing", ["country_id", "population_65", "null", "negative"])
def test_incomplete_territory_counts_do_not_silently_reduce_population(missing):
    state = snapshot()
    regions = state.tables["sp2_territories"]
    if missing in ("null", "negative"):
        regions = regions.with_columns(pl.Series("population_65", [5, None if missing == "null" else -1, 99]))
    else:
        regions = regions.drop(missing)
    state.tables["sp2_territories"] = regions
    frame = ui_frame()
    assert pillars.DemographicsPanel().render(state, frame)
    assert frame.ui.right_align_text.call_args.args[0] == "N/A"


@pytest.mark.parametrize(
    ("incoming", "outgoing", "net"),
    [(False, False, "+1.00%"), (True, False, "-1.00%"), (False, True, "+2.00%"),
     (True, True, "+0.00%"), (None, True, "N/A")],
)
def test_border_flags_apply_to_migration_rates(incoming, outgoing, net):
    state = snapshot()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(incoming).alias("immigration_closed"),
        pl.lit(outgoing).alias("emigration_closed"),
        pl.lit(0.02).alias("immigration_level"), pl.lit(0.01).alias("emigration_level"),
    )
    frame = ui_frame()
    assert pillars.DemographicsPanel().render(state, frame)
    frame.ui.text.assert_any_call("Net migration: " + net)
