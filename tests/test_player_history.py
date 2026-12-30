import polars as pl
import pytest
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.player_history import HISTORY_DAYS, TABLE, record_player_day
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from src.shared.state import GameState


def world():
    data = {
        **dict.fromkeys(
            (*RATIO_EXPENSE_COLUMNS, *EXPENSE_COLUMNS, *REVENUE_COLUMNS), 0.0
        ),
        "id": 1,
        "budget_revenue_tax": 100.0,
        "budget_expense_unit_upkeep": 30.0,
        "available_money": -100.0,
        "interest_level": 0.05,
        "resource_demand_total": 1.0,
        "population": 999,
        "gdp_value": 140.0,
        "human_development": 0.42,
    }
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame([data]),
            "sp2_territories": pl.DataFrame(
                {
                    "country_id": [1, 1, 2],
                    "population_15": [1, 2, 5],
                    "population_15_65": [3, 4, 5],
                    "population_65": [2, 2, 5],
                }
            ),
        }
    )
    state.globals.update(sp2_mode="free_play", sp2_player_country_id=1)
    return state


def test_population_is_live_and_budget_is_net_of_charges_and_interest():
    state = world()
    record_player_day(state)
    row = state.tables[TABLE].row(0, named=True)
    assert row["population"] == 14 and row["gdp_per_capita"] == 10
    assert row["budget"] == pytest.approx(60, abs=1e-6)
    assert row["human_development"] == 0.42
    assert row["gvt_approval"] is None
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("population_15", [1, None, 5])
    )
    state.time.total_minutes += 1440
    record_player_day(state)
    row = state.tables[TABLE].row(-1, named=True)
    assert row["population"] is None and row["gdp_per_capita"] is None


def test_history_does_not_invent_days_or_duplicate_reload_and_is_bounded():
    state = world()
    for day in [0, 0, 5, 5]:
        state.time.total_minutes = 1440 * day
        record_player_day(state)
    assert state.tables[TABLE]["day"].to_list() == [0, 5]
    for day in range(6, 6 + HISTORY_DAYS):
        state.time.total_minutes = 1440 * day
        record_player_day(state)
    history = state.tables[TABLE]
    assert history["day"].to_list() == list(range(6, 6 + HISTORY_DAYS))
    assert history.n_chunks() == 1
