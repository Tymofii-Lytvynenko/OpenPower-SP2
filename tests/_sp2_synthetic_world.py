"""Reusable BYOD-free synthetic SP2 GameState fixture for automated testing."""

from __future__ import annotations

import polars as pl
from sp2.funding import RATIO_EXPENSE_COLUMNS
from sp2.internal_laws import LAW_FIELDS
from sp2.research_orders import research_record
from sp2.schema import SP2_SAVE_SCHEMA_VERSION, build_sp2_schema_registry
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.state import GameState


def _countries_frame() -> pl.DataFrame:
    ratio_cols = {col: [0.5, 0.5, 0.5] for col in RATIO_EXPENSE_COLUMNS}
    return pl.DataFrame(
        {
            "id": [1, 2, 3],
            "code": ["ALP", "BET", "GAM"],
            "name": ["Alpha", "Beta", "Gamma"],
            "name_stid": [101, 102, 103],
            "activated": [True, True, True],
            "capital_id": [1, 2, 3],
            "gvt_type": [9, 9, 5],
            "available_money": [5_000_000_000.0, 4_000_000_000.0, 3_000_000_000.0],
            "personal_income_tax": [0.25, 0.22, 0.30],
            "global_tax_mod": [0.10, 0.10, 0.12],
            "interest_level": [0.05, 0.05, 0.06],
            "inflation_level": [0.02, 0.03, 0.04],
            "gvt_approval": [0.65, 0.60, 0.50],
            "gvt_stability": [0.75, 0.70, 0.60],
            "economic_health": [0.70, 0.65, 0.55],
            "economic_strength": [1.0, 0.8, 0.5],
            "corruption_level": [0.15, 0.20, 0.25],
            "human_development": [0.85, 0.80, 0.72],
            "country_economic_model": [0.65, 0.55, 0.35],
            "country_political_ideology": [0.10, -0.10, 0.40],
            "ai_individualism": [0.60, 0.50, 0.40],
            "ai_hierarchical_distance": [0.40, 0.50, 0.60],
            "ai_male_female": [0.50, 0.50, 0.50],
            "birth_rate": [0.015, 0.014, 0.018],
            "death_rate": [0.009, 0.010, 0.011],
            "emigration_level": [0.002, 0.002, 0.003],
            "immigration_level": [0.003, 0.002, 0.001],
            "population": [10_000_000, 8_000_000, 6_000_000],
            "gdp_value": [500_000_000_000.0, 400_000_000_000.0, 250_000_000_000.0],
            "budget_revenues": [100_000_000_000.0, 80_000_000_000.0, 50_000_000_000.0],
            "budget_expenses": [90_000_000_000.0, 75_000_000_000.0, 48_000_000_000.0],
            "budget_revenue_tax": [
                70_000_000_000.0,
                55_000_000_000.0,
                35_000_000_000.0,
            ],
            "budget_revenue_exports": [
                20_000_000_000.0,
                15_000_000_000.0,
                10_000_000_000.0,
            ],
            "budget_revenue_tourism": [
                10_000_000_000.0,
                10_000_000_000.0,
                5_000_000_000.0,
            ],
            "budget_revenue_imf": [0.0, 0.0, 0.0],
            "budget_expense_unit_upkeep": [
                10_000_000_000.0,
                8_000_000_000.0,
                6_000_000_000.0,
            ],
            "budget_expense_debt": [5_000_000_000.0, 4_000_000_000.0, 3_000_000_000.0],
            "budget_expense_imports": [
                8_000_000_000.0,
                7_000_000_000.0,
                5_000_000_000.0,
            ],
            "budget_expense_security": [
                6_000_000_000.0,
                5_000_000_000.0,
                4_000_000_000.0,
            ],
            "budget_expense_diplomacy": [
                2_000_000_000.0,
                2_000_000_000.0,
                1_000_000_000.0,
            ],
            "budget_expense_corruption": [
                3_000_000_000.0,
                3_000_000_000.0,
                2_000_000_000.0,
            ],
            "budget_expense_propaganda": [
                1_000_000_000.0,
                1_000_000_000.0,
                1_000_000_000.0,
            ],
            "budget_expense_research": [
                5_000_000_000.0,
                4_000_000_000.0,
                3_000_000_000.0,
            ],
            "budget_expense_telecom": [
                4_000_000_000.0,
                3_000_000_000.0,
                2_000_000_000.0,
            ],
            "budget_expense_infrastructure": [
                6_000_000_000.0,
                5_000_000_000.0,
                3_000_000_000.0,
            ],
            "budget_expense_healthcare": [
                8_000_000_000.0,
                7_000_000_000.0,
                4_000_000_000.0,
            ],
            "budget_expense_education": [
                8_000_000_000.0,
                7_000_000_000.0,
                4_000_000_000.0,
            ],
            "budget_expense_environment": [
                3_000_000_000.0,
                2_000_000_000.0,
                1_000_000_000.0,
            ],
            "budget_expense_tourism": [
                2_000_000_000.0,
                2_000_000_000.0,
                1_000_000_000.0,
            ],
            "budget_expense_imf": [1_000_000_000.0, 1_000_000_000.0, 1_000_000_000.0],
            "budget_expense_government": [
                5_000_000_000.0,
                4_000_000_000.0,
                3_000_000_000.0,
            ],
            "mili_manpower_available": [1_500_000, 1_200_000, 900_000],
            "martial_law": [False, False, False],
            "freedom_of_speech": [True, True, False],
            "freedom_of_demonstration": [True, True, False],
            "child_labor": [False, False, False],
            "emigration_closed": [False, False, False],
            "immigration_closed": [False, False, False],
            "internal_laws": [
                [True] * len(LAW_FIELDS),
                [True] * len(LAW_FIELDS),
                [False] * len(LAW_FIELDS),
            ],
            "religion_ids": pl.Series([[1, 2], [1], [2]], dtype=pl.List(pl.Int64)),
            "language_ids": pl.Series([[1, 2], [1], [2]], dtype=pl.List(pl.Int64)),
            "illegal_religion_ids": pl.Series([[], [], []], dtype=pl.List(pl.Int64)),
            "illegal_language_ids": pl.Series([[], [], []], dtype=pl.List(pl.Int64)),
            "nuclear_ready": [1.0, 0.5, 1.0],
            "amds_level": [1.0, 0.0, 0.0],
            "amds_research": [False, False, False],
            "resource_production_total": [1000.0, 900.0, 700.0],
            "resource_demand_total": [950.0, 880.0, 720.0],
            "resource_import_total": [100.0, 120.0, 150.0],
            "resource_export_total": [150.0, 140.0, 130.0],
            **ratio_cols,
        }
    )


def _resources_frame() -> pl.DataFrame:
    data: dict[str, list[object]] = {"id": [1, 2, 3]}
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES, start=1):
        data[f"{prefix}_production"] = [100.0 + idx * 5.0, 80.0 + idx, 60.0 + idx]
        data[f"{prefix}_demand"] = [90.0 + idx * 3.0, 85.0 + idx, 65.0 + idx]
        data[f"{prefix}_import"] = [10.0 + idx, 15.0, 10.0]
        data[f"{prefix}_export"] = [20.0 + idx, 10.0, 5.0]
        data[f"{prefix}_import_desired"] = [10.0 + idx, 15.0, 10.0]
        data[f"{prefix}_export_desired"] = [20.0 + idx, 10.0, 5.0]
        data[f"{prefix}_import_order"] = [10.0 + idx, 15.0, 10.0]
        data[f"{prefix}_export_order"] = [20.0 + idx, 10.0, 5.0]
        data[f"{prefix}_taxes"] = [round(0.05 + (idx % 10) * 0.02, 2), 0.12, 0.15]
        data[f"{prefix}_gdp"] = [0.05, 0.05, 0.05]
        data[f"{prefix}_gvt_ctrl"] = [idx % 2 == 0, False, True]
        data[f"{prefix}_legal"] = [True, True, True]
        data[f"{prefix}_meet_consumption"] = [True, True, False]
    return pl.DataFrame(data)


def _research_frame() -> pl.DataFrame:
    base = (
        (250_000_000.0, 250_000_000.0, 250_000_000.0, 250_000_000.0)
        + (10.0, 3.0) * 60
        + (0.0,)
    )
    rows = [research_record(cid, base) for cid in (1, 2, 3)]
    return pl.DataFrame(rows)


def _table_schema(name: str) -> dict[str, pl.DataType]:
    table = build_sp2_schema_registry().get(name)
    assert table is not None
    return {col: spec.dtype for col, spec in table.columns.items()}


def build_synthetic_sp2_world(*, player_id: str = "player") -> GameState:
    """Build a valid 43-table synthetic SP2 world that exercises all panels & commands."""
    state = GameState()
    build_sp2_schema_registry().ensure_state(state)

    state.update_table(
        "sp2_world_meta",
        pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
    )
    state.update_table(
        "sp2_common_config",
        pl.DataFrame(
            {
                "infantry_value": [1000.0],
                "selling_unit_cost_ratio": [0.5],
                "amds_research_cost": [500_000_000.0],
                "amds_research_time_days": [365.0],
                "normal_research_budget": [1_000_000_000.0],
            }
        ),
    )
    state.update_table(
        "sp2_strings",
        pl.DataFrame(
            {
                "id": [101, 102, 103, 201, 202, 301, 302],
                "text": [
                    "Alpha",
                    "Beta",
                    "Gamma",
                    "Alpha Party",
                    "Beta Party",
                    "Infantry",
                    "Tank",
                ],
            }
        ),
    )
    state.update_table("sp2_countries", _countries_frame())
    state.update_table("sp2_country_resources", _resources_frame())
    state.update_table("sp2_country_research", _research_frame())
    state.update_table(
        "sp2_regions",
        pl.DataFrame(
            {
                "node_index": [0, 1, 2, 3],
                "id": [1, 2, 3, 0],
                "longitude": [10.0, 20.0, 30.0, 15.0],
                "latitude": [45.0, 46.0, 47.0, 40.0],
                "neighbor_count": [2, 2, 1, 2],
            }
        ),
    )
    state.update_table(
        "sp2_region_adjacency",
        pl.DataFrame(
            {
                "source_id": [0, 1, 1, 2, 0, 3, 1, 3],
                "target_id": [1, 0, 2, 1, 3, 0, 3, 1],
                "distance": [100.0, 100.0, 120.0, 120.0, 80.0, 80.0, 90.0, 90.0],
                "flags": [0, 0, 0, 0, 1, 1, 1, 1],
                "weight": [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
            }
        ),
    )
    state.update_table(
        "sp2_cities",
        pl.DataFrame(
            {
                "id": [1, 2, 3],
                "name_stid": [101, 102, 103],
                "population": [2_000_000, 1_500_000, 1_000_000],
                "longitude": [10.0, 20.0, 30.0],
                "latitude": [45.0, 46.0, 47.0],
                "region_id": [1, 2, 3],
                "name": ["Alpha City", "Beta City", "Gamma City"],
            }
        ),
    )
    state.update_table(
        "sp2_territories",
        pl.DataFrame(
            {
                "id": [1, 2, 3],
                "country_id": [1, 2, 3],
                "military_owner_id": [1, 2, 3],
                "original_owner_id": [1, 2, 3],
                "population_15": [2_000_000, 1_600_000, 1_200_000],
                "population_15_65": [6_500_000, 5_200_000, 3_900_000],
                "population_65": [1_500_000, 1_200_000, 900_000],
                "infrastructure": [0.75, 0.65, 0.55],
                "telecom_level": [0.80, 0.70, 0.50],
                "tourism_income": [1_000_000.0, 800_000.0, 500_000.0],
            }
        ),
    )
    state.update_table(
        "sp2_parties",
        pl.DataFrame(
            {
                "party_id": [1, 2, 3],
                "country_id": [1, 1, 2],
                "name_id": [201, 202, 202],
                "status": [1, 1, 1],
                "percentage": [0.60, 0.40, 1.0],
                "political_ideology": [0.1, -0.3, 0.0],
                "gvt_type": [9, 9, 9],
                "in_power": [True, False, True],
            }
        ),
    )
    state.update_table(
        "sp2_relations",
        pl.DataFrame(
            {
                "country_a": [1, 1, 2],
                "country_b": [2, 3, 3],
                "relation": [40.0, -70.0, 10.0],
                "history_modifier": [0.0, 0.0, 0.0],
            }
        ),
    )
    state.update_table(
        "sp2_treaties",
        pl.DataFrame(
            {
                "treaty_id": [10, 11],
                "name": ["Alpha-Beta Pact", "Beta Trade Invite"],
                "treaty_type": [1, 5],
                "is_active": [True, False],
                "is_private": [False, False],
                "side_a_active": [[1, 2], [2]],
                "side_b_active": [[], []],
                "side_a_suspended": [[], [1]],
                "side_b_suspended": [[], []],
                "side_a_originals": [[1], [2]],
                "side_b_originals": [[], []],
                "pressure_members": [[], []],
                "conditions": [[0, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0]],
                "eligible_countries": [[1, 2], [1, 2]],
                "cost_country_ids": [[], []],
                "country_costs": [[], []],
            },
            schema=_table_schema("sp2_treaties"),
        ),
    )
    state.update_table(
        "sp2_treaty_members",
        pl.DataFrame(
            {
                "treaty_id": [10, 10, 11],
                "country_id": [1, 2, 2],
                "side": [1, 1, 1],
            }
        ),
    )
    state.update_table(
        "sp2_wars",
        pl.DataFrame(
            {
                "war_id": [1, 2],
                "declared_minute": [1440, 2880],
                "master_attacking": [1, 2],
                "master_defending": [3, 3],
                "attacker_wants_peace": [False, False],
                "defender_wants_peace": [False, False],
                "attacking_side": [[1], [2]],
                "defending_side": [[3], [3]],
                "is_active": [True, True],
            },
            schema=_table_schema("sp2_wars"),
        ),
    )
    state.update_table(
        "sp2_trade_offers",
        pl.DataFrame(
            {
                "offer_id": [1],
                "proposer": [2],
                "recipient": [1],
                "give_cash": [1_000_000.0],
                "request_cash": [500_000.0],
                "expires": [30],
                "status": ["pending"],
            }
        ),
    )
    state.update_table(
        "sp2_unit_types",
        pl.DataFrame(
            {
                "id": ["1", "4", "11", "19"],
                "name": [
                    "Infantry",
                    "Main Battle Tank",
                    "Fighter",
                    "Ballistic Missile",
                ],
                "category": ["Infantry", "Ground", "Air", "Nuclear"],
            }
        ),
    )
    state.update_table(
        "sp2_unit_type_defs",
        pl.DataFrame(
            {
                "id": [1, 4, 11, 19],
                "name_stid": [301, 302, 302, 302],
                "hp": [100, 500, 300, 100],
                "category": [0, 1, 2, 4],
                "gun_fire_rate": [1.0, 1.0, 1.0, 0.0],
                "missile_fire_rate": [0.0, 0.5, 1.0, 1.0],
                "missile_rearming_delay": [0.0, 2.0, 2.0, 5.0],
            }
        ),
    )
    state.update_table(
        "sp2_production_table",
        pl.DataFrame(
            {
                "unit_type_id": [1, 4, 11, 19],
                "unit_type_name": [
                    "Infantry",
                    "Main Battle Tank",
                    "Fighter",
                    "Ballistic Missile",
                ],
                "time_before_production_days": [5.0, 15.0, 20.0, 30.0],
                "units_per_day": [50.0, 5.0, 3.0, 1.0],
            }
        ),
    )
    state.update_table(
        "sp2_research_config",
        pl.DataFrame(
            {
                "level": [1, 2, 3, 4, 5],
                "days_to_complete": [30.0, 60.0, 90.0, 120.0, 150.0],
            }
        ),
    )
    state.update_table(
        "sp2_unit_designs",
        pl.DataFrame(
            {
                "design_id": [1, 2, 3, 4],
                "name": ["Alpha Infantry", "Alpha Tank", "Alpha ICBM", "Alpha Fighter"],
                "designer_id": [1, 1, 1, 1],
                "unit_type": [1, 4, 19, 11],
                "display_type_id": [1, 4, 19, 11],
                "unit_type_id": [1, 4, 19, 11],
                "cost": [1_000.0, 500_000.0, 5_000_000.0, 2_000_000.0],
                "speed_and_maneuverability": [2, 3, 3, 4],
                "sensors": [2, 3, 3, 4],
                "gun_range": [2, 3, 0, 3],
                "gun_precision": [2, 3, 0, 3],
                "gun_damage": [2, 3, 0, 3],
                "missile_payload": [0, 1, 3, 3],
                "missile_range": [0, 1, 3, 3],
                "missile_precision": [0, 1, 3, 3],
                "missile_damage": [0, 1, 3, 3],
                "stealth": [1, 2, 2, 3],
                "countermeasures": [1, 2, 2, 3],
                "armor": [1, 3, 1, 2],
            }
        ),
    )
    state.update_table(
        "sp2_unit_groups",
        pl.DataFrame(
            {
                "group_id": [101, 102, 103, 104, 201, 301],
                "owner_id": [1, 1, 1, 1, 2, 3],
                "longitude": [10.0, 10.5, 10.5, 10.5, 20.0, 30.0],
                "latitude": [45.0, 45.2, 45.2, 45.2, 46.0, 47.0],
                "status": [1, 0, 0, 0, 1, 1],
                "region_id": [1, 1, 1, 1, 2, 3],
                "action_at_dest": [0, 0, 0, 0, 0, 0],
                "move_region_id": [0, 0, 0, 0, 0, 0],
                "waypoint_count": [0, 0, 0, 0, 0, 0],
                "unit_count": [20, 10, 6, 4, 15, 12],
            }
        ),
    )
    state.update_table(
        "sp2_units",
        pl.DataFrame(
            {
                "unit_id": [1001, 1002, 1003, 1004, 2001, 3001],
                "group_id": [101, 102, 103, 104, 201, 301],
                "owner_id": [1, 1, 1, 1, 2, 3],
                "hp": [100, 500, 300, 100, 100, 100],
                "qty": [20, 10, 6, 4, 15, 12],
                "training": [1, 1, 1, 1, 1, 1],
                "design_id": [1, 2, 4, 3, 1, 1],
            }
        ),
    )
    state.update_table(
        "sp2_production_queue",
        pl.DataFrame(
            {
                "request_id": [1],
                "builder_country_id": [1],
                "destination_country_id": [1],
                "design_id": [2],
                "qty_wanted": [10],
                "qty_shipped": [2],
                "qty_accumulated": [0.5],
                "days_in_production": [3.0],
                "production_speed": [2],
                "priority": [1],
                "bonus_from_tech": [1.0],
            }
        ),
    )
    state.update_table(
        "sp2_missiles",
        pl.DataFrame(
            {
                "missile_id": [1],
                "design_id": [3],
                "country_id": [1],
                "quantity": [5],
                "from_sub": [False],
                "sub_id": [0],
            }
        ),
    )
    state.update_table(
        "sp2_combat_arenas",
        pl.DataFrame(
            {
                "arena_id": [1],
                "region_id": [3],
                "attacker_country_id": [1],
                "defender_country_id": [3],
                "attacker_countries": [[1]],
                "defender_countries": [[3]],
                "attacker_participants": [[101]],
                "defender_participants": [[301]],
                "attacker_losses": [[0]],
                "defender_losses": [[0]],
                "rounds_resolved": [1],
                "casualties_attacker": [0],
                "casualties_defender": [0],
                "is_active": [True],
                "winner_country_id": [0],
            },
            schema=_table_schema("sp2_combat_arenas"),
        ),
    )
    state.update_table(
        "sp2_battle_strategies",
        pl.DataFrame(
            {
                "strategy_id": [1],
                "name": ["Standard Assault"],
                "domain": ["ground"],
                "retreat": [False],
                "attack": [[1, 4]],
                "defend": [[1]],
            },
            schema=_table_schema("sp2_battle_strategies"),
        ),
    )
    state.update_table(
        "sp2_covert_cells",
        pl.DataFrame(
            {
                "cell_id": [1, 2],
                "name": ["Shadow-1", "Foreign-Cell"],
                "name_id": [0, 0],
                "experience_level": [0.5, 0.4],
                "owner_id": [1, 2],
                "assigned_country": [3, 1],
                "actual_status": [4, 2],
                "training": [1, 1],
            }
        ),
    )
    state.update_table(
        "sp2_fiscal_history",
        pl.DataFrame(
            {
                "country_id": [1, 1],
                "before": [4_900_000_000.0, 4_950_000_000.0],
                "after": [4_950_000_000.0, 5_000_000_000.0],
                "elapsed_days": [1.0, 1.0],
                "commit_minute": [1440, 2880],
            }
        ),
    )

    state.time.total_minutes = 14_400
    state.time.is_paused = True
    state.time.speed_level = 3
    state.globals["sp2_mode"] = "free_play"
    state.globals["sp2_player_id"] = player_id
    state.globals["sp2_player_country_id"] = 1
    state.globals["sp2_controller_countries"] = {player_id: 1}
    state.globals["sp2_game_time_days"] = 10.0
    state.globals["sp2_pending_minutes"] = 0
    state.globals["sp2_save_schema_version"] = SP2_SAVE_SCHEMA_VERSION
    state.globals["sp2_region_labels"] = {
        "1": "Alpha Core",
        "2": "Beta Core",
        "3": "Gamma Core",
    }
    state.globals["sp2_mail"] = [
        {
            "id": 1,
            "kind": "treaty",
            "treaty_id": 11,
            "subject": "Treaty Invitation",
            "body": "Beta invites Alpha to trade pact.",
            "from_country": 2,
            "day": 10.0,
            "read": False,
        }
    ]
    state.globals["sp2_news"] = [
        {"id": 1, "day": 10.0, "category": "political", "text": "Alpha news item"}
    ]
    return state
