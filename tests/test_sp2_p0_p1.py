"""Regression tests for P0 (causal cash-neutrality) and P1 (world provider & session host)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from sp2.domestic import DomesticAction
from sp2.session_host import SP2HeadlessSession
from sp2.world_provider import build_sp2_world, validate_sp2_world
from src.server.session import headless_services
from src.shared.state import GameState

from sp2_importer.causal_cash import (
    classify_cash_neutrality,
    verify_hard_fiscal_safeguards,
)


def test_p0_causal_cash_neutrality_classification_and_hard_safeguards() -> None:
    ctrl_none = {
        1: {"cash": 1000.0, "tax": 100.0},
        2: {"cash": 1000.0, "tax": 100.0},
        3: {"cash": 1000.0, "tax": 100.0},
        4: {"cash": 1000.0, "tax": 100.0},
    }
    arm_fiscal = {
        1: {"cash": 1000.0, "tax": 100.0},
        2: {"cash": 1000.0, "tax": 100.0},
        3: {"cash": 1000.0, "tax": 100.0},
        4: {"cash": 1000.0, "tax": 100.0},
    }
    arm_dip_only = {
        1: {"cash": 1000.0, "tax": 100.0},
        2: {"cash": 980.0, "tax": 100.0},  # -20 pure treaty effect
        3: {"cash": 1000.0, "tax": 100.0},
        4: {"cash": 1000.0, "tax": 100.0},  # 0 treaty effect
    }
    arm_fiscal_dip = {
        1: {"cash": 1000.0, "tax": 100.0},  # ok
        2: {"cash": 980.0, "tax": 100.0},   # explained by dip-only (-20)
        3: {"cash": 970.0, "tax": 100.0},   # confounded (fiscal traces differed)
        4: {"cash": 950.0, "tax": 100.0},   # unexplained (-50 with 0 treaty effect & same fiscal)
    }

    report = classify_cash_neutrality(
        ctrl_none=ctrl_none,
        arm_fiscal=arm_fiscal,
        arm_dip_only=arm_dip_only,
        arm_fiscal_dip=arm_fiscal_dip,
        country_ids=[1, 2, 3, 4],
        fiscal_traces_equal={1: True, 2: True, 3: False, 4: True},
    )
    by_cid = {r.country_id: r.classification for r in report.records}
    assert by_cid == {1: "ok", 2: "explained", 3: "confounded", 4: "unexplained"}
    assert report.has_unexplained is True
    assert report.unexplained_count == 1

    # Hard safeguards fail unconditionally on solvency breach or non-finite cash.
    assert verify_hard_fiscal_safeguards({1: {"cash": -3000.0, "tax": 100.0}}, debt_limit=25.0)
    assert verify_hard_fiscal_safeguards({1: {"cash": float("nan"), "tax": 100.0}})
    assert not verify_hard_fiscal_safeguards({1: {"cash": -100.0, "tax": 100.0}}, debt_limit=25.0)


@pytest.mark.parametrize("tax", [float("nan"), float("-inf"), float("inf")])
def test_fiscal_guard_checks_raw_tax_before_applying_the_floor(tax):
    assert verify_hard_fiscal_safeguards({1: {"cash": 0.0, "tax": tax}}) == [
        "country 1: non-finite cash/tax"
    ]


@pytest.mark.parametrize("arm", ["ctrl_none", "arm_fiscal", "arm_dip_only", "arm_fiscal_dip"])
@pytest.mark.parametrize("cash", [float("inf"), -2501.0])
def test_cash_classifier_never_explains_or_excuses_an_invalid_arm(arm, cash):
    arms = {
        name: {1: {"cash": 1000.0, "tax": 100.0}}
        for name in ("ctrl_none", "arm_fiscal", "arm_dip_only", "arm_fiscal_dip")
    }
    arms[arm][1]["cash"] = cash
    with pytest.raises(ValueError, match=f"{arm}.*country 1"):
        classify_cash_neutrality(**arms, country_ids=[1], fiscal_traces_equal={1: False})


@pytest.mark.parametrize("invalid", [-1.0, float("nan"), float("inf")])
def test_comparison_guards_require_finite_nonnegative_limits(invalid):
    with pytest.raises(ValueError, match="debt limit"):
        verify_hard_fiscal_safeguards({}, debt_limit=invalid)
    with pytest.raises(ValueError, match="tolerance"):
        classify_cash_neutrality(
            ctrl_none={}, arm_fiscal={}, arm_dip_only={}, arm_fiscal_dip={},
            country_ids=[], fiscal_traces_equal={}, rel_tax_tol=invalid,
        )


def test_p1_world_provider_rejects_missing_or_invalid_inputs(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        build_sp2_world(tmp_path / "missing.gss")

    bad_file = tmp_path / "truncated.gss"
    bad_file.write_bytes(b"short")
    with pytest.raises(ValueError, match="truncated"):
        build_sp2_world(bad_file)

    bad_state = GameState(tables={"sp2_countries": pl.DataFrame({"id": [1, 1]})})
    with pytest.raises(ValueError, match="unique"):
        validate_sp2_world(bad_state)


def _synthetic_session_state() -> GameState:
    return GameState(
        tables={
            "sp2_world_meta": pl.DataFrame({"id": ["sp2_world"], "starting_year": [2001]}),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "code": ["AAA", "BBB", "CCC"],
                    "name": ["Alpha", "Beta", "Gamma"],
                    "activated": [True, True, False],
                    "available_money": [1000.0, 1000.0, 500.0],
                    "budget_revenue_tax": [100.0, 100.0, 50.0],
                    "personal_income_tax": [0.30, 0.45, 0.30],
                    "economic_health": [0.7, 0.6, 0.5],
                    "human_development": [0.7, 0.6, 0.5],
                    "gvt_approval": [0.7, 0.6, 0.5],
                    "gvt_stability": [0.7, 0.6, 0.5],
                    "corruption_level": [0.1, 0.1, 0.1],
                    "gvt_type": [9, 9, 9],
                    "budget_expense_ratio_research": [0.5, 0.5, 0.5],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "continent_id": [2, 2],
                    "geo_group_id": [1, 1],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [15.0, 0.0, 0.0],
                    "expected_relation": [15.0, 0.0, 0.0],
                }
            ),
        }
    )


@pytest.mark.parametrize("turns", [None, "turn", [[1]], [[2, 3.0, 4]], [[True, 0.5]], [[1, "2.5"]]])
def test_checkpoint_rejects_malformed_country_turns_before_resuming(tmp_path: Path, turns) -> None:
    session = SP2HeadlessSession.create(_synthetic_session_state(), services=headless_services(), player_country_id=1)
    session.state.globals["sp2_scheduled_countries"] = turns
    session.save(tmp_path, "turns")
    with pytest.raises(ValueError, match="scheduled country turns"):
        SP2HeadlessSession.load(tmp_path, "turns", services=headless_services())


def test_p1_headless_session_authority_ai_exclusion_and_save_load_smoke(tmp_path: Path) -> None:
    # Reject inactive or unknown player country.
    with pytest.raises(ValueError, match="not activated"):
        SP2HeadlessSession.create(_synthetic_session_state(), services=headless_services(), player_country_id=3)
    with pytest.raises(ValueError, match="not found"):
        SP2HeadlessSession.create(_synthetic_session_state(), services=headless_services(), player_country_id=99)

    # Uninterrupted reference session (10 days)
    ref = SP2HeadlessSession.create(_synthetic_session_state(), services=headless_services(), player_country_id=1)
    assert ref.state.globals["sp2_controller_countries"] == {"player": 1}

    # Fail-closed: player cannot command another country; AI cannot control player country.
    with pytest.raises(PermissionError):
        ref.queue_player_action(DomesticAction("player", 2, "personal_income_tax", 0.25))
    with pytest.raises(PermissionError):
        ref.enable_ai_for_non_player_countries(country_ids=[1, 2])

    enabled_ref = ref.enable_ai_for_non_player_countries(interval_days=2)
    assert enabled_ref == [2]  # country 1 is player, country 3 is inactive
    ref.queue_player_action(DomesticAction("player", 1, "personal_income_tax", 0.25))
    ref.advance_days(10)

    # Save/load continuation session (5 days -> save -> load -> 5 days)
    sess = SP2HeadlessSession.create(_synthetic_session_state(), services=headless_services(), player_country_id=1)
    assert sess.enable_ai_for_non_player_countries(interval_days=2) == [2]
    sess.queue_player_action(DomesticAction("player", 1, "personal_income_tax", 0.25))
    sess.advance_days(5)
    sess.save(tmp_path, "smoke_day5")

    resumed = SP2HeadlessSession.load(tmp_path, "smoke_day5", services=headless_services())
    turns = sess.state.globals["sp2_scheduled_countries"]
    assert turns and resumed.state.globals["sp2_scheduled_countries"] == turns
    assert resumed.player_country_id == 1
    assert resumed.state.globals["sp2_controller_countries"]["player"] == 1
    resumed.advance_days(5)

    for name, frame in ref.state.tables.items():
        assert frame.equals(resumed.state.tables[name]), f"table mismatch: {name}"
    assert resumed.state.globals.get("sp2_controllers") == ref.state.globals.get("sp2_controllers")


def test_p1_byod_world_provider_deterministic_when_local_save_present() -> None:
    save_path = Path(
        r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save\usa_day0.gss"
    )
    if not save_path.is_file():
        pytest.skip("Local SP2 BYOD save unavailable")

    st1 = build_sp2_world(save_path)
    st2 = build_sp2_world(save_path)
    assert st1.tables["sp2_countries"].height == 194
    countries = st1.tables["sp2_countries"]
    assert all(st1.globals["sp2_climate_labels"][str(k)] for k in countries["climate_stid"])
    for key in ("political_pressure", "amds_level", "telecom_level", "infrastructure"):
        assert countries[key].is_between(0, 1).all()
    assert countries["nuclear_ready"].is_between(-1, 1).all()
    cover = countries.select(pl.sum_horizontal("arable_land", "forest_land", "parks_land", "unused_land"))
    assert (cover.to_series() - 1).abs().max() < 0.00001
    designs = st1.tables["sp2_unit_designs"]
    assert designs.height == 1022
    assert designs["cost"].min() > 0
    assert designs["display_type_id"].equals(designs["unit_type_id"])
    assert st1.tables["sp2_unit_type_defs"].height == 20
    assert st1.tables["sp2_production_table"].height == 20
    for kind in ("language", "religion"):
        labels = st1.globals[f"sp2_{kind}_labels"]
        groups = st1.tables["sp2_countries"].select(kind + "_ids", kind + "_populations")
        for keys, counts in groups.iter_rows():
            assert len(keys) == len(counts)
            assert all(labels[str(key)] for key in keys)
    assert st1.tables["sp2_territories"].height == 2604
    assert "history_modifier" in st1.tables["sp2_relations"].columns
    assert {"continent_id", "geo_group_id"}.issubset(st1.tables["sp2_territories"].columns)
    for name, frame in st1.tables.items():
        assert frame.equals(st2.tables[name]), f"non-deterministic table: {name}"
