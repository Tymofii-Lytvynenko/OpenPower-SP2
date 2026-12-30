"""Independent REAL32 arithmetic and public order checks for declaration observers."""

from ctypes import c_float

import polars as pl
import pytest
from sp2.systems.declaration_relations import _strength, apply_declaration
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.state import GameState


def _f(value):
    return c_float(value).value


def test_all_194_rank_weights_round_the_quotient_before_squaring():
    ranks = pl.DataFrame({"rank": range(1, 195)})
    result = ranks.select(_strength(pl.col("rank"), 194)).to_series()
    assert result.dtype == pl.Float32
    assert result.to_list() == [_f(_f((194 - rank) / 193) ** 2) for rank in range(1, 195)]


def reference(current, sympathy, prior, observer_rank, target_rank, ideology, count, ally, nearby, level):
    """Scalar check of SDK 1.5.7 sp2_data_control_layer.cpp, lines 4859–4950."""
    def strength(rank):
        relative = _f((count - rank) / (count - 1))
        return _f(relative * relative)

    defender = _f(_f(_f(sympathy) + 10 * ally) + 100)
    gap = _f(_f(_f(current) + 100) - (2 * defender if defender > 0 else defender))
    belief = _f(ideology)
    adjusted = _f(gap * (_f(belief + 0.5) if belief < 0.5 else _f(2 * belief)))
    cost = _f(_f(_f(prior) + 100) * strength(observer_rank))
    effect = _f(_f(adjusted - cost) * strength(target_rank))
    if effect > 0:
        effect = _f(effect * _f(0.1))
    if not nearby:
        effect = _f(effect * 0.5)
    effect = _f(effect * _f(0.5 + _f(level)))
    return min(100, max(-100, _f(_f(current) + effect)))


def _world(ally=False, ideology=0.31):
    state = GameState(tables={
        "sp2_countries": pl.DataFrame({
            "id": [1, 2, 3, 4], "activated": [True] * 4, "economic_rank": [1, 2, 3, 4],
            "leader_party_id": [10, 20, 30, 40],
        }),
        "sp2_parties": pl.DataFrame({
            "country_id": [1, 2, 3, 4, 3], "party_id": [10, 20, 30, 40, 35],
            "political_ideology": [0.0, 0.7, ideology, 0.55, 0.2], "in_power": [True] * 5,
        }),
        "sp2_territories": pl.DataFrame({"country_id": [1, 2, 3, 4, 2], "geo_group_id": [5, 4, 7, 5, 7]}),
        "sp2_treaties": pl.DataFrame({"is_active": [ally], "treaty_type": [0], "side_a_active": [[2, 3]]}),
        "sp2_relations": pl.DataFrame({
            "country_a": [2, 1, 3, 4, 2, 4], "country_b": [1, 3, 2, 1, 4, 3],
            "relation": [-53.2, 21.9, -35.25, 65.1, -98.2, 22.7],
            "expected_relation": [0.0, 1.0, 2.0, 3.0, 4.0, 5.0],
        }),
    })
    state.globals.update(sp2_controller_countries={"owner": 1, "entrant": 3})
    return state


def _declare(state):
    return execute_military_action(state, SP2MilitaryAction("owner", "declare_war", 1, 2))


@pytest.mark.parametrize("level", [0.0, 0.3333, 0.5, 0.75, 1.0])
@pytest.mark.parametrize("ally", [True, False])
@pytest.mark.parametrize("ideology", [0.0, 0.31, 0.5, 0.81, 1.0])
def test_declaration_reactions_match_reference_and_preserve_pairs(level, ally, ideology):
    state = _world(ally, ideology)
    state.globals["sp2_ai_aggressiveness"] = level
    before = state.tables["sp2_relations"]
    assert _declare(state).accepted
    after = state.tables["sp2_relations"]
    assert after.schema == before.schema
    assert after.select("country_a", "country_b").equals(before.select("country_a", "country_b"))
    assert after["expected_relation"].to_list() == [-100, 1, 2, 3, 4, 5]
    assert after["relation"].to_list() == [
        -100, reference(21.9, -35.25, -53.2, 3, 2, ideology, 4, ally, True, level), -35.25,
        reference(65.1, -98.2, -53.2, 4, 2, 0.55, 4, False, False, level), -98.2, 22.7,
    ]
    assert not _declare(state).accepted
    assert state.tables["sp2_relations"].equals(after)


@pytest.mark.parametrize("side", ["attackers", "defenders"])
def test_offensive_entry_changes_only_real_observers(side):
    state = _world()
    war = _declare(state)
    before = state.tables["sp2_relations"]["relation"].to_list()
    action = SP2MilitaryAction("entrant", "join_" + side, 3, war_id=war.war_id)
    assert execute_military_action(state, action).accepted
    after = state.tables["sp2_relations"]["relation"].to_list()
    if side == "attackers":
        assert after[1] == before[1] and after[2] == -100
        assert after[5] == reference(before[5], before[4], before[2], 4, 2, 0.55, 4, False, False, 0.5)
    else:
        assert after[1] == -100 and after[2:] == before[2:]


def test_offensive_entry_reacts_once_to_primary_defender():
    state = _world()
    tables = state.tables
    tables["sp2_countries"] = pl.concat([tables["sp2_countries"], pl.DataFrame({
        "id": [5], "activated": [True], "economic_rank": [5], "leader_party_id": [50],
    })])
    tables["sp2_parties"] = pl.concat([tables["sp2_parties"], pl.DataFrame({
        "country_id": [5], "party_id": [50], "political_ideology": [0.5], "in_power": [True],
    })])
    tables["sp2_territories"] = pl.concat([tables["sp2_territories"], pl.DataFrame({
        "country_id": [5], "geo_group_id": [7],
    })])
    tables["sp2_relations"] = pl.concat([tables["sp2_relations"], pl.DataFrame({
        "country_a": [1, 2, 3, 4], "country_b": [5, 5, 5, 5],
        "relation": [20.0, 40.0, 30.0, 50.0], "expected_relation": [0.0] * 4,
    })])
    state.globals["sp2_controller_countries"]["defender"] = 4
    war = _declare(state)
    assert execute_military_action(state, SP2MilitaryAction("defender", "join_defenders", 4, war_id=war.war_id)).accepted
    before = tables["sp2_relations"]
    prior = before.filter((pl.col("country_a") == 3) & (pl.col("country_b") == 2))["relation"].item()
    assert execute_military_action(state, SP2MilitaryAction("entrant", "join_attackers", 3, war_id=war.war_id)).accepted
    after = tables["sp2_relations"]
    observer = after.filter((pl.col("country_a") == 3) & (pl.col("country_b") == 5))["relation"].item()
    assert observer == reference(30.0, 40.0, prior, 5, 2, 0.5, 5, False, True, 0.5)
    assert after.filter((pl.col("country_a") == 3) & (pl.col("country_b") == 2))["relation"].item() == -100
    assert after.filter((pl.col("country_a") == 4) & (pl.col("country_b") == 3))["relation"].item() == -100


def test_missing_leader_does_not_guess_or_block_another_country():
    state = _world()
    state.tables["sp2_parties"] = state.tables["sp2_parties"].filter(pl.col("party_id") != 30)
    assert _declare(state).accepted
    after = state.tables["sp2_relations"]["relation"]
    assert after[1] == 21.9 and after[3] > 65.1


@pytest.mark.parametrize("missing", ["party", "geography", "rank", "duplicate", "inactive"])
def test_partial_observations_only_exclude_the_affected_country(missing):
    state = _world()
    tables = state.tables
    if missing == "party":
        parties = tables["sp2_parties"]
        tables["sp2_parties"] = pl.concat([parties, parties.filter(pl.col("party_id") == 30)])
    elif missing == "geography":
        tables["sp2_territories"] = tables["sp2_territories"].with_columns(
            pl.when(pl.col("country_id") != 3).then(pl.col("geo_group_id")).alias("geo_group_id")
        )
    elif missing == "rank":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") != 3).then(pl.col("economic_rank")).alias("economic_rank")
        )
    elif missing == "duplicate":
        pairs = tables["sp2_relations"]
        tables["sp2_relations"] = pl.concat([pairs, pairs.slice(2, 1)])
    else:
        tables["sp2_countries"] = tables["sp2_countries"].with_columns((pl.col("id") != 3).alias("activated"))
    assert _declare(state).accepted
    after = state.tables["sp2_relations"]["relation"]
    assert after[1] == 21.9 and after[3] > 65.1


def test_observers_exclude_coattackers_and_clamp_at_the_floor():
    state = _world()
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.Series("relation", [-20.0, -99.0, 100.0, 65.1, -98.2, 22.7])
    )
    apply_declaration(state, 1, 2, [1, 4])
    assert state.tables["sp2_relations"]["relation"].to_list() == [-20, -100, 100, 65.1, -98.2, 22.7]


def test_refused_alliance_exit_rolls_back_observer_updates():
    state = _world()
    state.tables["sp2_treaties"] = pl.DataFrame({
        "is_active": [True], "treaty_type": [0], "side_a_active": [[1, 2]],
    })
    before = state.tables["sp2_relations"]
    result = _declare(state)
    assert not result.accepted and "alliance identity" in result.reason
    assert state.tables["sp2_relations"].equals(before)
    assert "sp2_wars" not in state.tables
