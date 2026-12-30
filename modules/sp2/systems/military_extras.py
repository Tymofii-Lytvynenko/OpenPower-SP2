"""Additional SDK 1.5.7 Free Play military commands: GSplitUnits, GCancelDeployement, GOneClickInvade.

Verified against SDK 1.5.7:
- Server/Source/sp2_unit_production_event_handler.cpp L80-130 (HandleSplitUnits, HandleCancelDeployement)
- Server/Source/sp2_data_control_layer.cpp L6969-7055 & L7457-7498 (OccupyCountry, SplitUnit)
- Server/Source/sp2_unit_mover.cpp L2348-2389 (CancelDeployement)
"""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import polars as pl
from sp2.systems.naval_routes import naval_rosters
from sp2.systems.roster_costs import roster_before, sync_roster_metrics
from sp2.systems.sp2_diplomacy import active_war_pairs
from sp2.systems.sp2_military_status import (
    STATUS_DEPLOYING,
    STATUS_FORTIFIED,
    STATUS_PARKED,
    STATUS_READY,
)
from sp2.systems.sp2_production_and_market import reserve_group_id, with_group_counts
from src.shared.state import GameState

_INVADE_ELIGIBLE_STATUSES = (STATUS_READY, STATUS_FORTIFIED, STATUS_PARKED)


def split_reserve_unit(
    state: GameState, actor: int, unit_id: int, split_qty: int
) -> tuple[bool, str]:
    """SDK HandleSplitUnits / SplitUnit: split a reserve unit stack into two reserve stacks."""
    if unit_id <= 0 or split_qty <= 0:
        return False, "Invalid split quantity or unit"
    units = state.tables.get("sp2_units")
    if (
        units is None
        or units.is_empty()
        or not {"unit_id", "owner_id", "group_id", "qty"} <= set(units.columns)
    ):
        return False, "Missing units table"
    reserve_gid = reserve_group_id(state.tables, actor)
    if reserve_gid is None:
        return False, "No unique permanent reserve"
    matched = units.filter(
        (pl.col("unit_id") == unit_id)
        & (pl.col("owner_id") == actor)
        & (pl.col("group_id") == reserve_gid)
    )
    if matched.height != 1:
        return False, "Unit is not in reserve"
    training = state.tables.get("sp2_training_queue")
    if (
        training is not None
        and not training.is_empty()
        and "unit_id" in training.columns
        and unit_id in training["unit_id"].to_list()
    ):
        return False, "Unit is currently training"
    current_qty = int(cast(int, matched["qty"].item()))
    if split_qty >= current_qty:
        return False, "Split quantity must be less than stack size"

    max_id_raw = units["unit_id"].max()
    new_unit_id = (
        int(cast(int, max_id_raw)) + 1 if isinstance(max_id_raw, int) else unit_id + 1
    )
    remaining_qty = current_qty - split_qty
    updated = units.with_columns(
        pl.when(pl.col("unit_id") == unit_id)
        .then(pl.lit(remaining_qty, dtype=units.schema["qty"]))
        .otherwise(pl.col("qty"))
        .alias("qty")
    )
    new_row = matched.with_columns(
        pl.lit(new_unit_id, dtype=units.schema["unit_id"]).alias("unit_id"),
        pl.lit(split_qty, dtype=units.schema["qty"]).alias("qty"),
    )
    stacks = pl.concat([updated, new_row], how="vertical")
    groups = state.tables["sp2_unit_groups"]
    if "unit_count" in groups:
        state.update_table("sp2_unit_groups", with_group_counts(groups, stacks, {reserve_gid}))
    state.update_table("sp2_units", stacks)
    return (
        True,
        f"Split unit {unit_id} into {remaining_qty} + {split_qty} (unit {new_unit_id})",
    )


def cancel_deployment(state: GameState, actor: int, group_id: int) -> tuple[bool, str]:
    """SDK HandleCancelDeployement / GUnitMover::CancelDeployement."""
    if group_id <= 0:
        return False, "Invalid deployment group"
    groups = state.tables.get("sp2_unit_groups")
    units = state.tables.get("sp2_units")
    if (
        groups is None
        or units is None
        or not {"group_id", "owner_id", "status"} <= set(groups.columns)
        or not {"unit_id", "owner_id", "group_id"} <= set(units.columns)
    ):
        return False, "Missing deployment tables"
    target = groups.filter(
        (pl.col("group_id") == group_id) & (pl.col("owner_id") == actor)
    )
    if target.height != 1:
        return False, "Deployment group not found"
    if int(cast(int, target["status"].item())) != STATUS_DEPLOYING:
        return False, "Group is not in deployment"
    reserve_gid = reserve_group_id(state.tables, actor)
    if reserve_gid is None:
        return False, "No unique permanent reserve"

    before = roster_before(state)
    updated_units = units.with_columns(
        pl.when((pl.col("group_id") == group_id) & (pl.col("owner_id") == actor))
        .then(pl.lit(reserve_gid, dtype=units.schema["group_id"]))
        .otherwise(pl.col("group_id"))
        .alias("group_id")
    )
    updated_groups = groups.filter(pl.col("group_id") != group_id)
    state.update_table("sp2_units", updated_units)
    state.update_table("sp2_unit_groups", with_group_counts(updated_groups, updated_units, {reserve_gid}))
    sync_roster_metrics(state, before, {actor})
    return True, f"Deployment of group {group_id} cancelled"


def _invasion_target_regions(
    tables: dict[str, pl.DataFrame], actor: int, target_country_id: int
) -> list[int]:
    territories = tables.get("sp2_territories")
    if territories is None or not {"id", "country_id", "military_owner_id"} <= set(
        territories.columns
    ):
        return []
    rows = territories.filter(
        (pl.col("country_id") == target_country_id)
        & (pl.col("military_owner_id") != actor)
    ).sort("id")
    return [int(rid) for rid in cast(list[int], rows["id"].to_list())]


def _invasion_candidate_groups(
    tables: dict[str, pl.DataFrame], actor: int, target_country_id: int
) -> list[int]:
    groups = tables.get("sp2_unit_groups")
    if (
        groups is None
        or groups.is_empty()
        or not {"group_id", "owner_id", "status", "region_id"} <= set(groups.columns)
    ):
        return []
    own = groups.filter(
        (pl.col("owner_id") == actor)
        & pl.col("status").is_in(list(_INVADE_ELIGIBLE_STATUSES))
        & (pl.col("region_id") > 0)
    )
    if own.is_empty():
        return []
    gids = [int(g) for g in cast(list[int], own["group_id"].to_list())]
    naval = {gid for gid, _owner in naval_rosters(tables, gids)}
    territories = tables.get("sp2_territories")
    region_owner: dict[int, int] = {}
    if territories is not None and {"id", "country_id"} <= set(territories.columns):
        region_owner = {
            int(rid): int(cid)
            for rid, cid in cast(
                list[tuple[int, int | None]],
                territories.select("id", "country_id").iter_rows(),
            )
            if cid is not None
        }
    in_target: list[int] = []
    other_land: list[int] = []
    for gid, rid in cast(
        list[tuple[int, int]],
        own.select("group_id", "region_id").sort("group_id").iter_rows(),
    ):
        if gid in naval:
            continue
        if region_owner.get(rid) == target_country_id:
            in_target.append(gid)
        else:
            other_land.append(gid)
    return [*in_target, *other_land]


def one_click_invade(
    state: GameState,
    actor: int,
    target_country_id: int,
    *,
    declare_war: Callable[[int], tuple[bool, str]],
    dispatch_group: Callable[[int, int], tuple[bool, str]],
) -> tuple[bool, str]:
    """SDK HandleOneClickInvade / OccupyCountry: declare war if needed and dispatch land groups."""
    if target_country_id <= 0 or target_country_id == actor:
        return False, "Invalid invasion target"
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "activated"} <= set(countries.columns):
        return False, "Missing countries table"
    pair = countries.filter(pl.col("id").is_in([actor, target_country_id]))
    if pair.height != 2 or not pair["activated"].fill_null(False).all():
        return False, "Inactive country"
    if (
        "gvt_type" in pair.columns
        and int(
            cast(
                int,
                pair.filter(pl.col("id") == actor)["gvt_type"].item() or 2,
            )
        )
        <= 1
    ):
        return False, "Anarchy cannot invade"

    hostile = active_war_pairs(state.tables.get("sp2_wars"))
    if (actor, target_country_id) not in hostile:
        ok, reason = declare_war(target_country_id)
        if not ok:
            return False, reason

    targets = _invasion_target_regions(state.tables, actor, target_country_id)
    if not targets:
        return True, f"War declared on {target_country_id} (no unoccupied regions)"
    candidates = _invasion_candidate_groups(state.tables, actor, target_country_id)
    dispatched = 0
    for idx, gid in enumerate(candidates):
        dest_region = targets[idx % len(targets)]
        ok, _msg = dispatch_group(gid, dest_region)
        if ok:
            dispatched += 1
    return (
        True,
        f"Invasion ordered against {target_country_id} ({dispatched} groups dispatched)",
    )
