from copy import deepcopy

import polars as pl
import pytest
from sp2 import sovereign_bankruptcy as bankruptcy
from test_block3_politics_and_endstates import _political_world


def test_installed_columns_and_political_regions():
    state = _political_world()
    countries = (
        state.tables["sp2_countries"]
        .drop("budget_expense_debt")
        .rename(
            {
                "budget_revenue_trade": "budget_revenue_exports",
                "budget_expense_ratio_environment": "budget_expense_ratio_environ",
                "budget_expense_ratio_infrastructure": "budget_expense_ratio_infra",
            }
        )
        .with_columns(
            pl.when(pl.col("id") == 1)
            .then(-6e9)
            .otherwise(pl.col("available_money"))
            .alias("available_money")
        )
    )
    state.update_table("sp2_countries", countries)
    state.update_table(
        "sp2_territories",
        state.tables["sp2_territories"].with_columns(
            pl.when(pl.col("id") == 101)
            .then(2)
            .otherwise(pl.col("military_owner_id"))
            .alias("military_owner_id")
        ),
    )
    assert bankruptcy.verify_economic_failure(state, 1, is_human=True)
    assert bankruptcy.bankrupt_country(state, 1)
    row = state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    assert (
        row["budget_expense_ratio_environ"] == row["budget_expense_ratio_infra"] == 0.25
    )
    assert (
        state.tables["sp2_territories"]
        .filter(pl.col("id") == 101)["resource_production"]
        .item()[0]
        == 50
    )


def test_failure_rolls_back_all_tables_and_globals(monkeypatch):
    state = _political_world()
    tables = dict(state.tables)
    globals_before = deepcopy(state.globals)

    def fail(*args):
        raise RuntimeError("injected failure")

    monkeypatch.setattr(bankruptcy, "_clear_production_queue", fail)
    with pytest.raises(RuntimeError, match="injected failure"):
        bankruptcy.bankrupt_country(state, 1)
    assert state.globals == globals_before
    assert state.tables.keys() == tables.keys()
    assert all(state.tables[name].equals(table) for name, table in tables.items())


def test_queue_removes_builder_and_destination():
    state = _political_world()
    state.update_table(
        "sp2_production_queue",
        pl.DataFrame(
            {"builder_country_id": [1, 2, 2], "destination_country_id": [2, 1, 2]}
        ),
    )
    bankruptcy._clear_production_queue(state, 1)
    assert state.tables["sp2_production_queue"].rows() == [(2, 2)]


def test_registered_foreign_pilot_is_the_only_ai_classification(monkeypatch):
    state = _political_world()
    calls = []
    monkeypatch.setattr(
        bankruptcy,
        "verify_economic_failure",
        lambda state, cid, *, is_human: calls.append((cid, is_human)) or False,
    )
    bankruptcy.review_economic_failure(state)
    assert calls == [(1, True), (2, True)]
    state.globals.update(
        {
            "sp2_foreign_management": True,
            "sp2_controller_countries": {"owner": 1, "ai_fiscal_2": 2},
            "sp2_controllers": {
                "ai_fiscal_2": {
                    "config": {
                        "player_id": "ai_fiscal_2",
                        "country_id": 2,
                        "objective": "pilot",
                    }
                }
            },
        }
    )
    calls.clear()
    bankruptcy.review_economic_failure(state)
    assert calls == [(1, True), (2, False)]


def test_rejected_disband_restores_missiles_and_every_other_change(monkeypatch):
    state = _political_world()
    tables = dict(state.tables)
    globals_before = deepcopy(state.globals)

    def remove_missiles(state, unit_ids):
        state.update_table("sp2_missiles", state.tables["sp2_missiles"].clear())

    monkeypatch.setattr(bankruptcy, "remove_missiles_for_submarines", remove_missiles)
    monkeypatch.setattr(
        bankruptcy, "disband", lambda *args: "Cannot disband during combat"
    )
    with pytest.raises(RuntimeError, match="Cannot disband during combat"):
        bankruptcy.bankrupt_country(state, 1)
    assert state.globals == globals_before
    assert all(state.tables[name].equals(table) for name, table in tables.items())


def test_aid_departure_invalidates_only_affected_costs():
    state = _political_world()
    state.update_table(
        "sp2_treaties",
        pl.DataFrame(
            {
                "treaty_id": [1, 2],
                "treaty_type": [
                    bankruptcy.TREATY_ECONOMIC_AID,
                    bankruptcy.TREATY_ECONOMIC_AID,
                ],
                "side_a_active": [[1, 2], [2]],
                "side_b_active": [[3], [3]],
                "is_active": [True, True],
                "country_costs": [[5.0, 7.0], None],
                "cost_country_ids": [[1, 2], [2]],
            }
        ),
    )
    bankruptcy._leave_donor_aid_treaties(state, 1)
    rows = state.tables["sp2_treaties"].to_dicts()
    assert rows[0]["side_a_active"] == [2] and rows[0]["is_active"]
    assert rows[0]["country_costs"] is None and rows[0]["cost_country_ids"] is None
    assert rows[1]["cost_country_ids"] == [2]


@pytest.mark.parametrize(
    "field,value",
    [
        ("budget_revenue_exports", None),
        ("gdp_value", float("nan")),
        ("human_development", -1.0),
        ("personal_income_tax", 1.1),
        ("available_money", float("inf")),
    ],
)
def test_missing_or_invalid_inputs_do_not_activate_failure(field, value):
    state = _political_world()
    countries = (
        state.tables["sp2_countries"]
        .drop("budget_expense_debt")
        .rename({"budget_revenue_trade": "budget_revenue_exports"})
    )
    countries = countries.with_columns(
        pl.lit(value, dtype=countries.schema[field]).alias(field)
    )
    state.update_table("sp2_countries", countries)
    assert not bankruptcy.verify_economic_failure(state, 1, is_human=True)


def test_inactive_country_does_not_trigger():
    state = _political_world()
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.lit(False).alias("activated"), pl.lit(1e20).alias("budget_expense_debt")
        ),
    )
    assert not bankruptcy.verify_economic_failure(state, 1, is_human=True)


@pytest.mark.parametrize("status", [4, 5])
def test_ineligible_stacks_keep_their_group_and_missiles_during_resolution(status):
    state = _political_world()
    groups = state.tables["sp2_unit_groups"]
    state.update_table(
        "sp2_unit_groups",
        groups.with_columns(
            pl.when(pl.col("group_id") == 10)
            .then(status)
            .otherwise(pl.col("status"))
            .alias("status")
        ),
    )
    missiles = state.tables["sp2_missiles"].with_columns(pl.lit(2).alias("sub_id"))
    state.update_table("sp2_missiles", missiles)
    assert bankruptcy.bankrupt_country(state, 1)
    assert state.tables["sp2_units"]["unit_id"].to_list() == [1, 2]
    assert state.tables["sp2_missiles"].equals(missiles)
    assert state.globals["sp2_game_over"]["reason"] == "economic_failure"


def test_restructuring_preserves_other_builders_and_removes_suspended_and_pending_aid():
    state = _political_world()
    state.globals["sp2_production_remaining"] = {"1": 0.1, "2": 0.4}
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.lit(1.0).alias("budget_revenue_tax")
        ),
    )
    state.update_table(
        "sp2_treaties",
        pl.DataFrame(
            {
                "treaty_id": [1, 2, 3],
                "treaty_type": [bankruptcy.TREATY_ECONOMIC_AID] * 3,
                "side_a_active": [[2], [2], [2]],
                "side_a_suspended": [[1], [], []],
                "side_a_pending": [[], [1], []],
                "side_b_active": [[3], [3], [1]],
                "side_a_originals": [[1, 2], [1, 2], [2]],
                "is_active": [True] * 3,
            }
        ),
    )
    assert bankruptcy.bankrupt_country(state, 1)
    assert state.globals["sp2_production_remaining"] == {"1": 1.0, "2": 0.4}
    rows = state.tables["sp2_treaties"].to_dicts()
    assert not rows[0]["side_a_suspended"] and not rows[1]["side_a_pending"]
    assert rows[0]["side_a_originals"] == [1, 2]
    assert rows[2]["side_b_active"] == [1]
    assert all(r["is_active"] for r in rows)
    country = state.tables["sp2_countries"].filter(pl.col("id") == 1).row(0, named=True)
    assert country["budget_revenue_tax"] == pytest.approx(
        country["gdp_value"] * country["human_development"] * 0.4 / 4
    )


@pytest.mark.parametrize("human, divisor", [(True, 1), (False, 10)])
def test_occupied_political_output_and_exports_count_at_the_strict_boundary(
    human, divisor
):
    state = _political_world()
    regions = state.tables["sp2_territories"]
    size = len(regions["resource_production"].item(0))
    state.update_table(
        "sp2_territories",
        regions.with_columns(
            pl.Series("military_owner_id", [2, 1, 1]),
            pl.Series(
                "resource_production",
                [
                    [14e9] + [0.0] * (size - 1),
                    [2e9] + [0.0] * (size - 1),
                    [100e9] + [0.0] * (size - 1),
                ],
            ),
        ),
    )
    # The two politically owned regions total 16B. The occupied foreign
    # region is excluded, and the legacy trade alias must not be added twice.
    income = 16e9 * 0.8 * 0.25 / 4 + 25e6
    countries = state.tables["sp2_countries"].with_columns(
        pl.lit(25e6).alias("budget_revenue_exports"),
        pl.lit(25e6).alias("budget_revenue_trade"),
    )
    for extra in (0, 1):
        state.update_table(
            "sp2_countries",
            countries.with_columns(
                pl.lit((income + extra) * divisor).alias("budget_expense_debt")
            ),
        )
        assert bankruptcy.revenues_for_economic_failure(state, 1) == income
        assert bankruptcy.verify_economic_failure(state, 1, is_human=human) == (
            extra > 0
        )
