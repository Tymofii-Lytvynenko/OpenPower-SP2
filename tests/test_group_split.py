from dataclasses import replace

import polars as pl
import pytest
from sp2.systems.sp2_group_split import split_blocker
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_land_routes import graph_world


def setup_world():
    state = graph_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0.0, dtype=pl.Float32).alias("latitude")
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [11, 12, 13],
            "group_id": [1, 1, 2],
            "owner_id": [1, 1, 1],
            "qty": [5, 3, 2],
            "design_id": [1, 1, 1],
            "training": [1, 2, 1],
            "hp": [47, 30, 20],
        }
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame(
        {"design_id": [1], "unit_type_id": [1]}
    )
    state.tables["sp2_unit_type_defs"] = pl.DataFrame({"id": [1], "hp": [10]})
    return state


def action(**kwargs):
    return replace(
        SP2MilitaryAction(
            player_id="me",
            action_type="split_group",
            actor_country_id=1,
            group_id=1,
            split_units=((11, 2), (12, 3)),
            split_source_qty=8,
        ),
        **kwargs,
    )


def test_split_conserves_roster_and_health_and_rejects_replay():
    state = setup_world()
    before = state.tables["sp2_units"]
    assert split_blocker(state.tables, 1, 1) is None
    assert execute_military_action(state, action()).accepted
    units = state.tables["sp2_units"]
    assert units["qty"].sum() == before["qty"].sum()
    assert units["hp"].sum() == before["hp"].sum()
    assert units.filter(pl.col("unit_id") == 11).select("qty", "hp", "group_id").row(
        0
    ) == (3, 27, 1)
    assert units.filter(pl.col("unit_id") == 12)["group_id"].item() == 4
    assert units.filter(pl.col("unit_id") == 14).select(
        "qty", "hp", "group_id", "training"
    ).row(0) == (2, 20, 4, 1)
    group = (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 4)
        .row(0, named=True)
    )
    original = (
        state.tables["sp2_unit_groups"]
        .filter(pl.col("group_id") == 1)
        .row(0, named=True)
    )
    assert (
        group["longitude"],
        group["latitude"],
        group["region_id"],
        group["status"],
    ) == (original["longitude"], original["latitude"], original["region_id"], 1)
    assert not execute_military_action(state, action()).accepted


@pytest.mark.parametrize(
    "selection",
    [
        (),
        None,
        "invalid",
        ((11, 0),),
        ((11, 6),),
        ((11, 1), (11, 1)),
        ((11, 5), (12, 3)),
        ((13, 1),),
        ((True, 1),),
    ],
)
def test_invalid_selection_does_not_mutate(selection):
    state = setup_world()
    before = {
        name: state.tables[name].clone() for name in ("sp2_unit_groups", "sp2_units")
    }
    assert not execute_military_action(state, action(split_units=selection)).accepted
    assert all(state.tables[k].equals(v) for k, v in before.items())


@pytest.mark.parametrize(
    "table,column",
    [
        ("sp2_training_queue", "unit_id"),
        ("sp2_selling_units", "unit_id"),
        ("sp2_missiles", "sub_id"),
    ],
)
def test_attached_references_rejected(table, column):
    state = setup_world()
    state.tables[table] = pl.DataFrame({column: [11]})
    assert not execute_military_action(state, action()).accepted


def test_authority_route_and_ambiguous_health_are_rejected():
    state = setup_world()
    assert not execute_military_action(state, action(player_id="other")).accepted
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("path_node_ids", [[1], [], []])
    )
    assert split_blocker(state.tables, 1, 1)
    state = setup_world()
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.when(pl.col("unit_id") == 11).then(20).otherwise(pl.col("hp")).alias("hp")
    )
    assert not execute_military_action(state, action()).accepted


def test_list_transport_and_implicit_hp():
    state = setup_world()
    state.tables["sp2_units"] = state.tables["sp2_units"].drop("hp")
    assert execute_military_action(state, action(split_units=[[11, 2]])).accepted


def test_battle_readiness_and_single_unit_blocked():
    state = setup_world()
    state.tables["sp2_combat_arenas"] = pl.DataFrame(
        {
            "region_id": [1],
            "is_active": [True],
            "attacker_country_id": [1],
            "defender_country_id": [2],
        }
    )
    assert split_blocker(state.tables, 1, 1)
    state = setup_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("readiness_target", [0, None, None], dtype=pl.Int64)
    )
    assert split_blocker(state.tables, 1, 1)
    state = setup_world()
    state.tables["sp2_units"] = (
        state.tables["sp2_units"]
        .filter(pl.col("unit_id") != 12)
        .with_columns(
            pl.when(pl.col("unit_id") == 11)
            .then(1)
            .otherwise(pl.col("qty"))
            .alias("qty")
        )
    )
    assert split_blocker(state.tables, 1, 1)


def test_inconsistent_health_and_unrelated_parameters_rejected():
    state = setup_world()
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.when(pl.col("unit_id") == 11).then(39).otherwise(pl.col("hp")).alias("hp")
    )
    assert not execute_military_action(state, action()).accepted
    assert not execute_military_action(setup_world(), action(qty=1)).accepted


def test_partial_allocation_is_independent_of_selection_order():
    one, two = setup_world(), setup_world()
    assert execute_military_action(one, action(split_units=((11, 1), (12, 1)))).accepted
    assert execute_military_action(two, action(split_units=((12, 1), (11, 1)))).accepted
    assert one.tables["sp2_units"].equals(two.tables["sp2_units"])


def test_action_pickle_round_trip():
    import pickle

    original = action()
    assert pickle.loads(pickle.dumps(original)) == original


def test_source_quantity_prevents_partial_replay():
    state = setup_world()
    order = action(split_units=((11, 1),))
    assert execute_military_action(state, order).accepted
    assert not execute_military_action(state, order).accepted
    assert not execute_military_action(
        setup_world(), action(split_source_qty=0)
    ).accepted


def test_split_updates_parked_unit_upkeep_once():
    state = setup_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(0).alias("status")
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1000.0).alias("budget_expense_unit_upkeep"),
        pl.lit(0.75).alias("human_development"),
        pl.lit(1).alias("gvt_type"),
    )
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].with_columns(
        pl.lit(100.0).alias("cost")
    )
    assert execute_military_action(state, action()).accepted
    expense = (
        state.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["budget_expense_unit_upkeep"]
        .item()
    )
    assert expense == pytest.approx(1000 + (2 + 3 * 1.5) * 100 * 0.15)
    assert not execute_military_action(state, action()).accepted
    assert (
        state.tables["sp2_countries"]
        .filter(pl.col("id") == 1)["budget_expense_unit_upkeep"]
        .item()
        == expense
    )
