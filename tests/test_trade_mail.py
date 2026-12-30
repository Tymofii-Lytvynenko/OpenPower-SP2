"""Private trade notices and response authority across target changes."""

from dataclasses import replace
from itertools import product

import polars as pl
import pytest
from sp2.economy_details import TradePanel
from sp2.economy_orders import TradeAction
from sp2.service_records import MailPanel, _notices
from test_service_panels import _fixture


def _scene():
    state, frame, _ = _fixture()
    state.globals["sp2_player_id"] = "me"
    state.time.total_minutes = 300
    offers = [
        (ident, source, recipient, 123456789, 123432100, deadline, status)
        for ident, ((source, recipient), deadline, status) in enumerate(product(
            ((2, 1), (1, 2), (2, 3)), (299, 300, 301, 302),
            ("pending", "accepted", "rejected", "withdrawn"),
        ), start=1)
    ]
    state.tables["sp2_trade_offers"] = pl.DataFrame(
        offers, orient="row",
        schema=["offer_id", "proposer", "recipient", "give_cash", "request_cash", "expires", "status"],
    )
    return state, frame


def _ids(state, frame, **kwargs):
    return [n.offer_id for n in _notices(state, frame, **kwargs) if n.offer_id is not None]


def test_only_pending_live_incoming_offers_are_visible_to_the_recipient():
    state, frame = _scene()
    assert _ids(state, frame) == [13, 9]
    assert not _ids(state, frame, feed=True)
    assert _ids(state, replace(frame, target_tag="2", is_own_country=False)) == [13, 9]
    frame.net_client.player_id = "another"
    assert not _ids(state, frame)
    frame.net_client.player_id = "me"
    state.time.total_minutes += 1
    assert _ids(state, frame) == [13]
    state.time.total_minutes += 1
    assert not _ids(state, frame)


def test_delete_is_local_and_does_not_decline_the_offer():
    state, frame = _scene()
    offers = state.tables["sp2_trade_offers"].clone()
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kw: key == "mail.item.trade.13.delete"
    mail = MailPanel(inspect_trade=TradePanel().inspect_offer)
    mail.render(state, frame)
    mail.render(state, frame)
    keys = frame.ui.row_list.call_args.args[2]
    assert "trade.13" not in keys and "trade.9" in keys
    assert state.tables["sp2_trade_offers"].equals(offers)
    assert _ids(state, frame) == [13, 9]
    frame.net_client.send_action.assert_not_called()
    frame.open_panel.assert_not_called()


@pytest.mark.parametrize("reply", ["accept", "reject"])
def test_trade_link_returns_from_foreign_view_and_answers_only_once(reply):
    state, frame = _scene()
    panel = TradePanel()
    panel.giver = 2
    panel.offers = True
    panel.selected = 13
    panel.message = "An earlier response"
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kw: key == "mail.trade.9.view"
    mail = MailPanel(inspect_trade=panel.inspect_offer)
    mail.render(state, replace(frame, target_tag="2", is_own_country=False))
    frame.select_target.assert_called_once_with("1", True)
    frame.open_panel.assert_called_once_with("TRADE")
    frame.net_client.send_action.assert_not_called()
    frame.ui.row_list.side_effect = None
    assert panel.render(state, frame)
    assert panel.details and not panel.offers and panel.selected == 9
    assert panel.giver == 1 and not panel.message
    frame.net_client.send_action.assert_not_called()
    slots.button.side_effect = lambda slot, label, key, **kw: key == f"trade.deal.9.{reply}"
    for _ in range(2):
        assert panel.render(state, frame)
    frame.net_client.send_action.assert_called_once_with(TradeAction("me", 1, reply, offer_id=9))


@pytest.mark.parametrize("change", ["expire", "withdraw", "remove", "other_recipient"])
def test_stale_mail_links_cannot_authorize_settlement(change):
    state, frame = _scene()
    panel = TradePanel()
    panel.inspect_offer(9)
    ledger = state.tables["sp2_trade_offers"]
    if change == "expire":
        state.time.total_minutes = 301
    elif change == "withdraw":
        ledger = ledger.with_columns(pl.lit("withdrawn").alias("status"))
    elif change == "remove":
        ledger = ledger.filter(pl.col("offer_id") != 9)
    else:
        ledger = ledger.with_columns(pl.lit(3).alias("recipient"))
    state.tables["sp2_trade_offers"] = ledger
    frame.ui.row_list.side_effect = None
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kw: key == "trade.deal.9.accept"
    assert panel.render(state, frame)
    frame.net_client.send_action.assert_not_called()
    if change in ("remove", "other_recipient"):
        assert panel.offers and not panel.details
    else:
        assert panel.details and not panel.offers
        assert any(c.args[2] == "trade.deal.9.accept" and not c.kwargs["enabled"] for c in slots.button.call_args_list)
