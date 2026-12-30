"""Consent, political control, package identity and price evidence for region trade."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.economy_orders import TradeAction, execute_economy, review_trade_offers
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_movement import advance_group_movements
from sp2.trade_values import priced_regions
from test_annexation import occupied_world
from test_land_routes import group
from test_player_movement import order
from test_trade_responses import world

PROPOSE = TradeAction("me", 1, "propose", 2, give_cash=100, request_cash=30, give_regions=(2,), request_regions=(4,))
ACCEPT = TradeAction("ai", 2, "accept", offer_id=1)


def _state():
    state = occupied_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1000.0).alias("available_money"), pl.lit(100.0).alias("budget_revenues"),
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.lit([1.0] * 27).alias("resource_production"),
    )
    return state


def _unchanged(state, before):
    assert state.tables.keys() == before.keys()
    for name, table in before.items():
        assert state.tables[name].equals(table), name


def test_only_accept_transfers_the_package_once_and_keeps_original_borders():
    state = _state()
    state.globals["sp2_pending_minutes"] = 73
    before = dict(state.tables)
    assert execute_economy(state, PROPOSE).accepted
    assert not state.globals.get("sp2_political_events")
    for key, table in before.items():
        assert table.equals(state.tables[key])
    assert execute_economy(state, ACCEPT).accepted
    events = state.globals["sp2_political_events"]
    assert [(e["region"], e["previous"], e["country"]) for e in events] == [(4, 2, 1), (2, 1, 2)]
    assert all(e["minute"] == state.time.total_minutes + 73 for e in events)
    assert {e["minute"] for e in state.globals["sp2_control_events"]} == {state.time.total_minutes + 73}
    assert all(set(e) == {"kind", "minute", "region", "previous", "country", "sequence"} for e in events)
    regions = state.tables["sp2_territories"]
    assert regions["original_owner_id"].equals(before["sp2_territories"]["original_owner_id"])
    assert state.tables["sp2_unit_groups"].equals(before["sp2_unit_groups"])
    assert regions.select("country_id", "military_owner_id").rows() == [(1, 2), (2, 2), (1, 2), (1, 1), (2, 2)]
    countries = state.tables["sp2_countries"]
    assert countries["available_money"].to_list() == [930, 1070, 1000]
    assert countries["population"].to_list() == [300, 200, 10]
    assert countries["mili_manpower_available"].sum() == 152
    settled = dict(state.tables)
    assert not execute_economy(state, ACCEPT).accepted
    _unchanged(state, settled)
    assert state.globals["sp2_political_events"] == events


@pytest.mark.parametrize("transfer", [False, True])
def test_route_rechecks_the_traded_destination_on_entry(transfer):
    state = _state()
    assert execute_military_action(state, order()).accepted
    assert advance_group_movements(state, 1) == 1
    assert group(state)["region_id"] == 5 and group(state)["path_waypoints"] == [2]
    assert execute_economy(state, PROPOSE).accepted
    if transfer:
        assert execute_economy(state, ACCEPT).accepted
    assert group(state)["region_id"] == 5
    before = state.tables["sp2_territories"]
    assert advance_group_movements(state, 1) == int(not transfer)
    assert group(state)["region_id"] == (5 if transfer else 2)
    assert not group(state)["path_waypoints"] and not group(state)["return_from"]
    assert state.tables["sp2_territories"].equals(before)


def test_third_party_occupation_survives_a_change_in_political_ownership():
    state = _state()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("id") == 1).then(3).otherwise(pl.col("military_owner_id")).alias("military_owner_id"),
    )
    assert execute_economy(state, replace(PROPOSE, give_regions=(1,), request_regions=())).accepted
    assert execute_economy(state, ACCEPT).accepted
    row = state.tables["sp2_territories"].row(0, named=True)
    assert (row["country_id"], row["military_owner_id"]) == (2, 3)
    report, = state.globals["sp2_political_events"]
    assert (report["region"], report["previous"], report["country"]) == (1, 1, 2)
    assert not state.globals.get("sp2_control_events")


@pytest.mark.parametrize("ids", [(True,), ("1",), (0,), (-1,), (2**63,), (42,), (2, 2), (4,), (1, 2, 3), None])
def test_invalid_or_last_holdings_never_create_an_offer(ids):
    state = _state()
    before = dict(state.tables)
    assert not execute_economy(state, replace(PROPOSE, give_regions=ids, request_regions=())).accepted
    _unchanged(state, before)


@pytest.mark.parametrize("change", ["ownership", "combat", "claim", "price", "recipient", "response", "funds"])
def test_settlement_revalidates_every_leg_before_debit(change):
    state = _state()
    assert execute_economy(state, PROPOSE).accepted
    regions = state.tables["sp2_territories"]
    response = ACCEPT
    if change == "ownership":
        state.tables["sp2_territories"] = regions.with_columns(
            pl.when(pl.col("id") == 2).then(3).otherwise(pl.col("country_id")).alias("country_id"),
        )
    elif change == "combat":
        state.tables["sp2_combat_arenas"] = pl.DataFrame({"region_id": [4], "is_active": [True]})
    elif change == "claim":
        state.tables["sp2_annexations"] = pl.DataFrame({"region_id": [4], "status": ["pending"]})
    elif change == "price":
        state.tables["sp2_territories"] = regions.with_columns(pl.lit([float("nan")] * 27).alias("resource_production"))
    elif change == "recipient":
        response = replace(ACCEPT, player_id="me", actor_country_id=1)
    elif change == "response":
        response = replace(ACCEPT, give_regions=(1,))
    else:
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(1.0).alias("available_money"))
    before = dict(state.tables)
    assert not execute_economy(state, response).accepted
    _unchanged(state, before)
    assert execute_economy(state, replace(ACCEPT, action_type="reject")).accepted
    assert state.tables["sp2_trade_offers"]["status"].item() == "rejected"


def test_failure_after_military_control_rolls_back_tables_and_events(monkeypatch):
    state = _state()
    assert execute_economy(state, PROPOSE).accepted
    before = dict(state.tables)

    def fail(current, transfers, *, minute):
        assert not current.tables["sp2_territories"].equals(before["sp2_territories"])
        assert current.globals["sp2_control_events"]
        raise ValueError("Incomplete region area")

    monkeypatch.setattr("sp2.systems.annexation.transfer_regions", fail)
    assert not execute_economy(state, ACCEPT).accepted
    _unchanged(state, before)
    assert not state.globals.get("sp2_control_events")


def test_failed_capital_publication_cannot_leak_a_transfer(monkeypatch):
    state = _state()
    assert execute_economy(state, PROPOSE).accepted
    before = dict(state.tables)

    def fail(current, countries, *, minute):
        assert len(current.globals["sp2_political_events"]) == 2
        raise ValueError("Cannot finish transfer")

    monkeypatch.setattr("sp2.trade_regions.publish_relocations", fail)
    assert not execute_economy(state, ACCEPT).accepted
    _unchanged(state, before)
    assert not state.globals.get("sp2_political_events")
    assert not state.globals.get("sp2_control_events")


def test_older_cash_rows_are_preserved_and_can_still_settle():
    state = _state()
    cash = replace(PROPOSE, give_regions=(), request_regions=())
    assert execute_economy(state, cash).accepted
    old = state.tables["sp2_trade_offers"]
    assert "give_regions" not in old
    assert execute_economy(state, PROPOSE).accepted
    assert execute_economy(state, cash).accepted
    rows = state.tables["sp2_trade_offers"]
    assert rows.head(1).select(old.columns).equals(old)
    assert rows["give_regions"].to_list() == [[], [2], []]
    assert rows["request_regions"].to_list() == [[], [4], []]
    assert execute_economy(state, ACCEPT).accepted


@pytest.mark.parametrize(("give", "take", "cash", "status"), [
    ((2,), (), 0, "accepted"),
    ((), (4,), 0, "rejected"),
    ((2,), (), 91, "rejected"),
    ((2,), (), 89, "accepted"),
])
def test_controller_reviews_regions_and_revenue_before_acceptance(give, take, cash, status):
    state = _state()
    state.globals.update(world().globals)
    state.globals["sp2_pending_minutes"] = 240
    proposal = TradeAction("player", 1, "propose", 2, give_cash=1, request_cash=cash, give_regions=give, request_regions=take)
    assert execute_economy(state, proposal).accepted
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].item() == status
    history = state.globals.get("sp2_political_events", [])
    if status == "accepted":
        event, = history
        assert (event["country"], event["region"], event["minute"]) == (2, 2, state.time.total_minutes)
    else:
        assert not history


def test_incomplete_region_prices_are_not_zero():
    outputs = [[0.0] * 27, [1.0] * 27, [1.0] * 26, None, [None] * 27, [-1.0] * 27, [float("inf")] * 27]
    rows = pl.DataFrame({"id": range(len(outputs)), "country_id": 1, "resource_production": outputs})
    assert priced_regions(rows)["price"].to_list() == [0.0, 27000.0, None, None, None, None, None]
    assert priced_regions(rows.drop("resource_production"))["price"].null_count() == len(outputs)
