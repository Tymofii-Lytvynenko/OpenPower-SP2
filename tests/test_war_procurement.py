"""Scheduled wartime procurement, source selection and the server boundary."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.research_orders import research_record
from sp2.systems import sp2_military
from sp2.systems.sp2_military import execute_acquisition, execute_military_action
from sp2.war_procurement import Acquisition, choose_order, needed_type, wartime_orders
from test_foreign_production import ORDER, world
from test_war_positions import conflict

from sp2_importer.design_prices import DESIGN_FIELDS


@pytest.mark.parametrize("category,counts,expected", [
    (1, {}, 2), (1, {2: 3, 4: 7}, 6), (1, {2: 30, 6: 30, 4: 40}, 5),
    (1, {2: 30, 6: 30, 5: 20, 4: 20}, 3), (1, {2: 30, 6: 30, 5: 20, 3: 15, 4: 5}, 4),
    (2, {9: 100}, 8), (2, {8: 38, 12: 62, 9: 500}, 10),
    (2, {8: 38, 10: 22, 7: 20, 11: 10, 12: 10}, 12),
])
def test_first_shortfall_at_float_boundaries(category, counts, expected):
    assert needed_type(category, counts) == expected


def market():
    state = world()
    t = state.tables
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(
        pl.lit(2).alias("unit_type_id"), pl.Series("cost", [400.0, 500.0])
    )
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(0.5).alias("economic_health"))
    t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(2).alias("design_id"))
    t["sp2_selling_units"] = pl.DataFrame({"unit_id": [2, 3]})
    return state


def choose(t, qty=20):
    return choose_order(t, "me", 1, 1, 2, qty, (0.0, 0.0))


def test_full_price_ceiling_and_domestic_fallback():
    t = market().tables
    assert choose(t) == Acquisition("me", 1, 20, lot=3)
    assert choose(t, 21) == Acquisition("me", 1, 21, design=1)
    t["sp2_units"] = t["sp2_units"].with_columns(pl.lit(5).alias("qty"))
    assert choose(t, 21) == Acquisition("me", 1, 5, lot=3)
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.lit(500.0).alias("cost"))
    assert choose(t) == Acquisition("me", 1, 20, design=2, builder=2)
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(0.0).alias("gdp_value"))
    assert choose(t) is None


@pytest.mark.parametrize("reason", ["embargo", "war", "inactive", "training", "deployed"])
def test_unavailable_listings_cannot_win(reason):
    t = market().tables
    if reason == "embargo":
        t["sp2_embargoes"] = pl.DataFrame({
            "source_country_id": [2], "target_country_id": [1], "weapon_embargo": [True],
        })
    elif reason == "war":
        t["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    elif reason == "inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [True, False]))
    elif reason == "training":
        t["sp2_training_queue"] = pl.DataFrame({"unit_id": [3]})
    else:
        t["sp2_unit_groups"] = t["sp2_unit_groups"].filter(pl.col("owner_id") == 1)
    assert choose(t) == (
        Acquisition("me", 1, 20, design=2, builder=2)
        if reason in ("training", "deployed") else Acquisition("me", 1, 20, design=1)
    )


def test_missing_research_does_not_quote_an_unobserved_design():
    t = market().tables
    t["sp2_unit_designs"] = t["sp2_unit_designs"].tail(1).with_columns(pl.lit(1e8).alias("cost"))
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(1e12).alias("available_money"))
    del t["sp2_treaties"]
    assert choose(t) is None
    research = pl.DataFrame([research_record(1, (1.0,) * 125)])
    t["sp2_country_research"] = research
    assert choose(t) == Acquisition("me", 1, 20, lot=3)
    for broken in (research.drop("max_ground_speed"), research.with_columns(pl.lit(None).alias("max_ground_speed"))):
        t["sp2_country_research"] = broken
        assert choose(t) is None


def test_normal_export_priority_requires_current_foreign_grant():
    state = world()
    normal = replace(ORDER, priority=2)
    assert not execute_military_action(state, normal).accepted
    principal = "ai_fiscal_1"
    state.globals.update(
        sp2_foreign_management=True, sp2_player_country_id=2, sp2_controller_countries={principal: 1, "me": 2},
        sp2_controllers={principal: {"config": {"player_id": principal, "country_id": 1, "objective": "pilot"}}},
    )
    normal = replace(normal, player_id=principal)
    state.globals["sp2_player_country_id"] = 1
    assert not execute_military_action(state, normal).accepted
    state.globals["sp2_player_country_id"] = 2
    assert execute_military_action(state, normal).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [8600, 10400]
    assert state.tables["sp2_production_queue"]["priority"].item() == 2


def belligerent():
    state = conflict(reverse=True)
    state.globals["sp2_reserve_market_imported"] = True
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(
        pl.lit(1e9).alias("gdp_value"), pl.lit(0.5).alias("economic_health"), pl.lit(0.5).alias("infrastructure"),
    )
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.lit(0).alias("designer_id"))
    t["sp2_unit_groups"] = pl.DataFrame({"group_id": [7], "owner_id": [2], "status": [10], "region_id": [0]})
    t["sp2_units"] = t["sp2_units"].with_row_index("unit_id", offset=1).with_columns(pl.lit(7).alias("group_id"))
    t["sp2_selling_units"] = pl.DataFrame(schema={"unit_id": pl.Int64})
    return state


def design_world():
    state = belligerent()
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(1e12).alias("gdp_value"))
    t["sp2_country_research"] = pl.DataFrame([research_record(2, (2.9,) * 125)])
    t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(
        *(pl.lit(1, dtype=pl.Int64).alias(name) for name in DESIGN_FIELDS)
    )
    return state


@pytest.mark.parametrize("first", [True, False])
def test_domestic_design_uses_observed_levels_and_real_quote(first):
    state = design_world()
    t = state.tables
    if first:
        t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.lit(1).alias("designer_id"))
    order, = wartime_orders(state)
    assert order.prototype and order.prototype.levels == (2,) * 9 + (0, 0, 2)
    assert execute_acquisition(state, order).accepted
    row = state.tables["sp2_unit_designs"].tail(1).row(0, named=True)
    assert row["designer_id"] == 2 and row["cost"] == 644_000
    assert row["unit_type_id"] == row["display_type_id"] == 2 and row["unit_type"] == 0
    assert state.tables["sp2_production_queue"]["design_id"].item() == row["design_id"]
    assert not list(wartime_orders(state))
    assert not execute_acquisition(state, order).accepted
    # The next review can reuse the completed design without a duplicate.
    state.tables.pop("sp2_production_queue")
    again, = wartime_orders(state)
    assert again.design == row["design_id"] and again.prototype is None


@pytest.mark.parametrize("reason", ["locked", "nan", "unaffordable", "unchanged", "unknown", "top_over_cap"])
def test_skip_ineligible_upgrades_and_use_existing_design(reason):
    state = design_world()
    t = state.tables
    designs = t["sp2_unit_designs"]
    if reason in ("locked", "nan"):
        value = 0.99 if reason == "locked" else float("nan")
        t["sp2_country_research"] = t["sp2_country_research"].with_columns(pl.lit(value).alias("max_ground_stealth"))
    elif reason == "unaffordable":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(1e9).alias("gdp_value"))
    elif reason == "unchanged":
        t["sp2_unit_designs"] = designs.with_columns(*(pl.lit(2).alias(name) for name in DESIGN_FIELDS))
    elif reason == "unknown":
        t["sp2_unit_designs"] = designs.drop("armor")
    else:
        t["sp2_unit_designs"] = pl.concat([designs, designs.head(1).with_columns(
            pl.lit(5, dtype=pl.Int64).alias("design_id"), pl.lit(1e10).alias("cost")
        )])
    assert list(wartime_orders(state)) == [Acquisition("ai_fiscal_2", 2, 50, design=1)]


@pytest.mark.parametrize("failure", ["grant", "paused", "technology", "refused"])
def test_design_and_order_are_one_transaction(monkeypatch, failure):
    state = design_world()
    order, = wartime_orders(state)
    assert order.prototype
    attempts = []
    if failure == "grant":
        state.globals["sp2_player_country_id"] = 2
    elif failure == "paused":
        state.time.is_paused = True
    elif failure == "technology":
        state.tables["sp2_country_research"] = state.tables["sp2_country_research"].with_columns(
            pl.lit(1.0).alias("max_ground_speed")
        )
    else:
        def refuse(current, action):
            result = execute_military_action(current, action)
            assert result.accepted
            attempts.append(action.action_type)
            return replace(result, accepted=action.action_type != "build_units")

        monkeypatch.setattr(sp2_military, "execute_military_action", refuse)
    before = state.create_checkpoint()
    assert not execute_acquisition(state, order).accepted
    if failure == "refused":
        assert attempts == ["create_design", "build_units"]
    assert state.tables.keys() == before.tables.keys()
    assert all(table.equals(before.tables[key]) for key, table in state.tables.items())
    assert state.globals == before.globals
    assert state.create_checkpoint().table_revisions == before.table_revisions


def test_multiple_conflicts_use_one_order_and_respect_pending_production():
    state = belligerent()
    t = state.tables
    war = t["sp2_wars"]
    t["sp2_wars"] = pl.concat([war, war.with_columns(
        pl.lit(2, dtype=pl.Int64).alias("war_id"), pl.lit(3, dtype=pl.Int64).alias("master_defending"),
        pl.Series("defending_side", [[3]]),
    )])
    assert list(wartime_orders(state)) == [Acquisition("ai_fiscal_2", 2, 50, design=1)]
    t["sp2_production_queue"] = pl.DataFrame({"destination_country_id": [2], "design_id": [1]})
    assert not list(wartime_orders(state))


@pytest.mark.parametrize("reason", ["paused", "legacy", "off", "player", "unscheduled", "stronger", "no_budget"])
def test_no_autonomous_purchase_without_authority_evidence_and_need(reason):
    state = belligerent()
    assert list(wartime_orders(state))
    if reason == "paused":
        state.time.is_paused = True
    elif reason == "legacy":
        del state.globals["sp2_reserve_market_imported"]
    elif reason == "off":
        state.globals["sp2_foreign_management"] = False
    elif reason == "player":
        state.globals["sp2_player_country_id"] = 2
    elif reason == "unscheduled":
        state.globals["sp2_scheduled_countries"] = []
    elif reason == "stronger":
        state.tables["sp2_units"] = state.tables["sp2_units"].filter(pl.col("owner_id") != 1)
    else:
        state.tables["sp2_countries"] = state.tables["sp2_countries"].drop("budget_revenue_tax")
    assert not list(wartime_orders(state))
