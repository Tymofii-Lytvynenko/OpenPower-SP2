"""Block 7 Free Play AI depth tests: treaty initiatives, resource economy, and broader covert AI."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.cell_effects import CIVILIAN, MILITARY
from sp2.country_management import PARTNERSHIP_INTERVAL
from sp2.covert_ai import plan_broader_covert_mission, plan_cell_development
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.production_increase import ProductionIncreaseAction
from sp2.research_orders import BRANCHES, METRICS
from sp2.resource_ai import (
    plan_production_increase,
    plan_resource_economy,
    plan_resource_tax_adjustment,
    review_resource_economy,
)
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.systems.sp2_covert import (
    CELL_STATE_ACTIVE,
    CELL_STATE_IN_CREATION,
    CELL_STATE_TRAINING,
    COMPLEXITY_HIGH,
    COMPLEXITY_MEDIUM,
    MISSION_ASSASSINATION,
    MISSION_COUP_ETAT,
    MISSION_ESPIONAGE,
    MISSION_SABOTAGE,
    MISSION_TERRORISM,
    TRAINING_ELITE,
    TRAINING_RECRUIT,
    TRAINING_VETERAN,
    SP2CovertSystem,
)
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_RESEARCH_PARTNERSHIP,
    TREATY_WEAPON_TRADE,
    TREATY_WEAPON_TRADE_EMBARGO,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.treaty_conditions import (
    COND_RELATIONS_NOT_AT_WAR,
    COND_RESEARCH_LEVEL,
    RELATION_CONDITION_NOT_AT_WAR,
)
from sp2.treaty_initiatives import review_treaty_initiatives
from test_open_membership import public_world
from test_sp2_covert_operations import _covert_state


def _diplomatic_world(
    *,
    human: int = 1,
    relations: list[tuple[int, int, float]] | None = None,
    econ_ranks: list[int] | None = None,
    mil_ranks: list[int] | None = None,
    research_ratios: list[float] | None = None,
    available_money: list[float] | None = None,
) -> object:
    """Build a 3-country diplomatic world with empty sp2_treaties and full foreign grants."""
    state = public_world(TREATY_COMMON_MARKET, human=human)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("economic_rank", econ_ranks or [1, 2, 3]),
        pl.Series("military_rank", mil_ranks or [1, 2, 3]),
        pl.Series("gvt_type", [9, 9, 9]),
        pl.Series("available_money", available_money or [5e9, 5e9, 5e9]),
        pl.Series("budget_expense_ratio_research", research_ratios or [0.1, 0.1, 0.1]),
        pl.Series("budget_revenue_tax", [500e6, 500e6, 500e6]),
        pl.Series("budget_expense_education", [100e6, 100e6, 100e6]),
        pl.Series("population", [10_000_000, 10_000_000, 10_000_000]),
    )
    rel_rows = relations or [(1, 2, 50.0), (1, 3, 50.0), (2, 3, 50.0)]
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [a for a, _, _ in rel_rows],
            "country_b": [b for _, b, _ in rel_rows],
            "relation": [r for _, _, r in rel_rows],
        }
    )
    return state


def _resource_row(
    *,
    overrides: dict[str, float | bool] | None = None,
    default_prod: float = 100.0,
    default_demand: float = 100.0,
    default_tax: float = 0.10,
    default_share: float = 0.01,
) -> dict[str, object]:
    row: dict[str, object] = {}
    for prefix in SP2_RESOURCE_PREFIXES:
        row[f"{prefix}_export_desired"] = default_prod
        row[f"{prefix}_import_desired"] = default_demand
        row[f"{prefix}_taxes"] = default_tax
        row[f"{prefix}_market_share"] = default_share
        row[f"{prefix}_legal"] = True
        row[f"{prefix}_gvt_ctrl"] = False
    if overrides:
        row.update(overrides)
    return row


def _resource_world(
    *,
    c2_rev: float = 500e6,
    c2_exp: float = 100e6,
    c2_cash: float = 10e9,
    c2_gvt: int = 9,
    res_overrides: dict[str, float | bool] | None = None,
):
    state = _diplomatic_world()
    state.globals["sp2_scheduled_countries"] = [(1, 1.0), (2, 1.0), (3, 1.0)]
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("monetary_supply_amount", [10e9, c2_cash, 10e9]),
        pl.Series("available_money", [10e9, c2_cash, 10e9]),
        pl.Series("budget_revenue_tax", [500e6, c2_rev, 500e6]),
        pl.Series("budget_expense_unit_upkeep", [100e6, c2_exp, 100e6]),
        pl.Series("gvt_type", [9, c2_gvt, 9]),
        pl.Series("production_factor", [1.0, 1.0, 1.0]),
        pl.Series("gvt_stability", [0.8, 0.8, 0.8]),
        pl.Series("human_development", [0.8, 0.8, 0.8]),
        pl.Series("infrastructure", [0.8, 0.8, 0.8]),
        pl.Series("telecom_level", [0.8, 0.8, 0.8]),
        pl.Series("inflation_level", [0.02, 0.02, 0.02]),
        pl.Series("interest_level", [0.05, 0.05, 0.05]),
    )
    rows = []
    for cid in (1, 2, 3):
        entry: dict[str, object] = {"id": cid}
        entry.update(_resource_row(overrides=res_overrides if cid == 2 else None))
        rows.append(entry)
    state.tables["sp2_country_resources"] = pl.DataFrame(rows)
    base_vec = [100.0] * len(SP2_RESOURCE_PREFIXES)
    c2_vec = [
        float(rows[1][f"{prefix}_export_desired"]) for prefix in SP2_RESOURCE_PREFIXES
    ]
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [101, 102, 103],
            "country_id": [1, 2, 3],
            "military_owner_id": [1, 2, 3],
            "resource_production": [base_vec, c2_vec, base_vec],
        }
    )
    return state


def _broader_covert_world(
    *,
    relation: float = -82.0,
    at_war: bool = False,
    target_stability: float = 0.65,
    actor_econ_rank: int = 20,
    target_econ_rank: int = 5,
    actor_cash: float = 1e10,
    cell_training: int = TRAINING_RECRUIT,
    cell_assigned: int = 3,
    target_units: list[tuple[int, int, int]] | None = None,
    target_resource_output: float = 500.0,
):
    state = _covert_state()
    principal = "ai_fiscal_2"
    state.globals.update(
        sp2_foreign_management=True,
        sp2_player_id="local",
        sp2_player_country_id=1,
        sp2_controller_countries={"local": 1, principal: 2},
        sp2_controllers={
            principal: {
                "config": {
                    "country_id": 2,
                    "player_id": principal,
                    "objective": "pilot",
                }
            }
        },
        sp2_scheduled_countries=[(2, 1.0)],
        sp2_covert_news=[],
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(True).alias("activated"),
        pl.Series("available_money", [1e10, actor_cash, 1e10]),
        pl.Series("monetary_supply_amount", [1e10, actor_cash, 1e10]),
        pl.Series("gvt_type", [9, 9, 9]),
        pl.Series("gvt_stability", [0.8, 0.8, target_stability]),
        pl.Series("economic_rank", [1, actor_econ_rank, target_econ_rank]),
        pl.Series("production_factor", [1.0, 1.0, 1.0]),
        pl.Series("human_development", [0.8, 0.8, 0.8]),
        pl.Series("infrastructure", [0.8, 0.8, 0.8]),
        pl.Series("telecom_level", [0.8, 0.8, 0.8]),
        pl.Series("inflation_level", [0.02, 0.02, 0.02]),
        pl.Series("interest_level", [0.05, 0.05, 0.05]),
        pl.Series("gdp_value", [1e11, 1e11, 1e11]),
        pl.Series("population", [10_000_000, 10_000_000, 10_000_000]),
        pl.Series("population_15", [2_000_000, 2_000_000, 2_000_000]),
        pl.Series("population_15_65", [7_000_000, 7_000_000, 7_000_000]),
        pl.Series("population_65", [1_000_000, 1_000_000, 1_000_000]),
        pl.Series("personal_income_tax", [0.25, 0.25, 0.25]),
        pl.Series("corruption_level", [0.0, 0.0, 0.0]),
        *[
            pl.Series(
                col,
                [500e6, 500e6, 500e6]
                if col == "budget_revenue_tax"
                else [0.0, 0.0, 0.0],
            )
            for col in REVENUE_COLUMNS
        ],
        *[
            pl.Series(
                col,
                [100e6, 100e6, 100e6]
                if col == "budget_expense_unit_upkeep"
                else [0.0, 0.0, 0.0],
            )
            for col in EXPENSE_COLUMNS
        ],
        *[pl.Series(col, [0.0, 0.0, 0.0]) for col in RATIO_EXPENSE_COLUMNS],
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 1, 2],
            "country_b": [2, 3, 3],
            "relation": [0.0, 0.0, relation],
        }
    )
    state.tables["sp2_country_research"] = pl.DataFrame(
        {
            "id": [1, 2, 3],
            **{
                f"max_{branch}_{metric.lower()}": [2.0, 2.0, 2.5]
                for branch in BRANCHES
                for metric in METRICS
            },
        }
    )
    if at_war:
        state.tables["sp2_wars"] = pl.DataFrame(
            {"attacking_side": [[2]], "defending_side": [[3]]}
        )
    if target_resource_output > 0.0:
        r1 = _resource_row(default_prod=10.0)
        r2 = _resource_row(default_prod=10.0)
        r3 = _resource_row(
            default_prod=0.0,
            overrides={"fossile_fuels_export_desired": target_resource_output},
        )
        state.tables["sp2_country_resources"] = pl.DataFrame(
            [{"id": 1, **r1}, {"id": 2, **r2}, {"id": 3, **r3}]
        )
        vec_default = [10.0] * len(SP2_RESOURCE_PREFIXES)
        vec_r3 = [
            float(r3[f"{prefix}_export_desired"]) for prefix in SP2_RESOURCE_PREFIXES
        ]
        state.tables["sp2_territories"] = pl.DataFrame(
            {
                "id": [101, 102, 103],
                "country_id": [1, 2, 3],
                "military_owner_id": [1, 2, 3],
                "resource_production": [vec_default, vec_default, vec_r3],
            }
        )
    if target_units:
        state.tables["sp2_units"] = pl.DataFrame(
            {
                "owner_id": [owner for owner, _, _ in target_units],
                "design_id": [design for _, design, _ in target_units],
                "qty": [qty for _, _, qty in target_units],
            }
        )
        state.tables["sp2_unit_designs"] = pl.DataFrame(
            {"design_id": [10, 20, 30], "unit_type_id": [1, 2, 3]}
        )
        state.tables["sp2_unit_type_defs"] = pl.DataFrame(
            {"id": [1, 2, 3], "category": [1, 2, 3]}
        )
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {
            "cell_id": [20],
            "owner_id": [2],
            "actual_status": [CELL_STATE_ACTIVE],
            "assigned_country": [cell_assigned],
            "training": [cell_training],
        }
    )
    return state


# ---------------------------------------------------------------------------
# 1. Autonomous Treaty Initiatives & Post-War Annexation
# ---------------------------------------------------------------------------


def test_common_market_creation_ai_to_ai_active_and_player_stays_pending():
    state = _diplomatic_world(relations=[(1, 2, 45.0), (1, 3, 45.0), (2, 3, 45.0)])
    created = review_treaty_initiatives(state)
    assert created >= 1
    cm = state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_COMMON_MARKET
    )
    assert cm.height == 1
    row = cm.row(0, named=True)
    # Country 2 initiates, AI Country 3 joins atomically, Human Country 1 remains pending.
    assert 2 in row["side_a_active"] and 3 in row["side_a_active"]
    assert row["side_a_pending"] == [1]
    assert row["is_active"] is True
    assert row["conditions"][COND_RELATIONS_NOT_AT_WAR] == RELATION_CONDITION_NOT_AT_WAR


def test_research_partnership_tiering_and_rank_proximity():
    state = _diplomatic_world(
        relations=[(1, 2, 5.0), (1, 3, 5.0), (2, 3, 35.0)],
        econ_ranks=[50, 2, 6],
        research_ratios=[0.10, 0.80, 0.78],
    )
    review_treaty_initiatives(state)
    rp = state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_RESEARCH_PARTNERSHIP
    )
    assert rp.height == 1
    row = rp.row(0, named=True)
    assert sorted(row["side_a_active"]) == [2, 3]
    assert row["side_a_pending"] == []
    # 0.80 >= 0.75 -> SDK EConditionStatusResearch::High (3)
    assert row["conditions"][COND_RESEARCH_LEVEL] == 3


def test_weapon_trade_requires_friend_relation_and_military_rank_proximity():
    too_far = _diplomatic_world(
        relations=[(1, 2, 0.0), (1, 3, 0.0), (2, 3, 70.0)],
        mil_ranks=[1, 2, 15],
    )
    review_treaty_initiatives(too_far)
    assert (
        too_far.tables["sp2_treaties"]
        .filter(pl.col("treaty_type") == TREATY_WEAPON_TRADE)
        .is_empty()
    )

    state = _diplomatic_world(
        relations=[(1, 2, 0.0), (1, 3, 0.0), (2, 3, 70.0)],
        mil_ranks=[1, 2, 5],
    )
    review_treaty_initiatives(state)
    wt = state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_WEAPON_TRADE
    )
    assert wt.height == 1
    row = wt.row(0, named=True)
    assert row["is_private"] is True
    assert sorted(row["side_a_active"]) == [2, 3]


def test_economic_embargo_create_join_cap_and_weapon_embargo_exclude_war():
    state = _diplomatic_world(
        human=1,
        relations=[(1, 2, -55.0), (1, 3, -55.0), (2, 3, 50.0)],
        econ_ranks=[3, 1, 5],
    )
    # Country 2 (stronger than 1: rank 1 < 3) creates public embargo on 1;
    # Country 3 (weaker than 1: rank 5 > 3) joins Country 2's public embargo instead of duplicating.
    review_treaty_initiatives(state)
    econ = state.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_ECONOMIC_EMBARGO
    )
    assert econ.height == 1
    row = econ.row(0, named=True)
    assert row["side_b_active"] == [1]
    assert sorted(row["side_a_active"]) == [2, 3]

    # Hated rival (<= -80) triggers Weapon Trade Embargo unless at war.
    hated = _diplomatic_world(
        human=1,
        relations=[(1, 2, -85.0), (1, 3, 0.0), (2, 3, 0.0)],
        econ_ranks=[3, 1, 5],
    )
    review_treaty_initiatives(hated)
    we = hated.tables["sp2_treaties"].filter(
        pl.col("treaty_type") == TREATY_WEAPON_TRADE_EMBARGO
    )
    assert we.height == 1
    assert we.row(0, named=True)["side_a_active"] == [2]
    assert we.row(0, named=True)["side_b_active"] == [1]

    # At war: neither economic nor weapon embargo is created against active enemy.
    at_war = _diplomatic_world(
        human=1,
        relations=[(1, 2, -95.0), (1, 3, 0.0), (2, 3, 0.0)],
        econ_ranks=[3, 1, 5],
    )
    at_war.tables["sp2_wars"] = pl.DataFrame(
        {"attacking_side": [[2]], "defending_side": [[1]]}
    )
    review_treaty_initiatives(at_war)
    embargoes = at_war.tables["sp2_treaties"].filter(
        pl.col("treaty_type").is_in(
            [TREATY_ECONOMIC_EMBARGO, TREATY_WEAPON_TRADE_EMBARGO]
        )
    )
    assert embargoes.is_empty()


def test_post_war_annexation_adjacent_only_and_skips_active_war():
    state = _diplomatic_world(relations=[(1, 2, -30.0), (1, 3, 0.0), (2, 3, 50.0)])
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [10, 11, 20, 30],
            "country_id": [1, 1, 2, 3],
            "military_owner_id": [2, 1, 2, 3],
            "population_15": [100_000, 100_000, 100_000, 100_000],
            "population_15_65": [500_000, 500_000, 500_000, 500_000],
            "population_65": [50_000, 50_000, 50_000, 50_000],
        }
    )
    state.tables["sp2_regions"] = pl.DataFrame(
        {"id": [10, 11, 20, 30], "node_index": [0, 1, 2, 3]}
    )
    # Disconnected occupied region (no adjacency between node 0 and node 2) -> score -2.0 <= 0 -> skipped.
    state.tables["sp2_region_adjacency"] = pl.DataFrame(
        {"source_id": [1], "target_id": [3]}
    )
    review_treaty_initiatives(state)
    assert "sp2_annexations" not in state.tables

    # Adjacent occupied region (region 10/node 0 borders region 20/node 2) -> score +1.0 > 0 -> annexation declared!
    state.tables["sp2_region_adjacency"] = pl.DataFrame(
        {"source_id": [0], "target_id": [2]}
    )
    review_treaty_initiatives(state)
    claims = state.tables["sp2_annexations"]
    assert claims.height == 1
    assert claims.row(0, named=True)["region_id"] == 10
    assert claims.row(0, named=True)["holder_id"] == 2
    assert claims.row(0, named=True)["status"] == "pending"

    # Active war blocks autonomous annexation even when adjacent.
    wartime = _diplomatic_world(relations=[(1, 2, -30.0), (1, 3, 0.0), (2, 3, 50.0)])
    wartime.tables["sp2_territories"] = state.tables["sp2_territories"].clone()
    wartime.tables["sp2_regions"] = state.tables["sp2_regions"].clone()
    wartime.tables["sp2_region_adjacency"] = state.tables[
        "sp2_region_adjacency"
    ].clone()
    wartime.tables["sp2_wars"] = pl.DataFrame(
        {"attacking_side": [[2]], "defending_side": [[1]]}
    )
    review_treaty_initiatives(wartime)
    assert "sp2_annexations" not in wartime.tables


@pytest.mark.parametrize("reason", ["disabled", "paused", "no_player"])
def test_treaty_initiatives_respect_global_guards(reason: str):
    state = _diplomatic_world()
    if reason == "disabled":
        state.globals["sp2_foreign_management"] = False
    elif reason == "paused":
        state.time.is_paused = True
    else:
        del state.globals["sp2_player_country_id"]
    assert review_treaty_initiatives(state) == 0
    assert state.tables["sp2_treaties"].is_empty()


# ---------------------------------------------------------------------------
# 2. Resource Economy AI (Taxes & Production Investment)
# ---------------------------------------------------------------------------


def test_production_increase_deficit_priority_market_share_fallback_and_tiering():
    # Deficit resource selected first, ignoring illegal resource and zero-output resource.
    row = _resource_row(
        overrides={
            "cereals_legal": False,
            "cereals_export_desired": 50.0,
            "cereals_import_desired": 200.0,
            "dairy_export_desired": 0.0,
            "dairy_import_desired": 200.0,
            "fossile_fuels_export_desired": 1e6,
            "fossile_fuels_import_desired": 2e6,
            "wood_paper_market_share": 0.90,
        }
    )
    order = plan_production_increase(
        "ai_fiscal_2", 2, row, cash=10e6, revenue=500e6, expenses=100e6
    )
    assert isinstance(order, ProductionIncreaseAction)
    assert order.resource == "fossile_fuels"
    assert order.percent == 25

    # Tight cash cap forces stepping down from 25% -> 10% -> 5% -> 2%.
    tight = plan_production_increase(
        "ai_fiscal_2", 2, row, cash=200_000.0, revenue=500e6, expenses=100e6
    )
    assert (
        tight is not None and tight.resource == "fossile_fuels" and tight.percent == 5
    )

    # No deficit -> falls back to highest legal market share.
    surplus_row = _resource_row(
        default_prod=200.0,
        default_demand=100.0,
        overrides={"iron_steel_market_share": 0.42},
    )
    fallback = plan_production_increase(
        "ai_fiscal_2", 2, surplus_row, cash=10e6, revenue=500e6, expenses=100e6
    )
    assert fallback is not None and fallback.resource == "iron_steel"

    # Never invests when in debt or deficit.
    assert (
        plan_production_increase(
            "ai_fiscal_2", 2, row, cash=-1.0, revenue=500e6, expenses=100e6
        )
        is None
    )
    assert (
        plan_production_increase(
            "ai_fiscal_2", 2, row, cash=10e6, revenue=100e6, expenses=100e6
        )
        is None
    )


def test_resource_tax_raise_under_deficit_and_lower_under_surplus():
    # Drugs checked last; gvt_ctrl resources skipped; first legal private surplus resource raised by 1.5x.
    row = _resource_row(
        default_prod=100.0,
        default_demand=100.0,
        overrides={
            "cereals_export_desired": 400.0,
            "cereals_import_desired": 100.0,
            "cereals_gvt_ctrl": True,
            "drugs_export_desired": 500.0,
            "drugs_import_desired": 100.0,
            "drugs_taxes": 0.10,
            "fossile_fuels_export_desired": 300.0,
            "fossile_fuels_import_desired": 100.0,
            "fossile_fuels_taxes": 0.20,
        },
    )
    raise_order = plan_resource_tax_adjustment("ai_fiscal_2", 2, row, raise_tax=True)
    assert raise_order is not None
    assert raise_order.changes == (("fossile_fuels_taxes", 0.3),)

    # Deficit resource tax >= 0.02 halved under surplus.
    deficit_row = _resource_row(
        default_prod=100.0,
        default_demand=100.0,
        overrides={
            "iron_steel_export_desired": 50.0,
            "iron_steel_import_desired": 200.0,
            "iron_steel_taxes": 0.12,
        },
    )
    lower_order = plan_resource_tax_adjustment(
        "ai_fiscal_2", 2, deficit_row, raise_tax=False
    )
    assert lower_order is not None
    assert lower_order.changes == (("iron_steel_taxes", 0.06),)


def test_review_resource_economy_executes_and_respects_guards():
    # Surplus -> executes ProductionIncreaseAction on Country 2, never touches Player 1.
    state = _resource_world(
        c2_rev=500e6,
        c2_exp=100e6,
        c2_cash=10e9,
        res_overrides={
            "fossile_fuels_export_desired": 1000.0,
            "fossile_fuels_import_desired": 5000.0,
        },
    )
    before_p1 = state.tables["sp2_countries"]["available_money"][0]
    executed = review_resource_economy(state)
    assert executed >= 1
    assert state.tables["sp2_countries"]["available_money"][0] == before_p1
    assert state.tables["sp2_countries"]["available_money"][1] < 10e9

    # Deficit -> executes ResourcePolicyAction raising tax on first surplus resource.
    deficit_state = _resource_world(
        c2_rev=100e6,
        c2_exp=300e6,
        c2_cash=5e9,
        res_overrides={
            "fossile_fuels_export_desired": 500.0,
            "fossile_fuels_import_desired": 100.0,
            "fossile_fuels_taxes": 0.20,
        },
    )
    assert review_resource_economy(deficit_state) >= 1
    assert deficit_state.tables["sp2_country_resources"]["fossile_fuels_taxes"][
        1
    ] == pytest.approx(0.30)

    # Anarchy, paused, and disabled foreign management produce zero orders.
    anarchy = _resource_world(c2_gvt=1)
    assert all(o.actor_country_id != 2 for o in plan_resource_economy(anarchy))
    anarchy.time.is_paused = True
    assert plan_resource_economy(anarchy) == []
    anarchy.time.is_paused = False
    anarchy.globals["sp2_foreign_management"] = False
    assert plan_resource_economy(anarchy) == []


# ---------------------------------------------------------------------------
# 3. Broader Covert Operations & Cell Lifecycle AI
# ---------------------------------------------------------------------------


def test_wartime_military_sabotage_targets_strongest_unit_category():
    state = _broader_covert_world(
        relation=-95.0,
        at_war=True,
        cell_assigned=2,
        target_units=[(3, 10, 5), (3, 20, 40), (3, 30, 12)],
    )
    roster = state.tables["sp2_covert_cells"].filter(pl.col("owner_id") == 2)
    # Cell starts at home -> deploys to target 3 first.
    deploy = plan_broader_covert_mission(state, "ai_fiscal_2", 2, 3, roster)
    assert deploy is not None and deploy.action_type == "deploy_cell"
    assert deploy.target_country_id == 3

    # Once stationed in target 3 -> prepares Military Sabotage on category 2 (qty=40).
    state.tables["sp2_covert_cells"] = state.tables["sp2_covert_cells"].with_columns(
        pl.lit(3).alias("assigned_country")
    )
    roster = state.tables["sp2_covert_cells"].filter(pl.col("owner_id") == 2)
    prep = plan_broader_covert_mission(state, "ai_fiscal_2", 2, 3, roster)
    assert prep is not None and prep.action_type == "prepare_mission"
    assert prep.mission_type == MISSION_SABOTAGE
    assert prep.mission_complexity == COMPLEXITY_MEDIUM
    assert prep.target_sector == MILITARY
    assert prep.specific_target == 2


def test_deep_hate_civilian_sabotage_and_severe_hate_assassination_terrorism():
    # Deep hate (-82) -> Civilian Sabotage on rival's top resource (fossile_fuels).
    state = _broader_covert_world(relation=-82.0, at_war=False, cell_assigned=3)
    roster = state.tables["sp2_covert_cells"]
    sab = plan_broader_covert_mission(state, "ai_fiscal_2", 2, 3, roster)
    assert sab is not None and sab.mission_type == MISSION_SABOTAGE
    assert sab.target_sector == CIVILIAN
    assert sab.specific_target == SP2_RESOURCE_PREFIXES.index("fossile_fuels")

    # Severe hate (-86) with no resources and stability >= 0.50 -> Assassination.
    assassination_state = _broader_covert_world(
        relation=-86.0,
        target_stability=0.70,
        target_resource_output=0.0,
        cell_assigned=3,
    )
    assass = plan_broader_covert_mission(
        assassination_state,
        "ai_fiscal_2",
        2,
        3,
        assassination_state.tables["sp2_covert_cells"],
    )
    assert assass is not None and assass.mission_type == MISSION_ASSASSINATION

    # Severe hate (-86) with stability < 0.50 -> Terrorism.
    terror_state = _broader_covert_world(
        relation=-86.0,
        target_stability=0.35,
        target_resource_output=0.0,
        cell_assigned=3,
    )
    terror = plan_broader_covert_mission(
        terror_state, "ai_fiscal_2", 2, 3, terror_state.tables["sp2_covert_cells"]
    )
    assert terror is not None and terror.mission_type == MISSION_TERRORISM


def test_extreme_hate_coup_etat_requires_veteran_cell():
    # Recruit cell cannot lead Coup d'Etat; Veteran cell prepares Coup d'Etat (HIGH).
    recruit_state = _broader_covert_world(
        relation=-95.0,
        target_stability=0.20,
        target_resource_output=0.0,
        cell_training=TRAINING_RECRUIT,
        cell_assigned=3,
    )
    recruit_order = plan_broader_covert_mission(
        recruit_state, "ai_fiscal_2", 2, 3, recruit_state.tables["sp2_covert_cells"]
    )
    assert recruit_order is not None and recruit_order.mission_type != MISSION_COUP_ETAT

    vet_state = _broader_covert_world(
        relation=-95.0,
        target_stability=0.20,
        target_resource_output=0.0,
        cell_training=TRAINING_VETERAN,
        cell_assigned=3,
    )
    vet_order = plan_broader_covert_mission(
        vet_state, "ai_fiscal_2", 2, 3, vet_state.tables["sp2_covert_cells"]
    )
    assert vet_order is not None
    assert vet_order.mission_type == MISSION_COUP_ETAT
    assert vet_order.mission_complexity == COMPLEXITY_HIGH


def test_civilian_espionage_against_wealthier_rival():
    state = _broader_covert_world(
        relation=-65.0,
        at_war=False,
        actor_econ_rank=30,
        target_econ_rank=5,
        cell_assigned=3,
    )
    order = plan_broader_covert_mission(
        state, "ai_fiscal_2", 2, 3, state.tables["sp2_covert_cells"]
    )
    assert order is not None
    assert order.mission_type == MISSION_ESPIONAGE
    assert order.target_sector == CIVILIAN
    assert order.specific_target == SP2_RESOURCE_PREFIXES.index("fossile_fuels")


def test_cell_training_and_creation_respect_surplus_and_security_ceiling():
    state = _broader_covert_world(cell_training=TRAINING_RECRUIT, cell_assigned=2)
    roster = state.tables["sp2_covert_cells"]
    train = plan_cell_development(state, "ai_fiscal_2", 2, roster)
    assert (
        train is not None and train.action_type == "train_cell" and train.cell_id == 20
    )

    # Once all existing cells are Elite and security < 0.95 -> recruit a new cell.
    state.tables["sp2_covert_cells"] = state.tables["sp2_covert_cells"].with_columns(
        pl.lit(TRAINING_ELITE).alias("training")
    )
    create = plan_cell_development(
        state, "ai_fiscal_2", 2, state.tables["sp2_covert_cells"]
    )
    assert create is not None and create.action_type == "create_cell"

    # National security >= 0.95 blocks further cell creation (SDK GCreateSpecOpsCells).
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0).alias("population_level")
    )
    state.tables["sp2_covert_cells"] = pl.DataFrame(
        {
            "cell_id": [20, 21, 22],
            "owner_id": [2, 2, 2],
            "actual_status": [CELL_STATE_ACTIVE] * 3,
            "assigned_country": [2, 2, 2],
            "training": [TRAINING_ELITE] * 3,
        }
    )
    assert (
        plan_cell_development(state, "ai_fiscal_2", 2, state.tables["sp2_covert_cells"])
        is None
    )

    # Fiscal deficit blocks both training and creation.
    deficit_state = _broader_covert_world(
        cell_training=TRAINING_RECRUIT, cell_assigned=2
    )
    deficit_state.tables["sp2_countries"] = deficit_state.tables[
        "sp2_countries"
    ].with_columns(pl.Series("budget_revenue_tax", [500e6, 50e6, 500e6]))
    assert (
        plan_cell_development(
            deficit_state, "ai_fiscal_2", 2, deficit_state.tables["sp2_covert_cells"]
        )
        is None
    )


def test_covert_system_executes_training_and_creation_deterministically():
    def _run_once():
        state = _broader_covert_world(
            relation=-20.0, cell_training=TRAINING_RECRUIT, cell_assigned=2
        )
        system = SP2CovertSystem(covert_seed=77)
        state.time.total_minutes = 1440
        state.globals["sp2_game_time_days"] = 1.0
        system.update(state, 1.0)
        # Day 1 should begin training cell 20 (CELL_STATE_TRAINING).
        status_day1 = state.tables["sp2_covert_cells"]["actual_status"].to_list()
        # Once Elite and idle, day 200 should recruit a second cell (CELL_STATE_IN_CREATION).
        state.tables["sp2_covert_cells"] = state.tables[
            "sp2_covert_cells"
        ].with_columns(
            pl.lit(CELL_STATE_ACTIVE).alias("actual_status"),
            pl.lit(TRAINING_ELITE).alias("training"),
        )
        state.time.total_minutes = 1440 * 200
        state.globals["sp2_game_time_days"] = 200.0
        system.update(state, 1.0)
        return (
            status_day1,
            state.tables["sp2_covert_cells"].sort("cell_id").to_dicts(),
            system.total_covert_actions,
        )

    s1_a, cells_a, count_a = _run_once()
    s1_b, cells_b, count_b = _run_once()
    assert s1_a == [CELL_STATE_TRAINING]
    assert len(cells_a) == 2
    assert any(c["actual_status"] == CELL_STATE_IN_CREATION for c in cells_a)
    assert count_a == 2
    assert (s1_a, cells_a, count_a) == (s1_b, cells_b, count_b)


def test_block7_combined_review_is_deterministic():
    def _run():
        state = _resource_world(
            c2_rev=500e6,
            c2_exp=100e6,
            c2_cash=10e9,
            res_overrides={
                "fossile_fuels_export_desired": 1000.0,
                "fossile_fuels_import_desired": 5000.0,
            },
        )
        state.time.total_minutes = PARTNERSHIP_INTERVAL
        t_count = review_treaty_initiatives(state)
        r_count = review_resource_economy(state)
        return (
            t_count,
            r_count,
            state.tables["sp2_treaties"].sort("treaty_id").to_dicts(),
            state.tables["sp2_countries"].sort("id").to_dicts(),
        )

    assert _run() == _run()
