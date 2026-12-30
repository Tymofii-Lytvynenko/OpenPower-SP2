"""Tests for Block 3: ChangeGovernmentType, election override, CoupEtat, Bankruptcy, Conquest, Game_Over_Window."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.conquest import evaluate_conquests
from sp2.game_over_panel import GameOverModal
from sp2.government_change import (
    GVT_COMMUNIST,
    GVT_MILITARY_DICTATORSHIP,
    GVT_MONARCHY,
    GVT_THEOCRACY,
    RELATION_BONUS_COUP_ETAT,
    ConstitutionalAction,
    execute_constitutional,
    relation_between_government_type,
)
from sp2.sovereign_bankruptcy import (
    BANKRUPT_INFLATION,
    BANKRUPT_INTEREST,
    BANKRUPT_PERSONAL_TAX,
    BANKRUPT_PROGRAM_RATIO,
    bankrupt_country,
    review_economic_failure,
    verify_economic_failure,
)
from sp2.systems.region_control import change_control
from sp2.systems.sp2_covert import (
    CELL_STATE_READY_TO_EXECUTE,
    COMPLEXITY_LOW,
    MISSION_COUP_ETAT,
    TRAINING_ELITE,
    SP2CovertAction,
    execute_covert_action,
)
from sp2.systems.sp2_deployment import RESERVE
from sp2.systems.sp2_diplomacy import TREATY_ECONOMIC_AID
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_politics_system import (
    GVT_MULTI_PARTY_DEMOCRACY,
    GVT_SINGLE_PARTY_DEMOCRACY,
)
from sp2.systems.sp2_random_events import SeededRandomSource
from src.shared.state import GameState
from src.shared.ui_sdk import UIFeature
from src.shared.ui_testing import (
    HUD_SURFACE,
    CrawlContext,
    HeadlessUICrawler,
    validate_slot_accesses,
)


def _political_world() -> GameState:
    state = GameState(
        globals={
            "sp2_player_id": "owner",
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"owner": 1},
            "sp2_game_time_days": 10.0,
            "sp2_scheduled_countries": [(1, 10.0), (2, 10.0)],
        },
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "name": ["Alpha", "Beta"],
                    "code": ["ALP", "BET"],
                    "activated": [True, True],
                    "gvt_type": [
                        GVT_MULTI_PARTY_DEMOCRACY,
                        GVT_MULTI_PARTY_DEMOCRACY,
                    ],
                    "gvt_stability": [0.80, 0.75],
                    "gvt_approval": [0.60, 0.60],
                    "martial_law": [False, False],
                    "next_election": [100.0, 100.0],
                    "available_money": [500e6, 500e6],
                    "gdp_value": [10e9, 10e9],
                    "human_development": [0.8, 0.8],
                    "personal_income_tax": [0.25, 0.25],
                    "inflation_level": [0.05, 0.05],
                    "interest_level": [0.08, 0.08],
                    "budget_revenue_trade": [0.0, 0.0],
                    "budget_revenue_imf": [0.0, 0.0],
                    "budget_revenue_tourism": [0.0, 0.0],
                    "budget_expense_debt": [0.0, 0.0],
                    "budget_expense_ratio_education": [0.6, 0.6],
                    "budget_expense_ratio_environment": [0.5, 0.5],
                    "budget_expense_ratio_government": [0.5, 0.5],
                    "budget_expense_ratio_healthcare": [0.6, 0.6],
                    "budget_expense_ratio_imf": [0.4, 0.4],
                    "budget_expense_ratio_infrastructure": [0.5, 0.5],
                    "budget_expense_ratio_propaganda": [0.5, 0.5],
                    "budget_expense_ratio_research": [0.5, 0.5],
                    "budget_expense_ratio_telecom": [0.5, 0.5],
                    "budget_expense_ratio_tourism": [0.5, 0.5],
                    "population": [1_000_000, 1_000_000],
                    "national_security": [0.1, 0.1],
                    "budget_expense_security": [0.0, 0.0],
                }
            ),
            "sp2_parties": pl.DataFrame(
                {
                    "party_id": [1, 2, 3, 11, 12],
                    "country_id": [1, 1, 1, 2, 2],
                    "gvt_type": [
                        GVT_MULTI_PARTY_DEMOCRACY,
                        GVT_MULTI_PARTY_DEMOCRACY,
                        GVT_COMMUNIST,
                        GVT_MULTI_PARTY_DEMOCRACY,
                        GVT_MULTI_PARTY_DEMOCRACY,
                    ],
                    "status": [1, 1, 1, 1, 1],
                    "in_power": [True, False, False, True, False],
                    "percentage": [0.40, 0.45, 0.15, 0.35, 0.65],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1],
                    "country_b": [2],
                    "relation": [10.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [101, 102, 201],
                    "country_id": [1, 1, 2],
                    "military_owner_id": [1, 1, 2],
                    "population_15": [200_000, 50_000, 200_000],
                    "population_15_65": [500_000, 100_000, 500_000],
                    "population_65": [100_000, 50_000, 100_000],
                    "resource_production": [
                        [100.0] * len(SP2_RESOURCE_PREFIXES),
                        [100.0] * len(SP2_RESOURCE_PREFIXES),
                        [100.0] * len(SP2_RESOURCE_PREFIXES),
                    ],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1, 2],
                    "unit_type_id": [1, 2],
                    "cost": [1_000.0, 500_000.0],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [1, 2, 10],
                    "owner_id": [1, 2, 1],
                    "region_id": [0, 0, 101],
                    "longitude": [0.0, 0.0, 10.0],
                    "latitude": [0.0, 0.0, 10.0],
                    "status": [RESERVE, RESERVE, 1],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2],
                    "owner_id": [1, 1],
                    "group_id": [10, 10],
                    "design_id": [1, 2],
                    "qty": [100, 5],
                    "training": [1, 1],
                }
            ),
            "sp2_missiles": pl.DataFrame(
                {
                    "missile_id": [1],
                    "country_id": [1],
                    "design_id": [2],
                    "quantity": [10],
                }
            ),
            "sp2_covert_cells": pl.DataFrame(
                {
                    "cell_id": [500],
                    "name": ["Cell A"],
                    "owner_id": [1],
                    "assigned_country": [2],
                    "actual_status": [CELL_STATE_READY_TO_EXECUTE],
                    "training": [TRAINING_ELITE],
                    "target_training": [TRAINING_ELITE],
                    "mission_type": [MISSION_COUP_ETAT],
                    "mission_complexity": [COMPLEXITY_LOW],
                    "target_sector": [0],
                    "specific_target": [-1],
                    "country_frame": [0],
                    "state_days_remaining": [0.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [7],
                    "treaty_type": [TREATY_ECONOMIC_AID],
                    "is_active": [True],
                    "side_a_active": [[1]],
                    "side_b_active": [[2]],
                    "country_costs": [[50e6, 0.0]],
                }
            ),
            "sp2_production_queue": pl.DataFrame(
                {
                    "request_id": [1],
                    "builder_country_id": [1],
                    "destination_country_id": [1],
                    "design_id": [2],
                    "qty": [3],
                }
            ),
        },
    )
    state.time.is_paused = False
    return state


def test_constitutional_regime_change_and_rejections() -> None:
    state = _political_world()
    # Reject invalid / unauthorized requests first (exercises audit rejection path).
    assert not execute_constitutional(
        state, ConstitutionalAction("wrong", 1, gvt_type=GVT_COMMUNIST)
    ).accepted
    assert not execute_constitutional(
        state, ConstitutionalAction("owner", 1, gvt_type=99)
    ).accepted
    assert not execute_constitutional(state, ConstitutionalAction("owner", 1)).accepted
    assert not execute_constitutional(
        state,
        ConstitutionalAction("owner", 1, gvt_type=GVT_MONARCHY, override_election=True),
    ).accepted

    # Accepted regime transition: MultiPartyDemocracy (9) -> Communist (7).
    res = execute_constitutional(
        state, ConstitutionalAction("owner", 1, gvt_type=GVT_COMMUNIST)
    )
    assert res.accepted
    c1 = state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    assert c1["gvt_type"] == GVT_COMMUNIST
    assert c1["gvt_stability"] == pytest.approx(0.60, abs=1e-5)

    # Party 3 (Communist) becomes ruling & legal; others become illegal.
    p = state.tables["sp2_parties"].filter(pl.col("country_id") == 1)
    assert p.filter(pl.col("party_id") == 3)["in_power"].item() is True
    assert p.filter(pl.col("party_id") == 1)["status"].item() == 2

    # Relations shifted by (rel(9, 7) - rel(9, 9)) = (-20 - 10) = -30 -> 10 + (-30) = -20.
    expected_delta = relation_between_government_type(
        GVT_MULTI_PARTY_DEMOCRACY, GVT_COMMUNIST
    ) - relation_between_government_type(
        GVT_MULTI_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY
    )
    assert state.tables["sp2_relations"]["relation"].item() == pytest.approx(
        10.0 + expected_delta
    )


def test_election_override_and_single_party_downgrade() -> None:
    state = _political_world()
    # Early election picks higher-share legal democratic party (party 2: 45% > party 1: 40%).
    res = execute_constitutional(
        state, ConstitutionalAction("owner", 1, override_election=True)
    )
    assert res.accepted
    p = state.tables["sp2_parties"].filter(pl.col("country_id") == 1)
    assert p.filter(pl.col("party_id") == 2)["in_power"].item() is True
    assert state.tables["sp2_countries"].filter(pl.col("id") == 1)[
        "gvt_stability"
    ].item() == pytest.approx(0.75, abs=1e-5)

    # Non-democracy cannot override elections.
    assert execute_constitutional(
        state, ConstitutionalAction("owner", 1, gvt_type=GVT_THEOCRACY)
    ).accepted
    assert not execute_constitutional(
        state, ConstitutionalAction("owner", 1, override_election=True)
    ).accepted

    # Country with only 1 democratic party downgrades 9 -> 8 (SinglePartyDemocracy).
    state.tables["sp2_parties"] = state.tables["sp2_parties"].filter(
        pl.col("party_id") != 2
    )
    assert execute_constitutional(
        state, ConstitutionalAction("owner", 1, gvt_type=GVT_MULTI_PARTY_DEMOCRACY)
    ).accepted
    assert (
        state.tables["sp2_countries"].filter(pl.col("id") == 1)["gvt_type"].item()
        == GVT_SINGLE_PARTY_DEMOCRACY
    )


def test_coup_etat_swaps_ruling_party_and_adds_relation_bonus() -> None:
    state = _political_world()

    # Use a deterministic RNG that forces success (< 0.80) and non-identification.
    class _FixedRng(SeededRandomSource):
        def __init__(self) -> None:
            super().__init__(1)
            self._rolls = iter([0.01, 0.99])

        def uniform_unit(self) -> float:
            return next(self._rolls, 0.5)

    res = execute_covert_action(
        state,
        SP2CovertAction("owner", "execute_mission", 1, cell_id=500),
        rng=_FixedRng(),
    )
    assert res.accepted
    # Party 12 (65% opposition in country 2) replaced Party 11 (35% incumbent).
    p2 = state.tables["sp2_parties"].filter(pl.col("country_id") == 2)
    assert p2.filter(pl.col("party_id") == 12)["in_power"].item() is True
    assert p2.filter(pl.col("party_id") == 11)["in_power"].item() is False
    # Relation boosted by +50.0 (10.0 -> 60.0).
    assert state.tables["sp2_relations"]["relation"].item() == pytest.approx(
        10.0 + RELATION_BONUS_COUP_ETAT
    )


def test_sovereign_bankruptcy_applies_all_sdk_consequences() -> None:
    state = _political_world()
    # Revenues = 10e9 * 0.8 * 0.25 / 4 = 500M. Debt expense 600M triggers human failure.
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.when(pl.col("id") == 1)
        .then(600e6)
        .otherwise(0.0)
        .alias("budget_expense_debt"),
        pl.when(pl.col("id") == 1).then(-6e9).otherwise(500e6).alias("available_money"),
    )
    assert verify_economic_failure(state, 1, is_human=True)
    # AI gets 10x debt tolerance (600M / 10 = 60M < 500M).
    assert not verify_economic_failure(state, 1, is_human=False)

    bankrupted = review_economic_failure(state)
    assert bankrupted == [1]

    c1 = state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    assert c1["budget_expense_ratio_education"] == pytest.approx(BANKRUPT_PROGRAM_RATIO)
    assert c1["budget_expense_ratio_imf"] == 0.0
    assert c1["budget_expense_ratio_research"] == 0.0
    assert c1["personal_income_tax"] == pytest.approx(BANKRUPT_PERSONAL_TAX)
    assert c1["inflation_level"] == pytest.approx(BANKRUPT_INFLATION)
    assert c1["interest_level"] == pytest.approx(BANKRUPT_INTEREST)
    assert c1["available_money"] == 0.0
    # Non-infantry unit 2 disbanded; infantry unit 1 preserved.
    assert state.tables["sp2_units"]["unit_id"].to_list() == [1]
    # Covert cells owned by 1 cleared; production queue cleared; donor aid exited.
    assert state.tables["sp2_covert_cells"].is_empty()
    assert state.tables["sp2_production_queue"].is_empty()
    assert state.tables["sp2_treaties"]["is_active"].item() is False
    # Regional production scaled: cereals (idx 0) -> 50.0, drugs (idx 5) -> 20.0, electricity (idx 6) -> 10.0.
    r101 = (
        state.tables["sp2_territories"]
        .filter(pl.col("id") == 101)["resource_production"]
        .to_list()[0]
    )
    assert r101[0] == pytest.approx(50.0)
    assert r101[5] == pytest.approx(20.0)
    assert r101[6] == pytest.approx(10.0)
    # Human player receives Game Over notification payload.
    assert state.globals["sp2_game_over"]["reason"] == "economic_failure"
    assert not bankrupt_country(state, 999)


def test_complete_conquest_cascades_remaining_regions_and_clears_missiles() -> None:
    state = _political_world()
    # Eliminate country 1's deployed group so only reserve group 1 remains.
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].filter(
        pl.col("group_id") != 10
    )
    state.tables["sp2_units"] = state.tables["sp2_units"].clear()
    # Capture region 101 (800k / 1M = 80% of country 1's population).
    change_control(state, [(101, 2)])
    # Region 102 (remaining 20%) automatically cascades to conqueror 2.
    mils = dict(
        state.tables["sp2_territories"].select("id", "military_owner_id").iter_rows()
    )
    assert mils[101] == 2 and mils[102] == 2
    assert state.tables["sp2_missiles"].is_empty()
    assert state.globals["sp2_game_over"]["reason"] == "conquered"
    assert state.globals["sp2_game_over"]["conqueror_id"] == 2
    assert evaluate_conquests(state, {}, []) == []


def test_game_over_modal_renders_valid_template_and_triggers_main_menu() -> None:
    state = _political_world()
    state.globals["sp2_game_over"] = {
        "reason": "conquered",
        "country_id": 1,
        "conqueror_id": 2,
        "day": 42.0,
    }
    crawler = HeadlessUICrawler.from_factory(
        lambda: (UIFeature("test.game_over", hud=GameOverModal().render),)
    )
    ctx = CrawlContext(player_id="owner", target_tag="1", is_own_country=True)
    discovery = crawler.discover_surface(HUD_SURFACE, state, context=ctx)
    controls = {c.test_id: c for c in discovery.controls}
    assert "game_over.main_menu" in controls
    assert "game_over.dismiss" in controls

    probe = crawler.probe_control(
        HUD_SURFACE, controls["game_over.main_menu"], state, context=ctx
    )
    assert probe.effects.returned_to_menu is True

    # Verify slot usage against synthetic Game_Over_Window layout contract.
    errors = validate_slot_accesses(
        discovery.slot_accesses,
        {
            "Game_Over_Window": {
                "components": [
                    {"path": f"Game_Over_Window/{slot}"}
                    for slot in (
                        "frmTitle/lblTitle",
                        "frmTitle/btnExit",
                        "frmInner",
                        "frmInner/frmText",
                        "frmInner/frmText/txtText",
                        "frmInner/frmObjectives",
                        "frmInner/frmObjectives/lblTitle",
                        "frmInner/frmObjectives/lstObjectives",
                        "frmInner/btnMainMenu",
                    )
                ]
            }
        },
    )
    assert errors == ()
