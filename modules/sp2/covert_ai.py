"""Broader foreign covert missions and cell development AI for Free Play.

Verified against SDK 1.5.7 Server/Source:
- sp2_covert_actions_ehe.cpp:1-539 (GAssassination, GEspionageCivilian,
  GSabotageCivilian, GSabotageMilitary, GTerrorism, GCoupEtat, GCreateSpecOpsCells)
- sp2_train_specops.cpp:13-59 (GTrainSpecops)
- sp2_ai.cpp:3625-3651 (GAI::FindBestCellForJob)
"""

from __future__ import annotations

from collections.abc import Mapping
from math import isfinite
from typing import cast

import polars as pl
from sp2.cell_effects import CIVILIAN, MILITARY, MISSION_ESPIONAGE, MISSION_SABOTAGE
from sp2.systems.sp2_covert import (
    CELL_CREATION_COST,
    CELL_STATE_ACTIVE,
    CELL_TRAINING_COST_BY_TARGET,
    COMPLEXITY_HIGH,
    COMPLEXITY_MEDIUM,
    MISSION_ASSASSINATION,
    MISSION_COSTS,
    MISSION_COUP_ETAT,
    MISSION_TERRORISM,
    TRAINING_ELITE,
    TRAINING_LADDER,
    TRAINING_RECRUIT,
    TRAINING_VETERAN,
    SP2CovertAction,
    compute_mission_success_rate,
    mission_blocker,
    normalize_training_tier,
    security_level,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.treaty_access import active_war_pairs
from sp2.treasury import balance_field
from sp2.treaty_finance import current_budgets
from src.shared.state import GameState

# SDK sp2_covert_actions_ehe.cpp c_fWillingnessToTry = 0.15f.
_WILLINGNESS_TO_TRY = 0.15
_HATE_THRESHOLD = -80.0
_SEVERE_HATE_THRESHOLD = -85.0
_COUP_RELATION_THRESHOLD = -90.0
_COUP_STABILITY_CEILING = 0.40
_ASSASSINATION_STABILITY_FLOOR = 0.50
_MAX_SECURITY_FOR_CREATION = 0.95
_CASH_SAFETY_MULTIPLE = 4.0
_SURPLUS_RATIO = 1.05
_MILITARY_SECTOR_CATEGORIES: tuple[int, ...] = (1, 2, 3, 4)


def _treasury_cash(
    country_row: Mapping[str, object], columns: list[str]
) -> float | None:
    col = balance_field(columns)
    if col is None:
        return None
    val = country_row.get(col)
    if type(val) not in (int, float):
        return None
    fval = float(cast(int | float, val))
    return fval if isfinite(fval) else None


def _bilateral_relation(
    relations: pl.DataFrame | None, actor: int, target: int
) -> float | None:
    if (
        relations is None
        or relations.is_empty()
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        return None
    a, b = pl.col("country_a"), pl.col("country_b")
    matched = relations.filter(
        ((a == actor) & (b == target)) | ((a == target) & (b == actor))
    )
    if matched.height != 1:
        return None
    val: object = cast(object, matched["relation"][0])
    if not isinstance(val, (int, float)) or isinstance(val, bool):
        return None
    fval = float(val)
    return fval if isfinite(fval) else None


def _strongest_unit_category(
    tables: Mapping[str, pl.DataFrame], target: int
) -> int | None:
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    types = tables.get("sp2_unit_type_defs")
    if (
        units is None
        or designs is None
        or types is None
        or units.is_empty()
        or not {"owner_id", "design_id", "qty"} <= set(units.columns)
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
        or not {"id", "category"} <= set(types.columns)
    ):
        return None
    owned = (
        units.filter((pl.col("owner_id") == target) & (pl.col("qty") > 0))
        .join(designs.select("design_id", "unit_type_id"), on="design_id")
        .join(
            types.select(pl.col("id").alias("unit_type_id"), "category"),
            on="unit_type_id",
        )
    )
    if owned.is_empty():
        return None
    grouped = (
        owned.filter(pl.col("category").is_in(list(_MILITARY_SECTOR_CATEGORIES)))
        .group_by("category")
        .agg(pl.col("qty").sum().alias("total_qty"))
        .sort(["total_qty", "category"], descending=[True, False])
    )
    if grouped.is_empty():
        return None
    return int(cast(int, grouped["category"][0]))


def _top_resource_index(tables: Mapping[str, pl.DataFrame], target: int) -> int | None:
    resources = tables.get("sp2_country_resources")
    if resources is None or resources.is_empty() or "id" not in resources.columns:
        return None
    matched = resources.filter(pl.col("id") == target)
    if matched.height != 1:
        return None
    row = matched.row(0, named=True)
    best_idx: int | None = None
    best_val = 0.0
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        val: object = row.get(f"{prefix}_export_desired")
        if (
            isinstance(val, (int, float))
            and not isinstance(val, bool)
            and isfinite(float(val))
            and float(val) > best_val
        ):
            best_val = float(val)
            best_idx = idx
    return best_idx


def _target_stability(target_row: Mapping[str, object]) -> float | None:
    raw = target_row.get("gvt_stability")
    if type(raw) in (int, float) and isfinite(float(cast(int | float, raw))):
        return float(cast(int | float, raw))
    return None


def _build_mission_candidates(
    tables: Mapping[str, pl.DataFrame],
    target: int,
    actor_row: Mapping[str, object],
    target_row: Mapping[str, object],
    *,
    at_war: bool,
    relation: float,
    has_veteran_cell: bool,
) -> list[tuple[int, int, int, int]]:
    """Build ordered candidate (mission_type, complexity, sector, specific) tuples."""
    candidates: list[tuple[int, int, int, int]] = []
    target_stab = _target_stability(target_row)

    # 1. Coup d'Etat: extreme hostility against an unstable regime with a veteran+ cell.
    if (
        relation <= _COUP_RELATION_THRESHOLD
        and target_stab is not None
        and target_stab < _COUP_STABILITY_CEILING
        and has_veteran_cell
    ):
        candidates.append((MISSION_COUP_ETAT, COMPLEXITY_HIGH, 0, -1))

    # 2. Military sabotage during active war.
    if at_war:
        unit_cat = _strongest_unit_category(tables, target)
        if unit_cat is not None:
            candidates.append((MISSION_SABOTAGE, COMPLEXITY_MEDIUM, MILITARY, unit_cat))

    # 3. Civilian sabotage during war or deep hate (relation <= -80).
    top_res = _top_resource_index(tables, target)
    if (at_war or relation <= _HATE_THRESHOLD) and top_res is not None:
        candidates.append((MISSION_SABOTAGE, COMPLEXITY_MEDIUM, CIVILIAN, top_res))

    # 4. Assassination / Terrorism during war or severe hate (relation <= -85).
    if (at_war or relation <= _SEVERE_HATE_THRESHOLD) and target_stab is not None:
        if target_stab >= _ASSASSINATION_STABILITY_FLOOR:
            candidates.append((MISSION_ASSASSINATION, COMPLEXITY_MEDIUM, 0, -1))
        candidates.append((MISSION_TERRORISM, COMPLEXITY_MEDIUM, 0, -1))

    # 5. Civilian espionage against a wealthier rival.
    actor_rank = actor_row.get("economic_rank")
    target_rank = target_row.get("economic_rank")
    if (
        top_res is not None
        and type(actor_rank) is int
        and type(target_rank) is int
        and 0 < target_rank < actor_rank
    ):
        candidates.append((MISSION_ESPIONAGE, COMPLEXITY_MEDIUM, CIVILIAN, top_res))
    return candidates


def _choose_mission_spec(
    state: GameState,
    actor: int,
    target: int,
    actor_row: Mapping[str, object],
    target_row: Mapping[str, object],
    *,
    at_war: bool,
    relation: float,
    defense: float,
    cash: float,
    has_veteran_cell: bool,
) -> tuple[int, int, int, int] | None:
    """Return (mission_type, complexity, target_sector, specific_target) or None."""
    tables = state.tables
    candidates = _build_mission_candidates(
        tables,
        target,
        actor_row,
        target_row,
        at_war=at_war,
        relation=relation,
        has_veteran_cell=has_veteran_cell,
    )
    target_stab = _target_stability(target_row)
    for mission_type, complexity, sector, specific in candidates:
        if cash < MISSION_COSTS.get(mission_type, 0.0):
            continue
        # SDK sp2_covert_actions_ehe.cpp checks willingness using a Recruit benchmark
        # for standard missions; Coup d'Etat (HIGH complexity, 0.5 base) already
        # requires a Veteran+ cell so evaluate it at TRAINING_VETERAN.
        bench_training = (
            TRAINING_VETERAN if mission_type == MISSION_COUP_ETAT else TRAINING_RECRUIT
        )
        rate = compute_mission_success_rate(
            complexity,
            bench_training,
            mission_type,
            defense,
            target_stab or 0.0,
            has_specific_target=(specific >= 0),
        )
        if rate < _WILLINGNESS_TO_TRY:
            continue
        if (
            mission_blocker(
                tables,
                actor,
                target,
                mission_type,
                complexity,
                sector,
                specific,
                0,
            )
            is not None
        ):
            continue
        return mission_type, complexity, sector, specific
    return None


def _select_cell_for_mission(
    available: pl.DataFrame, target: int, *, require_veteran: bool
) -> tuple[int, bool] | None:
    """SDK GAI::FindBestCellForJob: prefer active cell already stationed in target."""
    pool = (
        available.filter(pl.col("training") >= TRAINING_VETERAN)
        if require_veteran
        else available
    )
    if pool.is_empty():
        return None
    local = pool.filter(pl.col("assigned_country") == target)
    chosen = pool if local.is_empty() else local
    cell_id = int(cast(int, chosen["cell_id"][0]))
    return cell_id, not local.is_empty()


def _mission_context(
    state: GameState, actor: int, target: int
) -> (
    tuple[Mapping[str, object], Mapping[str, object], float, float, bool, float] | None
):
    countries = state.tables.get("sp2_countries")
    cells = state.tables.get("sp2_covert_cells")
    if countries is None or cells is None:
        return None
    actor_df = countries.filter(pl.col("id") == actor)
    target_df = countries.filter(pl.col("id") == target)
    if actor_df.height != 1 or target_df.height != 1:
        return None
    actor_row = actor_df.row(0, named=True)
    target_row = target_df.row(0, named=True)
    cash = _treasury_cash(actor_row, countries.columns)
    defense = security_level(target_row, cells)
    if cash is None or defense is None:
        return None
    at_war = (actor, target) in active_war_pairs(state.tables.get("sp2_wars"))
    relation = _bilateral_relation(state.tables.get("sp2_relations"), actor, target)
    if relation is None:
        if not at_war:
            return None
        relation = -100.0
    return actor_row, target_row, cash, defense, at_war, relation


def plan_broader_covert_mission(
    state: GameState,
    principal: str,
    actor: int,
    target: int,
    roster: pl.DataFrame,
) -> SP2CovertAction | None:
    """Plan non-research covert missions (sabotage, civilian espionage, assassination, terrorism, coup)."""
    available = roster.filter(pl.col("actual_status") == CELL_STATE_ACTIVE)
    if available.is_empty():
        return None
    ctx = _mission_context(state, actor, target)
    if ctx is None:
        return None
    actor_row, target_row, cash, defense, at_war, relation = ctx
    has_veteran = not available.filter(
        pl.col("training") >= TRAINING_VETERAN
    ).is_empty()
    spec = _choose_mission_spec(
        state,
        actor,
        target,
        actor_row,
        target_row,
        at_war=at_war,
        relation=relation,
        defense=defense,
        cash=cash,
        has_veteran_cell=has_veteran,
    )
    if spec is None:
        return None
    mission_type, complexity, sector, specific = spec
    selected = _select_cell_for_mission(
        available, target, require_veteran=(mission_type == MISSION_COUP_ETAT)
    )
    if selected is None:
        return None
    cell_id, is_local = selected
    if not is_local:
        return SP2CovertAction(
            principal, "deploy_cell", actor, cell_id, target_country_id=target
        )
    return SP2CovertAction(
        principal,
        "prepare_mission",
        actor,
        cell_id,
        target_country_id=target,
        mission_type=mission_type,
        mission_complexity=complexity,
        target_sector=sector,
        specific_target=specific,
    )


def _next_training_cost(training: int) -> float | None:
    tier = normalize_training_tier(training)
    idx = TRAINING_LADDER.index(tier)
    if idx + 1 >= len(TRAINING_LADDER):
        return None
    return CELL_TRAINING_COST_BY_TARGET.get(TRAINING_LADDER[idx + 1])


def _development_context(
    state: GameState, actor: int
) -> tuple[Mapping[str, object], pl.DataFrame, float] | None:
    countries = state.tables.get("sp2_countries")
    cells = state.tables.get("sp2_covert_cells")
    if (
        countries is None
        or cells is None
        or not {"id", "economic_rank", "budget_revenue_tax"} <= set(countries.columns)
    ):
        return None
    actor_df = countries.filter(pl.col("id") == actor)
    if actor_df.height != 1:
        return None
    actor_row = actor_df.row(0, named=True)
    if cast(int, actor_row.get("gvt_type") or 2) <= 1:
        return None
    cash = _treasury_cash(actor_row, countries.columns)
    budgets = current_budgets(countries)
    if cash is None or actor not in budgets:
        return None
    revenue, expenses = budgets[actor]
    if revenue <= expenses * _SURPLUS_RATIO:
        return None
    return actor_row, cells, cash


def plan_cell_development(
    state: GameState,
    principal: str,
    actor: int,
    roster: pl.DataFrame,
) -> SP2CovertAction | None:
    """SDK GTrainSpecops & GCreateSpecOpsCells gated on fiscal surplus and security ceiling."""
    ctx = _development_context(state, actor)
    if ctx is None:
        return None
    actor_row, cells, cash = ctx

    # 1. SDK GTrainSpecops: upgrade an idle active non-elite cell when affordable.
    idle_active = roster.filter(pl.col("actual_status") == CELL_STATE_ACTIVE)
    for row in idle_active.iter_rows(named=True):
        cost = _next_training_cost(int(cast(int, row["training"])))
        if cost is not None and cash >= cost * _CASH_SAFETY_MULTIPLE:
            return SP2CovertAction(
                principal, "train_cell", actor, int(cast(int, row["cell_id"]))
            )

    # 2. SDK GCreateSpecOpsCells: recruit a new cell if national security < 0.95 and under cap.
    rank = actor_row.get("economic_rank")
    if type(rank) is not int or rank <= 0:
        return None
    cell_cap = max(2, min(6, 7 - rank // 30))
    if roster.height >= cell_cap or cash < CELL_CREATION_COST * _CASH_SAFETY_MULTIPLE:
        return None
    sec = security_level(actor_row, cells)
    if sec is None or sec >= _MAX_SECURITY_FOR_CREATION:
        return None
    return SP2CovertAction(
        principal,
        "create_cell",
        actor,
        cell_name=f"Cell {actor}-{roster.height + 1}",
    )
