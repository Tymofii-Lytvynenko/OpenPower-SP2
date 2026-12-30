import polars as pl
import pytest
from sp2.economy_orders import TradeAction, execute_economy, review_trade_offers
from src.shared.state import GameState


def world(give=30.0, request=0.0):
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "available_money": [100.0, 20.0],
                }
            )
        }
    )
    state.globals.update(
        {
            "sp2_foreign_management": True,
            "sp2_player_country_id": 1,
            "sp2_player_id": "player",
            "sp2_controller_countries": {"player": 1, "ai_fiscal_2": 2},
            "sp2_controllers": {
                "ai_fiscal_2": {
                    "config": {
                        "player_id": "ai_fiscal_2",
                        "country_id": 2,
                        "objective": "pilot",
                    }
                }
            },
        }
    )
    result = execute_economy(
        state,
        TradeAction(
            player_id="player",
            actor_country_id=1,
            action_type="propose",
            target_country_id=2,
            give_cash=give,
            request_cash=request,
        ),
    )
    assert result.accepted
    return state


def test_accept_gift_once():
    state = world()
    review_trade_offers(state)
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].to_list() == ["accepted"]
    assert state.tables["sp2_countries"]["available_money"].to_list() == [70, 50]


@pytest.mark.parametrize("give,requested", [(10, 10), (10, 15), (101, 0)])
def test_reject_other_offers(give, requested):
    state = world(give, requested)
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].to_list() == ["rejected"]
    assert state.tables["sp2_countries"]["available_money"].to_list() == [100, 20]


@pytest.mark.parametrize(
    "change", ["off", "grant", "principal", "objective", "inactive", "expired", "human"]
)
def test_no_unauthorized_or_closed_response(change):
    state = world()
    if change == "off":
        state.globals["sp2_foreign_management"] = False
    if change == "grant":
        state.globals["sp2_controller_countries"].pop("ai_fiscal_2")
    if change == "principal":
        state.globals["sp2_controllers"]["ai_fiscal_2"]["config"]["player_id"] = "other"
    if change == "objective":
        state.globals["sp2_controllers"]["ai_fiscal_2"]["config"]["objective"] = (
            "fiscal"
        )
    if change == "inactive":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(False).alias("activated")
        )
    if change == "expired":
        state.time.total_minutes = 30 * 1440
    if change == "human":
        state.globals["sp2_player_country_id"] = 2
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].to_list() == ["pending"]
    assert state.tables["sp2_countries"]["available_money"].to_list() == [100, 20]


@pytest.mark.parametrize("blocked", ["unmanaged", "inactive", "revoked"])
def test_ineligible_recipients_do_not_use_the_daily_response_limit(blocked):
    state = world(give=1)
    countries = state.tables["sp2_countries"]
    state.tables["sp2_countries"] = pl.concat([
        countries,
        countries.tail(1).with_columns(pl.lit(3, dtype=pl.Int64).alias("id")),
    ])
    offer = state.tables["sp2_trade_offers"]
    state.tables["sp2_trade_offers"] = pl.concat([offer] * 65).with_columns(
        pl.int_range(1, 66).alias("offer_id"),
        pl.when(pl.int_range(pl.len()) < 32).then(3).otherwise(2).cast(pl.Int64).alias("recipient"),
    )
    if blocked != "unmanaged":
        state.globals["sp2_controllers"]["ai_fiscal_3"] = {
            "config": {"player_id": "ai_fiscal_3", "country_id": 3, "objective": "pilot"},
        }
    if blocked == "inactive":
        state.globals["sp2_controller_countries"]["ai_fiscal_3"] = 3
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            (pl.col("id") != 3).alias("activated"),
        )

    review_trade_offers(state)
    status = state.tables["sp2_trade_offers"]["status"].to_list()
    assert status == ["pending"] * 32 + ["accepted"] * 32 + ["pending"]
    assert state.tables["sp2_countries"]["available_money"].to_list() == [68, 52, 20]
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"].to_list() == ["pending"] * 32 + ["accepted"] * 33
    assert state.tables["sp2_countries"]["available_money"].to_list() == [67, 53, 20]


def test_expired_offers_cannot_starve_live_responses():
    state = world()
    expired = state.tables["sp2_trade_offers"]
    state.tables["sp2_trade_offers"] = pl.concat(
        [
            expired.with_columns(pl.lit(x, dtype=pl.Int64).alias("offer_id"))
            for x in range(1, 33)
        ]
    )
    state.time.total_minutes = 30 * 1440
    assert execute_economy(
        state, TradeAction("player", 1, "propose", 2, give_cash=1)
    ).accepted
    review_trade_offers(state)
    assert state.tables["sp2_trade_offers"]["status"][-1] == "accepted"


@pytest.mark.parametrize(
    "kind", ["poor", "nan", "negative", "same", "duplicate_offer", "duplicate_country"]
)
def test_bad_settlement_is_atomic(kind):
    state = world()
    offers = state.tables["sp2_trade_offers"]
    countries = state.tables["sp2_countries"]
    if kind == "poor":
        countries = countries.with_columns(
            pl.when(pl.col("id") == 1)
            .then(1.0)
            .otherwise(pl.col("available_money"))
            .alias("available_money")
        )
    if kind == "nan":
        offers = offers.with_columns(pl.lit(float("nan")).alias("give_cash"))
    if kind == "negative":
        offers = offers.with_columns(pl.lit(-1.0).alias("request_cash"))
    if kind == "same":
        offers = offers.with_columns(pl.lit(1).alias("recipient"))
    if kind == "duplicate_offer":
        offers = pl.concat([offers, offers])
    if kind == "duplicate_country":
        countries = pl.concat([countries, countries.filter(pl.col("id") == 1)])
    state.tables["sp2_countries"] = countries
    state.tables["sp2_trade_offers"] = offers
    result = execute_economy(
        state,
        TradeAction(
            player_id="ai_fiscal_2",
            actor_country_id=2,
            action_type="accept",
            offer_id=1,
        ),
    )
    assert not result.accepted
    assert state.tables["sp2_countries"].equals(countries)
    assert state.tables["sp2_trade_offers"].equals(offers)
