"""Foreign fleet deployment, eligibility, repeatability and arrival revalidation."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.reserve_planner import pending_deployments
from sp2.systems.naval_routes import coastal_sites
from sp2.systems.sp2_deployment import finish_deployments
from sp2.systems.sp2_military import execute_military_action
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY
from test_reserve_planner import AI, ORDER, _listed_in_war, managed


def navy(count=0, *, listed=False):
    state = _listed_in_war() if listed else managed()
    t = state.tables
    t["sp2_regions"] = pl.DataFrame({
        "id": [2, 1, 1, 3, 0, 0, 0], "node_index": [3, 2, 1, 8, 0, 7, 9],
        "coastal_node": [7, 0, 0, 9, None, None, None],
        "longitude": [30.0, 60.0, 40.0, 5.0, 43.0, 32.0, 8.0],
        "latitude": [19.0, 25.0, 20.0, 6.0, 21.0, 17.0, 9.0],
    })
    units = t["sp2_units"].with_columns(
        pl.when(pl.col("unit_id") == 1).then(2).otherwise(pl.col("design_id")).alias("design_id")
    )
    groups = t["sp2_unit_groups"]
    t["sp2_units"] = pl.concat([units, *(
        units.head(1).with_columns(
            unit_id=pl.lit(i, pl.Int64), group_id=pl.lit(i, pl.Int64), qty=pl.lit(15 - i, pl.Int64),
        ) for i in range(4, 4 + count)
    )])
    t["sp2_unit_groups"] = pl.concat([groups, *(
        groups.head(1).with_columns(
            group_id=pl.lit(i, pl.Int64), longitude=pl.lit(float(i)), status=pl.lit(STATUS_READY, pl.Int64),
        ) for i in range(4, 4 + count)
    )])
    return state


@pytest.mark.parametrize("count", [0, 1, 4, 5, 6])
@pytest.mark.parametrize("reverse", [True, False])
def test_site_or_weakest_existing_fleet(count, reverse):
    state = navy(count)
    t = state.tables
    if reverse:
        for key in ("sp2_regions", "sp2_unit_groups", "sp2_units", "sp2_territories"):
            t[key] = t[key].reverse()
    assert coastal_sites(t, [1])["coastal_node"].to_list() == [0, 7]
    assert list(pending_deployments(state)) == [(AI, 1, 1)]
    assert execute_military_action(state, ORDER).accepted
    assert not list(pending_deployments(state))
    row = t["sp2_unit_groups"].row(-1, named=True)
    assert row["region_id"] == 0 and row["status"] == STATUS_DEPLOYING
    if count < 5:
        assert row["deploy_node"] == 0 and row["longitude"] == 43.0
        target = row["group_id"]
    else:
        target = count + 3
        assert row["deploy_fleet_id"] == target and row["longitude"] == float(target)
    finish_deployments(state, row["deploy_due_day"] - 0.01, STATUS_READY)
    assert t["sp2_unit_groups"]["status"][-1] == STATUS_DEPLOYING
    finish_deployments(state, row["deploy_due_day"], STATUS_READY)
    assert t["sp2_units"].filter(pl.col("unit_id") == 1)["group_id"].item() == target
    arrived = t["sp2_unit_groups"].filter(pl.col("group_id") == target).row(0, named=True)
    assert arrived["status"] == STATUS_READY and arrived["unit_count"] == 1 + (count >= 5)


@pytest.mark.parametrize("change", ["at_sea", "engaged", "moved", "lost_coast", "gone", "changed_owner", "mixed"])
def test_no_remote_or_busy_receiver_at_arrival(change):
    state = navy(5)
    t = state.tables
    assert execute_military_action(state, ORDER).accepted
    groups = t["sp2_unit_groups"]
    match = pl.col("group_id") == 8
    if change == "at_sea":
        t["sp2_unit_groups"] = groups.with_columns(pl.when(match).then(3).otherwise(pl.col("status")).alias("status"))
    elif change == "engaged":
        t["sp2_combat_arenas"] = pl.DataFrame({
            "arena_id": [1], "region_id": [0], "is_active": [True], "fleet_ids": [[8]],
        })
    elif change == "moved":
        t["sp2_unit_groups"] = groups.with_columns((pl.col("longitude") + match.cast(pl.Int64)).alias("longitude"))
    elif change == "lost_coast":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif change == "gone":
        t["sp2_unit_groups"] = groups.filter(~match)
    elif change == "changed_owner":
        t["sp2_unit_groups"] = groups.with_columns(pl.when(match).then(2).otherwise(pl.col("owner_id")).alias("owner_id"))
    else:
        t["sp2_units"] = t["sp2_units"].with_columns(pl.when(match).then(1).otherwise(pl.col("design_id")).alias("design_id"))
    finish_deployments(state, 99, STATUS_READY)
    assert t["sp2_units"].filter(pl.col("unit_id") == 1)["group_id"].item() == 1


@pytest.mark.parametrize("fleets", [0, 5])
@pytest.mark.parametrize("change", ["none", "drift", "lost_coast", "land_stack"])
def test_saved_sea_coordinates_without_a_local_node_or_fleet_id(fleets, change):
    state = navy(fleets)
    t = state.tables
    assert execute_military_action(state, ORDER).accepted
    groups = t["sp2_unit_groups"]
    incoming = groups["group_id"][-1]
    target = 8 if fleets else incoming
    groups = groups.drop("deploy_node", "deploy_fleet_id", strict=False)
    if change == "drift":
        groups = groups.with_columns(
            longitude=pl.col("longitude") + (pl.col("group_id") == incoming).cast(pl.Float64) * 0.01,
        )
    elif change == "lost_coast":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif change == "land_stack":
        t["sp2_units"] = t["sp2_units"].with_columns(
            design_id=pl.when(pl.col("unit_id") == 1).then(1).otherwise(pl.col("design_id")),
        )
    t["sp2_unit_groups"] = groups
    finish_deployments(state, 99, STATUS_READY)
    expected = target if change == "none" else 1
    assert t["sp2_units"].filter(pl.col("unit_id") == 1)["group_id"].item() == expected


def test_continuing_war_recall_preserves_unrelated_listings():
    state = navy(listed=True)
    assert list(pending_deployments(state)) == [(AI, 1, 1)]
    assert execute_military_action(state, ORDER).accepted
    assert state.tables["sp2_selling_units"]["unit_id"].to_list() == [3]


@pytest.mark.parametrize("reason", ["missing", "inland", "unverified", "lost", "revoked", "human", "peace", "training"])
def test_unavailable_naval_reserve_is_never_recalled(reason):
    state = navy(5, listed=True)
    assert list(pending_deployments(state))
    t = state.tables
    if reason == "missing":
        t["sp2_regions"] = t["sp2_regions"].drop("coastal_node")
    elif reason == "inland":
        t["sp2_regions"] = t["sp2_regions"].with_columns(pl.lit(None).alias("coastal_node"))
    elif reason == "unverified":
        t["sp2_regions"] = t["sp2_regions"].with_columns(pl.lit(3).alias("coastal_node"))
    elif reason == "lost":
        t["sp2_territories"] = t["sp2_territories"].with_columns(pl.lit(2).alias("military_owner_id"))
    elif reason == "revoked":
        del state.globals["sp2_controller_countries"][AI]
    elif reason == "human":
        state.globals["sp2_player_country_id"] = 1
    elif reason == "peace":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    else:
        t["sp2_training_queue"] = pl.DataFrame({"unit_id": [1]})
    assert not list(pending_deployments(state))
    checkpoint = state.create_checkpoint()
    assert not execute_military_action(state, ORDER).accepted
    assert all(t[key].equals(table) for key, table in checkpoint.tables.items())
    assert state.globals == checkpoint.globals


@pytest.mark.parametrize("invalid", [
    {"deployment_node": 7}, {"naval_node": 7}, {"group_id": 8}, {"target_region_id": 2}, {"player_id": "human"},
])
def test_foreign_mobilization_never_accepts_a_supplied_destination(invalid):
    state = navy(5)
    assert not execute_military_action(state, replace(ORDER, **invalid)).accepted
