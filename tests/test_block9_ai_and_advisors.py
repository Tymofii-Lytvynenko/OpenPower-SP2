"""Block 9 tests: nuclear AI, domestic politics/pressure/buyback AI, and player advisors."""

from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.advisors import (
    PLANS_KEY,
    SETTINGS_KEY,
    AdvisorPlanDecisionAction,
    AdvisorSettingsAction,
    current_advisor_settings,
    execute_advisor_plan_decision,
    execute_advisor_settings,
    pending_advisor_plans,
    review_player_advisors,
)
from sp2.domestic_ai import (
    plan_border_policy,
    plan_civil_liberties,
    plan_diplomatic_pressure,
    plan_martial_law,
    plan_region_buyback,
    review_domestic_ai,
)
from sp2.nuclear_ai import review_nuclear_ai, review_nuclear_retaliation
from sp2.service_panels import AdvisorSettingsPanel
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_FREE_REGION,
    TREATY_WAR,
)
from sp2.systems.sp2_military_status import STATUS_PARKED, STATUS_READY
from src.shared.state import GameState
from src.shared.ui_sdk import Commands, Frame, LayoutSlots, Widgets

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _ai_grants(countries: list[int], *, player: int = 1) -> dict[str, object]:
    grants: dict[str, int] = {"p1": player}
    controllers: dict[str, dict[str, object]] = {}
    for cid in countries:
        if cid == player:
            continue
        principal = f"ai_fiscal_{cid}"
        grants[principal] = cid
        controllers[principal] = {
            "config": {
                "player_id": principal,
                "country_id": cid,
                "objective": "pilot",
            }
        }
    return {
        "sp2_player_id": "p1",
        "sp2_player_country_id": player,
        "sp2_foreign_management": True,
        "sp2_controller_countries": grants,
        "sp2_controllers": controllers,
        "sp2_game_time_days": 10.0,
        "sp2_ai_aggressiveness": 0.8,
    }


def _nuclear_world(
    *,
    rel_1_2: float = -80.0,
    rel_2_3: float = 70.0,
    rel_1_3: float = -60.0,
    ally_2_3: bool = True,
    with_incoming: bool = True,
    occ_2_by_1: bool = False,
) -> GameState:
    treaty_rows = (
        [
            {
                "treaty_id": 10,
                "name": "Alliance",
                "treaty_type": TREATY_ALLIANCE,
                "is_active": True,
                "is_private": False,
                "side_a_active": [2, 3],
                "side_b_active": [],
                "side_a_suspended": [],
                "side_b_suspended": [],
                "side_a_originals": [2, 3],
                "side_b_originals": [],
                "pressure_members": [],
                "conditions": [],
                "eligible_countries": [],
                "cost_country_ids": [],
                "country_costs": [],
            }
        ]
        if ally_2_3
        else []
    )
    nuke_rows = (
        [
            {
                "missile_id": 900,
                "attacker_country_id": 1,
                "target_country_id": 2,
                "target_region_id": 20,
                "qty": 1,
                "launch_day": 10.0,
                "hit_day": 11.5,
                "amds_launched_mask": 0,
                "interception_day": 0.0,
            }
        ]
        if with_incoming
        else []
    )
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True, True, True],
                    "gvt_type": [9, 9, 9],
                    "available_money": [60e9, 60e9, 60e9],
                    "nuclear_ready": [1.0, 1.0, 1.0],
                    "amds_level": [0.0, 0.0, 0.0],
                    "military_strength": [100e9, 100e9, 100e9],
                    "military_rank": [1, 2, 3],
                    "gvt_approval": [0.7, 0.7, 0.7],
                    "gvt_stability": [0.7, 0.7, 0.7],
                    "human_development": [0.8, 0.8, 0.8],
                    "budget_expense_unit_upkeep": [1e9, 1e9, 1e9],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20, 30],
                    "country_id": [1, 2, 3],
                    "military_owner_id": [1, 1 if occ_2_by_1 else 2, 3],
                    "original_owner_id": [1, 2, 3],
                    "population_15": [100_000, 100_000, 100_000],
                    "population_15_65": [500_000, 500_000, 500_000],
                    "population_65": [100_000, 100_000, 100_000],
                    "infrastructure": [0.8, 0.8, 0.8],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [20],
                    "name": ["ICBM"],
                    "designer_id": [1],
                    "unit_type": [20],
                    "display_type_id": [20],
                    "unit_type_id": [20],
                    "cost": [50_000_000.0],
                    "speed_and_maneuverability": [1],
                    "sensors": [1],
                    "gun_range": [1],
                    "gun_precision": [1],
                    "gun_damage": [1],
                    "missile_payload": [5],
                    "missile_range": [10],
                    "missile_precision": [5],
                    "missile_damage": [10],
                    "stealth": [1],
                    "countermeasures": [1],
                    "armor": [1],
                }
            ),
            "sp2_missiles": pl.DataFrame(
                {
                    "missile_id": [101, 201, 301],
                    "design_id": [20, 20, 20],
                    "country_id": [1, 2, 3],
                    "quantity": [10, 10, 10],
                    "from_sub": [False, False, False],
                    "sub_id": [0, 0, 0],
                }
            ),
            "sp2_launched_nukes": pl.DataFrame(
                nuke_rows,
                schema={
                    "missile_id": pl.Int64,
                    "attacker_country_id": pl.Int64,
                    "target_country_id": pl.Int64,
                    "target_region_id": pl.Int64,
                    "qty": pl.Int64,
                    "launch_day": pl.Float64,
                    "hit_day": pl.Float64,
                    "amds_launched_mask": pl.Int64,
                    "interception_day": pl.Float64,
                },
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [rel_1_2, rel_1_3, rel_2_3],
                    "history_modifier": [0.0, 0.0, 0.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                treaty_rows,
                schema={
                    "treaty_id": pl.Int64,
                    "name": pl.Utf8,
                    "treaty_type": pl.Int64,
                    "is_active": pl.Boolean,
                    "is_private": pl.Boolean,
                    "side_a_active": pl.List(pl.Int64),
                    "side_b_active": pl.List(pl.Int64),
                    "side_a_suspended": pl.List(pl.Int64),
                    "side_b_suspended": pl.List(pl.Int64),
                    "side_a_originals": pl.List(pl.Int64),
                    "side_b_originals": pl.List(pl.Int64),
                    "pressure_members": pl.List(pl.Int64),
                    "conditions": pl.List(pl.Int64),
                    "eligible_countries": pl.List(pl.Int64),
                    "cost_country_ids": pl.List(pl.Int64),
                    "country_costs": pl.List(pl.Float64),
                },
            ),
            "sp2_wars": pl.DataFrame(
                [
                    {
                        "war_id": 1,
                        "declared_minute": 0,
                        "master_attacking": 1,
                        "master_defending": 2,
                        "attacker_wants_peace": False,
                        "defender_wants_peace": False,
                        "attacking_side": [1],
                        "defending_side": [2],
                        "is_active": True,
                    }
                ],
                schema={
                    "war_id": pl.Int64,
                    "declared_minute": pl.Int64,
                    "master_attacking": pl.Int64,
                    "master_defending": pl.Int64,
                    "attacker_wants_peace": pl.Boolean,
                    "defender_wants_peace": pl.Boolean,
                    "attacking_side": pl.List(pl.Int64),
                    "defending_side": pl.List(pl.Int64),
                    "is_active": pl.Boolean,
                },
            ),
        },
        globals=_ai_grants([1, 2, 3]),
    )


# ---------------------------------------------------------------------------
# 1. Nuclear AI (Retaliation, Ally Response, Existential Escalation, AMDS)
# ---------------------------------------------------------------------------


def test_nuclear_retaliation_direct_and_ally_and_no_infinite_loop() -> None:
    state = _nuclear_world(rel_2_3=70.0, ally_2_3=True, with_incoming=True)
    sent = review_nuclear_retaliation(state)
    assert sent >= 2
    launched = state.tables["sp2_launched_nukes"]
    # Both target (2) and loyal ally (3) retaliated against attacker (1).
    attackers = set(
        launched.filter(pl.col("target_country_id") == 1)[
            "attacker_country_id"
        ].to_list()
    )
    assert {2, 3} <= attackers
    # Second review on the same state must not recurse infinitely.
    assert review_nuclear_retaliation(state) == 0


def test_nuclear_ally_abandons_hated_target_instead_of_retaliating() -> None:
    state = _nuclear_world(rel_2_3=-60.0, ally_2_3=True, with_incoming=True)
    review_nuclear_retaliation(state)
    # Country 3 hates Country 2 (<= -50), so it leaves the alliance instead of nuking 1.
    launched = state.tables["sp2_launched_nukes"]
    assert launched.filter(pl.col("attacker_country_id") == 3).is_empty()
    treaty = state.tables["sp2_treaties"].row(0, named=True)
    assert 3 not in (treaty["side_a_active"] or [])


def test_nuclear_existential_escalation_and_amds_research() -> None:
    # Country 2 has 100% of home territory occupied by hated enemy 1, starts AMDS first,
    # then when AMDS already active escalates with 10% tactical nuke salvo.
    state = _nuclear_world(ally_2_3=False, with_incoming=False, occ_2_by_1=True)
    actions1 = review_nuclear_ai(state)
    assert actions1 >= 1
    assert (
        float(
            state.tables["sp2_countries"].filter(pl.col("id") == 2)["amds_level"].item()
        )
        > 0.0
    )

    # Now with AMDS already active and cooldown elapsed, existential occupation triggers tactical strike.
    state.globals["sp2_game_time_days"] = 50.0
    actions2 = review_nuclear_ai(state)
    assert actions2 >= 1
    assert (
        state.tables["sp2_launched_nukes"]
        .filter(
            (pl.col("attacker_country_id") == 2) & (pl.col("target_country_id") == 1)
        )
        .height
        >= 1
    )


# ---------------------------------------------------------------------------
# 2. Domestic Politics, Borders, Diplomatic Pressure & Region Buyback AI
# ---------------------------------------------------------------------------


def test_domestic_ai_planners_cover_martial_law_borders_liberties_pressure_buyback() -> (
    None
):
    # Martial law crisis vs recovery
    crisis = {"martial_law": False, "gvt_stability": 0.25, "gvt_approval": 0.30}
    assert plan_martial_law("ai", 2, crisis) == pytest.approx(
        plan_martial_law("ai", 2, crisis)
    )
    ml_on = plan_martial_law("ai", 2, crisis)
    assert ml_on is not None and ml_on.field == "martial_law" and ml_on.value is True
    ml_off = plan_martial_law(
        "ai", 2, {"martial_law": True, "gvt_stability": 0.70, "gvt_approval": 0.60}
    )
    assert ml_off is not None and ml_off.value is False

    # Borders: close emigration under high outflow + low stability
    b_emig = plan_border_policy(
        "ai",
        2,
        {"emigration_closed": False, "emigration_level": 0.06, "gvt_stability": 0.40},
    )
    assert (
        b_emig is not None
        and b_emig.field == "emigration_closed"
        and b_emig.value is True
    )
    # Borders: close immigration under high inflow + high unemployment
    b_immig = plan_border_policy(
        "ai",
        2,
        {
            "emigration_closed": False,
            "emigration_level": 0.0,
            "immigration_closed": False,
            "immigration_level": 0.08,
            "pop_15_65_unemployed": 0.30,
            "gvt_stability": 0.60,
        },
    )
    assert (
        b_immig is not None
        and b_immig.field == "immigration_closed"
        and b_immig.value is True
    )

    # Civil liberties: democracy restores freedom_of_speech
    lib = plan_civil_liberties(
        "ai",
        2,
        {
            "gvt_type": 9,
            "gvt_stability": 0.75,
            "gvt_approval": 0.40,
            "freedom_of_speech": False,
        },
    )
    assert lib is not None and lib.field == "freedom_of_speech" and lib.value is True

    # Diplomatic pressure on pending War & Free Region treaties
    treaties = pl.DataFrame(
        {
            "treaty_id": [5, 6],
            "treaty_type": [TREATY_WAR, TREATY_FREE_REGION],
            "is_active": [False, False],
            "is_private": [False, False],
            "side_a_active": [[1], [1]],
            "side_b_active": [[3], [3]],
            "pressure_members": [[], []],
        }
    )
    p_war = plan_diplomatic_pressure("ai", 2, treaties, {(2, 3): -40.0, (2, 1): 10.0})
    assert (
        p_war is not None
        and p_war.action_type == "sponsor_treaty"
        and p_war.treaty_id == 5
    )
    p_fr = plan_diplomatic_pressure("ai", 2, treaties, {(2, 1): 50.0, (2, 3): 50.0})
    assert p_fr is not None and p_fr.treaty_id == 6

    # Peaceful buyback of a lost core region held by a friendly nation
    territories = pl.DataFrame(
        {
            "id": [20],
            "country_id": [3],
            "military_owner_id": [3],
            "original_owner_id": [2],
        }
    )
    offer = plan_region_buyback(
        "ai", 2, 1_000_000_000.0, territories, {(2, 3): 25.0}, set()
    )
    assert offer is not None
    assert offer.action_type == "propose_trade"
    assert offer.target_country_id == 3
    assert offer.request_regions == (20,)
    assert offer.give_cash > 0.0


def test_review_domestic_ai_executes_opt_in_and_respects_cooldown() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "gvt_type": [9, 9],
                    "martial_law": [False, False],
                    "gvt_stability": [0.80, 0.25],
                    "gvt_approval": [0.80, 0.30],
                    "available_money": [1e9, 1e9],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [5],
                    "name": ["Pending War"],
                    "treaty_type": [TREATY_WAR],
                    "is_active": [False],
                    "is_private": [False],
                    "side_a_active": [[1]],
                    "side_b_active": [[3]],
                    "side_a_suspended": [[]],
                    "side_b_suspended": [[]],
                    "side_a_originals": [[1]],
                    "side_b_originals": [[3]],
                    "pressure_members": [[]],
                    "conditions": [[]],
                    "eligible_countries": [[]],
                    "cost_country_ids": [[]],
                    "country_costs": [[]],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 2],
                    "country_b": [2, 3],
                    "relation": [10.0, -40.0],
                    "history_modifier": [0.0, 0.0],
                }
            ),
        },
        globals=_ai_grants([1, 2]),
    )
    applied = review_domestic_ai(state)
    assert applied >= 2
    assert (
        bool(
            state.tables["sp2_countries"]
            .filter(pl.col("id") == 2)["martial_law"]
            .item()
        )
        is True
    )
    assert 2 in state.tables["sp2_treaties"].row(0, named=True)["pressure_members"]
    # Cooldown prevents immediate re-run on the same minute.
    assert review_domestic_ai(state) == 0


# ---------------------------------------------------------------------------
# 3. Player Advisors (Authoritative Actions, Automation, Confirmation & UI)
# ---------------------------------------------------------------------------


def _advisor_world() -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1],
                    "activated": [True],
                    "gvt_type": [9],
                    "martial_law": [False],
                    "gvt_stability": [0.25],
                    "gvt_approval": [0.30],
                    "personal_income_tax": [0.25],
                    "budget_revenues": [1_000_000_000.0],
                    "budget_expenses": [1_300_000_000.0],
                    "budget_expense_unit_upkeep": [600_000_000.0],
                    "gdp_value": [10_000_000_000.0],
                    "human_development": [0.80],
                    "budget_revenue_tax": [500_000_000.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [100],
                    "country_id": [1],
                    "military_owner_id": [1],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [10],
                    "owner_id": [1],
                    "status": [STATUS_READY],
                    "region_id": [100],
                    "longitude": [0.0],
                    "latitude": [0.0],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [100],
                    "group_id": [10],
                    "owner_id": [1],
                    "design_id": [1],
                    "qty": [10],
                    "training": [1],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [1],
                    "cost": [5000.0],
                    "unit_type_id": [1],
                }
            ),
        },
        globals={
            "sp2_player_id": "p1",
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"p1": 1},
        },
    )


def test_advisor_settings_and_plan_decision_accepted_and_rejected() -> None:
    state = _advisor_world()
    # Default manual mode is a no-op.
    assert current_advisor_settings(state.globals) == {
        "politics": "manual",
        "military": "manual",
        "economy": "manual",
    }
    assert review_player_advisors(state) == 0

    # Accepted settings update -> confirmation mode on all 3 domains.
    ok = execute_advisor_settings(
        state,
        AdvisorSettingsAction("p1", 1, "confirmation", "confirmation", "confirmation"),
    )
    assert ok.accepted
    assert state.globals[SETTINGS_KEY] == {
        "politics": "confirmation",
        "military": "confirmation",
        "economy": "confirmation",
    }

    # Rejected settings: invalid mode, unauthorized actor.
    for bad in (
        AdvisorSettingsAction("p1", 1, "bogus", "manual", "manual"),
        AdvisorSettingsAction("intruder", 1, "automatic", "manual", "manual"),
    ):
        assert not execute_advisor_settings(state, bad).accepted

    # Confirmation review queues all 3 recommendations (politics, economy, military).
    queued = review_player_advisors(state)
    assert queued == 3
    plans = pending_advisor_plans(state.globals)
    assert {p["domain"] for p in plans} == {"politics", "economy", "military"}

    # Accept politics plan -> enables martial_law; reject economy plan -> removes from queue.
    pol_id = int(next(p["plan_id"] for p in plans if p["domain"] == "politics"))
    eco_id = int(next(p["plan_id"] for p in plans if p["domain"] == "economy"))
    res_acc = execute_advisor_plan_decision(
        state, AdvisorPlanDecisionAction("p1", 1, pol_id, True)
    )
    assert res_acc.accepted
    assert bool(state.tables["sp2_countries"]["martial_law"].item()) is True
    res_rej = execute_advisor_plan_decision(
        state, AdvisorPlanDecisionAction("p1", 1, eco_id, False)
    )
    assert res_rej.accepted
    assert all(p["plan_id"] != eco_id for p in pending_advisor_plans(state.globals))

    # Rejected plan decisions: missing ID, non-positive ID, unauthorized actor.
    for bad_dec in (
        AdvisorPlanDecisionAction("p1", 1, 9999, True),
        AdvisorPlanDecisionAction("p1", 1, 0, True),
        AdvisorPlanDecisionAction("intruder", 1, pol_id, True),
    ):
        assert not execute_advisor_plan_decision(state, bad_dec).accepted


def test_advisor_automatic_mode_executes_all_three_domains() -> None:
    state = _advisor_world()
    assert execute_advisor_settings(
        state, AdvisorSettingsAction("p1", 1, "automatic", "automatic", "automatic")
    ).accepted
    handled = review_player_advisors(state)
    assert handled == 3
    row = state.tables["sp2_countries"].row(0, named=True)
    assert bool(row["martial_law"]) is True
    assert float(row["personal_income_tax"]) == pytest.approx(0.30)
    # Military advisor ordered peacetime group 10 to begin parking (readiness_target == STATUS_PARKED).
    g10 = state.tables["sp2_unit_groups"].row(0, named=True)
    assert (
        g10.get("readiness_target") == STATUS_PARKED or g10["status"] == STATUS_PARKED
    )


def test_advisor_settings_panel_submits_settings_and_plan_decisions() -> None:
    ui = Mock(spec=Widgets)
    ui.viewport_width.return_value = 1280
    ui.viewport_height.return_value = 720
    ui.window.side_effect = lambda *args, **kwargs: nullcontext(True)
    ui.button.side_effect = lambda label, *args, **kwargs: (
        kwargs.get("test_id") == "advisor.plan.7.accept"
    )
    slots = Mock(spec=LayoutSlots)
    slots.toggle.side_effect = lambda slot, value, test_id, **kwargs: (
        (True, True)
        if test_id == "advisor.settings.economy.automatic"
        else (False, value)
    )
    slots.button.side_effect = lambda slot, label, test_id, **kwargs: (
        test_id == "advisor.settings.apply"
    )
    ui.slots.return_value = slots
    commands = Mock(spec=Commands)
    commands.player_id = "me"
    context = Frame(ui, commands, Mock(), "1", True)
    state = SimpleNamespace(
        globals={
            "sp2_player_country_id": 1,
            SETTINGS_KEY: {
                "politics": "manual",
                "military": "manual",
                "economy": "manual",
            },
            PLANS_KEY: [
                {
                    "plan_id": 7,
                    "country_id": 1,
                    "domain": "politics",
                    "summary": "Enable martial law",
                }
            ],
        }
    )
    panel = AdvisorSettingsPanel()
    assert panel.render(state, context) is True
    sent = [call.args[0] for call in commands.send_action.call_args_list]
    assert AdvisorSettingsAction("me", 1, "manual", "manual", "automatic") in sent
    assert AdvisorPlanDecisionAction("me", 1, 7, True) in sent
