"""Military valuation and annual upkeep for affected countries."""

from collections.abc import Mapping, Sequence
from math import fsum, isfinite
from typing import cast

import polars as pl
from sp2.systems.sp2_military_status import (
    GVT_MILITARY_DICTATORSHIP,
    STATUS_ATTACKING,
    STATUS_FORTIFIED,
    STATUS_MOVING,
    STATUS_PARKED,
    STATUS_READY,
    STATUS_READY_TO_DEPLOY,
)
from src.shared.state import GameState

# Verified SDK 1.5.7 sp2_constants.h L625-630, L675-678, L977
UPKEEP_STATUS_READY = 0.25
UPKEEP_STATUS_FORTIFIED = 0.25
UPKEEP_STATUS_PARKED = 0.10
UPKEEP_HUMAN_DEV_OFFSET = 0.25
UPKEEP_MILITARY_DICTATORSHIP_REBATE = 0.75

TRAINING_UPKEEP_MODIFIERS: tuple[float, ...] = (
    0.75,
    1.0,
    1.5,
    3.0,
)  # Recruit, Regular, Veteran, Elite


def status_upkeep_modifier(status: int) -> float:
    if status in (STATUS_READY, STATUS_MOVING, STATUS_ATTACKING):
        return UPKEEP_STATUS_READY
    if status == STATUS_FORTIFIED:
        return UPKEEP_STATUS_FORTIFIED
    return UPKEEP_STATUS_PARKED


def _unit_charge(
    cost: float, qty: int, status: int, training: int, hdi: float, government: int
) -> float:
    factor = status_upkeep_modifier(status) * (float(hdi) + UPKEEP_HUMAN_DEV_OFFSET)
    if government == GVT_MILITARY_DICTATORSHIP:
        factor *= UPKEEP_MILITARY_DICTATORSHIP_REBATE
    return float(cost) * float(qty) * TRAINING_UPKEEP_MODIFIERS[training] * factor


def compute_country_military_upkeep(
    units: Sequence[
        tuple[int, int, int, int, int]
    ],  # (owner_id, group_status, design_id, qty, training)
    design_costs: Mapping[int, float],
    hdi_by_country: Mapping[int, float],
    gvt_type_by_country: Mapping[int, int],
    missile_value_by_country: Mapping[int, float] | None = None,
) -> dict[int, float]:
    """SDK IterateBudgetUnitUpkeep (sp2_data_control_layer.cpp L7723-7805)."""
    upkeep: dict[int, float] = dict.fromkeys(hdi_by_country, 0.0)
    for owner_id, status, design_id, qty, training in units:
        if owner_id not in upkeep or qty <= 0:
            continue
        cost = float(design_costs.get(design_id, 0.0))
        if cost <= 0.0:
            continue
        t_idx = max(0, min(len(TRAINING_UPKEEP_MODIFIERS) - 1, int(training)))
        upkeep[owner_id] += _unit_charge(
            cost,
            qty,
            status,
            t_idx,
            hdi_by_country[owner_id],
            gvt_type_by_country.get(owner_id, 0),
        )

    if missile_value_by_country:
        for cid, mval in missile_value_by_country.items():
            if cid in upkeep and mval > 0.0:
                upkeep[cid] += UPKEEP_STATUS_PARKED * float(mval)
    return upkeep


def compute_country_unit_values(
    units: Sequence[tuple[int, int, int]],  # (owner_id, design_id, qty)
    design_costs: Mapping[int, float],
) -> dict[int, float]:
    """Compute TotalUnitsValue per country (used for military rank & diplomatic pressure)."""
    totals: dict[int, float] = {}
    for owner_id, design_id, qty in units:
        if qty > 0:
            totals[owner_id] = totals.get(owner_id, 0.0) + float(
                design_costs.get(design_id, 0.0)
            ) * float(qty)
    return totals


# SDK 1.5.7 sp2_constants.h:624–630 and sp2_data_control_layer.cpp:7734–7804.
FOR_SALE = 0.10
IN_TRAINING = 2.5
_EXPENSE = "budget_expense_unit_upkeep"
_UNAPPLIED = "sp2_unapplied_upkeep_reductions"
_KEYS = ["owner_id", "design_id", "status", "training", "modifier"]
Tables = Mapping[str, pl.DataFrame]


def roster_before(state: GameState) -> dict[str, pl.DataFrame]:
    """Retain references across table replacement, including deleted groups and listings."""
    return {
        key: state.tables[key]
        for key in (
            "sp2_units",
            "sp2_unit_groups",
            "sp2_selling_units",
            "sp2_training_queue",
        )
        if key in state.tables
    }


def _queued(tables: Tables, name: str) -> pl.Expr:
    queue = tables.get(name)
    if queue is None or queue.is_empty() or "unit_id" not in queue.columns:
        return pl.lit(False)
    return pl.col("unit_id").is_in(queue["unit_id"].implode()).fill_null(False)


def _roster(tables: Tables, ids: list[int]) -> pl.DataFrame | None:
    units = tables.get("sp2_units")
    groups = tables.get("sp2_unit_groups")
    if units is None or units.is_empty():
        return pl.DataFrame(
            schema=dict.fromkeys((*_KEYS, "qty"), pl.Int64) | {"modifier": pl.Float64}
        )
    if (
        groups is None
        or not {"group_id", "owner_id", "status"} <= set(groups.columns)
        or not {"owner_id", "group_id", "design_id", "training", "qty"}
        <= set(units.columns)
    ):
        return None
    owned = units.filter(pl.col("owner_id").is_in(ids), pl.col("qty") > 0)
    fields = ["owner_id", "group_id", "design_id", "training", "qty"]
    if "unit_id" in owned.columns:
        fields.append("unit_id")
    roster = owned.select(fields).join(
        groups.select("owner_id", "group_id", "status"),
        on=["owner_id", "group_id"],
        how="left",
    )
    if roster.height != owned.height or roster["status"].null_count():
        return None
    modifier = pl.lit(1.0)
    if "unit_id" in roster.columns:
        reserve = pl.col("status") == STATUS_READY_TO_DEPLOY
        modifier = (
            pl.when(reserve & _queued(tables, "sp2_selling_units"))
            .then(FOR_SALE)
            .when(reserve & _queued(tables, "sp2_training_queue"))
            .then(IN_TRAINING)
            .otherwise(1.0)
        )
    return roster.select(
        pl.col("owner_id", "design_id", "status", "training", "qty").cast(pl.Int64),
        modifier.alias("modifier"),
    )


def sync_upkeep(
    state: GameState,
    before: Tables,
    owners: set[int],
    *,
    to_strategic_inventory: bool = False,
) -> None:
    """Cancel identical quantities before applying current rates to the changed units."""
    if not owners:
        return
    ids = sorted(owners)
    old = _roster(before, ids)
    new = _roster(state.tables, ids)
    if old is not None and new is not None:
        _apply_change(state, old, new, to_strategic_inventory=to_strategic_inventory)


def _compute_actor_upkeep(
    owner: pl.DataFrame,
    members: pl.DataFrame,
    prices: dict[int, float],
    pending: dict[str, float],
    actor: int,
    *,
    imported: bool,
    to_strategic_inventory: bool,
) -> float | None:
    current, hdi, government = cast(
        tuple[float | None, float | None, int | None],
        owner.select(_EXPENSE, "human_development", "gvt_type").row(0),
    )
    if current is None or hdi is None or government is None or not 0 <= hdi <= 1:
        return None
    terms: list[float] = []
    rows = cast(list[tuple[int, int, int, int, float, int]], members.rows())
    for _, design, status, grade, modifier, quantity in rows:
        cost = prices.get(design)
        if cost is None or not 0 < cost < float("inf") or grade not in range(4):
            return None
        terms.append(
            _unit_charge(cost, quantity, status, grade, hdi, government) * modifier
        )
        if to_strategic_inventory:
            # The conventional stack leaves with negative quantity; StrategicForces
            # charges PARKED on the same design cost for added inventory items.
            terms.append(-quantity * cost * UPKEEP_STATUS_PARKED)
    key = str(actor)
    revised = fsum((current, -pending.get(key, 0.0), fsum(terms)))
    if not isfinite(revised) or current < 0:
        return None
    if revised < 0:
        if not imported:
            return None
        pending[key] = -revised
        return 0.0
    pending.pop(key, None)
    return revised


def _apply_change(
    state: GameState,
    old: pl.DataFrame,
    new: pl.DataFrame,
    *,
    to_strategic_inventory: bool = False,
) -> None:
    if (
        "sp2_world_meta" in state.tables
        and state.globals.get("sp2_unit_quantity_basis") != "aggregate_hp_v7"
    ):
        return
    countries = state.tables.get("sp2_countries")
    designs = state.tables.get("sp2_unit_designs")
    if (
        countries is None
        or not {"id", _EXPENSE, "human_development", "gvt_type"}
        <= set(countries.columns)
        or designs is None
        or not {"design_id", "cost"} <= set(designs.columns)
    ):
        return
    # Sum signed integer quantities first. Sorting the survivors fixes the order
    # of floating point accumulation regardless of worker count and row order.
    changes = (
        pl.concat(
            [
                old.select(*_KEYS, (-pl.col("qty")).alias("qty")),
                new.select(*_KEYS, "qty"),
            ]
        )
        .group_by(_KEYS)
        .agg(pl.col("qty").sum())
        .filter(pl.col("qty") != 0)
        .sort(_KEYS)
    )
    if changes.is_empty():
        return
    priced = designs.filter(
        pl.col("design_id").is_in(changes["design_id"].implode()),
        pl.col("design_id").is_unique(),
    )
    prices = dict(priced.select("design_id", "cost").iter_rows())
    # Some imported quotes are smaller than one unit's listing discount.
    # Keep the unapplied part across saves so delisting cannot create expense.
    imported = (
        cast(object, state.globals.get("sp2_unit_quantity_basis")) == "aggregate_hp_v7"
    )
    raw_pending = state.globals.get(_UNAPPLIED)
    pending: dict[str, float] = (
        dict(cast(Mapping[str, float], raw_pending))
        if imported and isinstance(raw_pending, Mapping)
        else {}
    )
    updates: dict[int, float] = {}
    for actor in cast(list[int], changes["owner_id"].unique().sort().to_list()):
        owner = countries.filter(pl.col("id") == actor)
        if owner.height != 1:
            continue
        revised = _compute_actor_upkeep(
            owner,
            changes.filter(pl.col("owner_id") == actor),
            prices,
            pending,
            actor,
            imported=imported,
            to_strategic_inventory=to_strategic_inventory,
        )
        if revised is not None:
            updates[actor] = revised
    if updates:
        state.update_table(
            "sp2_countries",
            countries.with_columns(
                pl.col("id")
                .replace_strict(
                    updates, default=pl.col(_EXPENSE), return_dtype=pl.Float64
                )
                .alias(_EXPENSE)
            ),
        )
        if imported:
            if pending:
                state.globals[_UNAPPLIED] = pending
            else:
                state.globals.pop(_UNAPPLIED, None)


def refresh_readiness_cost(state: GameState, before: pl.DataFrame | None) -> None:
    after = state.tables.get("sp2_unit_groups")
    if (
        before is None
        or after is None
        or before is after
        or before["status"].equals(after["status"])
    ):
        return
    changed = (
        before.select("owner_id", "group_id", pl.col("status").alias("was"))
        .join(
            after.select("owner_id", "group_id", "status"), on=["owner_id", "group_id"]
        )
        .filter((pl.col("was") == STATUS_PARKED) != (pl.col("status") == STATUS_PARKED))
    )
    units = state.tables.get("sp2_units")
    if changed.is_empty() or units is None:
        return
    # A split supplies only the new group's prior status. Never interpret
    # omitted groups as additions to its owner's army.
    members = units.join(changed, on=["owner_id", "group_id"])
    if members.is_empty() or not {"qty", "training", "design_id"} <= set(
        members.columns
    ):
        return
    common = members.select(
        pl.col("owner_id", "qty", "training", "design_id", "was", "status").cast(
            pl.Int64
        ),
        pl.lit(1.0).alias("modifier"),
    )
    _apply_change(state, common.with_columns(pl.col("was").alias("status")), common)


def transfer_upkeep(
    state: GameState, units: pl.DataFrame, source: int, destination: int
) -> None:
    """The deployment group can disappear into another group at arrival."""
    if status_upkeep_modifier(source) == status_upkeep_modifier(destination):
        return
    if {"owner_id", "qty", "training", "design_id"} <= set(units.columns):
        roster = units.select(
            pl.col("owner_id", "qty", "training", "design_id").cast(pl.Int64),
            pl.lit(1.0).alias("modifier"),
        )
        _apply_change(
            state,
            roster.with_columns(pl.lit(source).alias("status")),
            roster.with_columns(pl.lit(destination).alias("status")),
        )


def _purge_destroyed_carrier_missiles(
    state: GameState, before_units: pl.DataFrame, after_units: pl.DataFrame
) -> None:
    if "unit_id" not in before_units.columns:
        return
    missiles = state.tables.get("sp2_missiles")
    if (
        missiles is None
        or missiles.is_empty()
        or not {"sub_id", "country_id", "design_id", "quantity"}
        <= set(missiles.columns)
    ):
        return
    destroyed = set(before_units["unit_id"].to_list()) - set(
        after_units["unit_id"].to_list()
    )
    if not destroyed:
        return
    removed = missiles.filter(pl.col("sub_id").is_in(sorted(destroyed)))
    if removed.is_empty():
        return
    state.update_table(
        "sp2_missiles", missiles.filter(~pl.col("sub_id").is_in(sorted(destroyed)))
    )
    designs = state.tables.get("sp2_unit_designs")
    if designs is None or not {"design_id", "cost"} <= set(designs.columns):
        return
    priced = (
        removed.join(
            designs.filter(pl.col("design_id").is_unique()).select("design_id", "cost"),
            on="design_id",
            how="inner",
        )
        .filter(pl.col("cost").is_finite(), pl.col("cost") > 0)
        .group_by("country_id")
        .agg((pl.col("quantity") * pl.col("cost")).sum().alias("value"))
    )
    cids = cast(list[int], priced["country_id"].to_list())
    vals = cast(list[float], priced["value"].to_list())
    for cid, val in zip(cids, vals, strict=True):
        sync_missile_upkeep_delta(state, cid, -val)


def sync_casualty_metrics(state: GameState, before: Tables) -> None:
    """Identify actual losses, including countries whose last unit disappeared."""
    after = state.tables["sp2_units"]
    # These transitions only remove quantities. Include the opening roster so
    # an eliminated army cannot retain its previous quote.
    changes = pl.concat(
        [
            roster.select(
                pl.col("owner_id").cast(pl.Int64),
                (pl.col("qty").cast(pl.Int64) * sign).alias("delta"),
            )
            for roster, sign in ((before["sp2_units"], 1), (after, -1))
        ]
    )
    losses = (
        changes.group_by("owner_id")
        .agg(pl.col("delta").sum())
        .filter(pl.col("delta") > 0)
    )
    _purge_destroyed_carrier_missiles(state, before["sp2_units"], after)
    sync_roster_metrics(state, before, set(losses["owner_id"]))


def sync_missile_upkeep_delta(
    state: GameState, country_id: int, delta_value: float
) -> None:
    """Apply SDK PARKED (0.10) upkeep delta for StrategicForces changes.

    Verified against live SP2 v7 usa_day0.gss across all 194 active countries
    (max relative error 3.8e-6): SDK GDataControlLayer::IterateBudgetUnitUpkeep
    charges UPKEEP_STATUS_PARKED * TotalMissileValue across both ground and
    submarine-based rows in sp2_missiles.
    """
    if not isfinite(delta_value) or delta_value == 0.0:
        return
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", _EXPENSE} <= set(countries.columns):
        return
    owner = countries.filter(pl.col("id") == country_id)
    if owner.height != 1:
        return
    raw_current = cast(object, owner[_EXPENSE].item())
    if (
        not isinstance(raw_current, (int, float))
        or isinstance(raw_current, bool)
        or not isfinite(raw_current)
        or raw_current < 0.0
    ):
        return
    imported = (
        cast(object, state.globals.get("sp2_unit_quantity_basis")) == "aggregate_hp_v7"
    )
    raw_pending = state.globals.get(_UNAPPLIED)
    pending: dict[str, float] = (
        dict(cast(Mapping[str, float], raw_pending))
        if imported and isinstance(raw_pending, Mapping)
        else {}
    )
    key = str(country_id)
    revised = fsum(
        (float(raw_current), -pending.get(key, 0.0), delta_value * UPKEEP_STATUS_PARKED)
    )
    if not isfinite(revised):
        return
    if revised < 0.0:
        if imported:
            pending[key] = -revised
        revised = 0.0
    else:
        pending.pop(key, None)
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(pl.col("id") == country_id)
            .then(pl.lit(revised, dtype=countries.schema[_EXPENSE]))
            .otherwise(pl.col(_EXPENSE))
            .alias(_EXPENSE)
        ),
    )
    if imported:
        if pending:
            state.globals[_UNAPPLIED] = pending
        else:
            state.globals.pop(_UNAPPLIED, None)


def _strategic_inventory_values(tables: Tables, owners: list[int]) -> dict[int, float]:
    inventory = tables.get("sp2_missiles")
    designs = tables["sp2_unit_designs"]
    if (
        inventory is None
        or inventory.is_empty()
        or not {"country_id", "design_id", "quantity"} <= set(inventory.columns)
        or not {"design_id", "cost"} <= set(designs.columns)
    ):
        return {}
    # SDK StrategicForces() sums quantity * design.cost across both ground and
    # submarine-based missiles (verified 194/194 on usa_day0.gss, max err 3.8e-6).
    totals = (
        inventory.filter(pl.col("country_id").is_in(owners), pl.col("quantity") > 0)
        .group_by("country_id", "design_id")
        .agg(pl.col("quantity").sum())
        .join(
            designs.filter(pl.col("design_id").is_unique()).select("design_id", "cost"),
            on="design_id",
        )
        .filter(pl.col("cost").is_finite(), pl.col("cost") > 0)
        .sort("country_id", "design_id")
        .group_by("country_id", maintain_order=True)
        .agg((pl.col("quantity") * pl.col("cost")).sum().alias("value"))
    )
    return dict(totals.iter_rows())


def _collect_unit_metrics(
    tables: Tables, ids: list[int]
) -> tuple[
    dict[int, float], list[tuple[int, int, int]], list[tuple[int, int, int, int, int]]
]:
    units = tables.get("sp2_units")
    groups = tables.get("sp2_unit_groups")
    designs = tables["sp2_unit_designs"]
    design_key = "design_id" if "design_id" in designs.columns else "id"
    if units is not None and not units.is_empty():
        units = units.filter(pl.col("owner_id").is_in(ids), pl.col("qty") > 0)
        if groups is not None and not groups.is_empty():
            groups = groups.filter(
                pl.col("group_id").is_in(units["group_id"].implode())
            )
        designs = designs.filter(pl.col(design_key).is_in(units["design_id"].implode()))
    price = pl.col("cost") if "cost" in designs.columns else pl.lit(5000.0)
    design_costs = {
        int(key): float(cost or 5000.0)
        for key, cost in designs.select(design_key, price).iter_rows()
    }
    group_status = (
        dict(groups.select("group_id", "status").iter_rows())
        if (groups is not None and not groups.is_empty())
        else {}
    )
    unit_tuples_val: list[tuple[int, int, int]] = []
    unit_tuples_upk: list[tuple[int, int, int, int, int]] = []
    if units is not None and not units.is_empty():
        training = pl.col("training") if "training" in units.columns else pl.lit(1)
        roster = units.select("owner_id", "group_id", "design_id", "qty", training)
        for owner, group, design, qty, grade in roster.iter_rows():
            unit_tuples_val.append((owner, design, qty))
            unit_tuples_upk.append(
                (owner, group_status.get(group, STATUS_READY), design, qty, grade)
            )
    return design_costs, unit_tuples_val, unit_tuples_upk


def sync_roster_metrics(state: GameState, before: Tables, owners: set[int]) -> None:
    """Refresh only countries whose roster changed, preserving all other saved quotes."""
    # Synthetic scenarios construct expenses from scratch. Imported worlds
    # carry source quotes with costs outside the modeled conventional roster.
    imported = (
        "sp2_world_meta" in state.tables
        or state.globals.get("sp2_unit_quantity_basis") == "aggregate_hp_v7"
    )
    if imported:
        sync_upkeep(state, before, owners)
    countries = state.tables.get("sp2_countries")
    if imported and (countries is None or "military_value" not in countries.columns):
        return
    designs = state.tables.get("sp2_unit_designs")
    if (
        not owners
        or countries is None
        or countries.is_empty()
        or designs is None
        or designs.is_empty()
        or (
            "military_value" not in countries.columns
            and "budget_expense_unit_upkeep" not in countries.columns
        )
    ):
        return

    ids = sorted(owners)
    selected = pl.col("id").is_in(ids)
    affected = countries.filter(selected)
    if affected.is_empty():
        return
    design_costs, unit_tuples_val, unit_tuples_upk = _collect_unit_metrics(
        state.tables, ids
    )
    val_map = compute_country_unit_values(unit_tuples_val, design_costs)
    hdi = (
        pl.col("human_development")
        if "human_development" in affected.columns
        else pl.lit(0.5)
    )
    government = pl.col("gvt_type") if "gvt_type" in affected.columns else pl.lit(0)
    hdi_map = {
        cid: value or 0.5 for cid, value in affected.select("id", hdi).iter_rows()
    }
    gvt_map = {
        cid: value or 0 for cid, value in affected.select("id", government).iter_rows()
    }
    upk_map = compute_country_military_upkeep(
        unit_tuples_upk,
        design_costs,
        hdi_map,
        gvt_map,
        missile_value_by_country=None
        if imported
        else _strategic_inventory_values(state.tables, ids),
    )

    # Imported upkeep can include unattributed costs. No roster event grants
    # authority to overwrite a bystander's saved expense with our estimate.
    updates = [
        pl.when(selected)
        .then(pl.col("id").replace_strict(values, default=0.0, return_dtype=pl.Float64))
        .otherwise(pl.col(name))
        .alias(name)
        for name, values in (
            ("military_value", val_map),
            ("budget_expense_unit_upkeep", upk_map),
        )
        if name in countries.columns and not (imported and name == _EXPENSE)
    ]
    if updates:
        state.update_table("sp2_countries", countries.with_columns(updates))
