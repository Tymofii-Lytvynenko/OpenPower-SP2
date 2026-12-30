"""Regression tests for SP2 domestic political simulation (SP2PoliticsSystem)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_politics_system import (
    GVT_ANARCHY,
    GVT_MULTI_PARTY_DEMOCRACY,
    SP2PoliticsSystem,
    evaluate_anarchy_transition,
    gdp_population_factor,
    human_development_factor,
    imf_receiving_factor,
    population_density_factor,
    tax_budget_factor,
    unemployment_factor,
)
from src.shared.state import GameState

GVT_MILITARY_DICTATORSHIP = 5


def test_sdk_political_factor_helpers() -> None:
    assert human_development_factor(0.95) == pytest.approx(1.0)
    assert human_development_factor(0.75) == pytest.approx(0.5)
    assert human_development_factor(0.30) == pytest.approx(0.0)

    assert tax_budget_factor(0.10, 0.0, 0.0, 0.0, 0.0, 0.0) == pytest.approx(1.0)
    assert tax_budget_factor(0.35, 0.25, 0.25, 0.25, 0.25, 0.25) == pytest.approx(0.5)

    assert imf_receiving_factor(0.0, 1e9) == pytest.approx(1.0)
    assert imf_receiving_factor(0.01e9, 1e9) == pytest.approx(0.5)

    assert gdp_population_factor(40000.0, 1) == pytest.approx(1.0)
    assert gdp_population_factor(10000.0, 1) == pytest.approx(0.5)
    assert gdp_population_factor(500.0, 1) == pytest.approx(0.0)

    assert unemployment_factor(0.0) == pytest.approx(1.0)
    assert unemployment_factor(0.10) == pytest.approx(0.5)
    assert unemployment_factor(0.50) == pytest.approx(0.0)

    assert population_density_factor(1, 1.0) == pytest.approx(1.0)
    assert population_density_factor(114, 1.0) == pytest.approx(0.5)
    assert population_density_factor(2000, 1.0) == pytest.approx(0.0)


def test_anarchy_transition_and_law_stability_bonuses() -> None:
    # With both freedoms enabled (bonus=0.0): stability < 0.10 & expected < 0.10 -> Anarchy
    assert evaluate_anarchy_transition(GVT_MULTI_PARTY_DEMOCRACY, 0.09, 0.08, True, True) == GVT_ANARCHY
    # With both freedoms disabled (bonus=0.05 -> lower limit 0.05): 0.08 stays stable!
    assert (
        evaluate_anarchy_transition(GVT_MULTI_PARTY_DEMOCRACY, 0.08, 0.08, False, False)
        == GVT_MULTI_PARTY_DEMOCRACY
    )
    # Recovery from Anarchy above 0.20 - bonus
    assert evaluate_anarchy_transition(GVT_ANARCHY, 0.21, 0.25, True, True, 9) == 9


def test_changing_variables_convergence_and_gvt_type_corruption_speed() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "gvt_type": [GVT_MULTI_PARTY_DEMOCRACY, GVT_MILITARY_DICTATORSHIP],
                    "gvt_stability": [0.5, 0.5],
                    "gvt_stability_expected": [1.0, 1.0],
                    "gvt_approval": [0.5, 0.5],
                    "gvt_approval_expected": [1.0, 1.0],
                    "corruption_level": [0.8, 0.8],
                    "corruption_level_expected": [0.2, 0.2],
                    "freedom_of_speech": [True, True],
                    "freedom_of_demonstration": [True, True],
                }
            )
        }
    )
    pol = SP2PoliticsSystem()
    state.globals["sp2_game_time_days"] = 90.0
    pol.update(state, 1.0)

    c = state.tables["sp2_countries"]
    # Approval period = 180d -> 90/180 = 0.5 of gap -> 0.5 + 0.25 = 0.75
    assert float(c["gvt_approval"][0]) == pytest.approx(0.75)
    # Stability period = 730d -> 90/730 of 0.5 gap
    assert float(c["gvt_stability"][0]) == pytest.approx(0.5 + 0.5 * (90.0 / 730.0))
    # Democracy (mod 0.2 -> 220d) reduces corruption ~5x faster than MilitaryDictatorship (mod 1.0 -> 1096d)!
    assert float(c["corruption_level"][0]) < float(c["corruption_level"][1])

    # Checkpoint roundtrip preserves last_changing_vars_day
    ckpt = pol.export_persistent_state()
    pol2 = SP2PoliticsSystem()
    pol2.import_persistent_state(ckpt)
    assert pol2.last_changing_vars_day == pytest.approx(90.0)


def test_real_save_corruption_convergence_and_expected_fidelity() -> None:
    save_dir = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save")
    d0 = save_dir / "usa_day0.gss"
    d15 = save_dir / "usa_day15.gss"
    if not (d0.is_file() and d15.is_file()):
        pytest.skip("Local SP2 reference saves unavailable")

    from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
    from sp2.systems.sp2_demographics_system import SP2DemographicsSystem

    from sp2_importer.country_save_decoder import countries_to_polars, parse_countries
    from sp2_importer.save_importer import (
        parse_cities,
        parse_regions,
        parse_server_save_block,
        parse_unit_designs,
        parse_unit_groups,
        regions_to_polars,
    )

    def _load(p: Path):
        raw = p.read_bytes()
        h = parse_server_save_block(raw)
        _, end, grp_count = parse_unit_designs(raw, 181, h.dal_unit_design_count)
        ug = parse_unit_groups(raw, end + 4, grp_count)
        _, c_end, nb_reg = parse_cities(raw, ug.end_offset + 4, ug.next_city_count)
        regs, r_end, nb_c = parse_regions(raw, c_end + 4, nb_reg)
        ctrs, _ = parse_countries(raw, r_end + 4, nb_c)
        return h, regs, ctrs

    h0, r0, c0 = _load(d0)
    _, _, c15 = _load(d15)
    iterated = sorted(
        [(a.country_id, b.last_iteration) for a, b in zip(c0, c15) if b.last_iteration > a.last_iteration + 1e-9],
        key=lambda x: x[1],
    )
    c0_df = countries_to_polars(c0)
    c15_df = countries_to_polars(c15)
    state = GameState(
        tables={
            "sp2_countries": c0_df,
            "sp2_territories": regions_to_polars(r0).filter(pl.col("id") > 0),
        }
    )
    demo = SP2DemographicsSystem()
    econ = SP2CountryEconomySystem()
    pol = SP2PoliticsSystem()
    pol.last_changing_vars_day = h0.game_time_days
    for cid, iter_time in iterated:
        state.globals["sp2_game_time_days"] = iter_time
        state.globals["sp2_scheduled_countries"] = [(cid, iter_time)]
        demo.update(state, 1.0)
        econ.update(state, 1.0)
        pol.update(state, 1.0)

    sim_c = state.tables["sp2_countries"]
    for col, max_rel in (("corruption_level", 0.01), ("corruption_level_expected", 0.01)):
        ref_sum = float((c15_df[col] - c0_df[col]).sum())
        sim_sum = float((sim_c[col] - c0_df[col]).sum())
        assert abs(sim_sum - ref_sum) / abs(ref_sum) < max_rel


def test_democratic_election_and_political_expected_value_formulas() -> None:
    """Verify SDK ExecuteElections, FindResourceFactor, CalculateProbabilityOfAction, and Approval/Stability."""
    from sp2.systems.sp2_political_factors import (
        AI_DOUBLE_MINUS,
        AI_DOUBLE_PLUS,
        AI_MINUS,
        AI_NEUTRAL,
        SP2PartyRecord,
        calculate_probability_of_action,
        compute_gvt_approval_expected,
        compute_gvt_stability_expected,
        compute_human_development,
        execute_democratic_election,
        find_resource_factor,
    )

    # 1. ExecuteElections: banned party (status=2) & non-democratic party get 0 votes; low approval flips leader.
    parties = [
        SP2PartyRecord(party_id=10, gvt_type=GVT_MULTI_PARTY_DEMOCRACY, status=1, political_ideology=0.5),
        SP2PartyRecord(party_id=20, gvt_type=GVT_MULTI_PARTY_DEMOCRACY, status=1, political_ideology=0.5),
        SP2PartyRecord(party_id=30, gvt_type=GVT_MULTI_PARTY_DEMOCRACY, status=2, political_ideology=0.5),  # banned
        SP2PartyRecord(party_id=40, gvt_type=GVT_MILITARY_DICTATORSHIP, status=1, political_ideology=0.5),  # non-dem
    ]
    winner, shares = execute_democratic_election(
        parties, former_leader_id=10, gvt_approval=0.30, gov_budget_ratio=0.50, pop_political_ideology=0.50
    )
    assert winner == 20
    assert shares[10] == pytest.approx(0.30)
    assert shares[20] == pytest.approx(0.70)
    assert shares[30] == pytest.approx(0.0)
    assert 40 not in shares

    # 2. FindResourceFactor: full satisfaction across all 27 resources == 1.0; zero production == 0.0
    assert find_resource_factor([100.0] * 27, [0.0] * 27, [0.0] * 27, [99.0] * 27) == pytest.approx(1.0)
    assert find_resource_factor([0.0] * 27, [0.0] * 27, [0.0] * 27, [100.0] * 27) == pytest.approx(0.0)

    # 3. CalculateProbabilityOfAction & expected stability / approval / HD bounds
    prob = calculate_probability_of_action(1.0, 0.25, 0.0, 1.0, AI_DOUBLE_PLUS, AI_MINUS, AI_DOUBLE_MINUS, AI_NEUTRAL)
    assert prob == pytest.approx(1.0)
    stab_e = compute_gvt_stability_expected(1.0, 0.95, 50_000.0, 1, 1.0, 1.0, GVT_MULTI_PARTY_DEMOCRACY, False, False, 0.2)
    assert stab_e == pytest.approx(1.0)
    stab_e_ml = compute_gvt_stability_expected(1.0, 0.95, 50_000.0, 1, 1.0, 1.0, GVT_MULTI_PARTY_DEMOCRACY, False, True, 0.2)
    assert stab_e_ml == pytest.approx(0.9)  # Martial law 0.9x multiplier
    appr_e = compute_gvt_approval_expected(
        0.1, 0.0, 1.0, 0.95, 10, 100.0, 0.5, 0.5, True, True, False,
        1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.5, 0.5, 0.5,
    )
    assert 0.9 <= appr_e <= 1.0
    hd_next = compute_human_development(0.8, 1.0, 1.0, 1.0, 1.0, 1.0, False, 0.0, 1.0)
    assert hd_next == pytest.approx(1.0)


def test_runtime_scheduled_election_updates_parties_leader_and_ideology() -> None:
    """Verify SP2PoliticsSystem.update() executes scheduled democratic elections end-to-end."""
    from sp2.systems.sp2_random_events import apply_economic_random_event

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1],
                    "activated": [True],
                    "gvt_type": [GVT_MULTI_PARTY_DEMOCRACY],
                    "gvt_approval": [0.25],
                    "gvt_stability": [0.70],
                    "budget_expense_ratio_government": [0.50],
                    "pop_political_ideology": [0.60],
                    "country_political_ideology": [0.20],
                    "leader_party_id": [101],
                    "next_election_day": [100.0],
                }
            ),
            "sp2_parties": pl.DataFrame(
                {
                    "party_id": [101, 102],
                    "country_id": [1, 1],
                    "name_id": [9001, 9002],
                    "status": [1, 1],
                    "percentage": [0.60, 0.40],
                    "political_ideology": [0.20, 0.60],
                    "gvt_type": [GVT_MULTI_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY],
                    "in_power": [True, False],
                }
            ),
        }
    )
    pol = SP2PoliticsSystem()
    # Before election day (day 50): no election runs.
    state.globals["sp2_game_time_days"] = 50.0
    pol.update(state, 1.0)
    assert int(state.tables["sp2_countries"]["leader_party_id"][0]) == 101

    # On election day (day 100): low approval (0.25) + closer ideology flips power to party 102!
    state.globals["sp2_game_time_days"] = 100.0
    pol.update(state, 1.0)
    c = state.tables["sp2_countries"]
    p = state.tables["sp2_parties"]
    assert int(c["leader_party_id"][0]) == 102
    assert float(c["country_political_ideology"][0]) == pytest.approx(0.60)
    assert float(c["next_election_day"][0]) == pytest.approx(100.0 + 4.0 * 365.0)
    assert bool(p.filter(pl.col("party_id") == 102)["in_power"][0]) is True
    assert bool(p.filter(pl.col("party_id") == 101)["in_power"][0]) is False

    # Verify domestic political random event (anti_global_protest: -0.10 approval & -0.10 stability)
    apply_economic_random_event(state, "anti_global_protest", target_country_id=1)
    assert float(state.tables["sp2_countries"]["gvt_approval"][0]) == pytest.approx(0.15)
    assert float(state.tables["sp2_countries"]["gvt_stability"][0]) == pytest.approx(0.60)
