"""Authorization, mixed settlement, fresh levels and technology selector contracts."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.economy_details import TradePanel
from sp2.economy_orders import TradeAction, execute_economy, review_trade_offers
from sp2.trade_technology import RESEARCH, TRACKS, levels, maxima
from sp2.treasury import adjust_balance
from test_economy_windows import scene
from test_region_trade import ACCEPT, PROPOSE, _state, _unchanged
from test_trade_responses import world

OFFER = TradeAction("me", 1, "propose", 2, give_technologies=((1, 0, 4),), request_technologies=((2, 11, 2),))


def _tech_world():
    state = _state()
    state.tables[RESEARCH] = pl.DataFrame({
        "id": [2, 3, 1],
        "max_ground_gunrange": [1.75, 3.5, 4.8],
        "max_air_armor": [2.9, 3.8, 1.3],
        "expense_ground_gunrange": [8.0, 3.0, 1.0],
        "budget_ground": [9.0, 7.0, 3.0],
    })
    return state


def test_acceptance_shares_only_the_requested_levels_without_debiting_estimates():
    state = _tech_world()
    before = dict(state.tables)
    assert execute_economy(state, OFFER).accepted
    assert state.tables[RESEARCH].equals(before[RESEARCH])
    assert execute_economy(state, ACCEPT).accepted
    actual = state.tables[RESEARCH]
    assert actual["max_ground_gunrange"].to_list() == [4.0, 3.5, 4.8]
    assert actual["max_air_armor"].to_list() == [2.9, 3.8, 2.0]
    for name, table in before.items():
        if name != RESEARCH:
            assert state.tables[name].equals(table)
    unchanged = ["id", "expense_ground_gunrange", "budget_ground"]
    assert actual.select(unchanged).equals(before[RESEARCH].select(unchanged))
    settled = dict(state.tables)
    assert not execute_economy(state, ACCEPT).accepted
    _unchanged(state, settled)


@pytest.mark.parametrize("technologies", [
    (1, 0, 4), [(1, 0)], [(1, 0, 2, 3)], [(True, 0, 2)], [(1, False, 3)], [(1, 0, True)],
    [(1, 0, 3.0)], [("1", 0, 3)], [(0, 0, 2)], [(5, 0, 2)], [(1, -1, 2)], [(1, 12, 2)],
    [(1, 0, 0)], [(1, 0, 11)], [(1, 0, 1)], [(1, 0, 5)], [(1, 0, 3), (1, 0, 4)],
    [(1, 0, 2), (1, 0, 2)], [(1, 1, 2)], [(2, 11, 2)], None, "technology", {},
])
def test_invalid_levels_never_create_an_offer(technologies):
    state = _tech_world()
    before = dict(state.tables)
    assert not execute_economy(state, replace(OFFER, give_technologies=technologies)).accepted
    _unchanged(state, before)


@pytest.mark.parametrize("reason", ["lost", "caught_up", "duplicate", "missing", "corrupt", "foreign", "forged"])
def test_stale_and_forged_acceptance_cannot_commit_any_part_of_a_mixed_trade(reason):
    state = _tech_world()
    mixed = replace(PROPOSE, give_technologies=OFFER.give_technologies, request_technologies=OFFER.request_technologies)
    assert execute_economy(state, mixed).accepted
    response = ACCEPT
    table = state.tables[RESEARCH]
    if reason == "lost":
        table = table.with_columns(pl.lit(3.9).alias("max_ground_gunrange"))
    elif reason == "caught_up":
        table = table.with_columns(pl.lit(4.6).alias("max_ground_gunrange"))
    elif reason == "duplicate":
        table = pl.concat([table, table.head(1)])
    elif reason == "missing":
        table = table.drop("max_air_armor")
    elif reason == "corrupt":
        table = table.with_columns(pl.lit(float("nan")).alias("max_air_armor"))
    elif reason == "foreign":
        response = replace(ACCEPT, player_id="me")
    else:
        response = replace(ACCEPT, give_technologies=((1, 0, 2),))
    state.tables[RESEARCH] = table
    before = dict(state.tables)
    assert not execute_economy(state, response).accepted
    _unchanged(state, before)
    assert execute_economy(state, replace(ACCEPT, action_type="reject")).accepted
    assert state.tables[RESEARCH].equals(table)


@pytest.mark.parametrize("first", [PROPOSE, OFFER])
def test_legacy_ledgers_extend_in_either_order_and_settle_mixed_terms(first):
    state = _tech_world()
    cash = replace(PROPOSE, give_regions=(), request_regions=())
    mixed = replace(PROPOSE, give_technologies=OFFER.give_technologies, request_technologies=OFFER.request_technologies)
    for action in (cash, first, mixed, cash):
        assert execute_economy(state, action).accepted
    ledger = state.tables["sp2_trade_offers"]
    assert ledger.row(0, named=True)["give_technologies"] == []
    assert ledger.row(3, named=True)["request_regions"] == []
    assert ledger.row(2, named=True)["give_technologies"] == [[1, 0, 4]]
    assert execute_economy(state, replace(ACCEPT, offer_id=3)).accepted
    assert state.tables[RESEARCH]["max_ground_gunrange"].to_list() == [4.0, 3.5, 4.8]
    assert state.tables["sp2_countries"]["available_money"].to_list() == [930, 1070, 1000]
    assert state.tables["sp2_territories"]["country_id"].to_list() == [1, 2, 1, 1, 2]
    assert not execute_economy(state, replace(ACCEPT, offer_id=2)).accepted


def test_all_48_tracks_and_integer_boundaries():
    state = _tech_world()
    given = tuple((category, metric, 10) for category in range(1, 5) for metric in range(12))
    research = pl.DataFrame({"id": [1, 2], **{k: [10.0, 0.7] for k in TRACKS}})
    state.tables[RESEARCH] = research
    high, low = maxima(research, 1), maxima(research, 2)
    for category, metric, _ in given:
        assert list(levels(high, low, category, metric)) == list(range(1, 11))
        assert not levels(low, high, category, metric)
    assert execute_economy(state, replace(OFFER, give_technologies=given, request_technologies=())).accepted
    assert execute_economy(state, ACCEPT).accepted
    assert state.tables[RESEARCH].row(1)[1:] == (10.0,) * 48


@pytest.mark.parametrize("gift", [True, False])
def test_managed_response_compares_research_alongside_cash(gift):
    state = _tech_world()
    state.globals.update(world().globals)
    offer = replace(OFFER, player_id="player", give_cash=1, give_technologies=OFFER.give_technologies if gift else ())
    assert execute_economy(state, offer).accepted
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].item() == ("accepted" if gift else "rejected")
    assert state.tables[RESEARCH]["max_air_armor"].to_list()[-1] == (2.0 if gift else 1.3)


def test_failed_second_payment_rolls_back_regions_technology_and_first_payment(monkeypatch):
    state = _tech_world()
    assert execute_economy(state, replace(PROPOSE, give_technologies=OFFER.give_technologies)).accepted
    before = dict(state.tables)

    def transfer(current, country, delta):
        if country == 2:
            assert current.tables[RESEARCH]["max_ground_gunrange"][0] == 4.0
            assert current.tables["sp2_countries"]["available_money"][0] == 930
            assert not current.tables["sp2_territories"].equals(before["sp2_territories"])
            raise ValueError("Second payment failed")
        adjust_balance(current, country, delta)

    monkeypatch.setattr("sp2.economy_orders.adjust_balance", transfer)
    with pytest.raises(ValueError, match="Second payment failed"):
        execute_economy(state, ACCEPT)
    _unchanged(state, before)


@pytest.mark.parametrize(("operation", "caught_up", "sent"), [
    ("accept", False, True), ("accept", True, False), ("reject", True, True),
])
def test_recipient_can_decline_but_cannot_accept_an_obsolete_level(operation, caught_up, sent):
    state = _tech_world()
    assert execute_economy(state, OFFER).accepted
    state.globals["sp2_player_country_id"] = 2
    if caught_up:
        state.tables[RESEARCH] = state.tables[RESEARCH].with_columns(pl.lit(4.0).alias("max_ground_gunrange"))
    _, frame = scene(f"trade.deal.1.{operation}")
    panel = TradePanel()
    panel.giver = 2
    panel.details = True
    panel.selected = 1
    assert panel.render(state, replace(frame, target_tag="2"))
    assert frame.net_client.send_action.call_count == int(sent)
    if sent:
        assert frame.net_client.send_action.call_args.args == (TradeAction("human", 2, operation, offer_id=1),)


def test_draft_refresh_rechecks_both_countries_and_prevents_stale_submission():
    state, frame = scene("trade.offer.add_technology")
    state.tables[RESEARCH] = _tech_world().tables[RESEARCH]
    panel = TradePanel()
    panel.category = 2
    assert panel.render(state, frame)
    assert panel.left.technologies == ((1, 0, 2),)
    assert panel.render(state, frame)
    assert len(panel.left.assets) == 1
    state.tables[RESEARCH] = state.tables[RESEARCH].with_columns(pl.lit(4.0).alias("max_ground_gunrange"))
    _, send = scene("trade.send")
    assert panel.render(state, send)
    send.net_client.send_action.assert_not_called()
    assert panel.left.technology.level is None
