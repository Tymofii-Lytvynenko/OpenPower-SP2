"""Ballistic Missile Submarine (SSBN) missile provisioning, removal, and reloading.

Verified against SDK 1.5.7:
- Server/Source/sp2_country_data_holder.cpp:1623-1675:
  * CreateMissilesForNuclearSubmarine: spawns `payload * qty` submarine-based
    missiles (design_id = submarine design, quantity = 1, from_sub = True,
    sub_id = unit_id) when an SSBN (unit_type_id == 18) deploys.
  * RemoveMissilesForNuclearSubmarine: strips missiles attached to a destroyed
    or removed SSBN.
- Server/Source/sp2_country_data_holder.cpp:1676-1775:
  * StartNuclearSubmarineReloadClock / ReloadSubmarinesNuclearMissiles: after
    launching a submarine missile, waits `MissileRearmingDelay(type 18)` days
    and refills deployed SSBNs up to their design payload capacity.
- Server/Source/sp2_data_control_layer.cpp:5863-5866:
  * MissileRearmingDelay = c_fSP2NormalTimeSpeed * (atan(0.002 * raw_delay) * 300 + 5)
    (~47.28 days for vanilla SSBN missile_rearming_delay = 43200.0).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import atan, isfinite
from typing import cast

import polars as pl
from sp2.systems.roster_costs import sync_missile_upkeep_delta
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY_TO_DEPLOY
from sp2.systems.unit_ids import next_unit_id, remember_unit_ids
from src.shared.state import GameState

NUCLEAR_SUBMARINE_TYPE_ID = 18  # SDK sp2_constants.h:1165
_NORMAL_TIME_SPEED = 0.1  # SDK sp2_constants.h:1009 (1 / 10)
_DEFAULT_RAW_REARM_DELAY = 43200.0
_RELOAD_CLOCKS_KEY = "sp2_sub_reload_clocks"
_DEFAULT_SSBN_PAYLOAD_BY_LEVEL: tuple[int, ...] = (
    8,
    12,
    18,
    26,
    34,
    40,
    44,
    46,
    48,
    50,
)


def missile_rearming_delay_days(tables: Mapping[str, pl.DataFrame]) -> float:
    """SDK GDataControlLayer::MissileRearmingDelay for SSBN (type 18)."""
    raw_delay = _DEFAULT_RAW_REARM_DELAY
    defs = tables.get("sp2_unit_type_defs")
    if defs is not None and {"id", "missile_rearming_delay"} <= set(defs.columns):
        row = defs.filter(pl.col("id") == NUCLEAR_SUBMARINE_TYPE_ID)
        if row.height == 1:
            val = cast(object, row["missile_rearming_delay"].item())
            if isinstance(val, (int, float)) and isfinite(val) and val > 0.0:
                raw_delay = float(val)
    return _NORMAL_TIME_SPEED * (atan(0.002 * raw_delay) * 300.0 + 5.0)


def ssbn_payload_per_ship(
    tables: Mapping[str, pl.DataFrame], design_id: int
) -> tuple[int, float]:
    """Return `(payload_per_ship, unit_design_cost)` for an SSBN design, or `(0, 0.0)`."""
    designs = tables.get("sp2_unit_designs")
    if designs is None or not {"design_id", "unit_type_id"} <= set(designs.columns):
        return 0, 0.0
    matched = designs.filter(pl.col("design_id") == design_id)
    if matched.height != 1:
        return 0, 0.0
    row = cast(dict[str, object], matched.row(0, named=True))
    if row.get("unit_type_id") != NUCLEAR_SUBMARINE_TYPE_ID:
        return 0, 0.0
    raw_cost = row.get("cost")
    cost = (
        float(raw_cost)
        if isinstance(raw_cost, (int, float)) and isfinite(raw_cost) and raw_cost > 0.0
        else 0.0
    )
    raw_level = row.get("missile_payload")
    level = raw_level if type(raw_level) is int else 1
    if level <= 0:
        return 0, cost
    chars = tables.get("sp2_unit_type_characteristics")
    if chars is not None and {"unit_type_id", "level", "missile_payload"} <= set(
        chars.columns
    ):
        found = chars.filter(
            (pl.col("unit_type_id") == NUCLEAR_SUBMARINE_TYPE_ID)
            & (pl.col("level") == level)
        )
        if found.height >= 1:
            val = cast(object, found["missile_payload"][0])
            if isinstance(val, (int, float)) and isfinite(val) and val > 0:
                return int(val), cost
    idx = max(0, min(len(_DEFAULT_SSBN_PAYLOAD_BY_LEVEL) - 1, level - 1))
    return _DEFAULT_SSBN_PAYLOAD_BY_LEVEL[idx], cost


def _append_sub_missiles(
    state: GameState,
    country_id: int,
    design_id: int,
    sub_unit_id: int,
    count: int,
    unit_cost: float,
) -> int:
    if count <= 0:
        return 0
    roster = state.tables.get("sp2_missiles")
    if roster is None or not {
        "missile_id",
        "design_id",
        "country_id",
        "quantity",
        "from_sub",
        "sub_id",
    } <= set(roster.columns):
        return 0
    first = next_unit_id(state)
    if first + count >= 2**63:
        return 0
    from_sub_dtype = roster.schema["from_sub"]
    from_sub_val: bool | int = True if from_sub_dtype == pl.Boolean else 1
    additions = pl.DataFrame(
        {"missile_id": pl.int_range(first, first + count, eager=True)}
    ).with_columns(
        design_id=pl.lit(design_id, dtype=roster.schema["design_id"]),
        country_id=pl.lit(country_id, dtype=roster.schema["country_id"]),
        quantity=pl.lit(1, dtype=roster.schema["quantity"]),
        from_sub=pl.lit(from_sub_val, dtype=from_sub_dtype),
        sub_id=pl.lit(sub_unit_id, dtype=roster.schema["sub_id"]),
    )
    updated = pl.concat([roster, additions], how="diagonal_relaxed")
    state.update_table("sp2_missiles", updated)
    remember_unit_ids(state)
    if unit_cost > 0.0:
        sync_missile_upkeep_delta(state, country_id, unit_cost * float(count))
    return count


def create_missiles_for_submarine(state: GameState, unit_id: int) -> int:
    """SDK GCountryData::CreateMissilesForNuclearSubmarine (L1623-1645)."""
    if state.globals.get("sp2_nuclear_allowed", True) is False:
        return 0
    units = state.tables.get("sp2_units")
    if units is None or not {"unit_id", "owner_id", "design_id", "qty"} <= set(
        units.columns
    ):
        return 0
    row_df = units.filter(pl.col("unit_id") == unit_id)
    if row_df.height != 1:
        return 0
    owner = cast(list[int], row_df["owner_id"].to_list())[0]
    design = cast(list[int], row_df["design_id"].to_list())[0]
    qty = cast(list[int], row_df["qty"].to_list())[0]
    if qty <= 0:
        return 0
    payload, cost = ssbn_payload_per_ship(state.tables, design)
    if payload <= 0:
        return 0
    missiles = state.tables.get("sp2_missiles")
    existing = 0
    if (
        missiles is not None
        and not missiles.is_empty()
        and {"sub_id", "quantity"} <= set(missiles.columns)
    ):
        found = missiles.filter(pl.col("sub_id") == unit_id)
        if not found.is_empty():
            raw_sum = cast(object, found["quantity"].sum())
            existing = int(raw_sum) if isinstance(raw_sum, (int, float)) else 0
    needed = max(0, payload * qty - existing)
    return _append_sub_missiles(state, owner, design, unit_id, needed, cost)


def remove_missiles_for_submarines(state: GameState, unit_ids: Iterable[int]) -> int:
    """SDK GCountryData::RemoveMissilesForNuclearSubmarine (L1650-1673)."""
    ids = sorted({uid for uid in unit_ids if uid > 0})
    if not ids:
        return 0
    missiles = state.tables.get("sp2_missiles")
    if (
        missiles is None
        or missiles.is_empty()
        or not {"sub_id", "country_id", "design_id", "quantity"}
        <= set(missiles.columns)
    ):
        return 0
    removed = missiles.filter(pl.col("sub_id").is_in(ids))
    if removed.is_empty():
        return 0
    remaining = missiles.filter(~pl.col("sub_id").is_in(ids))
    state.update_table("sp2_missiles", remaining)
    remember_unit_ids(state)

    designs = state.tables.get("sp2_unit_designs")
    if designs is not None and {"design_id", "cost"} <= set(designs.columns):
        priced = (
            removed.join(
                designs.filter(pl.col("design_id").is_unique()).select(
                    "design_id", "cost"
                ),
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
    return removed.height


def purge_destroyed_submarine_missiles(
    state: GameState, before_units: pl.DataFrame | None
) -> int:
    """Remove attached SLBMs for any submarine units eliminated from `sp2_units`."""
    if before_units is None or before_units.is_empty() or "unit_id" not in before_units:
        return 0
    after_units = state.tables.get("sp2_units")
    before_ids = set(cast(list[int], before_units["unit_id"].to_list()))
    after_ids = (
        set(cast(list[int], after_units["unit_id"].to_list()))
        if after_units is not None and "unit_id" in after_units
        else set()
    )
    destroyed = before_ids - after_ids
    return remove_missiles_for_submarines(state, destroyed) if destroyed else 0


def start_submarine_reload_clock(state: GameState, country_id: int) -> None:
    """SDK GCountryData::StartNuclearSubmarineReloadClock (L1676-1680)."""
    raw_clocks = state.globals.get(_RELOAD_CLOCKS_KEY)
    clocks: dict[str, float] = (
        dict(cast(Mapping[str, float], raw_clocks))
        if isinstance(raw_clocks, Mapping)
        else {}
    )
    key = str(country_id)
    if key in clocks:
        return
    raw_day = cast(object, state.globals.get("sp2_game_time_days", 0.0))
    clocks[key] = float(raw_day) if isinstance(raw_day, (int, float)) else 0.0
    state.globals[_RELOAD_CLOCKS_KEY] = clocks


def _reload_country_submarines(state: GameState, country_id: int) -> int:
    units = state.tables.get("sp2_units")
    groups = state.tables.get("sp2_unit_groups")
    missiles = state.tables.get("sp2_missiles")
    if (
        units is None
        or groups is None
        or missiles is None
        or not {"unit_id", "owner_id", "group_id", "design_id", "qty"}
        <= set(units.columns)
        or not {"group_id", "owner_id", "status"} <= set(groups.columns)
    ):
        return 0
    deployed = groups.filter(
        (pl.col("owner_id") == country_id)
        & (~pl.col("status").is_in([STATUS_READY_TO_DEPLOY, STATUS_DEPLOYING]))
    )
    if deployed.is_empty():
        return 0
    deployed_gids = cast(list[int], deployed["group_id"].to_list())
    own_units = units.filter(
        (pl.col("owner_id") == country_id)
        & pl.col("group_id").is_in(deployed_gids)
        & (pl.col("qty") > 0)
    )
    if own_units.is_empty():
        return 0

    existing_by_sub: dict[int, int] = {}
    if not missiles.is_empty() and {"country_id", "sub_id", "quantity"} <= set(
        missiles.columns
    ):
        attached = missiles.filter(
            (pl.col("country_id") == country_id) & (pl.col("sub_id") > 0)
        )
        if not attached.is_empty():
            grouped = attached.group_by("sub_id").agg(pl.col("quantity").sum())
            sids = cast(list[int], grouped["sub_id"].to_list())
            qtys = cast(list[int], grouped["quantity"].to_list())
            existing_by_sub = dict(zip(sids, qtys, strict=True))

    uids = cast(list[int], own_units["unit_id"].to_list())
    dids = cast(list[int], own_units["design_id"].to_list())
    qtys = cast(list[int], own_units["qty"].to_list())
    added = 0
    for uid, did, qty in zip(uids, dids, qtys, strict=True):
        payload, cost = ssbn_payload_per_ship(state.tables, did)
        if payload <= 0:
            continue
        cap = payload * qty
        have = existing_by_sub.get(uid, 0)
        if have < cap:
            added += _append_sub_missiles(state, country_id, did, uid, cap - have, cost)
    return added


def reload_submarines_due(state: GameState, cur_day: float) -> int:
    """SDK GCountryData::ReloadSubmarinesNuclearMissiles (L1684-1775)."""
    if state.globals.get("sp2_nuclear_allowed", True) is False:
        return 0
    raw_clocks = state.globals.get(_RELOAD_CLOCKS_KEY)
    if not isinstance(raw_clocks, Mapping) or not raw_clocks:
        return 0
    delay = missile_rearming_delay_days(state.tables)
    clocks = dict(cast(Mapping[str, float], raw_clocks))
    total_reloaded = 0
    finished: list[str] = []
    for key, started in sorted(clocks.items()):
        if cur_day - float(started) < delay:
            continue
        cid = int(key)
        total_reloaded += _reload_country_submarines(state, cid)
        finished.append(key)
    if finished:
        for key in finished:
            clocks.pop(key, None)
        if clocks:
            state.globals[_RELOAD_CLOCKS_KEY] = clocks
        else:
            state.globals.pop(_RELOAD_CLOCKS_KEY, None)
    return total_reloaded
