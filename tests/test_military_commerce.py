"""Military commerce requires authoritative prices, types, balances and receipts."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.state import GameState
from test_sp2_pillars import military_windows, snapshot, ui_frame


def commerce():
    source = snapshot()
    state = GameState(tables=source.tables)
    state.globals.update(source.globals, sp2_controller_countries={"me": 1, "ai": 2})
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(10000.0).alias("available_money"),
        pl.Series("mili_manpower_available", [12, 100]),
    )
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 2, 3, 4],
            "owner_id": [1, 1, 2, 1],
            "status": [0, 0, 10, 10],
            "region_id": [1, 1, 0, 0],
            "unit_count": [1, 1, 1, 0],
        }
    )
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.Series("unit_type_id", [1, 9]), pl.lit(500.0).alias("cost")
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_row_index(
        "id", offset=1
    )
    state.tables["sp2_unit_type_defs"] = pl.DataFrame(
        {"id": [1, 9], "category": [0, 3], "hp": [5, 100]}
    )
    return state


@pytest.mark.parametrize("value", ["", "0", "-2", "1.5", "1e2", "13", "9" * 5000])
def test_invalid_or_unavailable_quantity_never_places_a_smaller_order(value):
    state = commerce()
    panel = military_windows()["UNIT_PRODUCTION"]
    frame = ui_frame(click="unit_production.build")
    frame.ui.table.return_value = 0
    frame.ui.input_text.side_effect = lambda *a, entry=value, **kw: (True, entry)
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    slots = frame.ui.slots.return_value
    slots.text.assert_any_call("frmDesignList/frmCost/txtTotalCost", "N/A", test_id="unit_production.total")
    button = next(c for c in slots.button.call_args_list if c.args[2] == "unit_production.build")
    assert button.args[1] == "ENROLL" and not button.kwargs["enabled"] and "12" in button.kwargs["tooltip"]


def test_enrollment_shows_server_reserve_and_revalidates_typed_quantity():
    state = commerce()
    panel = military_windows()["UNIT_PRODUCTION"]
    frame = ui_frame()
    frame.ui.table.return_value = 0
    frame.ui.input_text.side_effect = lambda *a, **kw: (True, "12")
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    assert frame.ui.input_text.call_args.kwargs["anchor"] == (
        "Unit_Production_Window/frmDesignList/frmCost/frmQty/edtText"
    )
    slots = frame.ui.slots.return_value
    slots.text.assert_any_call("frmDesignList/frmCost/lblTotalUnits", "AVAILABLE")
    slots.text.assert_any_call("frmDesignList/frmCost/txtTotalCost", "6,000.00", test_id="unit_production.total")
    for available in (11, None, 0, 12):
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.Series("mili_manpower_available", [available, 100]),
        )
        attempt = ui_frame(click="unit_production.build")
        assert panel.render(state, attempt)
        attempt.ui.slots.return_value.text.assert_any_call(
            "frmDesignList/frmCost/txtUnitCost", "N/A" if available is None else str(available),
            test_id="unit_production.available",
        )
        if available == 12:
            assert attempt.net_client.send_action.call_args.args[0].qty == 12
        else:
            attempt.net_client.send_action.assert_not_called()


def test_enrollment_step_buttons_preserve_whole_numbers_above_float_precision():
    state = commerce()
    maximum = 16_777_218
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("mili_manpower_available", [maximum, 100]),
    )
    panel = military_windows()["UNIT_PRODUCTION"]
    frame = ui_frame(click="unit_production.quantity.up")
    frame.ui.input_text.return_value = (True, "16777217")
    frame.ui.table.return_value = 0
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    for direction in ("up", "down"):
        step = ui_frame(click="unit_production.quantity." + direction)
        assert panel.render(state, step)
        assert step.ui.input_text.call_args.args[1] == str(maximum)
        step.net_client.send_action.assert_not_called()
    confirm = ui_frame(click="unit_production.build")
    assert panel.render(state, confirm)
    assert confirm.net_client.send_action.call_args.args[0].qty == maximum - 1


def test_typed_used_unit_quantity_and_current_listing_limit():
    state = commerce()
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [3]})
    market = military_windows()["UNIT_MARKET"]
    for value in ("101", "2"):
        frame = ui_frame(click="unit_market.buy")
        frame.ui.table.return_value = 0
        frame.ui.input_text.return_value = (True, value)
        assert market.render(state, frame)
        assert frame.ui.input_text.call_args.kwargs["anchor"] == (
            "Unit_Buy_Used_Window/frmBorder/frmInner/frmDesignList/frmUpdatableValue1/edtText"
        )
        if value == "101":
            frame.net_client.send_action.assert_not_called()
        else:
            action = frame.net_client.send_action.call_args.args[0]
            assert action.qty == 2 and execute_military_action(state, action).accepted
            assert state.tables["sp2_countries"]["available_money"][0] == 9250


def test_production_request_and_domestic_cancel():
    state = commerce()
    panel = military_windows()["UNIT_PRODUCTION"]
    frame = ui_frame(click="unit_production.build")
    frame.ui.table.return_value = 0
    assert panel.render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert (
        order.action_type == "build_units" and order.qty == 1 and order.design_id == 1
    )
    assert order_blocker(state.tables, order) is None
    for invalid in (
        replace(order, target_country_id=2),
        replace(order, priority=4),
        replace(order, qty=-1),
    ):
        assert order_blocker(state.tables, invalid)
    assert execute_military_action(state, order).accepted
    assert state.tables["sp2_production_queue"].height == 1
    assert state.tables["sp2_countries"]["available_money"][0] == 9500
    state.journal.command_results.append({"command_id": "ticket", "status": "executed"})
    frame = ui_frame()

    def cancel_row(anchor, layout, keys, draw):
        assert keys == ("unit_production.queue.1",)
        row = ui_frame().ui.slots.return_value
        row.combo_at.return_value = (True, 4)
        draw(0, row)
        assert row.combo_at.call_args.args[3] == ("High", "Normal", "Low", "Hold", "Cancel")

    frame.ui.row_list.side_effect = cancel_row
    assert panel.render(state, frame)
    cancel = frame.net_client.send_action.call_args.args[0]
    assert cancel.action_type == "cancel_production"
    assert order_blocker(state.tables, cancel) is None
    assert order_blocker(state.tables, replace(cancel, actor_country_id=2))
    assert execute_military_action(state, cancel).accepted
    assert state.tables["sp2_production_queue"].is_empty()


def test_purchase_requires_real_pricing():
    state = commerce()
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [3]})
    market = military_windows()["UNIT_MARKET"]
    frame = ui_frame(click="unit_market.buy")
    frame.ui.table.return_value = 0
    assert market.render(state, frame)
    buy = frame.net_client.send_action.call_args.args[0]
    assert buy.action_type == "buy_used_unit" and buy.unit_id == 3
    assert order_blocker(state.tables, buy) is None
    assert order_blocker(state.tables, replace(buy, qty=101))
    assert execute_military_action(state, buy).accepted
    assert state.tables["sp2_countries"]["available_money"][0] == 9625
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].drop("cost")
    assert order_blocker(state.tables, buy)
    assert order_blocker(
        state.tables,
        SP2MilitaryAction(
            player_id="me",
            actor_country_id=1,
            action_type="build_units",
            design_id=1,
            qty=1,
        ),
    )


def test_malformed_order_tag_fails_closed():
    order = SP2MilitaryAction(
        player_id="me", actor_country_id=1, action_type="build_units"
    )
    assert (
        order_blocker(commerce().tables, replace(order, action_type=[]))
        == "Invalid military order"
    )


def test_shared_infantry_does_not_grant_foreign_or_nuclear_production():
    state = commerce()
    action = SP2MilitaryAction(
        player_id="me",
        actor_country_id=1,
        action_type="build_units",
        design_id=1,
        qty=1,
    )
    designs = state.tables["sp2_unit_designs"]
    state.tables["sp2_unit_designs"] = designs.with_columns(
        pl.lit(0).alias("designer_id")
    )
    assert order_blocker(state.tables, action) is None
    state.tables["sp2_unit_designs"] = designs.with_columns(
        pl.lit(2).alias("designer_id")
    )
    assert order_blocker(state.tables, action)
    state.tables["sp2_unit_designs"] = designs.with_columns(
        pl.lit(20).alias("unit_type_id")
    )
    assert order_blocker(state.tables, action) == "Nuclear research incomplete"


def test_import_rejects_missing_production_values(tmp_path):
    import pytest

    from sp2_importer.combat_data_parser import parse_unit_type_definitions
    from sp2_importer.parsers import parse_common_config

    path = tmp_path / "data.xml"
    path.write_text("<UNIT_TYPES><TYPE><ID>2</ID></TYPE></UNIT_TYPES>")
    with pytest.raises(ValueError, match="Incomplete unit type"):
        parse_unit_type_definitions(path, strict=True)
    with pytest.raises(ValueError, match="InfantryValue"):
        parse_common_config(path, strict_production=True)


def test_saved_design_characteristics_and_sdk_prices():
    import struct

    from sp2_importer.design_prices import design_price
    from sp2_importer.military_save_decoder import parse_unit_designs_semantic

    data = struct.pack("<II", 1, 0) + bytes(range(32))
    designs, _, _ = parse_unit_designs_semantic(data, 0, 1)
    assert designs[0].spec_levels == (18, 17, 12, 11, 10, 14, 16, 15, 13, 19, 5, 0)
    # Public SDK REAL32 results for a synthetic vector, independent of BYOD assets.
    levels = (*range(1, 11), 3, 4)
    expected = (
        5000,
        2352500,
        78800000,
        23155000,
        3161250,
        2650000,
        3557440000,
        33000000,
        224500000,
        8447649792,
        10159399936,
        500807991296,
        443920000,
        891340032,
        1114800000,
        2259599872,
        18147999744,
        60509999104,
        41813000192,
        81550000,
    )
    assert tuple(design_price(i, levels, 5000) for i in range(1, 21)) == expected
    assert design_price(1, levels, 7000) == 7000


def test_used_market_type_filter_keeps_quantities_visible_and_clears_a_stale_row():
    state = commerce()
    state.globals["sp2_unit_type_labels"] = {"1": "Infantry", "9": "ASW helicopter"}
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [2, 3]})
    market = military_windows()["UNIT_MARKET"]
    first = ui_frame()
    first.ui.table.return_value = 0
    assert market.render(state, first)
    assert first.ui.slots.return_value.combo_at.call_args.args[3] == ("Infantry", "ASW helicopter")
    assert first.ui.table.call_args.args[2] == (("100  Personnel",),)
    first.net_client.send_action.assert_not_called()
    switch = ui_frame(click="unit_market.buy")
    switch.ui.slots.return_value.combo_at.return_value = (True, 1)
    assert market.render(state, switch)
    assert switch.ui.table.call_args.args[2] == (("32  ASW",),)
    switch.net_client.send_action.assert_not_called()
    state.tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [3]})
    fallback = ui_frame(click="unit_market.buy")
    assert market.render(state, fallback)
    assert fallback.ui.table.call_args.args[2] == (("100  Personnel",),)
    fallback.net_client.send_action.assert_not_called()
