"""Player economic orders must settle once, through authoritative tables only."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.economy_details import ResourcesPanel, TradePanel
from sp2.economy_orders import ResourcePolicyAction, TradeAction, execute_economy
from sp2.session_host import SP2HeadlessSession
from src.server.session import headless_services
from test_economy_windows import scene
from test_sp2_p0_p1 import _synthetic_session_state


def world():
    state = _synthetic_session_state()
    state.globals.update(
        sp2_player_country_id=1, sp2_controller_countries={"human": 1, "peer": 2}
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.12).alias("global_tax_mod")
    )
    state.tables["sp2_country_resources"] = pl.DataFrame(
        {
            "id": [1, 2],
            "cereals_taxes": [0.1, 0.5],
            "cereals_legal": [False, True],
            "cereals_meet_consumption": [True, False],
            "cereals_gvt_ctrl": [False, True],
            "cereals_import_order": [0.0, 0.0],
            "cereals_export_order": [0.0, 0.0],
            "meat_taxes": [0.1, 0.5],
            "meat_gvt_ctrl": [False, True],
        }
    )
    return state


def test_resource_update_validates_whole_package_before_settlement():
    state = world()
    before = dict(state.tables)
    changes = (
        ("cereals_gvt_ctrl", True),
        ("cereals_legal", True),
        ("global_tax_mod", 0.25),
        ("meat_taxes", 0.2),
        ("cereals_meet_consumption", False),
        ("cereals_export_order", 11000000.0),
    )
    order = ResourcePolicyAction("human", 1, changes)
    for invalid in (
        replace(order, actor_country_id=2),
        replace(order, changes=changes + (("cereals_import_order", 9.0),)),
        replace(order, changes=changes + (("cereals_taxes", 0.3),)),
        replace(order, changes=changes + (("meat_taxes", 0.4),)),
        replace(order, changes=changes + (("meat_legal", 0),)),
        replace(order, changes=changes + (("cereals_import_order", float("nan")),)),
        replace(order, changes=changes + (("personal_income_tax", 0.0),)),
    ):
        assert not execute_economy(state, invalid).accepted
        assert all(table.equals(state.tables[name]) for name, table in before.items())
    assert execute_economy(state, order).accepted
    current = state.tables["sp2_country_resources"]
    assert current.row(1) == before["sp2_country_resources"].row(1)
    assert current["cereals_export_order"][0] == 11000000.0
    assert current["meat_taxes"][0] == 0.2
    assert state.tables["sp2_countries"]["global_tax_mod"][0] == 0.25


def test_policy_draft_switches_sectors_and_sends_one_receipted_request():
    state = world()
    panel = ResourcesPanel()
    for idx in (1, 2):
        _, frame = scene("resources.policy.tax.increment")
        frame.ui.table.return_value = idx
        frame.ui.slots.return_value.toggle.return_value = (False, False)
        assert panel.render(state, frame)
    _, frame = scene("resources.apply")
    frame.ui.slots.return_value.toggle.return_value = (False, False)
    assert panel.render(state, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert dict(action.changes) == {"cereals_taxes": 0.11, "meat_taxes": 0.11}
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    assert execute_economy(state, action).accepted
    state.journal.command_results.append({"command_id": "cmd-1", "status": "executed"})
    assert panel.render(state, frame)
    assert not panel.policy.dirty


@pytest.mark.parametrize("order", [
    TradeAction("human", 1, "propose", target_country_id=1, give_cash=10),
    TradeAction("human", 1, "propose", target_country_id=2, days=366, give_cash=10),
    TradeAction("human", 1, "reject", offer_id=1),
    TradeAction("peer", 2, "withdraw", offer_id=1),
])
def test_invalid_terms_and_wrong_side_cannot_close_or_change_offer(order):
    state = world()
    offer = TradeAction("human", 1, "propose", target_country_id=2, give_cash=4)
    assert execute_economy(state, offer).accepted
    before = state.create_checkpoint()
    result = execute_economy(state, order)
    assert not result.accepted and result.reason
    assert state.tables.keys() == before.tables.keys()
    assert all(state.tables[key].equals(frame) for key, frame in before.tables.items())
    assert state.globals == before.globals and dict(state.table_revisions) == before.table_revisions
    assert execute_economy(state, TradeAction("peer", 2, "accept", offer_id=1)).accepted


def test_trade_proposal_requires_consent_before_settlement():
    state = world()
    _, frame = scene("trade.send")
    panel = TradePanel()
    panel.giver = 1
    panel.recipient = 2
    panel.left.assets.append(("Cash", 100))
    panel.right.assets.append(("Cash", 30))
    assert panel.render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert execute_economy(state, order).accepted
    reply = TradeAction("peer", 2, "accept", offer_id=1)
    for bad in (
        replace(reply, player_id="human"),
        replace(reply, player_id="human", actor_country_id=1),
        replace(reply, give_cash=99),
        replace(reply, offer_id=True),
    ):
        assert not execute_economy(state, bad).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [
        1000.0,
        1000.0,
        500.0,
    ]
    assert execute_economy(state, reply).accepted
    assert not execute_economy(state, reply).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [
        930.0,
        1070.0,
        500.0,
    ]


@pytest.mark.parametrize("op", ["reject", "withdraw", "expire"])
def test_trade_closes_without_money_movement(op):
    state = world()
    offer = TradeAction(
        "human", 1, "propose", target_country_id=2, give_cash=4.0, days=1
    )
    assert execute_economy(state, offer).accepted
    if op == "expire":
        state.time.total_minutes += 1440
    else:
        user, country = ("human", 1) if op == "withdraw" else ("peer", 2)
        assert execute_economy(
            state, TradeAction(user, country, op, offer_id=1)
        ).accepted
    assert not execute_economy(
        state, TradeAction("peer", 2, "accept", offer_id=1)
    ).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [
        1000.0,
        1000.0,
        500.0,
    ]


def test_checkpoint_preserves_proposal_and_policy(tmp_path):
    session = SP2HeadlessSession.create(
        world(), services=headless_services(), player_country_id=1
    )
    for order in (
        TradeAction("player", 1, "propose", target_country_id=2, give_cash=10),
        ResourcePolicyAction("player", 1, (("cereals_legal", True),)),
    ):
        assert execute_economy(session.state, order).accepted
    session.save(tmp_path, "policy")
    resumed = SP2HeadlessSession.load(tmp_path, "policy", services=headless_services())
    for name in ("sp2_trade_offers", "sp2_country_resources"):
        assert session.state.tables[name].equals(resumed.state.tables[name])


def test_resource_sector_expansion_preserves_draft_and_toggle_authority():
    state = world()
    _, frame = scene()
    panel = ResourcesPanel()
    frame.ui.table.side_effect = [0, None]
    frame.ui.slots.return_value.toggle.return_value = (False, False)
    assert panel.render(state, frame)
    assert panel.collapsed == {"Food and Agriculture"}
    assert panel.render(state, frame)
    table = frame.ui.table.call_args_list[1]
    assert table.kwargs["row_ids"] == ("resources.category.food_and_agriculture",)
    assert frame.net_client.send_action.call_count == 0


def test_manual_orders_apply_across_status_and_management_in_one_request():
    state = world()
    _, frame = scene("resources.apply")
    panel = ResourcesPanel()
    ui = frame.ui.slots.return_value
    ui.combo_at.side_effect = lambda slot, *args, **kw: (True, 1)
    ui.toggle.return_value = (True, False)
    ui.input_float.side_effect = lambda slot, label, value, *args, **kw: (
        (True, 1.5) if slot == "frmDesired/edtText" else (False, value)
    )
    assert panel.render(state, frame)
    order = frame.net_client.send_action.call_args.args[0]
    assert execute_economy(state, order).accepted
    data = state.tables["sp2_country_resources"].row(0, named=True)
    assert data["cereals_legal"] and data["cereals_gvt_ctrl"]
    assert data["cereals_import_order"] == 1500000.0
    assert not data["cereals_meet_consumption"]


def test_resources_renders_global_availability_and_share_in_existing_labels():
    state = world()
    state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].with_columns(
        pl.lit(0.012345).alias("cereals_market_share")
    )
    state.globals["sp2_market_availability"] = {"cereals": 1234.1e6}
    _, frame = scene()
    frame.ui.table.return_value = None
    ui = frame.ui.slots.return_value
    ui.toggle.return_value = (False, False)
    pictures = {"picStockMarketLeft": "market_left", "picStockMarketRight": "market_right"}
    assert ResourcesPanel(pictures).render(state, frame)
    frame.ui.table.assert_called_once()
    for slot, tag in pictures.items():
        frame.ui.image_at.assert_any_call("Resources_Window/frmInner/frmResources/frmStockMarket/" + slot, tag)
    ui.text.assert_any_call("txtAvailability", "1 234 M", test_id="resources.market_availability")
    ui.text.assert_any_call("txtMarketShare", "1.23 %", test_id="resources.market_share")
    frame.net_client.send_action.assert_not_called()
