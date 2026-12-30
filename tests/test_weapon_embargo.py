"""The treaty, listing and settlement use the same live seller-to-buyer restriction."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.politics_ui_diplomacy import _responses
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_EMBARGO,
    TREATY_WEAPON_TRADE_EMBARGO,
    SP2DiplomaticAction,
    execute_diplomatic_action,
    iterate_treaty_suspensions,
)
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import blocked_weapon_sellers
from test_military_commerce import commerce
from test_sp2_pillars import military_windows, ui_frame


def listing():
    state = commerce()
    sale = SP2MilitaryAction("ai", "sell_unit", 2, unit_id=3)
    assert not execute_military_action(state, replace(sale, player_id="me")).accepted
    assert execute_military_action(state, sale).accepted
    return state


def impose(seller=2, kind=TREATY_WEAPON_TRADE_EMBARGO):
    return SP2DiplomaticAction(
        "ai" if seller == 2 else "me",
        "create_treaty",
        seller,
        treaty_type=kind,
        target_country_id=3 - seller,
    )


def test_embargo_invalidates_open_selection_and_stale_purchase_until_lifted():
    state = listing()
    market = military_windows()["UNIT_MARKET"]
    frame = ui_frame(click="unit_market.buy")
    frame.ui.table.return_value = 0
    assert market.render(state, frame)
    buy = frame.net_client.send_action.call_args.args[0]
    assert buy.unit_id == 3 and buy.actor_country_id == 1
    assert order_blocker(state.tables, buy) is None
    result = execute_diplomatic_action(state, impose())
    assert result.accepted
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert (
        row["is_active"] and row["side_b_active"] == [1] and not row["side_b_pending"]
    )
    assert not execute_diplomatic_action(state, impose()).accepted
    snapshot = dict(state.tables)
    leave = SP2DiplomaticAction("me", "leave_treaty", 1, treaty_id=result.treaty_id)
    assert not execute_diplomatic_action(state, leave).accepted
    target = ui_frame(click="treaties.details.leave")
    _responses(state, target, row, target.ui.slots.return_value)
    target.net_client.send_action.assert_not_called()
    assert "embargo" in order_blocker(state.tables, buy)
    assert not execute_military_action(state, buy).accepted
    assert state.tables.keys() == snapshot.keys()
    for key, table in snapshot.items():
        assert state.tables[key].equals(table), key
    state.journal.command_results.append({"command_id": "ticket", "status": "rejected"})
    blocked = ui_frame(click="unit_market.buy")
    assert market.render(state, blocked)
    blocked.ui.table.assert_not_called()
    blocked.net_client.send_action.assert_not_called()
    assert execute_diplomatic_action(
        state, replace(leave, player_id="ai", actor_country_id=2)
    ).accepted
    assert order_blocker(state.tables, buy) is None
    refreshed = ui_frame(click="unit_market.buy")
    assert market.render(state, refreshed)
    refreshed.net_client.send_action.assert_not_called()
    refreshed.ui.table.return_value = 0
    assert market.render(state, refreshed)
    assert execute_military_action(
        state, refreshed.net_client.send_action.call_args.args[0]
    ).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [9625, 10375]
    assert state.tables["sp2_units"].filter(pl.col("unit_id") == 3)["qty"].item() == 99


@pytest.mark.parametrize(
    "seller,kind", [(1, TREATY_WEAPON_TRADE_EMBARGO), (2, TREATY_ECONOMIC_EMBARGO)]
)
def test_reverse_or_economic_embargo_does_not_stop_weapon_purchase(seller, kind):
    state = listing()
    assert execute_diplomatic_action(state, impose(seller, kind)).accepted
    assert not blocked_weapon_sellers(state.tables, 1)
    if seller == 1:
        assert execute_diplomatic_action(state, impose(2)).accepted
        assert 2 in blocked_weapon_sellers(state.tables, 1)
        assert 1 in blocked_weapon_sellers(state.tables, 2)


def test_only_active_imposing_members_restrict_sales():
    state = listing()
    assert execute_diplomatic_action(state, impose()).accepted
    state.tables["sp2_treaties"] = (
        state.tables["sp2_treaties"]
        .drop("conditions")
        .with_columns(pl.lit([1]).alias("eligible_countries"))
    )
    assert iterate_treaty_suspensions(state) == 1
    assert not blocked_weapon_sellers(state.tables, 1)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit([2]).alias("eligible_countries")
    )
    assert iterate_treaty_suspensions(state) == 1
    assert 2 in blocked_weapon_sellers(state.tables, 1)


def test_hostility_excludes_listings_on_both_sides():
    state = listing()
    state.tables["sp2_wars"] = pl.DataFrame(
        {"attacking_side": [[1]], "defending_side": [[2]]}
    )
    assert 2 in blocked_weapon_sellers(state.tables, 1)
    assert 1 in blocked_weapon_sellers(state.tables, 2)
    frame = ui_frame(click="unit_market.buy")
    assert military_windows()["UNIT_MARKET"].render(state, frame)
    frame.ui.table.assert_not_called()
    frame.net_client.send_action.assert_not_called()
    assert not execute_military_action(
        state, SP2MilitaryAction("me", "buy_used_unit", 1, unit_id=3, qty=1)
    ).accepted
