"""A declaration may invite a defensive response, never a blanket commitment."""

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import active_allies
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.state import GameState

from sp2_importer.parsers import ai_aggressiveness


def _world(*, affinity=31.0, opposition=-80.0, allied=True, strength=100.0):
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3],
                    "activated": [True] * 3,
                    "gvt_stability": [0.5, 0.5, 0.5],
                    "economic_rank": [1, 18, 22],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [2, 1, 3],
                    "country_b": [1, 3, 2],
                    "relation": [32.0, opposition, affinity],
                    "expected_relation": [1.0, 2.0, 3.0],
                }
            ),
            "sp2_units": pl.DataFrame(
                {"owner_id": [1, 2, 3], "design_id": [1, 2, 3], "qty": [1, 1, 1]}
            ),
            "sp2_unit_designs": pl.DataFrame(
                {"design_id": [1, 2, 3], "cost": [100.0, strength, 30.0]}
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [4],
                    "treaty_type": [0],
                    "side_a_active": [[2, 3]],
                    "side_b_active": [[]],
                    "is_active": [allied],
                }
            ),
        }
    )
    state.globals.update(
        sp2_foreign_management=True,
        sp2_player_country_id=1,
        sp2_controller_countries={"player": 1, "ai_fiscal_3": 3},
        sp2_controllers={
            "ai_fiscal_3": {
                "config": {
                    "country_id": 3,
                    "player_id": "ai_fiscal_3",
                    "objective": "pilot",
                }
            }
        },
    )
    return state


def _declare(state):
    result = execute_military_action(
        state, SP2MilitaryAction("player", "declare_war", 1, target_country_id=2)
    )
    assert result.accepted, result.reason
    return state.tables["sp2_wars"].row(0, named=True)["defending_side"]


def test_allied_administration_chooses_defense_and_only_opponents_turn_hostile():
    state = _world()
    assert _declare(state) == [2, 3]
    assert state.tables["sp2_relations"]["relation"].to_list() == [-100.0, -100.0, 31.0]
    assert state.tables["sp2_relations"]["expected_relation"].to_list() == [
        -100.0,
        -100.0,
        3.0,
    ]
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True] * 3
    assert active_allies(state.tables["sp2_treaties"], 2) == {3}


@pytest.mark.parametrize(
    "case",
    [
        "off",
        "human",
        "grant",
        "controller",
        "missing_price",
        "missing_observation",
        "weak_support",
        "low_affinity",
        "third_party",
        "strength",
        "passive",
        "no_stability",
    ],
)
def test_war_notice_does_not_force_participation(case):
    state = _world(
        affinity=30.0 if case == "weak_support" else 31.0,
        opposition=-79.99 if case == "low_affinity" else -80.0,
        allied=case != "third_party",
        strength=62.5 if case == "strength" else 100.0,
    )
    if case == "off":
        state.globals["sp2_foreign_management"] = False
    if case == "human":
        state.globals["sp2_player_country_id"] = 3
    if case == "grant":
        state.globals["sp2_controller_countries"].pop("ai_fiscal_3")
    if case == "controller":
        state.globals["sp2_controllers"]["ai_fiscal_3"]["config"]["objective"] = "other"
    if case == "missing_price":
        state.tables.pop("sp2_unit_designs")
    if case == "missing_observation":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].head(2)
    if case == "passive":
        state.globals["sp2_ai_aggressiveness"] = 0.0
    if case == "no_stability":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].drop(
            "gvt_stability"
        )
    assert _declare(state) == [2]
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, True, False]


def test_unallied_volunteer_requires_independent_support():
    state = _world(allied=False, affinity=45.0, opposition=-72.0)
    state.globals["sp2_ai_aggressiveness"] = 1.0
    state.tables["sp2_territories"] = pl.DataFrame(
        {"country_id": [2, 3], "geo_group_id": [4, 4]}
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("country_economic_model", [0.1, 0.4, 0.4])
    )
    assert _declare(state) == [2, 3]


def test_a_direct_declaration_leaves_shared_alliances_without_disbanding_them():
    state = _world(opposition=0.0)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit([1, 2, 3]).alias("side_a_active")
    )
    assert _declare(state) == [2]
    treaties = state.tables["sp2_treaties"]
    assert not active_allies(treaties, 1)
    assert active_allies(treaties, 2) == {3}


def test_failure_to_leave_one_agreement_restores_all_memberships():
    state = _world()
    treaties = state.tables["sp2_treaties"].with_columns(
        pl.lit([1, 2]).alias("side_a_active")
    )
    state.tables["sp2_treaties"] = pl.concat(
        [treaties, treaties.with_columns(pl.lit(-1, dtype=pl.Int64).alias("treaty_id"))]
    )
    before = dict(state.tables)
    revisions = dict(state._table_revisions)
    result = execute_military_action(
        state, SP2MilitaryAction("player", "declare_war", 1, target_country_id=2)
    )
    assert not result.accepted
    assert state.tables.keys() == before.keys() and state._table_revisions == revisions
    for name, table in before.items():
        assert table.equals(state.tables[name])


def test_aggressiveness_is_read_only_from_the_original_game_option(tmp_path):
    path = tmp_path / "sp2_cfg_client.xml"
    assert ai_aggressiveness(path) == 0.5
    for value in ("0", "0.75", "1", "nan", "1.01", "-1"):
        path.write_text(
            f"<CLIENT_CONFIG><GameOptions><AI_AGGRESSIVENESS>{value}</AI_AGGRESSIVENESS></GameOptions></CLIENT_CONFIG>"
        )
        if 0 <= float(value) <= 1:
            assert ai_aggressiveness(path) == float(value)
        else:
            with pytest.raises(ValueError):
                ai_aggressiveness(path)
