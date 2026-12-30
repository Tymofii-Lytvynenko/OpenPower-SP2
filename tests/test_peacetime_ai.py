"""Tests for Block 2 peacetime AI: ExamineUnitMovement and peacetime force management."""

from __future__ import annotations

import polars as pl
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.peacetime_ai import review_peacetime_military
from sp2.peacetime_forces import plan_peacetime_forces
from sp2.peacetime_movement import plan_peacetime_movement
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
)
from sp2.systems.sp2_deployment import RESERVE
from sp2.systems.sp2_military_status import (
    STATUS_PARKED,
    STATUS_READY,
)
from src.shared.state import GameState

AI = "ai_fiscal_1"


def _budget_columns(
    revenue: list[float], expense: list[float]
) -> dict[str, list[float]]:
    cols: dict[str, list[float]] = {}
    for name in REVENUE_COLUMNS:
        cols[name] = revenue if name == "budget_revenue_tax" else [0.0] * len(revenue)
    for name in EXPENSE_COLUMNS:
        cols[name] = (
            expense if name == "budget_expense_unit_upkeep" else [0.0] * len(expense)
        )
    for name in RATIO_EXPENSE_COLUMNS:
        cols[name] = [0.0] * len(revenue)
    return cols


def _peacetime_world(
    *,
    revenue: float = 200e6,
    expense: float = 100e6,
    balance: float = 500e6,
    manpower: int = 1_000_000,
    extra_countries: int = 0,
) -> GameState:
    n = 2 + extra_countries
    cids = list(range(1, n + 1))
    revs = [revenue] + [100e6] * (n - 1)
    exps = [expense] + [100e6] * (n - 1)
    bals = [balance] + [100e6] * (n - 1)
    state = GameState(
        globals={
            "sp2_foreign_management": True,
            "sp2_reserve_market_imported": True,
            "sp2_player_id": "human",
            "sp2_player_country_id": 2,
            "sp2_controller_countries": {AI: 1, "human": 2},
            "sp2_controllers": {
                AI: {"config": {"player_id": AI, "country_id": 1, "objective": "pilot"}}
            },
            "sp2_scheduled_countries": [(1, 1.0)],
            "sp2_game_time_days": 1.0,
        },
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": cids,
                    "activated": [True] * n,
                    "gvt_type": [8] * n,
                    "available_money": bals,
                    "gdp_value": [100e9] * n,
                    "infrastructure": [0.8] * n,
                    "economic_health": [0.8] * n,
                    "corruption_level": [0.0] * n,
                    "human_development": [0.8] * n,
                    "mili_manpower_available": [manpower] + [0] * (n - 1),
                    **_budget_columns(revs, exps),
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 11, 20, 30],
                    "country_id": [1, 1, 2, 2],
                    "military_owner_id": [1, 2, 1, 2],
                    "population_15": [100_000, 50_000, 80_000, 80_000],
                    "population_15_65": [400_000, 100_000, 200_000, 200_000],
                    "population_65": [100_000, 50_000, 50_000, 50_000],
                }
            ),
            "sp2_regions": pl.DataFrame(
                {
                    "id": [10, 11, 20, 30, 0],
                    "node_index": [0, 1, 2, 3, 4],
                    "coastal_node": [4, 4, 4, 4, None],
                    "longitude": [10.0, 25.0, 40.0, 60.0, 5.0],
                    "latitude": [10.0, 10.0, 10.0, 10.0, 5.0],
                }
            ),
            "sp2_region_adjacency": pl.DataFrame(
                {
                    "source_id": [0, 1, 2, 3, 2, 1, 3, 0],
                    "target_id": [1, 0, 1, 2, 3, 2, 0, 3],
                    "distance": [1.0] * 8,
                }
            ),
            "sp2_cities": pl.DataFrame(
                schema={
                    "id": pl.Int64,
                    "region_id": pl.Int64,
                    "longitude": pl.Float64,
                    "latitude": pl.Float64,
                }
            ),
            "sp2_unit_type_defs": pl.DataFrame(
                {
                    "id": [1, 2, 8, 13],
                    "category": [
                        UNIT_CATEGORY_INFANTRY,
                        UNIT_CATEGORY_GROUND,
                        UNIT_CATEGORY_AIR,
                        UNIT_CATEGORY_NAVAL,
                    ],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1, 2, 3, 4],
                    "designer_id": [0, 0, 0, 0],
                    "unit_type_id": [1, 2, 8, 13],
                    "cost": [1_000.0, 500_000.0, 2_000_000.0, 10_000_000.0],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [1, 101],
                    "owner_id": [1, 1],
                    "region_id": [0, 10],
                    "longitude": [0.0, 10.0],
                    "latitude": [0.0, 10.0],
                    "status": [RESERVE, STATUS_READY],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [10],
                    "owner_id": [1],
                    "group_id": [101],
                    "design_id": [2],
                    "qty": [5],
                    "training": [1],
                }
            ),
            "sp2_selling_units": pl.DataFrame(schema={"unit_id": pl.Int64}),
            "sp2_training_queue": pl.DataFrame(schema={"unit_id": pl.Int64}),
            "sp2_production_queue": pl.DataFrame(
                schema={
                    "request_id": pl.Int64,
                    "builder_country_id": pl.Int64,
                    "destination_country_id": pl.Int64,
                    "design_id": pl.Int64,
                    "qty": pl.Int64,
                }
            ),
            "sp2_treaties": pl.DataFrame(
                schema={
                    "treaty_id": pl.Int64,
                    "treaty_type": pl.Int64,
                    "is_active": pl.Boolean,
                    "side_a_active": pl.List(pl.Int64),
                    "side_b_active": pl.List(pl.Int64),
                }
            ),
            "sp2_wars": pl.DataFrame(
                schema={
                    "war_id": pl.Int64,
                    "is_active": pl.Boolean,
                    "attacking_side": pl.List(pl.Int64),
                    "defending_side": pl.List(pl.Int64),
                }
            ),
        },
    )
    state.time.is_paused = False
    state.time.total_minutes = 1440
    return state


def test_peacetime_movement_returns_abroad_units_home_by_population() -> None:
    state = _peacetime_world()
    # Group 101 is abroad in region 30 (foreign pol/mil) with 100% of land value.
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 101],
            "owner_id": [1, 1],
            "region_id": [0, 30],
            "longitude": [0.0, 60.0],
            "latitude": [0.0, 10.0],
            "status": [RESERVE, STATUS_READY],
        }
    )
    orders = plan_peacetime_movement(state)
    assert len(orders) == 1
    assert orders[0].action_type == "move_unit_group"
    assert orders[0].group_id == 101
    # Region 10 has pop 600k > region 11 pop 200k, so it receives the returning group.
    assert orders[0].target_region_id == 10


def test_peacetime_movement_sets_sdk_stances_and_merges_within_five_degrees() -> None:
    state = _peacetime_world()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 101, 102, 103, 104, 105, 106],
            "owner_id": [1, 1, 1, 1, 1, 1, 1],
            "region_id": [0, 10, 11, 20, 30, 0, 10],
            "longitude": [0.0, 10.0, 25.0, 40.0, 60.0, 5.0, 12.0],
            "latitude": [0.0, 10.0, 10.0, 10.0, 10.0, 5.0, 11.0],
            "status": [
                RESERVE,
                STATUS_READY,
                STATUS_READY,
                STATUS_READY,
                STATUS_PARKED,
                STATUS_READY,
                STATUS_READY,
            ],
        }
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [10, 11, 12, 13, 14, 15],
            "owner_id": [1, 1, 1, 1, 1, 1],
            "group_id": [101, 102, 103, 104, 105, 106],
            "design_id": [2, 2, 2, 2, 4, 2],
            "qty": [10, 5, 1, 1, 1, 5],
            "training": [1, 1, 1, 1, 1, 1],
        }
    )
    orders = plan_peacetime_movement(state)
    by_group = {order.group_id: order for order in orders}

    # 101 & 106 are both land in region 10 at distance ~2.24 deg <= 5.0 -> 101 merges into 106.
    assert by_group[101].action_type == "move_unit_group"
    assert by_group[101].merge_with_group_id == 106
    # 102 is own pol / foreign mil -> Fortified.
    assert by_group[102].action_type == "fortify_group"
    # 103 is foreign pol / own mil -> Fortified.
    assert by_group[103].action_type == "fortify_group"
    # 104 is foreign pol & foreign mil (currently Parked) -> Ready.
    assert by_group[104].action_type == "ready_group"
    # 105 is naval fleet -> Parked.
    assert by_group[105].action_type == "park_group"


def test_peacetime_movement_skips_countries_at_war() -> None:
    state = _peacetime_world()
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "war_id": [1],
            "is_active": [True],
            "attacking_side": [[1]],
            "defending_side": [[2]],
        }
    )
    assert plan_peacetime_movement(state) == ()
    assert plan_peacetime_forces(state) == ()


def test_peacetime_forces_disbands_or_sells_under_fiscal_distress() -> None:
    # Deficit: expenses 150M > 1.15 * 100M revenue and negative balance -50M.
    state = _peacetime_world(revenue=100e6, expense=150e6, balance=-50e6)
    orders = plan_peacetime_forces(state)
    assert len(orders) == 1
    # Country 1 only holds Ground units (design 2), so it sells cheapest equipment.
    assert orders[0].action_type == "sell_unit"
    assert orders[0].unit_id == 10

    # If country 1 only holds Infantry, SDK DisbandUnits disbands instead of selling.
    state.tables["sp2_units"] = state.tables["sp2_units"].with_columns(
        pl.lit(1, dtype=pl.Int64).alias("design_id")
    )
    orders_inf = plan_peacetime_forces(state)
    assert len(orders_inf) == 1
    assert orders_inf[0].action_type == "disband_unit"
    assert orders_inf[0].unit_id == 10


def test_peacetime_forces_trains_and_enrolls_infantry_or_builds_in_surplus() -> None:
    # Add 26 other countries with infantry so country 1's infantry rank is 27 (> 25).
    state = _peacetime_world(
        revenue=300e6,
        expense=100e6,
        balance=500e6,
        manpower=1_000_000,
        extra_countries=26,
    )
    other_infantry = pl.DataFrame(
        {
            "unit_id": list(range(100, 127)),
            "owner_id": list(range(2, 29)),
            "group_id": list(range(200, 227)),
            "design_id": [1] * 27,
            "qty": [100] * 27,
            "training": [1] * 27,
        }
    )
    state.tables["sp2_units"] = pl.concat([state.tables["sp2_units"], other_infantry])
    orders = plan_peacetime_forces(state)
    actions = {order.action_type: order for order in orders}
    assert "train_unit" in actions
    assert actions["train_unit"].unit_id == 10
    assert "build_units" in actions
    assert actions["build_units"].design_id == 1
    assert actions["build_units"].qty == 1000  # 1_000_000 * 0.002 * 0.5


def test_peacetime_ai_executes_cleanly_through_review_peacetime_military() -> None:
    state = _peacetime_world(revenue=300e6, expense=100e6, balance=500e6, manpower=0)
    # Give country 1 two field groups far apart (> 5 deg): unit 10 in group 101 trains,
    # while group 102 in home region 10 initiates parking.
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 101, 102],
            "owner_id": [1, 1, 1],
            "region_id": [0, 10, 10],
            "longitude": [0.0, 10.0, 20.0],
            "latitude": [0.0, 10.0, 10.0],
            "status": [RESERVE, STATUS_READY, STATUS_READY],
        }
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "unit_id": [10, 11],
            "owner_id": [1, 1],
            "group_id": [101, 102],
            "design_id": [2, 2],
            "qty": [5, 5],
            "training": [1, 1],
        }
    )
    executed = review_peacetime_military(state)
    assert executed >= 2
    assert state.tables["sp2_training_queue"].height == 1
    g102 = state.tables["sp2_unit_groups"].filter(pl.col("group_id") == 102)
    assert (
        g102["status"].item() == STATUS_PARKED
        or g102["readiness_target"].item() == STATUS_PARKED
    )
