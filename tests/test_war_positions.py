"""Scheduled foreign positions, decision boundaries and private responses."""

import polars as pl
import pytest
from sp2 import war_positions as policy
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_player_notices import notices
from test_treaty_finance import countries
from test_treaty_responses import world

DAY = 1440


def conflict(*, reverse=False, age=4 * DAY):
    state = world()
    state.time.is_paused = False
    state.time.total_minutes = age
    state.globals["sp2_scheduled_countries"] = [(2, age / DAY)]
    state.globals["sp2_player_id"] = "player"
    state.tables.pop("sp2_treaties")
    state.tables["sp2_countries"] = countries().with_columns(
        pl.lit(0.5).alias("gvt_stability_expected"),
        pl.lit(1e9).alias("budget_revenue_tax"),
        pl.lit(0.0).alias("budget_revenue_imf"),
        pl.lit(0.0).alias("budget_revenue_tourism"),
        pl.lit(0.0).alias("budget_revenue_exports"),
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 3, 1],
            "country_b": [2, 2, 3],
            "relation": [-100.0, -60.0, 0.0],
        }
    )
    a, b = (2, 1) if reverse else (1, 2)
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "war_id": [1],
            "declared_minute": [0],
            "master_attacking": [a],
            "master_defending": [b],
            "attacking_side": [[a]],
            "defending_side": [[b]],
            "is_active": [True],
            "attacker_wants_peace": [False],
            "defender_wants_peace": [True],
        }
    )
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "country_id": [1, 2, 2],
            "military_owner_id": [1, 2, 1],
        }
    )
    state.tables["sp2_unit_type_defs"] = pl.DataFrame(
        {"id": [2, 3, 4, 5], "category": [1, 2, 3, 0]}
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame(
        {
            "design_id": [1, 2, 3, 4],
            "unit_type_id": [2, 3, 4, 5],
            "cost": [1.0, 1.0, 1e9, 1.0],
        }
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {
            "owner_id": [1, 2, 1, 3],
            "design_id": [1, 2, 3, 4],
            "qty": [1000, 10, 1, 2],
        }
    )
    return state


def apply(state, order):
    return execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            "offer_peace" if order.peace else "withdraw_peace",
            order.country,
            war_id=order.war_id,
        ),
    )


def test_defender_withdraws_until_liberated_then_accepts_with_bounded_notices():
    state = conflict()
    (order,) = policy.review_positions(state)
    assert order == policy.Position("ai_fiscal_2", 2, 1, False)
    assert apply(state, order).accepted
    assert not policy.review_positions(state)
    assert execute_military_action(
        state, SP2MilitaryAction("player", "offer_peace", 1, war_id=1)
    ).accepted
    assert state.tables["sp2_wars"]["is_active"].item()
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.col("country_id").alias("military_owner_id")
    )
    (next_order,) = policy.review_positions(state)
    assert next_order.peace and apply(state, next_order).accepted
    assert not state.tables["sp2_wars"]["is_active"].item()
    assert not policy.review_positions(state)
    assert [n.subject for n in notices(state)] == ["Peace concluded", "Peace withdrawn"]
    assert notices(state)[0].message.endswith("2001-01-05 00:00")
    assert not notices(state, "observer")


@pytest.mark.parametrize(
    "guard",
    [
        "manual",
        "player",
        "grant",
        "registry",
        "paused",
        "early",
        "turn",
    ],
)
def test_unauthorized_or_unscheduled_review_never_orders(guard):
    state = conflict()
    data = state.globals
    if guard == "manual":
        data["sp2_foreign_management"] = False
    elif guard == "player":
        data["sp2_player_country_id"] = 2
    elif guard == "grant":
        data["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif guard == "registry":
        data["sp2_controllers"] = {}
    elif guard == "paused":
        state.time.is_paused = True
    elif guard == "early":
        data["sp2_scheduled_countries"] = [(2, 5)]
    elif guard == "turn":
        data["sp2_scheduled_countries"] = [(1, 4)]
    assert policy.review_positions(state) == []


@pytest.mark.parametrize(
    "guard", ["ally", "inactive", "legacy", "opinion", "occupation", "overlap"]
)
def test_ambiguous_participation_never_orders(guard):
    state = conflict()
    tables = state.tables
    war = tables["sp2_wars"]
    if guard == "ally":
        tables["sp2_wars"] = war.with_columns(
            pl.lit(3).alias("master_defending"), pl.Series("defending_side", [[2, 3]])
        )
    elif guard == "inactive":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns(
            (pl.col("id") != 2).alias("activated")
        )
    elif guard == "legacy":
        tables["sp2_wars"] = war.drop("declared_minute")
    elif guard == "opinion":
        tables["sp2_wars"] = war.drop("defender_wants_peace")
    elif guard == "occupation":
        tables["sp2_territories"] = tables["sp2_territories"].drop("military_owner_id")
    elif guard == "overlap":
        tables["sp2_wars"] = war.with_columns(pl.Series("attacking_side", [[1, 2]]))
    assert policy.review_positions(state) == []


@pytest.mark.parametrize("guard", ["cost", "type", "qty", "duplicate", "missing"])
def test_incomplete_force_evidence_never_orders(guard):
    state = conflict()
    tables = state.tables
    if guard == "cost":
        tables["sp2_unit_designs"] = tables["sp2_unit_designs"].with_columns(
            pl.lit(float("nan")).alias("cost")
        )
    elif guard == "type":
        tables["sp2_unit_type_defs"] = tables["sp2_unit_type_defs"].head(1)
    elif guard == "qty":
        tables["sp2_units"] = tables["sp2_units"].with_columns(pl.lit(-1).alias("qty"))
    elif guard == "duplicate":
        tables["sp2_unit_designs"] = pl.concat([tables["sp2_unit_designs"]] * 2)
    elif guard == "missing":
        del tables["sp2_units"]
    assert policy.review_positions(state) == []


def test_defensive_strength_counts_coalition_field_units_only_and_obeys_strict_threshold():
    state = conflict()
    values = policy.forces(state.tables)
    assert values.field == {1: 1000, 2: 10, 3: 2}
    assert values.total[1] > 1e9
    war = state.tables["sp2_wars"].row(0, named=True)
    regions = state.tables["sp2_territories"]
    assert policy.defensive_peace(war, values, regions) is False
    war["attacking_side"].append(3)
    assert policy.defensive_peace(war, values, regions) is True
    war["attacking_side"].remove(3)
    values.field[2] = 1
    assert policy.defensive_peace(war, values, regions) is True
    values.field[2] = 9
    war["defending_side"].append(3)
    assert policy.defensive_peace(war, values, regions) is False


@pytest.mark.parametrize(
    "ratio,expected", [(0, -1), (0.2, -1), (0.6, -0.5), (1, 0), (3, 0.5), (5, 1)]
)
def test_strength_breakpoints(ratio, expected):
    assert policy.strength_level(ratio, 1) == expected
    assert policy.strength_level(0, 0) == 1


@pytest.mark.parametrize(
    "ratio,expected", [(0, -1), (0.5, -1), (0.75, -0.5), (1, 0), (1.5, 0.5), (2, 1)]
)
def test_budget_breakpoints(ratio, expected):
    assert policy.money_level(ratio, 1) == expected
    assert policy.money_level(0, 0) == 1


def test_age_limits_and_missing_observations(monkeypatch):
    monkeypatch.setattr(policy.SeededRandomSource, "uniform_unit", lambda self: 0.9)
    for age in (31 * DAY, 1825 * DAY):
        state = conflict(reverse=True, age=age)
        assert policy.review_positions(state)[0].peace
        state.tables["sp2_relations"] = state.tables["sp2_relations"].head(1)
        assert not policy.review_positions(state)
    early = conflict(reverse=True, age=31 * DAY - 1)
    assert not policy.review_positions(early)
    expired = conflict(reverse=True, age=1825 * DAY + 1)
    del expired.tables["sp2_units"]
    assert policy.review_positions(expired)[0].peace
    defense = conflict(age=1825 * DAY)
    assert not policy.review_positions(defense)[0].peace
    defense.time.total_minutes += 1
    defense.globals["sp2_scheduled_countries"] = [(2, 1825 + 1 / DAY)]
    assert not policy.review_positions(defense)


def test_only_committed_sides_contribute_to_strength(monkeypatch):
    state = conflict(reverse=True, age=40 * DAY)
    values = policy.Forces({1: 1, 2: 5, 3: 100}, {})
    war = state.tables["sp2_wars"].row(0, named=True)
    monkeypatch.setattr(policy.SeededRandomSource, "uniform_unit", lambda self: 0.6)
    assert not policy.offensive_peace(state, war, values, {1, 2, 3}, 40 * DAY)
    pairs = state.tables["sp2_relations"]
    state.tables["sp2_relations"] = pairs.with_columns(
        pl.Series("relation", [-100.0, -60.1, 0.0])
    )
    assert not policy.offensive_peace(state, war, values, {1, 2, 3}, 40 * DAY)
    war["defending_side"].append(3)
    assert policy.offensive_peace(state, war, values, {1, 2, 3}, 40 * DAY)
    state.tables["sp2_relations"] = pl.concat([pairs, pairs.head(1)])
    assert policy.offensive_peace(state, war, values, {1, 2, 3}, 40 * DAY) is None


def test_same_batch_withdrawal_precedes_the_other_sides_offer(monkeypatch):
    monkeypatch.setattr(policy.SeededRandomSource, "uniform_unit", lambda self: 0.9)
    state = conflict(reverse=True, age=40 * DAY)
    state.globals.update(
        {
            "sp2_player_country_id": 3,
            "sp2_controller_countries": {
                "player": 3,
                "ai_fiscal_1": 1,
                "ai_fiscal_2": 2,
            },
            "sp2_scheduled_countries": [(2, 40.0), (1, 40.0)],
        }
    )
    state.globals["sp2_controllers"]["ai_fiscal_1"] = {
        "config": {"player_id": "ai_fiscal_1", "country_id": 1, "objective": "pilot"},
    }
    regions = state.tables["sp2_territories"]
    state.tables["sp2_territories"] = regions.with_columns(
        pl.lit(2).alias("military_owner_id")
    )
    orders = policy.review_positions(state)
    assert [(o.country, o.peace) for o in orders] == [(1, False), (2, True)]
    for order in orders:
        assert apply(state, order).accepted
    assert state.tables["sp2_wars"]["is_active"].item()
    assert "sp2_response_history" not in state.tables
    assert not policy.review_positions(state)


def test_legacy_and_current_wars_do_not_share_a_start_date():
    state = conflict()
    state.tables["sp2_wars"] = state.tables["sp2_wars"].drop("declared_minute")
    state.globals["sp2_pending_minutes"] = 1439
    assert execute_military_action(
        state, SP2MilitaryAction("player", "declare_war", 1, 3)
    ).accepted
    assert state.tables["sp2_wars"]["declared_minute"].to_list() == [None, 5 * DAY - 1]
    assert not policy.review_positions(state)


def test_failed_private_history_rolls_back_position():
    state = conflict()
    state.globals["sp2_response_sequence"] = -1
    before = dict(state.tables)
    with pytest.raises(ValueError, match="response sequence"):
        apply(state, policy.review_positions(state)[0])
    assert state.tables.keys() == before.keys()
    assert all(state.tables[name].equals(frame) for name, frame in before.items())


def test_completed_primary_objective_promotes_peace_only_after_31_days(monkeypatch):
    state = conflict(reverse=True, age=31 * DAY - 1)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("country_id") == 1)
        .then(2)
        .otherwise(pl.col("military_owner_id"))
        .alias("military_owner_id")
    )
    monkeypatch.setattr(policy, "offensive_peace", lambda *args: False)
    assert not policy.review_positions(state)
    state.time.total_minutes += 1
    state.globals["sp2_scheduled_countries"] = [(2, 31.0)]
    (order,) = policy.review_positions(state)
    assert order.peace
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.when(pl.col("country_id") == 1)
        .then(1)
        .otherwise(pl.col("military_owner_id"))
        .alias("military_owner_id")
    )
    assert not policy.review_positions(state)
