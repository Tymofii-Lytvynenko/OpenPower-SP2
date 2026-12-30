"""Ranked commodity trades must respect bilateral restrictions at both stages."""

from ctypes import c_float

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_WEAPON_TRADE_EMBARGO,
)
from sp2.systems.sp2_market_system import SP2MarketSystem, market_availability
from src.shared.state import GameState

RATE = c_float(0.1).value
CARRY = c_float(1.0 + RATE).value


def _market(*, kind=TREATY_ECONOMIC_EMBARGO, active=True, market=True, war=False):
    # IDs, resource row positions and economic ranks deliberately differ.
    treaties = pl.DataFrame({
        "treaty_id": [7, 9], "treaty_type": [TREATY_COMMON_MARKET, kind],
        "is_active": [market, active], "side_a_active": [[20, 30], [20]], "side_b_active": [[], [30]],
        "side_a_pending": [[], [40]], "side_a_suspended": [[], [10]],
    })
    state = GameState(tables={
        "sp2_treaties": treaties,
        "sp2_countries": pl.DataFrame({
            "id": [20, 30, 40, 10], "economic_rank": [1, 2, 4, 3],
            "activated": [True] * 4, "resource_import_total": [0.0] * 4,
            "resource_export_total": [0.0] * 4, "economic_activity": [0.0] * 4,
        }),
        "sp2_country_resources": pl.DataFrame({
            "id": [30, 40, 20, 10],
            "meat_export_desired": [0.0, 0.0, 80.0, 35.0],
            "meat_import_desired": [70.0, 100.0, 0.0, 0.0],
            "meat_legal": [True] * 4, "meat_gvt_ctrl": [False, True, False, False],
            "meat_taxes": [0.1] * 4,
            "dairy_export_desired": [25.0, 0.0, 0.0, 0.0],
            "dairy_import_desired": [0.0, 0.0, 50.0, 0.0],
        }),
        "sp2_wars": pl.DataFrame({
            "is_active": [war], "attacking_side": [[30]], "defending_side": [[20, 40]],
        }),
    })
    state.globals["sp2_global_cycles_elapsed_days"] = [1.0]
    return state


def _settle(state):
    SP2MarketSystem().update(state, 0.0)
    resources = state.tables["sp2_country_resources"]
    for prefix in ("meat", "dairy"):
        assert resources[prefix + "_export"].sum() == pytest.approx(
            resources[prefix + "_import_gross"].sum(), rel=1e-14
        )
    return resources


@pytest.mark.parametrize("market", [True, False])
def test_embargo_skips_only_blocked_seller_and_releases_supply(market):
    state = _market(market=market)
    result = _settle(state)
    assert result["meat_import_gross"].to_list() == [35.0, 80.0, 0.0, 0.0]
    assert result["meat_import"].to_list() == [35 * (1 - RATE), 80 * (1 - RATE), 0, 0]
    assert result["dairy_import"].to_list() == [0.0, 0.0, 25.0, 0.0]
    countries = state.tables["sp2_countries"]
    assert countries["resource_import_total"].to_list() == [25, 35 * (1 - RATE), 80 * (1 - RATE), 0]
    assert countries["budget_expense_imports"].to_list() == [25.0, 0.0, 20.0, 0.0]
    assert countries["budget_revenue_exports"].to_list() == pytest.approx([8, 28.5, 0, 3.5])
    assert countries["economic_activity"].to_list() == [80 * (1 - RATE), -35, 0, 35 * (1 - RATE)]


@pytest.mark.parametrize("kind,active", [(TREATY_ECONOMIC_EMBARGO, False), (TREATY_WEAPON_TRADE_EMBARGO, True)])
def test_inactive_and_weapon_embargo_allow_commodities(kind, active):
    result = _settle(_market(kind=kind, active=active))
    _assert_open_access(result)


def _assert_open_access(result):
    # The common market supplies 70. A later world fill covers the gap
    # between the original request and its revalued credit.
    previous = 70 * (1 - RATE) * CARRY
    extra = 70 - previous
    assert result["meat_import_gross"].to_list() == pytest.approx(
        [70 + extra, 45 - extra, 0, 0], rel=1e-14
    )
    assert result["meat_import"].to_list() == pytest.approx([
        previous + extra * (1 - RATE),
        (10 - extra) * (1 - RATE) * CARRY + 35 * (1 - RATE), 0, 0,
    ], rel=1e-14)


def test_war_excludes_both_directions_until_peace():
    state = _market(active=False, war=True)
    result = _settle(state)
    assert result["meat_import_gross"].to_list() == [35, 80, 0, 0]
    assert result["dairy_import"].sum() == 0
    state.tables["sp2_wars"] = state.tables["sp2_wars"].clear()
    restored = _settle(state)
    _assert_open_access(restored)
    assert restored["dairy_import"].sum() == 25


def test_inactive_sellers_and_buyers_do_not_consume_ranked_orders():
    state = _market(active=False)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.col("id").is_in([40, 10]).alias("activated")
    )
    result = _settle(state)
    assert result["meat_import_gross"].to_list() == [0, 35, 0, 0]
    assert result["meat_import"].to_list() == [0, 35 * (1 - RATE), 0, 0]
    assert result["dairy_export"].sum() == 0


def test_treaty_has_first_claim_on_shared_purchasing_capacity_across_resources():
    state = _market(active=False)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(100.0).alias("gdp_value_base")
    )
    state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].with_columns(
        pl.Series("cereals_export_desired", [0.0, 0.0, 0.0, 60.0]),
        pl.Series("cereals_import_desired", [60.0, 0.0, 0.0, 0.0]),
        pl.lit(True).alias("cereals_legal"), pl.lit(False).alias("cereals_gvt_ctrl"),
    )
    result = _settle(state)
    assert result["meat_import_gross"][0] == 50.0
    assert result["meat_import"][0] == 50 * (1 - RATE)
    assert result["cereals_import"][0] == 0.0


@settings(max_examples=100, deadline=None, derandomize=True)
@given(
    order=st.permutations([10, 20, 30, 40]),
    ranks=st.permutations([1, 2, 3, 4]),
    net=st.lists(st.integers(-20, 20), min_size=8, max_size=8),
    cash=st.lists(st.integers(0, 24), min_size=4, max_size=4),
    conflict=st.booleans(),
)
def test_shuffled_market_against_buyer_first_reference(order, ranks, net, cash, conflict):
    """Independent order traversal using IDs and one unit of capacity per unit bought."""
    ids = [10, 20, 30, 40]
    goods = ("meat", "dairy")
    state = _market(war=conflict)
    state.tables["sp2_countries"] = pl.DataFrame({
        "id": ids, "economic_rank": ranks, "gdp_value_base": [2.0 * x for x in cash],
    })
    columns = {"id": order}
    balance = {}
    for index, key in enumerate(goods):
        for j, cid in enumerate(ids):
            balance[cid, key] = net[4 * index + j]
        columns[key + "_import_desired"] = [max(0, -balance[c, key]) for c in order]
        columns[key + "_export_desired"] = [max(0, balance[c, key]) for c in order]
        columns[key + "_legal"] = [True] * 4
        columns[key + "_gvt_ctrl"] = [False] * 4
    state.tables["sp2_country_resources"] = pl.DataFrame(columns)
    result = _settle(state).sort("id")

    blocked = {(20, 30)}
    if conflict:
        blocked.update({(30, 20), (30, 40), (40, 30)})
    remaining = dict(zip(ids, cash, strict=True))
    original = balance.copy()
    ranked = sorted(ids, key=lambda c: ranks[ids.index(c)])
    for members in ({20, 30}, set(ids)):
        for buyer in ranked:
            if buyer not in members:
                continue
            for key in goods:
                for seller in ranked:
                    if seller not in members or (seller, buyer) in blocked:
                        continue
                    units = min(-balance[buyer, key], balance[seller, key], remaining[buyer])
                    if units > 0:
                        balance[buyer, key] += units
                        balance[seller, key] -= units
                        remaining[buyer] -= units
    for key in goods:
        received = [balance[c, key] - original[c, key] for c in ids]
        assert result[key + "_import"].to_list() == [max(0, x) for x in received]
        assert result[key + "_export"].to_list() == [max(0, -x) for x in received]


def test_availability_sums_only_unsold_surplus_and_reprices_global_shares():
    state = _market()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        (pl.col("id") != 40).alias("activated")
    )
    state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].with_columns(
        pl.Series("meat_export_desired", [10.0, 5000.0, 90.0, 35.0]),
        pl.Series("meat_import_desired", [70.0, 0.0, 10.0, 0.0]),
        pl.lit(0.25).alias("meat_market_share"),
    )
    state.globals["sp2_market_availability"] = {"meat": 19.0}
    state.time.is_paused = True
    SP2MarketSystem().update(state, 0.0)
    assert state.globals["sp2_market_availability"] == {"meat": 19.0}
    state.time.is_paused = False
    result = _settle(state)
    assert result["meat_export"].to_list() == [0, 0, 0, 35]
    assert result["meat_market_share"].to_list() == pytest.approx([10/136, 0.25, 90/136, 35/136])
    assert state.globals["sp2_market_availability"] == {"meat": 80.0, "dairy": 0.0}
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    _settle(state)
    extra = 60 - 60 * (1 - RATE) * CARRY
    assert state.globals["sp2_market_availability"]["meat"] == pytest.approx(55 - extra, rel=1e-14)


def test_missing_producers_or_unknown_observations_cannot_report_zero_supply():
    ledger = pl.DataFrame({
        "id": [2, 1], "meat_export_desired": [100.0, 0.0],
        "meat_import_desired": [20.0, 0.0], "meat_export": [12.0, None],
    })
    assert market_availability(ledger, pl.Series([1, 2])) == {}
    assert market_availability(ledger, pl.Series([2, 3])) == {}
    assert market_availability(ledger, pl.Series([2])) == {"meat": 68.0}
