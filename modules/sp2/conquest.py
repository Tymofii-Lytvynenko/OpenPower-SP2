"""Complete military conquest resolution (SDK GDataControlLayer::ConquerCountry).

Verified against SDK 1.5.7 Server/Source/sp2_data_control_layer.cpp:89-140:
- Triggered when a politically owned region's military control flips from the
  political owner to a conqueror (prev_mil == prev_pol and new_mil != prev_pol).
- Requires:
  1. The victim has zero remaining deployed military unit groups (only the
     permanent reserve group status == 10 may remain, or zero living deployed units).
  2. The conqueror holds military control over >= 80% (c_fConquerThreshold = 0.80)
     of the victim's total political population.
- Effects:
  1. Transfers military control of all remaining victim-held political regions
     to the conqueror.
  2. Clears all nuclear missiles belonging to the conquered country.
  3. Records sp2_game_over when the conquered country is the human player.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

import polars as pl
from sp2.systems.sp2_military_status import STATUS_READY_TO_DEPLOY
from src.shared.state import GameState

CONQUER_POPULATION_THRESHOLD = 0.80  # SDK sp2_constants.h:996


def _has_deployed_units(state: GameState, country_id: int) -> bool:
    groups = state.tables.get("sp2_unit_groups")
    if groups is None or groups.is_empty():
        return False
    if not {"group_id", "owner_id", "status"} <= set(groups.columns):
        return False
    deployed = groups.filter(
        (pl.col("owner_id") == country_id)
        & (pl.col("status") != STATUS_READY_TO_DEPLOY)
    )
    if deployed.is_empty():
        return False
    units = state.tables.get("sp2_units")
    if units is None or not {"group_id", "qty"} <= set(units.columns):
        return True
    deployed_ids = cast(list[int], deployed["group_id"].to_list())
    live = units.filter(pl.col("group_id").is_in(deployed_ids) & (pl.col("qty") > 0))
    return not live.is_empty()


def _population_ratio_held(
    territories: pl.DataFrame, victim_id: int, conqueror_id: int
) -> tuple[float, list[int]]:
    pol_rows = territories.filter(pl.col("country_id") == victim_id)
    if pol_rows.is_empty():
        return 0.0, []
    has_pop = {"population_15", "population_15_65", "population_65"}.issubset(
        pol_rows.columns
    )
    pop_expr = (
        (
            pl.col("population_15").fill_null(0)
            + pl.col("population_15_65").fill_null(0)
            + pl.col("population_65").fill_null(0)
        )
        if has_pop
        else pl.lit(1)
    )
    summary = pol_rows.select(
        pl.col("id").cast(pl.Int64),
        pl.col("military_owner_id").cast(pl.Int64).fill_null(0),
        pop_expr.cast(pl.Float64).alias("_pop"),
    )
    rids = cast(list[int], summary["id"].to_list())
    mils = cast(list[int], summary["military_owner_id"].to_list())
    pops = cast(list[float], summary["_pop"].to_list())

    total_pop = sum(max(0.0, p) for p in pops)
    remaining: list[int] = []
    conqueror_pop = 0.0
    for rid, mil, pop in zip(rids, mils, pops, strict=True):
        weight = max(0.0, pop) if total_pop > 0.0 else 1.0
        if mil == conqueror_id:
            conqueror_pop += weight
        elif mil == victim_id:
            remaining.append(rid)
    denom = total_pop if total_pop > 0.0 else float(len(rids))
    return (conqueror_pop / denom if denom > 0.0 else 0.0), remaining


def _clear_country_missiles(state: GameState, country_id: int) -> None:
    missiles = state.tables.get("sp2_missiles")
    if missiles is None or missiles.is_empty() or "country_id" not in missiles.columns:
        return
    remaining = missiles.filter(pl.col("country_id") != country_id)
    if remaining.height != missiles.height:
        state.update_table("sp2_missiles", remaining)


def evaluate_conquests(
    state: GameState,
    previous_controls: Mapping[int, tuple[int, int]],
    changes: Sequence[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Evaluate SDK ConquerCountry after military control changes.

    Returns additional `(region_id, conqueror_id)` military flips to apply with
    `test_conquer=False`.
    """
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"id", "country_id", "military_owner_id"} <= set(
        territories.columns
    ):
        return []

    checked: set[tuple[int, int]] = set()
    cascaded: list[tuple[int, int]] = []
    player_id = state.globals.get("sp2_player_country_id")

    for region_id, conqueror_id in changes:
        prev = previous_controls.get(region_id)
        if prev is None:
            continue
        prev_pol, prev_mil = prev
        if prev_pol <= 0 or prev_mil != prev_pol or conqueror_id == prev_pol:
            continue
        pair = (prev_pol, conqueror_id)
        if pair in checked:
            continue
        checked.add(pair)

        if _has_deployed_units(state, prev_pol):
            continue
        ratio, remaining = _population_ratio_held(territories, prev_pol, conqueror_id)
        if ratio < CONQUER_POPULATION_THRESHOLD:
            continue

        cascaded.extend((rid, conqueror_id) for rid in remaining)
        _clear_country_missiles(state, prev_pol)
        if player_id == prev_pol and not state.globals.get("sp2_game_over"):
            raw_day = cast(object, state.globals.get("sp2_game_time_days", 0.0))
            state.globals["sp2_game_over"] = {
                "reason": "conquered",
                "country_id": prev_pol,
                "conqueror_id": conqueror_id,
                "day": float(raw_day) if isinstance(raw_day, (int, float)) else 0.0,
            }
    return cascaded
