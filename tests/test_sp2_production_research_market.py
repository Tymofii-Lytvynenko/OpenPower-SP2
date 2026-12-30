"""Regression tests for SDK-verified SP2 military production, research, unit design, training, and marketplace."""

from __future__ import annotations

import math
from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_military import SP2MilitaryAction, SP2MilitarySystem
from sp2.systems.sp2_nuclear import iterate_nuclear_research_level
from sp2.systems.sp2_production_and_market import (
    PRIORITY_NORMAL,
    PRIORITY_ON_HOLD,
    PRODUCTION_REFUND_RATE,
    USED_UNITS_REBATE,
    country_military_production_value,
    country_production_capacity,
)
from sp2.systems.sp2_research_and_design import (
    TREATY_RESEARCH_PARTNERSHIP,
    can_build_unit_category,
    compute_research_progression,
    iterate_country_research,
)
from src.shared.state import GameState

from sp2_importer.parsers import parse_common_config


def test_progress_preserves_unrelated_empty_list_types_and_sentinels() -> None:
    levels = [-1.0, None, math.nan, 0.0, 0.5, 0.9999, 1.0]
    countries = pl.DataFrame({
        "id": range(1, len(levels) + 1),
        "nuclear_ready": levels,
        "amds_level": levels,
        "illegal_language_ids": pl.Series([[]] * len(levels), dtype=pl.List(pl.Int64)),
    })
    state = GameState(tables={"sp2_countries": countries})
    assert iterate_nuclear_research_level(state, 1.0) == 3
    iterate_country_research(state, 1.0)
    result = state.tables["sp2_countries"]
    assert result.schema == countries.schema
    assert result["illegal_language_ids"].equals(countries["illegal_language_ids"])
    for name, start, days in (("amds_level", 0.0, 730), ("nuclear_ready", 1 / 1095, 1095)):
        assert result[name].equals(pl.Series([-1.0, None, math.nan, start, 0.5 + 1 / days, 1.0, 1.0]))


@pytest.mark.parametrize("inactive", [None, -1.0, 1.0, math.nan])
def test_inactive_research_keeps_original_country_frame(inactive: float | None) -> None:
    countries = pl.DataFrame({"id": [1], "amds_level": [inactive], "nuclear_ready": [inactive]})
    state = GameState(tables={"sp2_countries": countries})
    assert iterate_nuclear_research_level(state, 1.0) == 0
    iterate_country_research(state, 1.0)
    assert state.tables["sp2_countries"] is countries


def _base_military_state() -> GameState:
    return GameState(
        tables={
            "sp2_unit_groups": pl.DataFrame({"group_id": [900, 901], "owner_id": [1, 2], "region_id": [0, 0], "move_region_id": [0, 0], "status": [10, 10]}),
            "sp2_common_config": pl.DataFrame(
                {
                    "infantry_value": [5000.0],
                    "selling_unit_cost_ratio": [1.25],
                    "amds_research_cost": [30_000_000_000.0],
                    "amds_research_time_days": [730.0],
                    "normal_research_budget": [600_000_000.0],
                    "max_production_money_per_day": [2_000_000.0],
                }
            ),
            "sp2_production_table": pl.DataFrame(
                {
                    "unit_type_id": [1, 5],
                    "unit_type_name": ["Infantry", "Tank"],
                    "time_before_production_days": [10.0, 25.0],
                    "units_per_day": [250.0, 1.0],
                }
            ),
            "sp2_unit_type_defs": pl.DataFrame(
                {
                    "id": [1, 5],
                    "name_stid": [100262, 100247],
                    "hp": [5, 200],
                    "category": [0, 1],
                    "gun_fire_rate": [3.0, 0.1],
                    "missile_fire_rate": [-1.0, -1.0],
                    "missile_rearming_delay": [-1.0, -1.0],
                }
            ),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "gdp_value": [1_000_000_000_000.0, 500_000_000_000.0],
                    "mili_manpower_available": [100_000, 50_000],
                    "infrastructure": [0.8, 0.7],
                    "human_development": [0.8, 0.7],
                    "gvt_type": [1, 1],
                    "monetary_supply_amount": [100_000_000_000.0, 50_000_000_000.0],
                    "budget_expense_research": [600_000_000.0, 600_000_000.0],
                    "amds_level": [0.0, 0.0],
                    "military_value": [0.0, 0.0],
                    "budget_expense_unit_upkeep": [0.0, 0.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "military_owner_id": [1, 2],
                    "population_15_65": [1_000_000, 500_000],
                    "population_15": [100_000, 50_000],
                    "population_65": [100_000, 50_000],
                }
            ),
            "sp2_country_research": pl.DataFrame(
                {
                    "id": [1, 2],
                    "expense_ground_speed": [600_000_000.0, 0.0],
                    "max_ground_speed": [2.0, 1.0],
                    "expense_ground_sensors": [0.0, 0.0],
                    "max_ground_sensors": [2.0, 1.0],
                    "expense_ground_gunrange": [0.0, 0.0],
                    "max_ground_gunrange": [2.0, 1.0],
                    "expense_ground_gunprecision": [0.0, 0.0],
                    "max_ground_gunprecision": [2.0, 1.0],
                    "expense_ground_gundamage": [0.0, 0.0],
                    "max_ground_gundamage": [2.0, 1.0],
                    "expense_ground_missilepayload": [0.0, 0.0],
                    "max_ground_missilepayload": [1.0, 1.0],
                    "expense_ground_missilerange": [0.0, 0.0],
                    "max_ground_missilerange": [1.0, 1.0],
                    "expense_ground_missileprecision": [0.0, 0.0],
                    "max_ground_missileprecision": [1.0, 1.0],
                    "expense_ground_missiledamage": [0.0, 0.0],
                    "max_ground_missiledamage": [1.0, 1.0],
                    "expense_ground_stealth": [0.0, 0.0],
                    "max_ground_stealth": [1.0, 1.0],
                    "expense_ground_countermeasures": [0.0, 0.0],
                    "max_ground_countermeasures": [1.0, 1.0],
                    "expense_ground_armor": [0.0, 0.0],
                    "max_ground_armor": [2.0, 1.0],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1, 2],
                    "designer_id": [1, 1],
                    "unit_type_id": [1, 5],
                    "name": ["Standard Infantry", "Base Tank"],
                    "cost": [5000.0, 200_000.0],
                    "speed_and_maneuverability": [1, 1],
                    "sensors": [1, 1],
                    "gun_range": [1, 1],
                    "gun_precision": [1, 1],
                    "gun_damage": [1, 1],
                    "missile_payload": [0, 0],
                    "missile_range": [0, 0],
                    "missile_precision": [0, 0],
                    "missile_damage": [0, 0],
                    "stealth": [0, 0],
                    "countermeasures": [0, 0],
                    "armor": [1, 1],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "treaty_type": [TREATY_RESEARCH_PARTNERSHIP],
                    "is_active": [True],
                    "side_a_active": [[1, 2]],
                }
            ),
        },
        globals={"sp2_game_time_days": 0.0},
    )


def test_byod_common_xml_parser_on_local_install() -> None:
    """Verify common.xml parser loads all 20 ProductionTable rows and 10 Research NbDays."""
    local_common = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\data\config\common.xml")
    if not local_common.is_file():
        pytest.skip("Local SP2 common.xml not present")
    cfg = parse_common_config(local_common)
    assert cfg["scalars"]["infantry_value"] == pytest.approx(5000.0)
    assert cfg["scalars"]["selling_unit_cost_ratio"] == pytest.approx(1.25)
    assert cfg["scalars"]["amds_research_cost"] == pytest.approx(30_000_000_000.0)
    assert cfg["scalars"]["amds_research_time_days"] == pytest.approx(730.0)
    assert cfg["scalars"]["normal_research_budget"] == pytest.approx(600_000_000.0)
    assert len(cfg["research_days"]) == 10
    assert cfg["research_days"][0]["days_to_complete"] == pytest.approx(100.0)
    assert cfg["research_days"][9]["days_to_complete"] == pytest.approx(12800.0)
    assert len(cfg["production_table"]) == 20
    tank = next(r for r in cfg["production_table"] if r["unit_type_id"] == 5)
    assert tank["time_before_production_days"] == pytest.approx(25.0)
    assert tank["units_per_day"] == pytest.approx(1.0)


def test_research_progression_amds_and_custom_design_tech_restrictions() -> None:
    """Verify SDK research progression, ResearchPartnership bonus, AMDS, and design validation."""
    # Zero budget -> no progress; level 10 -> capped
    assert compute_research_progression(0.0, 1.0, 50.0) == pytest.approx(1.0)
    assert compute_research_progression(600_000_000.0, 10.0, 50.0) == pytest.approx(10.0)
    # Clamped at next integer level per single large update
    assert compute_research_progression(600_000_000.0, 1.5, 5000.0) == pytest.approx(2.0)

    state = _base_military_state()
    assert can_build_unit_category(state, 1, 1) is True  # Ground unlocked (>= 1.0)
    mil = SP2MilitarySystem()

    # Reject design requesting armor=5 when only level 2 unlocked
    state.current_actions = [
        SP2MilitaryAction(
            action_type="create_design",
            actor_country_id=1,
            unit_type_id=5,
            design_name="Too Advanced Tank",
            design_specs={"speed_and_maneuverability": 2, "armor": 5},
        ),
        SP2MilitaryAction(
            action_type="create_design",
            actor_country_id=1,
            unit_type_id=5,
            design_name="MBT Mk2",
            design_specs={"speed_and_maneuverability": 2, "sensors": 2, "gun_range": 2, "gun_precision": 2, "gun_damage": 2, "armor": 2},
        ),
        SP2MilitaryAction(action_type="start_amds", actor_country_id=1),
    ]
    state.globals["sp2_game_time_days"] = 36.5  # 5% of 730d AMDS
    mil.update(state, 1.0)
    res = state.globals["sp2_military_action_results"]
    assert res[0]["accepted"] is False
    assert res[1]["accepted"] is True
    assert res[2]["accepted"] is True

    # Verify custom design registered and AMDS + ground speed research advanced
    designs = state.tables["sp2_unit_designs"]
    assert designs.filter(pl.col("name") == "MBT Mk2").height == 1
    amds = float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["amds_level"][0])
    assert amds == pytest.approx(36.5 / 730.0, rel=1e-4)
    new_speed = float(state.tables["sp2_country_research"].filter(pl.col("id") == 1)["max_ground_speed"][0])
    assert new_speed > 2.0


def test_production_queue_manpower_refunds_deployment_and_training() -> None:
    """Verify GUnitProductor capacity, infantry manpower, cancellation refund, deployment, and training."""
    # Exact SDK capacity & military production value
    expected_cap = max(0.5, math.log10(1000.0) + (-1.0 + 3.0 * 0.8))
    assert country_production_capacity(1e12, 0.8) == pytest.approx(expected_cap)
    assert country_military_production_value(1e12, 0.75) == pytest.approx(1e12 * 0.002 * 0.75)

    state = _base_military_state()
    mil = SP2MilitarySystem()
    init_money = float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["monetary_supply_amount"][0])

    # Order 1000 Infantry (design 1, $5000 each = $5M) + 2 Tanks (design 2, $200K each = $400K)
    state.current_actions = [
        SP2MilitaryAction(action_type="build_units", actor_country_id=1, design_id=1, qty=1000, priority=PRIORITY_NORMAL),
        SP2MilitaryAction(action_type="build_units", actor_country_id=1, design_id=2, qty=2, priority=PRIORITY_ON_HOLD),
    ]
    mil.update(state, 1.0)
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 10)["population_15_65"][0]) == 999_000

    # Cancel OnHold Tank order -> 90% refund
    tank_req_id = state.globals["sp2_military_action_results"][1]["war_id"]
    state.current_actions = [SP2MilitaryAction(action_type="cancel_production", actor_country_id=1, request_id=tank_req_id)]
    mil.update(state, 1.0)
    money_after_cancel = float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["monetary_supply_amount"][0])
    assert money_after_cancel == pytest.approx(init_money - 5_000_000.0 - 400_000.0 * (1.0 - PRODUCTION_REFUND_RATE))

    # Advance 15 days (> 10d TimeBeforeProduction for Infantry) -> all 1000 Infantry ship & deploy as Recruit (0)
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 15.0
    mil.update(state, 1.0)
    units = state.tables["sp2_units"]
    assert int(units["qty"].sum()) == 1000
    assert int(units["training"][0]) == 0
    assert state.tables["sp2_production_queue"].is_empty()

    # Train unit from Recruit (0) -> Regular (1) over 30 days, checkpointing mid-training
    uid = int(units["unit_id"][0])
    state.current_actions = [SP2MilitaryAction(action_type="train_unit", actor_country_id=1, unit_id=uid)]
    mil.update(state, 1.0)
    ckpt = mil.export_persistent_state()
    mil_restored = SP2MilitarySystem()
    mil_restored.import_persistent_state(ckpt)

    state.current_actions = []
    state.globals["sp2_game_time_days"] = 45.0
    mil_restored.update(state, 1.0)
    assert int(state.tables["sp2_units"].filter(pl.col("unit_id") == uid)["training"][0]) == 1
    assert state.tables["sp2_training_queue"].is_empty()


def test_used_unit_marketplace_embargoes_and_partial_split_purchase() -> None:
    """Verify SellUnit toggle, BuyUnit hostility/embargo gates, 0.75 rebate, and partial unit splits."""
    state = _base_military_state()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {"group_id": [100, 900, 901], "owner_id": [1, 1, 2], "region_id": [10, 0, 0], "move_region_id": [10, 0, 0], "status": [2, 10, 10]}
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {"unit_id": [50], "owner_id": [1], "group_id": [100], "design_id": [2], "qty": [10], "training": [1]}
    )
    state.tables["sp2_embargoes"] = pl.DataFrame(
        {"source_country_id": [1], "target_country_id": [2], "weapon_embargo": [True]}
    )

    mil = SP2MilitarySystem()
    # Country 1 lists unit 50 for sale; Country 2 blocked by weapon embargo
    state.current_actions = [
        SP2MilitaryAction(action_type="sell_unit", actor_country_id=1, unit_id=50),
        SP2MilitaryAction(action_type="buy_used_unit", actor_country_id=2, unit_id=50, qty=4),
    ]
    mil.update(state, 1.0)
    res = state.globals["sp2_military_action_results"]
    assert res[0]["accepted"] is True
    assert res[1]["accepted"] is False

    # Lift weapon embargo -> Country 2 buys 4 of 10 tanks at 75% rebate ($200K * 4 * 0.75 = $600K)
    state.tables["sp2_embargoes"] = pl.DataFrame(
        {"source_country_id": [1], "target_country_id": [2], "weapon_embargo": [False]}
    )
    c1_before = float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["monetary_supply_amount"][0])
    c2_before = float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["monetary_supply_amount"][0])

    state.current_actions = [SP2MilitaryAction(action_type="buy_used_unit", actor_country_id=2, unit_id=50, qty=4)]
    mil.update(state, 1.0)
    assert state.globals["sp2_military_action_results"][0]["accepted"] is True

    expected_price = 4 * 200_000.0 * USED_UNITS_REBATE
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["monetary_supply_amount"][0]) == pytest.approx(
        c1_before + expected_price
    )
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["monetary_supply_amount"][0]) == pytest.approx(
        c2_before - expected_price
    )
    # Seller keeps 6 tanks (still listed), buyer owns 4 newly deployed tanks
    assert int(state.tables["sp2_units"].filter(pl.col("owner_id") == 1)["qty"].sum()) == 6
    assert int(state.tables["sp2_units"].filter(pl.col("owner_id") == 2)["qty"].sum()) == 4
