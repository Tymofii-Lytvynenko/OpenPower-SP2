"""Abstract covert operations gameplay system for OpenPower-SP2.

Public references for the fictional gameplay rules in SDK 1.5.7:
- includes/common_lib/sp2_covert_actions_cell.h L22-155:
  * State timers: GettingReady=28d, Training=120d, InTransit=40d, PreparingMission=60d
  * Training tiers: Recruit=0 (0.5), Regular=1000 (1.0), Veteran=2500 (1.5), Elite=10000 (2.0)
  * Upkeep: $10M base * (0.75 / 1.0 / 4.0 / 10.0) * (0.5 if Dormant)
  * Complexity modifiers: Low=(2.0 success, 0.25 effect), Medium=(1.0, 1.0), High=(0.5, 2.0)
  * Mission base rates, knowing modifiers, relation losses, stability hits, capture chance (0.33),
    max national security (0.95), max success rate (0.80), framing modifier (0.25).
- includes/common_lib/sp2_constants.h L642-660:
  * Creation cost ($100M), training costs ($2M/$10M/$100M), mission costs ($500K..$1B).
- Server/Source/sp2_data_control_layer.cpp L6224-6890, L7926-8027:
  * ExecuteMission, IterateBudgetExpenseSecurity, FindNationalSecurity, FindCovertOpsSuccessRate.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any, ClassVar, cast

import polars as pl
from sp2.authority import authorized, foreign_principal, known_country, valid_parameters
from sp2.cell_effects import (
    CIVILIAN,
    MILITARY,
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
    apply_effect,
    effect_blocker,
)
from sp2.cell_news import publish_mission
from sp2.cell_review import can_prepare, rivals
from sp2.field_defense import scheduled_defenders
from sp2.government_change import apply_coup_etat_effect
from sp2.systems.sp2_random_events import IRandomSource, SeededRandomSource
from sp2.transactions import atomic
from sp2.treasury import adjust_balance as _adjust_money
from sp2.treasury import balance_field
from sp2.war_news import order_minute
from src.shared.actions import GameAction
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import SYSTEM_STATE_CHECKPOINT

# Verified SDK 1.5.7 ECovertActionsCellState
CELL_STATE_IN_CREATION = 1
CELL_STATE_DORMANT = 2
CELL_STATE_GETTING_READY = 3
CELL_STATE_ACTIVE = 4
CELL_STATE_TRAINING = 5
CELL_STATE_IN_TRANSIT = 6
CELL_STATE_PREPARING_MISSION = 7
CELL_STATE_READY_TO_EXECUTE = 8

# Verified SDK 1.5.7 ECovertActionCellTraining
TRAINING_RECRUIT = 0
TRAINING_REGULAR = 1000
TRAINING_VETERAN = 2500
TRAINING_ELITE = 10000
TRAINING_LADDER: tuple[int, ...] = (
    TRAINING_RECRUIT,
    TRAINING_REGULAR,
    TRAINING_VETERAN,
    TRAINING_ELITE,
)

# Verified SDK 1.5.7 ECovertActionsMissionType
MISSION_SOCIAL_UPHEAVAL = 1
MISSION_ASSASSINATION = 2
MISSION_TERRORISM = 4
MISSION_COUP_ETAT = 5

COMPLEXITY_LOW = 0
COMPLEXITY_MEDIUM = 1
COMPLEXITY_HIGH = 2

# Existing checkpoints predate the graded quotes and used the generic
# creation timer. Never reinterpret their remaining days as a new order.
CELL_CREATION_DAYS = 60.0
# SDK sp2_constants.h:662–665 and sp2_covert_actions_new_cell.cpp:171–201.
# Its 120-day and 180-day periods at lines 981–989 use 30-day months.
CELL_CREATION_MONTHS = {
    TRAINING_RECRUIT: 1,
    TRAINING_REGULAR: 2,
    TRAINING_VETERAN: 4,
    TRAINING_ELITE: 8,
}
CELL_CREATION_DAYS_BY_TRAINING = {
    tier: 30.0 * months for tier, months in CELL_CREATION_MONTHS.items()
}
CELL_GETTING_READY_DAYS = 28.0
CELL_TRAINING_DAYS = 120.0
CELL_IN_TRANSIT_DAYS = 40.0
CELL_PREPARING_MISSION_DAYS = 60.0

# Verified SDK 1.5.7 costs ($)
CELL_CREATION_COST = 100_000_000.0
CELL_UPKEEP_BASE = 10_000_000.0
CELL_UPKEEP_DORMANT_MOD = 0.5
CELL_UPKEEP_MOD_BY_TRAINING: dict[int, float] = {
    TRAINING_RECRUIT: 0.75,
    TRAINING_REGULAR: 1.0,
    TRAINING_VETERAN: 4.0,
    TRAINING_ELITE: 10.0,
}
CELL_TRAINING_COST_BY_TARGET: dict[int, float] = {
    TRAINING_REGULAR: 2_000_000.0,
    TRAINING_VETERAN: 10_000_000.0,
    TRAINING_ELITE: 100_000_000.0,
}
# SDK 1.5.7 GDALInterface::CovertActionCellSetupCost charges only
# the selected grade's premium. Sequential upgrades are separate orders.
CELL_SETUP_COST_BY_TRAINING = {
    TRAINING_RECRUIT: CELL_CREATION_COST,
    **{
        tier: CELL_CREATION_COST + cost
        for tier, cost in CELL_TRAINING_COST_BY_TARGET.items()
    },
}
MISSION_COSTS: dict[int, float] = {
    MISSION_SABOTAGE: 100_000_000.0,
    MISSION_SOCIAL_UPHEAVAL: 50_000_000.0,
    MISSION_ASSASSINATION: 10_000_000.0,
    MISSION_ESPIONAGE: 10_000_000.0,
    MISSION_TERRORISM: 500_000.0,
    MISSION_COUP_ETAT: 1_000_000_000.0,
}

# Verified SDK 1.5.7 rates, modifiers & penalties
TRAINING_SUCCESS_RATE: dict[int, float] = {
    TRAINING_RECRUIT: 0.5,
    TRAINING_REGULAR: 1.0,
    TRAINING_VETERAN: 1.5,
    TRAINING_ELITE: 2.0,
}
COMPLEXITY_SUCCESS_MOD: dict[int, float] = {
    COMPLEXITY_LOW: 2.0,
    COMPLEXITY_MEDIUM: 1.0,
    COMPLEXITY_HIGH: 0.5,
}
COMPLEXITY_EFFECT_MOD: dict[int, float] = {
    COMPLEXITY_LOW: 0.25,
    COMPLEXITY_MEDIUM: 1.0,
    COMPLEXITY_HIGH: 2.0,
}
MISSION_SUCCESS_BASE: dict[int, float] = {
    MISSION_SABOTAGE: 1.0,
    MISSION_SOCIAL_UPHEAVAL: 1.0,
    MISSION_ASSASSINATION: 1.0,
    MISSION_ESPIONAGE: 1.0,
    MISSION_TERRORISM: 1.25,
    MISSION_COUP_ETAT: 0.5,
}
MISSION_KNOWING_MOD: dict[int, float] = {
    MISSION_SABOTAGE: 1.0,
    MISSION_SOCIAL_UPHEAVAL: 0.0,
    MISSION_ASSASSINATION: 0.75,
    MISSION_ESPIONAGE: 0.5,
    MISSION_TERRORISM: 1.25,
    MISSION_COUP_ETAT: 1.5,
}
MISSION_RELATION_LOSS: dict[int, float] = {
    MISSION_SABOTAGE: 30.0,
    MISSION_SOCIAL_UPHEAVAL: 40.0,
    MISSION_ASSASSINATION: 50.0,
    MISSION_ESPIONAGE: 20.0,
    MISSION_TERRORISM: 80.0,
    MISSION_COUP_ETAT: 100.0,
}
MISSION_STABILITY_CHANGE: dict[int, float] = {
    MISSION_SOCIAL_UPHEAVAL: -0.15,
    MISSION_ASSASSINATION: -0.075,
    MISSION_TERRORISM: -0.10,
}
SPECIFIC_TARGET_MODIFIER = 0.75
COUNTRY_TO_FRAME_MODIFIER = 0.25
MAX_NATIONAL_SECURITY = 0.95
MAX_SUCCESS_RATE = 0.80
CHANCE_OF_CAPTURE = 0.33


def normalize_training_tier(raw_training: int) -> int:
    """Map numeric training value (0..10000 or 0..3 index) to SDK ECovertActionCellTraining tier."""
    v = int(raw_training)
    if v in TRAINING_SUCCESS_RATE:
        return v
    if 0 <= v < len(TRAINING_LADDER):
        return TRAINING_LADDER[v]
    if v >= TRAINING_ELITE:
        return TRAINING_ELITE
    if v >= TRAINING_VETERAN:
        return TRAINING_VETERAN
    if v >= TRAINING_REGULAR:
        return TRAINING_REGULAR
    return TRAINING_RECRUIT


def cell_upkeep_fee(training: int, cell_state: int) -> float:
    """Exact SDK GCovertActionCell::UpkeepFee ($10M * training_mod * dormant_mod)."""
    tier = normalize_training_tier(training)
    mod = CELL_UPKEEP_MOD_BY_TRAINING[tier]
    if int(cell_state) == CELL_STATE_DORMANT:
        mod *= CELL_UPKEEP_DORMANT_MOD
    return CELL_UPKEEP_BASE * mod


def compute_national_security(
    num_defense_cells: int,
    population_level: int,
    avg_training_rate: float,
) -> float:
    """Exact SDK GDataControlLayer::FindNationalSecurity (sp2_data_control_layer.cpp L6871-6890)."""
    if num_defense_cells <= 0 or avg_training_rate <= 0.0:
        return 0.0
    denom = float(max(0, int(population_level)) + 1)
    sec = 0.0
    for _ in range(int(num_defense_cells)):
        sec = sec + (float(avg_training_rate) * (MAX_NATIONAL_SECURITY - sec)) / denom
    return max(0.0, min(MAX_NATIONAL_SECURITY, sec))


def compute_mission_success_rate(
    complexity: int,
    training: int,
    mission_type: int,
    national_security: float,
    target_stability: float = 0.0,
    *,
    is_framing: bool = False,
    has_specific_target: bool = False,
    is_self_target: bool = False,
) -> float:
    """Exact SDK FindCovertOpsSuccessRate (sp2_data_control_layer.cpp L6327-6341, L7926-8027)."""
    if is_self_target:
        return 0.40 if is_framing else 0.80
    diff_mod = COMPLEXITY_SUCCESS_MOD.get(int(complexity), 0.0)
    train_mod = TRAINING_SUCCESS_RATE.get(normalize_training_tier(training), 0.0)
    base_rate = MISSION_SUCCESS_BASE.get(int(mission_type), 0.0)
    if diff_mod <= 0.0 or train_mod <= 0.0 or base_rate <= 0.0:
        return 0.0
    if has_specific_target and int(mission_type) in (
        MISSION_ESPIONAGE,
        MISSION_SABOTAGE,
    ):
        base_rate *= SPECIFIC_TARGET_MODIFIER
    stab_rate = (
        float(target_stability) if int(mission_type) == MISSION_COUP_ETAT else 0.0
    )
    frame_mod = COUNTRY_TO_FRAME_MODIFIER if is_framing else 1.0
    raw = (
        diff_mod
        * frame_mod
        * train_mod
        * base_rate
        * (1.0 - float(national_security))
        * (1.0 - stab_rate)
    )
    return max(0.0, min(MAX_SUCCESS_RATE, raw))


def compute_chance_of_knowing_attacker(
    mission_type: int,
    national_security: float,
    training: int,
) -> float:
    """Exact SDK ExecuteMission attribution probability (sp2_data_control_layer.cpp L6401)."""
    know_mod = MISSION_KNOWING_MOD.get(int(mission_type), 0.0)
    train_mod = TRAINING_SUCCESS_RATE.get(normalize_training_tier(training), 0.5)
    return max(
        0.0,
        min(1.0, know_mod * ((float(national_security) * 0.75) - (train_mod * 0.20))),
    )


@dataclass
class SP2CovertAction(GameAction):
    """Dedicated OpenPower GameAction contract for abstract SP2 covert cell operations."""

    player_id: str = "player"
    action_type: str = ""  # create_cell | disband_cell | set_dormant | activate_cell | train_cell | deploy_cell | prepare_mission | execute_mission | cancel_mission
    actor_country_id: int = 0
    cell_id: int = 0
    cell_name: str = ""
    target_country_id: int = 0
    country_to_frame: int = 0
    mission_type: int = MISSION_ESPIONAGE
    mission_complexity: int = COMPLEXITY_MEDIUM
    target_sector: int = 0
    specific_target: int = -1
    additional_cell_ids: tuple[int, ...] = ()
    initial_training: int = TRAINING_RECRUIT

    def orders(self) -> tuple[SP2CovertAction, ...]:
        """Keep one stable roster order for effects, costs and the mission stream."""
        if self.action_type == "create_cell":
            if self.cell_id or self.initial_training not in CELL_SETUP_COST_BY_TRAINING:
                return ()
        elif self.initial_training != TRAINING_RECRUIT:
            return ()
        extra = self.additional_cell_ids
        if not isinstance(extra, (tuple, list)):
            return ()
        if not extra:
            return (self,)
        if self.action_type not in {
            "train_cell",
            "disband_cell",
            "deploy_cell",
            "set_dormant",
            "activate_cell",
            "prepare_mission",
            "execute_mission",
            "cancel_mission",
        }:
            return ()
        ids = (self.cell_id, *extra)
        if any(type(i) is not int or not 0 < i < 2**63 for i in ids) or len(
            set(ids)
        ) != len(ids):
            return ()
        # Reports survive in a bounded history. Never drop an outcome from the same order.
        if self.action_type == "execute_mission" and len(ids) > CELL_NEWS_LIMIT:
            return ()
        return tuple(replace(self, cell_id=i, additional_cell_ids=()) for i in ids)


CELL_NEWS_LIMIT = 100


@dataclass(frozen=True)
class SP2CovertActionResult:
    accepted: bool
    reason: str
    cell_id: int = 0
    mission_succeeded: bool = False
    cell_captured: bool = False
    attacker_identified: bool = False


def _ensure_cell_columns(cells: pl.DataFrame) -> pl.DataFrame:
    adds: list[pl.Expr] = []
    if "state_days_remaining" not in cells.columns:
        adds.append(pl.lit(0.0, dtype=pl.Float64).alias("state_days_remaining"))
    if "target_training" not in cells.columns:
        adds.append(pl.lit(0, dtype=pl.Int64).alias("target_training"))
    return cells.with_columns(adds) if adds else cells


def _pair(a: int, b: int) -> pl.Expr:
    first, second = pl.col("country_a"), pl.col("country_b")
    return ((first == a) & (second == b)) | ((first == b) & (second == a))


def _adjust_bilateral_relation(
    state: GameState, cid_a: int, cid_b: int, delta: float
) -> None:
    relations = state.tables["sp2_relations"]
    value = pl.col("relation")
    updated = relations.with_columns(
        pl.when(_pair(cid_a, cid_b))
        .then((value + delta).clip(-100.0, 100.0))
        .otherwise(value)
        .cast(relations.schema["relation"])
        .alias("relation")
    )
    state.update_table("sp2_relations", updated)


def security_level(country: Mapping[str, Any], cells: pl.DataFrame) -> float | None:
    """Compute defense from the current roster, including imported day-zero cells."""
    level = country.get("population_level")
    if level is None:
        # SDK sp2_data_access_layer.cpp:2332–2344 uses strict upper bounds.
        population = country.get("population")
        if population is None or population < 0:
            return country.get("national_security")
        level = min(12, 1 + (int(population) // 4_000_000).bit_length())
    home = cast(int, country["id"])
    defense = cells.filter(
        (pl.col("owner_id") == home)
        & (pl.col("assigned_country") == home)
        & (pl.col("actual_status") == CELL_STATE_ACTIVE)
    )
    trainings = cast(list[int], defense["training"].to_list())
    rates = [TRAINING_SUCCESS_RATE[normalize_training_tier(t)] for t in trainings]
    return compute_national_security(
        len(rates), int(level), sum(rates) / len(rates) if rates else 0.0
    )


def _relation_pairs_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, target: int, framed: int
) -> str | None:
    pairs = [(actor, target)] if actor != target else []
    if framed:
        pairs.append((actor, framed))
        if actor != target:
            pairs.append((target, framed))
    if not pairs:
        return None
    relations = tables.get("sp2_relations")
    if (
        relations is None
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
        or not relations.schema["relation"].is_float()
    ):
        return "Missing bilateral relations"
    for a, b in pairs:
        values = relations.filter(_pair(a, b))["relation"]
        if len(values) != 1 or not values.is_finite().item():
            return "Invalid bilateral relation"
    return None


def _mission_target_blocker(
    tables: Mapping[str, pl.DataFrame],
    countries: pl.DataFrame,
    actor: int,
    target: int,
    kind: int,
    complexity: int,
    sector: int,
    specific: int,
) -> str | None:
    if kind in (MISSION_ESPIONAGE, MISSION_SABOTAGE):
        if sector not in (CIVILIAN, MILITARY):
            return "Invalid sector"
        if (
            kind == MISSION_SABOTAGE
            and sector == MILITARY
            and complexity == COMPLEXITY_LOW
        ):
            return "Military sabotage requires medium or high complexity"
        if specific != -1:
            return effect_blocker(tables, actor, target, kind, sector, specific)
        return None
    if specific != -1 or sector != 0:
        return "Unexpected mission target"
    if kind == MISSION_COUP_ETAT:
        return None
    if (
        "gvt_stability" not in countries
        or countries.filter(pl.col("id") == target)["gvt_stability"].item() is None
    ):
        return "Missing stability"
    return None


def mission_blocker(
    tables: Mapping[str, pl.DataFrame],
    actor: int,
    target: int,
    kind: int,
    complexity: int,
    sector: int,
    specific: int,
    framed: int,
) -> str | None:
    if kind not in MISSION_COSTS or complexity not in COMPLEXITY_EFFECT_MOD:
        return "Invalid mission"
    if kind == MISSION_COUP_ETAT and actor == target:
        return "Cannot launch a coup against yourself"
    countries = tables.get("sp2_countries")
    cells = tables.get("sp2_covert_cells")
    if countries is None or cells is None or "id" not in countries:
        return "Missing mission records"
    if framed and framed in (actor, target):
        return "Invalid attribution"
    for cid in (target, framed) if framed else (target,):
        row = countries.filter(pl.col("id") == cid)
        if (
            cid <= 0
            or row.height != 1
            or ("activated" in row and not row["activated"].item())
        ):
            return "Country unavailable"
        if cid == target and security_level(row.row(0, named=True), cells) is None:
            return "National security unavailable"
    rel_err = _relation_pairs_blocker(tables, actor, target, framed)
    if rel_err:
        return rel_err
    if actor == target and (
        "gvt_approval" not in countries
        or countries.filter(pl.col("id") == target)["gvt_approval"].item() is None
    ):
        return "Missing approval"
    return _mission_target_blocker(
        tables, countries, actor, target, kind, complexity, sector, specific
    )


def _cell_update(state: GameState, cell_id: int, **changes: float) -> None:
    cells = _ensure_cell_columns(state.tables["sp2_covert_cells"])
    selected = pl.col("cell_id") == cell_id
    state.update_table(
        "sp2_covert_cells",
        cells.with_columns(
            pl.when(selected)
            .then(pl.lit(value, pl.Float64 if isinstance(value, float) else pl.Int64))
            .otherwise(pl.col(key) if key in cells else pl.lit(None))
            .alias(key)
            for key, value in changes.items()
        ),
    )


def sync_country_security_metrics(state: GameState, actor: int | None = None) -> None:
    """Recompute `budget_expense_security` and `national_security` per country from `sp2_covert_cells`."""
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty():
        return
    cells = state.tables.get("sp2_covert_cells")
    if cells is None:
        return
    # A single order must not reprice other national budgets. Reuse the
    # same population bands and active roster as mission resolution.
    subset = countries if actor is None else countries.filter(pl.col("id") == actor)
    charges: dict[int, float] = {}
    for cid, training, status in cells.select(
        "owner_id", "training", "actual_status"
    ).iter_rows():
        if actor is None or actor == cid:
            charges[cid] = charges.get(cid, 0.0) + cell_upkeep_fee(training, status)
    changes = []
    if "budget_expense_security" in countries:
        amounts = {cid: charges.get(cid, 0.0) for cid in subset["id"]}
        changes.append(
            pl.col("id")
            .replace_strict(
                amounts,
                default=pl.col("budget_expense_security"),
                return_dtype=pl.Float64,
            )
            .alias("budget_expense_security")
        )
    if "national_security" in countries:
        levels = {
            row["id"]: security_level(row, cells)
            for row in subset.iter_rows(named=True)
        }
        changes.append(
            pl.col("id")
            .replace_strict(
                levels, default=pl.col("national_security"), return_dtype=pl.Float64
            )
            .alias("national_security")
        )
    if changes:
        state.update_table("sp2_countries", countries.with_columns(changes))


@atomic
def execute_covert_action(
    state: GameState,
    action: SP2CovertAction,
    *,
    rng: IRandomSource | None = None,
) -> SP2CovertActionResult:
    """Validate and apply an authoritative SP2CovertAction to GameState."""
    if not valid_parameters(action):
        return SP2CovertActionResult(False, "Malformed action parameters")
    actor = action.actor_country_id
    if not authorized(state, action.player_id, actor):
        return SP2CovertActionResult(False, "Unauthorized actor")
    if (
        action.action_type in ("create_cell", "train_cell", "prepare_mission")
        and balance_field(state.tables["sp2_countries"].columns) is None
    ):
        return SP2CovertActionResult(False, "Missing treasury")
    if type(action.target_country_id) is not int or (
        action.target_country_id and not known_country(state, action.target_country_id)
    ):
        return SP2CovertActionResult(False, "Invalid target")
    if actor <= 0:
        return SP2CovertActionResult(False, "Invalid actor_country_id")

    orders = action.orders()
    if not orders:
        return SP2CovertActionResult(False, "Invalid cell selection")
    for order in orders:
        result = _apply_cell_order(state, order, rng)
        if not result.accepted or len(orders) == 1:
            return result
    return SP2CovertActionResult(True, f"Order applied to {len(orders)} cells")


def _int_val(row: Mapping[str, object], key: str, default: int = 0) -> int:
    raw = row.get(key)
    return raw if type(raw) is int else default


def _float_val(row: Mapping[str, object], key: str, default: float = 0.0) -> float:
    raw = row.get(key)
    return float(raw) if isinstance(raw, (int, float)) else default


def _handle_create_cell(
    state: GameState, action: SP2CovertAction, cells_df: pl.DataFrame | None
) -> SP2CovertActionResult:
    actor = action.actor_country_id
    destination = action.target_country_id or actor
    countries = state.tables["sp2_countries"]
    if (
        "activated" in countries
        and not countries["activated"].filter(countries["id"] == destination).item()
    ):
        return SP2CovertActionResult(False, "Country unavailable")
    max_cid = (
        cast(int | None, cells_df["cell_id"].max())
        if cells_df is not None and cells_df.height
        else None
    )
    next_cid = (max_cid + 1) if max_cid is not None else 10_001
    tier = action.initial_training
    duration = CELL_CREATION_DAYS_BY_TRAINING[tier]
    _adjust_money(state, actor, -CELL_SETUP_COST_BY_TRAINING[tier])
    created = pl.DataFrame(
        [
            {
                "cell_id": next_cid,
                "experience_level": float(tier),
                "name_id": 0,
                "name": action.cell_name.strip() or f"Cell {next_cid}",
                "owner_id": actor,
                "assigned_country": destination,
                "actual_status": CELL_STATE_IN_CREATION,
                "training": tier,
                "target_training": tier,
                "mission_type": MISSION_ESPIONAGE,
                "mission_complexity": COMPLEXITY_MEDIUM,
                "target_sector": 0,
                "specific_target": -1,
                "country_frame": 0,
                "creation_days": duration,
                "state_days_remaining": duration,
            }
        ]
    )
    updated = (
        pl.concat([cells_df, created], how="diagonal_relaxed")
        if cells_df is not None
        else created
    )
    state.update_table("sp2_covert_cells", updated)
    sync_country_security_metrics(state, actor)
    return SP2CovertActionResult(True, "Covert cell creation started", cell_id=next_cid)


def _handle_lifecycle_order(
    state: GameState,
    action: SP2CovertAction,
    cells_df: pl.DataFrame,
    cell: dict[str, object],
    status: int,
) -> SP2CovertActionResult | None:
    actor = action.actor_country_id
    if action.action_type == "disband_cell":
        state.update_table(
            "sp2_covert_cells", cells_df.filter(pl.col("cell_id") != action.cell_id)
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(
            True, "Covert cell disbanded", cell_id=int(action.cell_id)
        )
    if action.action_type == "set_dormant" and status == CELL_STATE_ACTIVE:
        _cell_update(
            state,
            action.cell_id,
            actual_status=CELL_STATE_DORMANT,
            state_days_remaining=0.0,
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(
            True, "Covert cell set dormant", cell_id=int(action.cell_id)
        )
    if action.action_type == "activate_cell" and status == CELL_STATE_DORMANT:
        _cell_update(
            state,
            action.cell_id,
            actual_status=CELL_STATE_GETTING_READY,
            state_days_remaining=CELL_GETTING_READY_DAYS,
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(
            True, "Covert cell activating", cell_id=int(action.cell_id)
        )
    if action.action_type == "train_cell":
        cur_tier = normalize_training_tier(_int_val(cell, "training"))
        idx = TRAINING_LADDER.index(cur_tier)
        if idx >= len(TRAINING_LADDER) - 1:
            return SP2CovertActionResult(False, "Cell is already Elite")
        next_tier = TRAINING_LADDER[idx + 1]
        _adjust_money(state, actor, -CELL_TRAINING_COST_BY_TARGET[next_tier])
        waking = status == CELL_STATE_DORMANT
        _cell_update(
            state,
            action.cell_id,
            target_training=next_tier,
            actual_status=CELL_STATE_GETTING_READY if waking else CELL_STATE_TRAINING,
            state_days_remaining=CELL_GETTING_READY_DAYS
            if waking
            else CELL_TRAINING_DAYS,
            after_activation=CELL_STATE_TRAINING if waking else 0,
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(
            True, "Covert cell training started", cell_id=int(action.cell_id)
        )
    if action.action_type == "deploy_cell":
        target_cid = int(action.target_country_id)
        if target_cid <= 0 or target_cid == cell["assigned_country"]:
            return SP2CovertActionResult(False, "Invalid target_country_id")
        _cell_update(
            state,
            action.cell_id,
            assigned_country=target_cid,
            actual_status=CELL_STATE_IN_TRANSIT,
            state_days_remaining=CELL_IN_TRANSIT_DAYS,
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(
            True, "Covert cell deployed in transit", cell_id=int(action.cell_id)
        )
    return None


def _prepare_mission_order(
    state: GameState,
    action: SP2CovertAction,
    cell: dict[str, object],
    status: int,
) -> SP2CovertActionResult:
    actor = action.actor_country_id
    target = _int_val(cell, "assigned_country")
    if action.target_country_id and action.target_country_id != target:
        return SP2CovertActionResult(False, "Assignment changed")
    reason = mission_blocker(
        state.tables,
        actor,
        target,
        action.mission_type,
        action.mission_complexity,
        action.target_sector,
        action.specific_target,
        action.country_to_frame,
    )
    if reason:
        return SP2CovertActionResult(False, reason)
    _adjust_money(state, actor, -MISSION_COSTS[action.mission_type])
    waking = status == CELL_STATE_DORMANT
    _cell_update(
        state,
        action.cell_id,
        mission_type=action.mission_type,
        mission_complexity=action.mission_complexity,
        target_sector=action.target_sector,
        specific_target=action.specific_target,
        country_frame=action.country_to_frame,
        prepared_minute=order_minute(state, actor),
        actual_status=CELL_STATE_GETTING_READY
        if waking
        else CELL_STATE_PREPARING_MISSION,
        state_days_remaining=CELL_GETTING_READY_DAYS
        if waking
        else CELL_PREPARING_MISSION_DAYS,
        after_activation=CELL_STATE_PREPARING_MISSION if waking else 0,
    )
    sync_country_security_metrics(state, actor)
    return SP2CovertActionResult(True, "Mission preparation started", action.cell_id)


def _execute_mission_order(
    state: GameState,
    action: SP2CovertAction,
    cell: dict[str, object],
    status: int,
    rng: IRandomSource | None,
) -> SP2CovertActionResult:
    actor = action.actor_country_id
    if status != CELL_STATE_READY_TO_EXECUTE:
        return SP2CovertActionResult(False, "Cell is not ready")
    keys = (
        "mission_type",
        "mission_complexity",
        "target_sector",
        "specific_target",
        "country_frame",
    )
    if not all(type(cell.get(k)) is int for k in keys):
        return SP2CovertActionResult(False, "Missing mission record")
    reason = mission_blocker(
        state.tables,
        actor,
        _int_val(cell, "assigned_country"),
        _int_val(cell, "mission_type"),
        _int_val(cell, "mission_complexity"),
        _int_val(cell, "target_sector"),
        _int_val(cell, "specific_target", -1),
        _int_val(cell, "country_frame"),
    )
    if reason:
        return SP2CovertActionResult(False, reason)
    if rng is not None:
        return _resolve_covert_mission(state, cell, rng)
    # Interactive commands may execute while paused, outside the system update.
    # Persist that stream only on commit so retrying a rejection consumes no roll.
    stream = SeededRandomSource(3001)
    saved_rng = state.globals.get("sp2_cell_order_rng")
    if isinstance(saved_rng, Mapping):
        stream.import_state(cast(Mapping[str, object], saved_rng))
    result = _resolve_covert_mission(state, cell, stream)
    if result.accepted:
        state.globals["sp2_cell_order_rng"] = stream.export_state()
    return result


def _handle_mission_order(
    state: GameState,
    action: SP2CovertAction,
    cell: dict[str, object],
    status: int,
    rng: IRandomSource | None,
) -> SP2CovertActionResult | None:
    if action.action_type == "prepare_mission":
        return _prepare_mission_order(state, action, cell, status)
    if action.action_type == "execute_mission":
        return _execute_mission_order(state, action, cell, status, rng)
    return None


def _apply_cell_order(
    state: GameState, action: SP2CovertAction, rng: IRandomSource | None
) -> SP2CovertActionResult:
    actor = action.actor_country_id
    cells_tbl = state.tables.get("sp2_covert_cells")
    cells_df = _ensure_cell_columns(cells_tbl) if cells_tbl is not None else None
    if action.action_type == "create_cell":
        return _handle_create_cell(state, action, cells_df)
    if cells_df is None or "cell_id" not in cells_df:
        return SP2CovertActionResult(False, "No cells")
    selected = cells_df.filter(pl.col("cell_id") == action.cell_id)
    if selected.height != 1 or selected["owner_id"].item() != actor:
        return SP2CovertActionResult(False, "Covert cell not found or unauthorized")

    cell = cast(dict[str, object], selected.row(0, named=True))
    status = _int_val(cell, "actual_status")
    if action.action_type == "cancel_mission":
        if status not in (CELL_STATE_PREPARING_MISSION, CELL_STATE_READY_TO_EXECUTE):
            return SP2CovertActionResult(False, "No mission to cancel")
        _cell_update(
            state,
            action.cell_id,
            actual_status=CELL_STATE_ACTIVE,
            state_days_remaining=0.0,
        )
        sync_country_security_metrics(state, actor)
        return SP2CovertActionResult(True, "Mission cancelled", action.cell_id)
    if action.action_type != "execute_mission" and status not in (
        CELL_STATE_ACTIVE,
        CELL_STATE_DORMANT,
    ):
        return SP2CovertActionResult(False, "Cell unavailable")

    handled = _handle_lifecycle_order(state, action, cells_df, cell, status)
    if handled is not None:
        return handled
    handled = _handle_mission_order(state, action, cell, status, rng)
    if handled is not None:
        return handled
    return SP2CovertActionResult(
        False, f"Unsupported covert action: {action.action_type!r}"
    )


def _apply_mission_success(
    state: GameState,
    cell: dict[str, object],
    tgt_c: dict[str, object],
    owner: int,
    target: int,
    framed: int,
    m_type: int,
    complexity: int,
    specific: int,
    rel_loss: float,
    rand: IRandomSource,
) -> tuple[bool | None, str | None]:
    if framed > 0:
        if target == owner and "gvt_approval" in tgt_c:
            tgt_c["gvt_approval"] = max(0.0, _float_val(tgt_c, "gvt_approval") - 0.5)
        else:
            _adjust_bilateral_relation(state, target, framed, -rel_loss)
    eff_mod = COMPLEXITY_EFFECT_MOD.get(complexity, 1.0)
    if m_type in MISSION_STABILITY_CHANGE and "gvt_stability" in tgt_c:
        delta_s = MISSION_STABILITY_CHANGE[m_type] * eff_mod
        tgt_c["gvt_stability"] = max(
            0.0, min(1.0, _float_val(tgt_c, "gvt_stability") + delta_s)
        )
        return None, None
    if m_type == MISSION_COUP_ETAT:
        apply_coup_etat_effect(state, owner, target)
        return True, None
    if m_type in (MISSION_SABOTAGE, MISSION_ESPIONAGE):
        sector = _int_val(cell, "target_sector")
        chosen = specific
        if chosen == -1:
            chosen = (
                int(rand.uniform_unit() * 27)
                if sector == CIVILIAN
                else 1 + int(rand.uniform_unit() * 4)
            )
        table = "sp2_territories" if sector == CIVILIAN else "sp2_country_research"
        before = state.tables.get(table)
        reason = apply_effect(state, owner, target, m_type, sector, chosen, eff_mod)
        if reason:
            return None, reason
        return before is not None and not before.equals(state.tables[table]), None
    return None, None


def _apply_mission_failure(
    state: GameState,
    tgt_c: dict[str, object],
    owner: int,
    target: int,
    framed: int,
    rel_loss: float,
    rand: IRandomSource,
) -> bool:
    if target == owner and "gvt_approval" in tgt_c:
        tgt_c["gvt_approval"] = max(0.0, _float_val(tgt_c, "gvt_approval") - 0.5)
    else:
        _adjust_bilateral_relation(state, target, owner, -rel_loss)
    if framed > 0:
        _adjust_bilateral_relation(state, owner, framed, -rel_loss)
    return rand.uniform_unit() < CHANCE_OF_CAPTURE


def _resolve_covert_mission(
    state: GameState,
    cell: dict[str, object],
    rand: IRandomSource,
) -> SP2CovertActionResult:
    """SDK GDataControlLayer::ExecuteMission abstract resolution (sp2_data_control_layer.cpp L6224-6796)."""
    cell_id = _int_val(cell, "cell_id")
    owner = _int_val(cell, "owner_id")
    target = _int_val(cell, "assigned_country")
    framed = _int_val(cell, "country_frame")
    m_type = _int_val(cell, "mission_type")
    complexity = _int_val(cell, "mission_complexity")
    training = normalize_training_tier(_int_val(cell, "training"))
    specific = _int_val(cell, "specific_target", -1)

    countries = state.tables["sp2_countries"]
    cells = state.tables["sp2_covert_cells"]
    tgt_c = cast(
        dict[str, object], countries.filter(pl.col("id") == target).row(0, named=True)
    )
    nat_sec = security_level(tgt_c, cells)
    if nat_sec is None:
        return SP2CovertActionResult(False, "National security unavailable")
    tgt_stab = _float_val(tgt_c, "gvt_stability")
    previous = tgt_c.copy()

    success_rate = compute_mission_success_rate(
        complexity,
        training,
        m_type,
        nat_sec,
        tgt_stab,
        is_framing=(framed > 0),
        has_specific_target=(specific >= 0),
        is_self_target=(target == owner),
    )
    effect_changed: bool | None = None
    succeeded = rand.uniform_unit() < success_rate
    captured = False
    identified = False
    rel_loss = MISSION_RELATION_LOSS.get(m_type, 20.0)

    if not succeeded:
        captured = _apply_mission_failure(
            state, tgt_c, owner, target, framed, rel_loss, rand
        )
    else:
        know_chance = compute_chance_of_knowing_attacker(m_type, nat_sec, training)
        if rand.uniform_unit() < know_chance:
            identified = True
            framed = owner
        effect_changed, error = _apply_mission_success(
            state,
            cell,
            tgt_c,
            owner,
            target,
            framed,
            m_type,
            complexity,
            specific,
            rel_loss,
            rand,
        )
        if error:
            return SP2CovertActionResult(False, error)

    changes = [
        pl.when(pl.col("id") == target)
        .then(pl.lit(tgt_c[key]))
        .otherwise(pl.col(key))
        .cast(countries.schema[key])
        .alias(key)
        for key in ("gvt_stability", "gvt_approval")
        if tgt_c.get(key) != previous.get(key)
    ]
    if changes:
        state.update_table("sp2_countries", countries.with_columns(changes))

    if captured:
        state.update_table(
            "sp2_covert_cells", cells.filter(pl.col("cell_id") != cell_id)
        )
    else:
        _cell_update(
            state,
            cell_id,
            actual_status=CELL_STATE_ACTIVE,
            state_days_remaining=0.0,
        )

    sync_country_security_metrics(state, owner)
    report: dict[str, object] = {
        "cell_id": cell_id,
        "owner_id": owner,
        "target_country_id": target,
        "cell_name": cell.get("name", ""),
        "mission_complexity": complexity,
        "target_sector": _int_val(cell, "target_sector"),
        "specific_target": specific,
        "country_frame": _int_val(cell, "country_frame"),
        "mission_type": m_type,
        "succeeded": succeeded,
        "effect_changed": effect_changed,
        "captured": captured,
        "attacker_identified": identified,
        "attributed_country_id": framed,
    }
    raw_cap = tgt_c.get("capital_id")
    publish_mission(state, report, raw_cap if type(raw_cap) is int else None)
    # The operations panel consumes this bounded list as private player receipts.
    if owner == state.globals.get("sp2_player_country_id", owner):
        news = cast(list[object], state.globals.get("sp2_covert_news", []))
        state.globals["sp2_covert_news"] = [*news, report][-CELL_NEWS_LIMIT:]
    return SP2CovertActionResult(
        accepted=True,
        reason="Mission succeeded"
        if succeeded
        else ("Cell captured" if captured else "Mission failed"),
        cell_id=cell_id,
        mission_succeeded=succeeded,
        cell_captured=captured,
        attacker_identified=identified,
    )


def iterate_covert_cells(state: GameState, dt_days: float) -> int:
    """Advance all covert-cell state timers by `dt_days` and transition completed states."""
    if dt_days <= 0.0:
        return 0
    cells_tbl = state.tables.get("sp2_covert_cells")
    if cells_tbl is None or cells_tbl.is_empty():
        return 0

    cells_df = _ensure_cell_columns(cells_tbl)
    status = pl.col("actual_status")
    timed = status.is_in(
        [
            CELL_STATE_IN_CREATION,
            CELL_STATE_GETTING_READY,
            CELL_STATE_TRAINING,
            CELL_STATE_IN_TRANSIT,
            CELL_STATE_PREPARING_MISSION,
        ]
    )
    remaining = pl.col("state_days_remaining").cast(pl.Float64) - float(dt_days)
    done = cells_df.select(timed & (remaining <= 1e-9)).to_series()
    transitions = int(done.sum())
    updates = [
        pl.when(done)
        .then(0.0)
        .when(timed)
        .then(remaining)
        .otherwise(pl.col("state_days_remaining"))
        .alias("state_days_remaining")
    ]
    if transitions:
        trained = (status == CELL_STATE_TRAINING) & done
        target = pl.col("target_training").cast(pl.Int64)
        next_status = (
            pl.when(status == CELL_STATE_PREPARING_MISSION)
            .then(CELL_STATE_READY_TO_EXECUTE)
            .otherwise(CELL_STATE_ACTIVE)
        )
        if "after_activation" in cells_df:
            queued = pl.col("after_activation")
            waking = (status == CELL_STATE_GETTING_READY) & queued.is_in(
                [CELL_STATE_PREPARING_MISSION, CELL_STATE_TRAINING]
            )
            duration = (
                pl.when(queued == CELL_STATE_TRAINING)
                .then(CELL_TRAINING_DAYS)
                .otherwise(CELL_PREPARING_MISSION_DAYS)
            )
            # Carry elapsed time past the awakening boundary, including bulk advances.
            left = duration + remaining
            finished = (
                pl.when(queued == CELL_STATE_PREPARING_MISSION)
                .then(CELL_STATE_READY_TO_EXECUTE)
                .otherwise(CELL_STATE_ACTIVE)
            )
            next_status = (
                pl.when(waking)
                .then(pl.when(left > 1e-9).then(queued).otherwise(finished))
                .otherwise(next_status)
            )
            updates[0] = (
                pl.when(waking & done & (left > 1e-9))
                .then(left)
                .otherwise(updates[0])
                .alias("state_days_remaining")
            )
            updates.append(
                pl.when(waking & done)
                .then(0)
                .otherwise(queued)
                .alias("after_activation")
            )
            trained = trained | (
                waking & done & (queued == CELL_STATE_TRAINING) & (left <= 1e-9)
            )
        updates.append(
            pl.when(done).then(next_status).otherwise(status).alias("actual_status")
        )
        if "training" in cells_df:
            updates.append(
                pl.when(trained)
                .then(target)
                .otherwise(pl.col("training"))
                .alias("training")
            )
        if "experience_level" in cells_df:
            updates.append(
                pl.when(trained)
                .then(target.cast(pl.Float64))
                .otherwise(pl.col("experience_level"))
                .alias("experience_level")
            )
    state.update_table("sp2_covert_cells", cells_df.with_columns(updates))
    if transitions > 0:
        for owner in sorted(set(cells_df["owner_id"].filter(done))):
            sync_country_security_metrics(state, owner)
    return transitions


def _research_order(
    state: GameState,
    principal: str,
    actor: int,
    target: int,
    roster: pl.DataFrame,
) -> SP2CovertAction | None:
    available = roster.filter(pl.col("actual_status") == CELL_STATE_ACTIVE)
    if available.is_empty() or mission_blocker(
        state.tables,
        actor,
        target,
        MISSION_ESPIONAGE,
        COMPLEXITY_MEDIUM,
        MILITARY,
        -1,
        0,
    ):
        return None
    country = (
        state.tables["sp2_countries"].filter(pl.col("id") == target).row(0, named=True)
    )
    defense = security_level(country, state.tables["sp2_covert_cells"])
    # SDK 1.5.7 sp2_covert_actions_ehe.cpp:182-199 tests a recruit
    # regardless of the training of the cell eventually selected.
    if (
        defense is None
        or compute_mission_success_rate(
            COMPLEXITY_MEDIUM,
            TRAINING_RECRUIT,
            MISSION_ESPIONAGE,
            defense,
        )
        < 0.15
        or not can_prepare(state, actor, target)
    ):
        return None
    local = available.filter(pl.col("assigned_country") == target)
    chosen = available if local.is_empty() else local
    return SP2CovertAction(
        principal,
        "deploy_cell" if local.is_empty() else "prepare_mission",
        actor,
        chosen["cell_id"][0],
        target_country_id=target,
        target_sector=MILITARY,
    )


def _actor_foreign_orders(
    state: GameState,
    principal: str,
    actor: int,
    roster: pl.DataFrame,
    target: int | None,
) -> Iterator[SP2CovertAction]:
    from sp2.covert_ai import plan_broader_covert_mission, plan_cell_development

    busy = False
    cell_ids = cast(list[int], roster["cell_id"].to_list())
    statuses = cast(list[int], roster["actual_status"].to_list())
    assigned_list = cast(list[int], roster["assigned_country"].to_list())
    for cell, status, assigned in zip(cell_ids, statuses, assigned_list, strict=True):
        if status == CELL_STATE_READY_TO_EXECUTE:
            yield SP2CovertAction(principal, "execute_mission", actor, cell)
            busy = True
        elif status == CELL_STATE_DORMANT and assigned == actor:
            yield SP2CovertAction(principal, "activate_cell", actor, cell)
            busy = True
        elif status in (
            CELL_STATE_IN_CREATION,
            CELL_STATE_TRAINING,
            CELL_STATE_IN_TRANSIT,
            CELL_STATE_PREPARING_MISSION,
        ):
            busy = True
    if busy:
        return
    if target is not None:
        order = _research_order(state, principal, actor, target, roster)
        if order is None:
            order = plan_broader_covert_mission(state, principal, actor, target, roster)
        if order is not None:
            yield order
            return
    dev_order = plan_cell_development(state, principal, actor, roster)
    if dev_order is not None:
        yield dev_order


def _foreign_orders(state: GameState) -> Iterator[SP2CovertAction]:
    cells = state.tables.get("sp2_covert_cells")
    if state.globals.get("sp2_foreign_management") is not True or cells is None:
        return
    due = scheduled_defenders(state)
    player_id = state.globals.get("sp2_player_id")
    player_cid = state.globals.get("sp2_player_country_id")
    if (
        not due
        or not isinstance(player_id, str)
        or type(player_cid) is not int
        or not authorized(state, player_id, player_cid)
    ):
        return
    selected = cells.filter(pl.col("owner_id").is_in(due))
    targets = rivals(state, due)
    for actor in sorted(due):
        principal = foreign_principal(state, actor)
        if principal is None:
            continue
        roster = selected.filter(pl.col("owner_id") == actor)
        yield from _actor_foreign_orders(
            state, principal, actor, roster, targets.get(actor)
        )


class SP2CovertSystem(ISystem, ICheckpointedSystem):
    """Authoritative OpenPower system for SP2 abstract covert operations."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_countries",
                "sp2_territories",
                "sp2_relations",
                "sp2_wars",
                "sp2_units",
                "sp2_unit_designs",
                "sp2_unit_type_defs",
                "sp2_covert_cells",
                "sp2_country_research",
                "sp2_country_resources",
                "sp2_cities",
                "sp2_regions",
                "sp2_parties",
            }
        ),
        writes=frozenset(
            {
                "sp2_countries",
                "sp2_territories",
                "sp2_relations",
                "sp2_covert_cells",
                "sp2_country_research",
                "sp2_country_resources",
                "sp2_parties",
            }
        ),
        handles=frozenset({SP2CovertAction}),
        phase=SystemPhase.MILITARY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "total_covert_actions": SYSTEM_STATE_CHECKPOINT,
        "last_covert_day": SYSTEM_STATE_CHECKPOINT,
        "covert_rng": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self, covert_seed: int = 3001) -> None:
        self.total_covert_actions: int = 0
        self.last_covert_day: float = 0.0
        self.covert_rng = SeededRandomSource(seed=covert_seed)

    @property
    def id(self) -> str:
        return "sp2.covert"

    @property
    def dependencies(self) -> list[str]:
        return [
            "sp2.clock",
            "sp2.scheduler",
            "sp2.rankings",
            "sp2.market",
            "sp2.imf",
            "sp2.budget",
            "sp2.migration",
            "sp2.demographics",
            "sp2.country_economy",
            "sp2.politics",
            "sp2.diplomacy",
            "sp2.military",
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        return {
            "total_covert_actions": self.total_covert_actions,
            "last_covert_day": self.last_covert_day,
            "covert_rng": self.covert_rng.export_state(),
        }

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.total_covert_actions = int(data.get("total_covert_actions", 0) or 0)
        self.last_covert_day = float(data.get("last_covert_day", 0.0) or 0.0)
        rng_data = data.get("covert_rng")
        if isinstance(rng_data, Mapping):
            self.covert_rng.import_state(rng_data)

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        state.globals["sp2_covert_action_results"] = []
        if state.current_actions:
            results: list[dict[str, Any]] = []
            for act in state.current_actions:
                if isinstance(act, SP2CovertAction):
                    res = execute_covert_action(state, act, rng=self.covert_rng)
                    self.total_covert_actions += 1
                    results.append(
                        {
                            "player_id": act.player_id,
                            "actor_country_id": act.actor_country_id,
                            "action": act.action_type,
                            "accepted": res.accepted,
                            "reason": res.reason,
                            "cell_id": res.cell_id,
                            "mission_succeeded": res.mission_succeeded,
                            "cell_captured": res.cell_captured,
                            "attacker_identified": res.attacker_identified,
                        }
                    )
            if results:
                state.globals["sp2_covert_action_results"] = results

        cur_day = float(state.globals.get("sp2_game_time_days", 0.0))
        if self.last_covert_day == 0.0:
            self.last_covert_day = state.globals.pop("sp2_covert_epoch", 0.0)
        dt_days = max(0.0, cur_day - self.last_covert_day)
        if dt_days > 0.0:
            iterate_covert_cells(state, dt_days)
            self.last_covert_day = cur_day
            for order in _foreign_orders(state):
                result = execute_covert_action(state, order, rng=self.covert_rng)
                if result.accepted:
                    self.total_covert_actions += 1
