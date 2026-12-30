"""Military state transitions may only reprice the rosters they change."""

import polars as pl
import pytest
from sp2.systems.roster_costs import roster_before, sync_casualty_metrics
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY
from sp2.systems.sp2_production_and_market import (
    buy_used_unit,
    iterate_unit_production,
    iterate_unit_training,
    order_unit_production,
    order_unit_training,
    toggle_sell_unit,
)
from test_reserve_delivery import market_world

UPKEEP = "budget_expense_unit_upkeep"
VALUE = "military_value"


def world():
    state = market_world()
    countries = state.tables["sp2_countries"]
    third = countries.head(1).with_columns(
        pl.lit(3, dtype=countries.schema["id"]).alias("id")
    )
    state.tables["sp2_countries"] = countries.vstack(third).with_columns(
        pl.Series(UPKEEP, [51.0, 52.0, 53.0]),
        pl.Series(VALUE, [101.0, 102.0, 103.0]),
    )
    return state


def test_training_does_not_reprice_other_countries_or_design_value():
    state = world()
    units = state.tables["sp2_units"]
    countries = state.tables["sp2_countries"]
    state.tables["sp2_training_queue"] = pl.DataFrame(
        {
            "unit_id": [50, 99],
            "completion_day": [2.0, 7.0],
            "target_training": [3, 2],
        }
    )
    assert iterate_unit_training(state, 1.0) == 0
    assert iterate_unit_training(state, 2.0) == 1
    result = state.tables["sp2_countries"]
    assert result.tail(2).equals(countries.tail(2))
    assert result[VALUE].equals(countries[VALUE])
    assert result[UPKEEP][0] == pytest.approx(
        51.0 + 10 * 200_000 * 0.25 * 1.05 * (3 - 1.5)
    )
    assert state.tables["sp2_units"].schema == units.schema
    assert state.tables["sp2_units"]["training"].to_list() == [3]
    assert state.tables["sp2_training_queue"]["unit_id"].to_list() == [99]


def test_reserve_transfer_and_training_preserve_the_unexplained_part_of_a_quote():
    state = world()
    state.tables.pop("sp2_selling_units")
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series(UPKEEP, [2_000_000.0, 52.0, 53.0])
    )
    assert order_unit_training(state, 1, 50)[0]
    annual_base = 10 * 200_000 * 1.05
    # The training surcharge applies to the reserve rate until graduation.
    reserved = 2_000_000.0 + annual_base * (0.10 * 2.5 - 0.25) * 1.5
    assert state.tables["sp2_countries"][UPKEEP][0] == pytest.approx(reserved)
    day = state.tables["sp2_training_queue"]["completion_day"].item()
    assert iterate_unit_training(state, day) == 1
    assert iterate_unit_training(state, day + 1) == 0
    final = reserved + annual_base * 0.10 * (3.0 - 1.5 * 2.5)
    assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
        [final, 52.0, 53.0]
    )


def test_duplicate_grade_does_not_replace_an_imported_quote():
    state = world()
    before = state.tables["sp2_countries"]
    state.tables["sp2_training_queue"] = pl.DataFrame(
        {"unit_id": [50], "completion_day": [5.0], "target_training": [2]}
    )
    assert iterate_unit_training(state, 5.0) == 1
    assert state.tables["sp2_training_queue"].is_empty()
    assert state.tables["sp2_countries"].equals(before)


def test_shipment_reprices_only_recipient():
    state = world()
    assert order_unit_production(state, 1, 1, 1, 10).accepted
    countries = state.tables["sp2_countries"]
    assert iterate_unit_production(state, 15.0) == 10
    result = state.tables["sp2_countries"]
    assert result.tail(2).equals(countries.tail(2))
    assert result[VALUE][0] > countries[VALUE][0]
    assert result[UPKEEP][0] > countries[UPKEEP][0]


@pytest.mark.parametrize("qty", [4, 10])
def test_sale_reprices_both_parties_and_preserves_unrelated_quotes(qty):
    state = world()
    countries = state.tables["sp2_countries"]
    assert buy_used_unit(state, 2, 50, qty)[0]
    result = state.tables["sp2_countries"]
    assert result.tail(1).equals(countries.tail(1))
    for field in (UPKEEP, VALUE):
        assert result[field][1] > countries[field][1]
        if qty == 10:
            assert result[field][0] == 0.0
        else:
            assert result[field][0] > countries[field][0]


@pytest.mark.parametrize("remaining", [0, 5])
def test_loss_of_last_unit_clears_its_owners_quote_only(remaining):
    state = world()
    countries = state.tables["sp2_countries"]
    units = state.tables["sp2_units"]
    before = roster_before(state)
    state.tables["sp2_units"] = (
        units.with_columns(pl.lit(remaining).alias("qty"))
        if remaining
        else units.clear()
    )
    sync_casualty_metrics(state, before)
    result = state.tables["sp2_countries"]
    assert result.tail(2).equals(countries.tail(2))
    for field in (UPKEEP, VALUE):
        assert result[field][0] != countries[field][0]
        assert (result[field][0] == 0) == (remaining == 0)


@pytest.mark.parametrize("controlled", [True, False])
def test_only_completed_deployment_to_ready_changes_annual_upkeep(controlled):
    state = world()
    groups = state.tables["sp2_unit_groups"]
    state.tables["sp2_unit_groups"] = groups.with_columns(
        pl.when(pl.col("group_id") == 100)
        .then(STATUS_DEPLOYING)
        .otherwise(pl.col("status"))
        .alias("status"),
        pl.lit(3.0).alias("deploy_due_day"),
        pl.lit(0.0).alias("latitude"),
    )
    if not controlled:
        state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
            pl.lit(2).alias("military_owner_id")
        )
    finish_deployments(state, 2.5, STATUS_READY)
    assert state.tables["sp2_countries"][UPKEEP][0] == 51.0
    finish_deployments(state, 3.0, STATUS_READY)
    finish_deployments(state, 4.0, STATUS_READY)
    change = 10 * 200_000 * 1.05 * 1.5 * (0.25 - 0.10) if controlled else 0.0
    assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
        [51.0 + change, 52.0, 53.0]
    )


def imported_world():
    state = world()
    state.tables.pop("sp2_selling_units")
    state.globals["sp2_unit_quantity_basis"] = "aggregate_hp_v7"
    state.tables["sp2_world_meta"] = pl.DataFrame({"version": [7]})
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series(UPKEEP, [2_000_000.0, 3_000_000.0, 53.0])
    )
    return state


@pytest.mark.parametrize("qty", [4, 10])
def test_imported_sale_changes_only_transferred_quantities(qty):
    state = imported_world()
    assert toggle_sell_unit(state, 1, 50)[0]
    seller = 200_000 * 1.5 * 1.05
    listed = 2_000_000 + 10 * seller * (0.10 * 0.10 - 0.25)
    assert state.tables["sp2_countries"][UPKEEP][0] == pytest.approx(listed)
    assert buy_used_unit(state, 2, 50, qty)[0]
    after = listed - qty * seller * 0.10 * 0.10
    buyer = 3_000_000 + qty * 200_000 * 1.5 * 0.95 * 0.10
    assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
        [after, buyer, 53.0]
    )
    if qty < 10:
        assert toggle_sell_unit(state, 1, 50)[0]
        assert state.tables["sp2_countries"][UPKEEP][0] == pytest.approx(
            after + (10 - qty) * seller * (0.10 - 0.01)
        )
        assert toggle_sell_unit(state, 1, 50)[0]
        assert state.tables["sp2_countries"][UPKEEP][0] == pytest.approx(after)


def test_imported_shipment_adds_only_reserve_expense():
    state = imported_world()
    assert order_unit_production(state, 1, 1, 1, 10).accepted
    assert iterate_unit_production(state, 15.0) == 10
    expected = 2_000_000 + 10 * 5_000 * 0.75 * 1.05 * 0.10
    assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
        [expected, 3_000_000, 53]
    )


@pytest.mark.parametrize("remaining", [0, 5])
def test_imported_losses_preserve_costs_outside_the_roster(remaining):
    state = imported_world()
    before = roster_before(state)
    units = before["sp2_units"]
    state.tables["sp2_units"] = (
        units.with_columns(pl.lit(remaining).alias("qty"))
        if remaining
        else units.clear()
    )
    if not remaining:
        state.tables["sp2_unit_groups"] = before["sp2_unit_groups"].filter(
            pl.col("group_id") != 100
        )
    sync_casualty_metrics(state, before)
    expected = 2_000_000 - (10 - remaining) * 200_000 * 0.25 * 1.5 * 1.05
    assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
        [expected, 3_000_000, 53]
    )
    assert state.tables["sp2_countries"][VALUE][0] == remaining * 200_000


def test_unknown_quantity_basis_preserves_imported_expenses():
    state = imported_world()
    del state.globals["sp2_unit_quantity_basis"]
    before = state.tables["sp2_countries"][UPKEEP]
    assert toggle_sell_unit(state, 1, 50)[0]
    assert buy_used_unit(state, 2, 50, 4)[0]
    assert state.tables["sp2_countries"][UPKEEP].equals(before)


def test_listing_discount_larger_than_imported_quote_is_reversible():
    state = imported_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series(UPKEEP, [4_000.0, 3_000_000.0, 53.0])
    )
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.lit(900).alias("group_id")
    )
    original = dict(state.globals)
    for _ in range(2):
        assert toggle_sell_unit(state, 1, 50)[0]
        assert state.tables["sp2_countries"][UPKEEP][0] == 0.0
        assert toggle_sell_unit(state, 1, 50)[0]
        assert state.tables["sp2_countries"][UPKEEP].to_list() == pytest.approx(
            [4_000, 3_000_000, 53]
        )
        assert state.globals == original
