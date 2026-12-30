"""Foreign procurement uses builder designs, buyer authority and current treaty access."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import (
    foreign_builders,
    iterate_unit_production,
    production_days,
)
from src.shared.state import GameState
from test_military_commerce import commerce
from test_sp2_pillars import military_windows, ui_frame


def world(kind=11):
    state = commerce()
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(
        pl.lit(True).alias("activated"), pl.lit(True).alias("accept_foreign_order"),
        pl.lit(10_000_000_000.0).alias("gdp_value"), pl.lit(1/3).alias("infrastructure"),
    )
    t["sp2_treaties"] = pl.DataFrame({
        "treaty_type": [kind], "is_active": [True], "side_a_active": [[1, 2]],
        "side_b_active": [[]], "side_a_suspended": [[]],
    })
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.Series("designer_id", [0, 2]))
    t["sp2_common_config"] = pl.DataFrame({"selling_unit_cost_ratio": [1.4]})
    t["sp2_production_table"] = pl.DataFrame({
        "unit_type_id": [9], "time_before_production_days": [1.0], "units_per_day": [1.0],
    })
    return state


ORDER = SP2MilitaryAction("me", "build_units", 1, 2, design_id=2, qty=2, priority=3)


@pytest.mark.parametrize("kind", [0, 11])
def test_builder_list_and_authority_recheck(kind):
    game = world(kind)
    t = game.tables
    assert foreign_builders(t, 1) == {2}
    assert order_blocker(t, ORDER) is None
    for action in (
        replace(ORDER, priority=2), replace(ORDER, production_speed=1),
        replace(ORDER, design_id=1), replace(ORDER, qty=1_000_001),
    ):
        assert order_blocker(t, action)
        assert not execute_military_action(game, action).accepted
    disable = SP2MilitaryAction("ai", "refuse_foreign_orders", 2)
    assert not execute_military_action(game, replace(disable, player_id="me")).accepted
    assert not execute_military_action(game, replace(disable, target_country_id=1)).accepted
    assert execute_military_action(game, disable).accepted
    assert not execute_military_action(game, disable).accepted
    assert not foreign_builders(game.tables, 1)
    assert not execute_military_action(game, ORDER).accepted
    assert execute_military_action(game, replace(disable, action_type="accept_foreign_orders")).accepted
    t = game.tables
    assert foreign_builders(t, 1) == {2}
    assert t["sp2_countries"]["available_money"].to_list() == [10_000, 10_000]
    assert "sp2_production_queue" not in t


@pytest.mark.parametrize("reason", [
    "suspended", "inactive", "pending", "old", "invalid", "war", "embargo", "missing",
    "duplicate", "nuclear", "licence", "inactive_country",
])
def test_no_orders_or_payments_on_ineligible_source(reason):
    game = world()
    t = game.tables
    if reason in ("suspended", "inactive", "pending"):
        name, value = {
            "suspended": ("side_a_suspended", [1]), "inactive": ("is_active", False),
            "pending": ("side_a_active", [1]),
        }[reason]
        t["sp2_treaties"] = t["sp2_treaties"].with_columns(pl.Series(name, [value]))
    elif reason == "old":
        t["sp2_countries"] = t["sp2_countries"].drop("accept_foreign_order")
    elif reason == "invalid":
        t["sp2_common_config"] = pl.DataFrame({"selling_unit_cost_ratio": [float("nan")]})
    elif reason == "war":
        t["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    elif reason == "embargo":
        t["sp2_embargoes"] = pl.DataFrame({
            "source_country_id": [2], "target_country_id": [1], "weapon_embargo": [True],
        })
    elif reason == "missing":
        del t["sp2_common_config"]
    elif reason == "duplicate":
        t["sp2_countries"] = pl.concat([t["sp2_countries"], t["sp2_countries"].tail(1)])
    elif reason == "nuclear":
        t["sp2_unit_type_defs"] = t["sp2_unit_type_defs"].with_columns(pl.Series("category", [0, 4]))
    elif reason == "licence":
        t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.lit(1).alias("designer_id"))
    else:
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [True, False]))
    before = dict(t)
    assert order_blocker(t, ORDER)
    assert not execute_military_action(game, ORDER).accepted
    t = game.tables
    assert t.keys() == before.keys() and all(t[k].equals(v) for k, v in before.items())


@pytest.mark.parametrize("canceller,credit", [(1, 400), (2, 200)])
def test_partial_delivery_then_cancel_after_expiry(canceller, credit):
    game = world()
    t = game.tables
    item = t["sp2_unit_designs"].row(1, named=True)
    assert production_days(t, 2, item, 2, 0) == 3
    assert execute_military_action(game, ORDER).accepted
    assert t["sp2_countries"]["available_money"].to_list() == [8600, 10400]
    del t["sp2_treaties"]
    assert not foreign_builders(t, 1)
    assert iterate_unit_production(game, 1) == 0
    assert iterate_unit_production(game, 1) == 1
    assert t["sp2_units"].select("owner_id", "group_id", "design_id", "qty").row(-1) == (1, 4, 2, 1)
    cancel = SP2MilitaryAction("me" if canceller == 1 else "ai", "cancel_production", canceller, request_id=1)
    assert order_blocker(t, cancel) is None
    assert execute_military_action(game, cancel).accepted
    assert not execute_military_action(game, cancel).accepted
    assert game.tables["sp2_countries"]["available_money"].to_list() == [9050, 10000 + credit]


def test_exports_then_high_priority_then_fifo_with_shared_capacity():
    game = world()
    local = SP2MilitaryAction("ai", "build_units", 2, design_id=2, qty=1)
    for action in (local, replace(local, priority=3), local, ORDER, ORDER):
        assert execute_military_action(game, action).accepted
    assert game.tables["sp2_production_queue"]["request_id"].to_list() == [4, 5, 2, 1, 3]
    assert iterate_unit_production(game, 1) == 0
    assert iterate_unit_production(game, 1) == 1
    assert game.tables["sp2_production_queue"]["qty_shipped"].to_list() == [1, 0, 0, 0, 0]


def test_ui_uses_quoted_supplier_and_drops_stale_selection():
    game = world()
    windows = military_windows()
    panel = windows["UNIT_PRODUCTION"]
    frame = ui_frame(click="unit_production.build")
    slots = frame.ui.slots.return_value
    slots.toggle.side_effect = lambda *a, **kw: (a[2] == "unit_production.category.naval", False)
    slots.combo_at.side_effect = lambda *a, **kw: (True, 1) if a[4] == "unit_production.builder" else (False, a[2])
    frame.ui.table.return_value = 0
    assert panel.render(game, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert action == replace(ORDER, qty=1)
    assert any(c.args[1] == "700.00" for c in slots.text.call_args_list)
    assert panel.render(game, frame)
    assert windows["UNIT_DESIGN"].render(game, frame)
    slots.text_at.assert_any_call(
        "frmInner/frmUnitInfo/cboUnitName", "ASW", test_id="unit_design.detail.selected"
    )
    frame.net_client.send_action.assert_called_once()
    game.journal.command_results.append({"command_id": "ticket", "status": "rejected"})
    del game.tables["sp2_treaties"]
    retry = ui_frame(click="unit_production.build")
    assert panel.render(game, retry)
    retry.net_client.send_action.assert_not_called()


def test_delayed_cancel_cannot_remove_replacement_order():
    game = world()
    cancel = SP2MilitaryAction("me", "cancel_production", 1, request_id=1)
    assert execute_military_action(game, ORDER).accepted
    assert execute_military_action(game, cancel).accepted
    assert execute_military_action(game, ORDER).accepted
    assert not execute_military_action(game, cancel).accepted
    assert game.tables["sp2_production_queue"]["request_id"].to_list() == [2]


def test_missing_price_multiplier_is_not_silently_invented(tmp_path):
    from sp2_importer.parsers import parse_common_config

    path = tmp_path / "common.xml"
    path.write_text("<Config><InfantryValue>5000</InfantryValue></Config>")
    with pytest.raises(ValueError, match="SellingUnitCostRatio"):
        parse_common_config(path, strict_production=True)


def test_producer_holds_and_resumes_without_rebilling_or_losing_partial_work():
    game = world()
    assert execute_military_action(game, ORDER).accepted
    assert iterate_unit_production(game, 1) == 0
    assert iterate_unit_production(game, 1) == 1
    after = game.tables["sp2_countries"]
    hold = SP2MilitaryAction("ai", "production_priority", 2, request_id=1, priority=0)
    for invalid in (
        replace(hold, player_id="me", actor_country_id=1), replace(hold, priority=4),
        replace(hold, target_country_id=1), replace(hold, request_id=2),
    ):
        assert order_blocker(game.tables, invalid)
        assert not execute_military_action(game, invalid).accepted
    assert order_blocker(game.tables, hold) is None
    assert execute_military_action(game, hold).accepted
    assert iterate_unit_production(game, 1) == 0
    current = game.tables["sp2_production_queue"]
    assert current.select("request_id", "qty_accumulated", "qty_shipped", "priority").row(0) == (1, 1, 1, 0)
    assert execute_military_action(game, replace(hold, priority=3)).accepted
    assert iterate_unit_production(game, 1) == 1
    assert game.tables["sp2_production_queue"].is_empty()
    assert game.tables["sp2_countries"].equals(after)


def test_reprioritizing_reinserts_after_existing_peers():
    game = world()
    local = SP2MilitaryAction("ai", "build_units", 2, design_id=2, qty=1, priority=1)
    for action in (local, replace(local, priority=3), local, ORDER):
        assert execute_military_action(game, action).accepted
    change = SP2MilitaryAction("ai", "production_priority", 2, request_id=3, priority=3)
    assert execute_military_action(game, change).accepted
    assert game.tables["sp2_production_queue"]["request_id"].to_list() == [4, 2, 3, 1]


def test_visible_order_limit_counts_both_roles_and_never_charges_for_denial():
    state = world()
    state.tables["sp2_production_queue"] = pl.DataFrame({
        "request_id": range(1, 51), "builder_country_id": [1, 2] * 25,
        "destination_country_id": [2, 1] * 25,
    })
    before = state.tables["sp2_countries"]
    assert order_blocker(state.tables, ORDER) == "Production queue full"
    assert not execute_military_action(state, ORDER).accepted
    assert state.tables["sp2_countries"].equals(before)
    assert state.tables["sp2_production_queue"].height == 50


@pytest.mark.parametrize("actor,options", [
    (1, ("High", "Cancel")),
    (2, ("High", "Normal", "Low", "Hold", "Cancel")),
])
def test_queue_row_exposes_only_authorized_actions_and_waits_for_receipt(actor, options):
    from sp2.production_queue import draw_queue

    game = world()
    assert execute_military_action(game, ORDER).accepted
    frame = ui_frame()
    row = ui_frame().ui.slots.return_value
    frame.ui.row_list.side_effect = lambda path, template, keys, draw: draw(0, row)
    row.combo_at.return_value = (True, len(options) - 1)
    slot = frame.ui.slots.return_value
    action = draw_queue(game, frame, slot, actor, False)
    assert row.combo_at.call_args.args[3] == options
    assert action == SP2MilitaryAction("me", "cancel_production", actor, request_id=1)
    if actor == 2:
        row.combo_at.return_value = (True, 3)
        assert draw_queue(game, frame, slot, actor, False) == SP2MilitaryAction(
            "me", "production_priority", actor, request_id=1, priority=0
        )
    assert draw_queue(game, frame, slot, actor, True) is None
    assert row.combo_at.call_args.kwargs["enabled"] is False
    frame.net_client.send_action.assert_not_called()


def test_remaining_capacity_is_charged_to_the_builder_through_delivery():
    game = world()
    game.tables["sp2_countries"] = game.tables["sp2_countries"].with_columns(
        pl.lit(1e11).alias("gdp_value")
    )
    assert execute_military_action(game, replace(ORDER, qty=1)).accepted
    panel = military_windows()["UNIT_PRODUCTION"]

    def capacity(target, label, fraction):
        frame = ui_frame(target=target)
        slots = frame.ui.slots.return_value
        frame.ui.row_list.side_effect = lambda anchor, layout, ids, draw: [
            draw(i, slots) for i in range(len(ids))
        ]
        view = GameState(tables=game.tables)
        view.globals.update(game.globals, sp2_player_country_id=int(target))
        assert panel.render(view, frame)
        frame.net_client.send_action.assert_not_called()
        root = "frmRight/frmProduction/"
        values = [c.args[1] for c in slots.text.call_args_list if c.args[0] == root + "txtValue"]
        assert values == [label]
        bars = [c.args[1] for c in slots.meter.call_args_list if c.args[0] == root + "frmCapacity"]
        assert bars == ([] if fraction is None else [fraction])

    assert iterate_unit_production(game, 1) == 0
    capacity("2", "100%", 1.0)
    assert iterate_unit_production(game, 1) == 1
    assert game.tables["sp2_production_queue"].is_empty()
    capacity("1", "100%", 1.0)
    capacity("2", "50%", 0.5)
    assert iterate_unit_production(game, 1) == 0
    capacity("2", "100%", 1.0)
    game.tables["sp2_countries"] = game.tables["sp2_countries"].with_columns(
        pl.lit(1e8).alias("gdp_value")
    )
    capacity("2", "0%", 0.0)
    game.tables["sp2_countries"] = game.tables["sp2_countries"].drop("infrastructure")
    capacity("2", "--", None)
