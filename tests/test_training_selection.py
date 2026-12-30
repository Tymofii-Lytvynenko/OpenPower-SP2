"""A training confirmation is one server transaction, including across groups."""

import json
from dataclasses import asdict, replace

import polars as pl
import pytest
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_production_and_market import iterate_unit_training
from test_reserve_delivery import market_world

ORDER = SP2MilitaryAction(
    "owner", "train_unit", 1, unit_id=50, training_units=((50, 100, 10, 2), (51, 101, 8, 0)),
)


@pytest.mark.parametrize("order", [
    ORDER,
    SP2MilitaryAction("owner", "start_amds", 1),
    SP2MilitaryAction("owner", "split_group", 1, group_id=100, split_units=((50, 1),)),
])
def test_pending_military_command_round_trips_through_checkpoint_json(order):
    restored = SP2MilitaryAction(**json.loads(json.dumps(asdict(order))))
    assert restored == order
    if order == ORDER:
        assert execute_military_action(roster(), restored).accepted


def roster():
    state = market_world()
    state.globals["sp2_controller_countries"] = {"owner": 1, "other": 2}
    del state.tables["sp2_selling_units"]
    groups = state.tables["sp2_unit_groups"]
    units = state.tables["sp2_units"]
    state.tables["sp2_unit_groups"] = groups.vstack(
        groups.head(1).with_columns(pl.lit(101, pl.Int64).alias("group_id"))
    )
    state.tables["sp2_units"] = units.vstack(units.with_columns(
        pl.lit(51, pl.Int64).alias("unit_id"), pl.lit(101, pl.Int64).alias("group_id"),
        pl.lit(8, pl.Int32).alias("qty"), pl.lit(0, pl.Int8).alias("training"),
    ))
    return state


def test_two_groups_charge_once_keep_distinct_courses_and_remove_empty_groups():
    state = roster()
    assert execute_military_action(state, ORDER).accepted
    assert state.tables["sp2_countries"]["monetary_supply_amount"].to_list() == [1e11 - 44000, 5e10]
    assert state.tables["sp2_unit_groups"].select("group_id", "unit_count").rows() == [(900, 2), (901, 0)]
    assert state.tables["sp2_units"]["group_id"].to_list() == [900, 900]
    assert state.tables["sp2_training_queue"].select("unit_id", "completion_day").rows() == [(50, 120), (51, 30)]
    assert not execute_military_action(state, ORDER).accepted
    assert iterate_unit_training(state, 30) == 1
    assert state.tables["sp2_units"]["training"].to_list() == [2, 1]
    assert iterate_unit_training(state, 120) == 1
    assert state.tables["sp2_units"]["training"].to_list() == [3, 1]
    assert state.tables["sp2_countries"]["monetary_supply_amount"].to_list() == [1e11 - 44000, 5e10]


@pytest.mark.parametrize("change", [
    {"player_id": "other"}, {"actor_country_id": 2}, {"action_type": "sell_unit"},
    {"qty": 1}, {"unit_id": 51}, {"training_units": None}, {"training_units": 1},
    *({"training_units": (ORDER.training_units[0], item)} for item in (
        (50, 100, 10, 2), (51, 101, 8), (51, 101, 8, False), (51, 101, 8, 1),
        (51, 101, 0, 0), (51, 101, 9, 0), (51, 100, 8, 0), (52, 101, 8, 0),
    )),
])
def test_invalid_confirmation_cannot_change_any_table(change):
    state = roster()
    before = dict(state.tables)
    assert not execute_military_action(state, replace(ORDER, **change)).accepted
    assert before.keys() == state.tables.keys()
    assert all(state.tables[k].equals(v) for k, v in before.items())


@pytest.mark.parametrize("blocked", ["sale", "training", "deploying", "foreign", "missile", "assigned"])
def test_ineligible_second_member_cannot_move_or_charge_first(blocked):
    state = roster()
    t = state.tables
    if blocked in ("sale", "training"):
        key = "sp2_selling_units" if blocked == "sale" else "sp2_training_queue"
        t[key] = pl.DataFrame({"unit_id": [51]})
    elif blocked == "foreign":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.Series("owner_id", [1, 2]))
    elif blocked == "deploying":
        t["sp2_unit_groups"] = t["sp2_unit_groups"].with_columns(pl.Series("status", [1, 10, 10, 4]))
    elif blocked == "missile":
        t["sp2_units"] = t["sp2_units"].with_columns(pl.Series("design_id", [2, 1]))
        t["sp2_unit_designs"] = t["sp2_unit_designs"].with_columns(pl.Series("unit_type_id", [20, 5]))
    else:
        t["sp2_missiles"] = pl.DataFrame({"sub_id": [51]})
    before = dict(t)
    assert not execute_military_action(state, ORDER).accepted
    assert before.keys() == t.keys()
    assert all(t[k].equals(v) for k, v in before.items())
