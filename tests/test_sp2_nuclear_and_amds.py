"""Regression tests for SDK-verified SP2 abstract nuclear gameplay, AMDS defense, and persistence."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.systems.sp2_military import SP2MilitaryAction, SP2MilitarySystem
from sp2.systems.sp2_nuclear import (
    ATTACKER_APPROVAL_NUKE_DELTA,
    INFRASTRUCTURE_IMPACT_MULTIPLIER,
    NUCLEAR_RESEARCH_COST,
    NUCLEAR_RESEARCH_TIME_DAYS,
    RELATIONS_LOSS_AMDS_START,
    RELATIONS_LOSS_FIRST_NUKE,
    RELATIONS_LOSS_NUCLEAR_START,
    iterate_launched_nukes,
    resolve_amds_interception,
)
from sp2.systems.sp2_random_events import IRandomSource
from src.shared.state import GameState


class _SeqRNG(IRandomSource):
    def __init__(self, values: list[float]) -> None:
        self._vals = list(values)
        self._idx = 0

    def uniform_unit(self) -> float:
        v = self._vals[self._idx % len(self._vals)]
        self._idx += 1
        return v

    def export_state(self) -> dict[str, object]:
        return {"idx": self._idx}

    def import_state(self, state: dict[str, object]) -> None:
        self._idx = int(state.get("idx", 0))


def _nuclear_state() -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "monetary_supply_amount": [200_000_000_000.0, 200_000_000_000.0, 100_000_000_000.0],
                    "nuclear_ready": [-1.0, 1.0, -1.0],
                    "amds_level": [0.0, 0.0, 1.0],
                    "gvt_approval": [0.8, 0.8, 0.8],
                    "gvt_stability": [0.9, 0.9, 0.9],
                    "human_development": [0.8, 0.8, 0.8],
                    "gvt_type": [1, 1, 1],
                    "military_value": [0.0, 100_000.0, 0.0],
                    "budget_expense_unit_upkeep": [0.0, 0.0, 0.0],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [50.0, 50.0, 50.0],
                    "expected_relation": [50.0, 50.0, 50.0],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [10, 20],
                    "country_id": [1, 2],
                    "military_owner_id": [1, 2],
                    "infrastructure": [0.80, 0.80],
                    "population_15": [100_000, 100_000],
                    "population_15_65": [500_000, 500_000],
                    "population_65": [100_000, 100_000],
                    **{f"res_{i}_prod": [1000.0, 1000.0] for i in range(27)},
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {"design_id": [1], "unit_type_id": [1], "cost": [5000.0]}
            ),
            "sp2_unit_groups": pl.DataFrame(
                {"group_id": [200], "owner_id": [2], "region_id": [20], "move_region_id": [20], "status": [2]}
            ),
            "sp2_units": pl.DataFrame(
                {"unit_id": [1], "owner_id": [2], "group_id": [200], "design_id": [1], "qty": [20], "training": [1]}
            ),
            "sp2_missiles": pl.DataFrame(
                {
                    "missile_id": [101, 102],
                    "country_id": [1, 2],
                    "design_id": [1089, 1089],
                    "quantity": [1, 1],
                    "from_sub": [0, 0],
                    "sub_id": [0, 0],
                }
            ),
        },
        globals={"sp2_game_time_days": 0.0, "sp2_nuclear_allowed": True},
    )


def test_nuclear_and_amds_research_progression_and_relation_penalties() -> None:
    """Verify SDK StartNuclearResearch ($25B, -55 rel, 1095d) and StartAMDSResearch ($30B, -35 rel, 730d)."""
    state = _nuclear_state()
    mil = SP2MilitarySystem()

    # Country 1 starts nuclear research; Country 2 starts AMDS
    state.current_actions = [
        SP2MilitaryAction(action_type="start_nuclear_research", actor_country_id=1),
        SP2MilitaryAction(action_type="start_amds", actor_country_id=2),
    ]
    state.globals["sp2_game_time_days"] = 109.5  # 10% of 1095d
    mil.update(state, 1.0)
    res = state.globals["sp2_military_action_results"]
    assert res[0]["accepted"] is True
    assert res[1]["accepted"] is True

    c1 = state.tables["sp2_countries"].filter(pl.col("id") == 1).to_dicts()[0]
    assert float(c1["monetary_supply_amount"]) == pytest.approx(200_000_000_000.0 - NUCLEAR_RESEARCH_COST)
    assert float(c1["nuclear_ready"]) == pytest.approx(109.5 / NUCLEAR_RESEARCH_TIME_DAYS, rel=1e-4)

    # Bilateral relation (1, 3) lost 55; (2, 3) lost 35; (1, 2) lost 55 + 35 = 90
    r13 = float(state.tables["sp2_relations"].filter((pl.col("country_a") == 1) & (pl.col("country_b") == 3))["relation"][0])
    r23 = float(state.tables["sp2_relations"].filter((pl.col("country_a") == 2) & (pl.col("country_b") == 3))["relation"][0])
    assert r13 == pytest.approx(50.0 - RELATIONS_LOSS_NUCLEAR_START)
    assert r23 == pytest.approx(50.0 - RELATIONS_LOSS_AMDS_START)


def test_two_stage_amds_interception_rules() -> None:
    """Verify exact SDK two-stage AMDS checks (long 60%, short 50%, inactive < 1.0)."""
    assert resolve_amds_interception(0.99, _SeqRNG([0.01, 0.01])) == (0, 0)
    assert resolve_amds_interception(1.0, _SeqRNG([0.40, 0.90])) == (1, 1)  # Long range hit
    assert resolve_amds_interception(1.0, _SeqRNG([0.75, 0.30])) == (3, 2)  # Short range hit
    assert resolve_amds_interception(1.0, _SeqRNG([0.75, 0.80])) == (3, 0)  # Penetrated


def test_nuclear_launch_gating_submarine_assignment_checkpoint_and_impact() -> None:
    """Verify launch gating, war/stability/approval/first-user effects, checkpoint restore, and impact."""
    state = _nuclear_state()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(False).alias("is_at_war"))
    for name in ("sp2_countries", "sp2_territories", "sp2_units", "sp2_missiles"):
        state.tables[name] = state.tables[name].with_columns(
            pl.lit([], dtype=pl.List(pl.Int32)).alias("empty_list"),
            pl.lit(1.0, dtype=pl.Float32).alias("coefficient"),
        )
    schemas = {key: table.schema for key, table in state.tables.items()}
    mil = SP2MilitarySystem(combat_seed=42)

    # Country 1 is NOT nuclear_ready -> launch rejected; submarine assignment succeeds
    state.current_actions = [
        SP2MilitaryAction(action_type="launch_nuke", actor_country_id=1, target_country_id=2, target_region_id=20, missile_id=101),
        SP2MilitaryAction(action_type="assign_missile_sub", actor_country_id=1, missile_id=101, unit_id=9144),
    ]
    mil.update(state, 1.0)
    assert state.globals["sp2_military_action_results"][0]["accepted"] is False
    assert state.globals["sp2_military_action_results"][1]["accepted"] is True
    m101 = state.tables["sp2_missiles"].filter(pl.col("missile_id") == 101).to_dicts()[0]
    assert int(m101["from_sub"]) == 1 and int(m101["sub_id"]) == 9144

    # Make Country 1 nuclear_ready=1.0 and launch missile 101 at Country 2 (region 20, AMDS=0.0, 2.0d flight)
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 1).then(1.0).otherwise(pl.col("nuclear_ready")).alias("nuclear_ready")
        ),
    )
    state.current_actions = [
        SP2MilitaryAction(
            action_type="launch_nuke",
            actor_country_id=1,
            target_country_id=2,
            target_region_id=20,
            missile_id=101,
            travel_days=2.0,
        )
    ]
    mil.update(state, 1.0)
    assert state.globals["sp2_military_action_results"][0]["accepted"] is True

    # Immediate launch effects: war declared, approval -0.5, target stability 0.0, first-user -40 relations
    assert int(state.globals["sp2_last_country_that_nuked"]) == 1
    assert state.tables["sp2_missiles"].filter(pl.col("missile_id") == 101).is_empty()
    assert state.tables["sp2_launched_nukes"].height == 1
    assert state.tables["sp2_wars"].height == 1
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 1)["gvt_approval"][0]) == pytest.approx(
        0.8 + ATTACKER_APPROVAL_NUKE_DELTA
    )
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["gvt_stability"][0]) == pytest.approx(0.0)
    r13 = float(state.tables["sp2_relations"].filter((pl.col("country_a") == 1) & (pl.col("country_b") == 3))["relation"][0])
    assert r13 == pytest.approx(50.0 - RELATIONS_LOSS_FIRST_NUKE)

    # Checkpoint mid-flight and restore into a fresh SP2MilitarySystem before impact
    ckpt = mil.export_persistent_state()
    mil_restored = SP2MilitarySystem(combat_seed=999)
    mil_restored.import_persistent_state(ckpt)

    state.current_actions = []
    state.globals["sp2_game_time_days"] = 2.5  # Past hit_day=2.0
    mil_restored.update(state, 1.0)

    # Impact resolved: pending queue empty, infrastructure *= 0.9, pop & units & military_value reduced
    assert state.tables["sp2_launched_nukes"].is_empty()
    t20 = state.tables["sp2_territories"].filter(pl.col("id") == 20).to_dicts()[0]
    assert float(t20["infrastructure"]) == pytest.approx(0.80 * INFRASTRUCTURE_IMPACT_MULTIPLIER)
    assert int(t20["population_15_65"]) < 500_000
    assert int(state.tables["sp2_units"].filter(pl.col("owner_id") == 2)["qty"].sum()) < 20
    assert float(state.tables["sp2_countries"].filter(pl.col("id") == 2)["military_value"][0]) < 100_000.0
    assert int(state.globals["sp2_nuclear_stats"]["impacts_resolved"]) == 1
    for name in ("sp2_countries", "sp2_territories", "sp2_units", "sp2_missiles"):
        assert state.tables[name].schema == schemas[name], name


def test_multiple_events_keep_queue_order_and_synchronize_the_current_owner():
    state = _nuclear_state()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("country_id", [1, 3]), pl.Series("population_15_65", [11, 7]),
        pl.Series("resource_production", [[10.0] * 27, [100.0] * 27]),
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("population", [200_011, 1_000, 200_007]),
        pl.Series("mili_manpower_available", [10, 20, 5]),
        pl.Series("pop_15_65", [11, 1_000, 7]), pl.Series("pop_political_control", [200_011, 1_000, 0]),
    )
    pending = pl.DataFrame({
        "target_region_id": [20, 10, 20], "target_country_id": [2, 1, 2],
        "qty": [1, 1, 2], "hit_day": [1.0, 3.0, 1.0],
        "optional": pl.Series([None] * 3, dtype=pl.Int32),
    })
    state.tables["sp2_launched_nukes"] = pending
    initial = state.tables["sp2_territories"]
    assert iterate_launched_nukes(state, 0.5) == 0
    assert iterate_launched_nukes(state, 1.0) == 2
    assert iterate_launched_nukes(state, 1.0) == 0
    assert state.tables["sp2_launched_nukes"].equals(pending.slice(1, 1))
    assert state.tables["sp2_launched_nukes"].schema == pending.schema
    regions = state.tables["sp2_territories"]
    assert regions.head(1).equals(initial.head(1))
    region = regions.row(1, named=True)
    assert region["population_15_65"] == int(int(7 * 0.85) * 0.7) == 3
    assert region["resource_production"] == pytest.approx([100.0 * 0.9**3] * 27)
    assert region["res_0_prod"] == pytest.approx(1000.0 * 0.9**3)
    countries = state.tables["sp2_countries"]
    assert countries["pop_15_65"].to_list() == [11, 1_000, 3]
    # Both events debit the current owner, rounding once per event (0 then 1).
    assert countries["mili_manpower_available"].to_list() == [10, 20, 4]
    assert countries["pop_political_control"].to_list() == [200_011, 1_000, 0]
    assert countries["population"][2] == 2 * int(int(100_000 * 0.85) * 0.7) + 3
    assert state.globals["sp2_nuclear_stats"]["civilian_casualties"] == 200_007 - countries["population"][2]
    assert state.tables["sp2_units"]["qty"].item() == int(int(20 * 0.85) * 0.7)


@pytest.mark.parametrize(("adults", "saved", "remaining"), [
    (1, 10, 9), (0, 10, 10), (500_000, 3, 0), (500_000, None, None),
])
def test_civilian_losses_respect_the_last_adult_and_saved_reserve(adults, saved, remaining):
    state = _nuclear_state()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("country_id", [1, 2]), pl.Series("population_15_65", [11, adults]),
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("mili_manpower_available", [10, saved, 5]),
    )
    state.tables["sp2_launched_nukes"] = pl.DataFrame({"target_region_id": [20], "hit_day": [1.0]})
    assert iterate_launched_nukes(state, 1.0) == 1
    assert state.tables["sp2_countries"]["mili_manpower_available"].to_list() == [10, remaining, 5]
    assert not any(name.startswith("_") for name in state.tables["sp2_territories"].columns)
