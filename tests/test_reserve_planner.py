"""Foreign command isolation, deployment routing and completion."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.reserve_planner import pending_deployments
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY
from sp2.war_positions import review_positions
from test_capital_deployment import reserve_world

AI = "ai_fiscal_1"
ORDER = SP2MilitaryAction(AI, "mobilize_reserve", 1, unit_id=1)


def managed():
    state = reserve_world()
    state.time.is_paused = False
    state.globals.update(
        sp2_foreign_management=True, sp2_player_country_id=2, sp2_reserve_market_imported=True,
        sp2_controller_countries={AI: 1, "human": 2}, sp2_scheduled_countries=[(1, 0.25), (2, 0.25)],
        sp2_controllers={AI: {"config": {"player_id": AI, "country_id": 1, "objective": "pilot"}}},
    )
    tables = state.tables
    tables["sp2_selling_units"] = tables["sp2_selling_units"].clear()
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(True).alias("activated"))
    tables["sp2_regions"] = pl.DataFrame({
        "id": [2, 1, 1], "node_index": [3, 2, 1],
        "longitude": [30.0, 60.0, 40.0], "latitude": [19.0, 25.0, 20.0],
    })
    return state


def test_regional_deployment_uses_first_vertex_and_returns_to_reserve_after_loss():
    state = managed()
    assert list(pending_deployments(state)) == [(AI, 1, 1)]
    assert execute_military_action(state, ORDER).accepted
    assert not list(pending_deployments(state))
    assert not execute_military_action(state, ORDER).accepted
    group = state.tables["sp2_unit_groups"].row(-1, named=True)
    assert group["status"] == STATUS_DEPLOYING and group["region_id"] == 1
    assert (group["longitude"], group["latitude"]) == (40, 20)
    deadline = group["deploy_due_day"]
    assert 2.4 < deadline < 2.6
    finish_deployments(state, deadline - 0.01, STATUS_READY)
    assert state.tables["sp2_unit_groups"]["status"][-1] == STATUS_DEPLOYING
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("id") == 1).then(2).otherwise(pl.col("military_owner_id")).alias("military_owner_id")
    )
    finish_deployments(state, deadline, STATUS_READY)
    assert state.tables["sp2_units"]["group_id"][0] == 1
    assert execute_military_action(state, ORDER).accepted
    assert state.tables["sp2_unit_groups"]["region_id"][-1] == 2


@pytest.mark.parametrize("bad", [
    "paused", "inactive", "listed", "training", "naval", "human", "revoked", "future", "disabled", "legacy",
])
def test_exclusions_apply_to_planning_and_dispatch(bad):
    state = managed()
    tables = state.tables
    if bad == "paused":
        state.time.is_paused = True
    elif bad == "inactive":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(False).alias("activated"))
    elif bad == "listed":
        tables["sp2_selling_units"] = pl.DataFrame({"unit_id": [1]})
    elif bad == "training":
        tables["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    elif bad == "naval":
        tables["sp2_unit_type_defs"] = tables["sp2_unit_type_defs"].with_columns(pl.lit(3).alias("category"))
    elif bad == "human":
        state.globals["sp2_player_country_id"] = 1
    elif bad == "revoked":
        del state.globals["sp2_controller_countries"][AI]
    elif bad == "future":
        state.globals["sp2_scheduled_countries"] = [(1, 1.0)]
    elif bad == "disabled":
        state.globals["sp2_foreign_management"] = False
    elif bad == "legacy":
        del state.globals["sp2_reserve_market_imported"]
    before = state.create_checkpoint()
    assert not list(pending_deployments(state))
    assert not execute_military_action(state, ORDER).accepted
    assert all(tables[key].equals(frame) for key, frame in before.tables.items())
    assert state.globals == before.globals


def test_no_injected_target_or_duration_and_no_borrowed_grant():
    state = managed()
    for order in (
        replace(ORDER, target_region_id=1), replace(ORDER, travel_days=0.5),
        replace(ORDER, player_id="human"), replace(ORDER, unit_id=3),
    ):
        assert not execute_military_action(state, order).accepted


def test_large_army_reinforces_group_with_fewest_of_same_type():
    state = managed()
    tables = state.tables
    groups = tables["sp2_unit_groups"]
    units = tables["sp2_units"]
    extra = groups.filter(pl.col("group_id") == 2)
    recruit = units.filter(pl.col("unit_id") == 1)
    tables["sp2_unit_groups"] = pl.concat([groups, *(
        extra.with_columns(group_id=pl.lit(i, pl.Int64), longitude=pl.lit(float(i))) for i in range(4, 13)
    )])
    tables["sp2_units"] = pl.concat([units, *(
        recruit.with_columns(group_id=pl.lit(i, pl.Int64), unit_id=pl.lit(i, pl.Int64), qty=pl.lit(14-i, pl.Int64))
        for i in range(4, 13)
    )])
    tables["sp2_units"] = tables["sp2_units"].with_columns(
        pl.when(pl.col("group_id") == 2).then(10).otherwise(pl.col("qty")).alias("qty"),
        pl.lit(1, pl.Int64).alias("design_id"),
    )
    assert execute_military_action(state, ORDER).accepted
    assert tables["sp2_unit_groups"]["longitude"][-1] == 12.0
    finish_deployments(state, 10, STATUS_READY)
    assert tables["sp2_units"]["group_id"][0] == 12


def _listed_in_war():
    state = managed()
    state.tables["sp2_selling_units"] = pl.DataFrame({"id": [1, 2], "unit_id": [1, 3]})
    state.tables["sp2_wars"] = pl.DataFrame({
        "war_id": [1], "declared_minute": [0], "master_attacking": [1], "master_defending": [2],
        "attacking_side": [[1]], "defending_side": [[2]], "is_active": [True],
        "attacker_wants_peace": [False], "defender_wants_peace": [True],
    })
    return state


def test_continuation_recalls_only_own_listing_without_duplicate_peace_commands():
    state = _listed_in_war()
    assert not review_positions(state)
    assert list(pending_deployments(state)) == [(AI, 1, 1)]
    assert execute_military_action(state, ORDER).accepted
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [3]
    assert not list(pending_deployments(state))
    assert not review_positions(state)


@pytest.mark.parametrize("case", ["peace", "unknown", "human", "occupied_capital", "training", "legacy"])
def test_wartime_recall_revalidates_eligibility_before_removing_listing(case):
    state = _listed_in_war()
    tables = state.tables
    assert list(pending_deployments(state))
    if case == "peace":
        tables["sp2_wars"] = tables["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    elif case == "unknown":
        tables["sp2_wars"] = tables["sp2_wars"].with_columns(pl.lit(None).alias("attacker_wants_peace"))
    elif case == "human":
        state.globals["sp2_player_country_id"] = 1
    elif case == "occupied_capital":
        tables["sp2_territories"] = tables["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif case == "training":
        tables["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    else:
        tables["sp2_wars"] = tables["sp2_wars"].drop("declared_minute")
    before = state.create_checkpoint()
    assert not execute_military_action(state, ORDER).accepted
    assert all(tables[key].equals(frame) for key, frame in before.tables.items())
    assert state.globals == before.globals
