"""SP2 military UI orders and their atomic server-side effects."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.military_orders import order_blocker
from sp2.pillars import MilitaryPanel
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from test_military_commerce import commerce
from test_sp2_pillars import military_windows, ui_frame


def world():
    state = commerce()
    state.tables["sp2_unit_groups"] = pl.DataFrame(
        {
            "group_id": [1, 2, 3],
            "owner_id": [1, 1, 2],
            "status": [0, 0, 0],
            "region_id": [1, 1, 3],
            "unit_count": [1, 1, 1],
        }
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(-1.0).alias("nuclear_ready"),
        pl.lit(0.0).alias("amds_level"),
        pl.lit(17.0).alias("budget_expense_unit_upkeep"),
        pl.Series("illegal_language_ids", [[], []], dtype=pl.List(pl.Int64)),
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1], "country_b": [2], "relation": [70.0]}
    )
    return state


@pytest.mark.parametrize(
    ("click", "field", "level", "penalty", "cost"),
    (
        ("military.open_missile_research", "amds_level", 1e-9, 35, 30e9),
        ("military.start_nuclear_research", "nuclear_ready", 0, 55, 25e9),
    ),
)
def test_program_starts_once_and_preserves_unrelated_data(
    click, field, level, penalty, cost
):
    state = world()
    frame = ui_frame(click=click)
    panel = MilitaryPanel()
    panel.render(state, frame)
    panel.render(state, frame)
    frame.net_client.send_action.assert_called_once()
    action = frame.net_client.send_action.call_args.args[0]
    assert order_blocker(state.tables, action) is None
    before = state.tables["sp2_countries"]
    assert not execute_military_action(
        state, replace(action, actor_country_id=2)
    ).accepted
    state.globals["sp2_nuclear_allowed"] = False
    assert not execute_military_action(state, action).accepted
    state.globals["sp2_nuclear_allowed"] = True
    assert execute_military_action(state, action).accepted
    after = state.tables["sp2_countries"]
    assert before.schema == after.schema and before.row(1) == after.row(1)
    assert after[field][0] == level
    assert after["available_money"][0] == before["available_money"][0] - cost
    assert state.tables["sp2_relations"]["relation"].item() == 70 - penalty
    assert order_blocker(state.tables, action)


@pytest.mark.parametrize("status", [0, 10])
def test_disband_releases_training_listing_and_preserves_permanent_queue(status):
    state = world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(status).alias("status")
    )
    for table in ("sp2_training_queue", "sp2_selling_units"):
        state.tables[table] = pl.DataFrame({"unit_id": [1, 3]})
    frame = ui_frame(click="unit_list.disband", unit_click="unit_list.view_design.1")
    military_windows()["UNIT_LIST"].render(state, frame)
    action = frame.net_client.send_action.call_args.args[0]
    assert action.action_type == "disband_unit"
    assert execute_military_action(state, action).accepted
    assert not execute_military_action(state, action).accepted
    assert state.tables["sp2_units"]["unit_id"].to_list() == [2, 3]
    assert state.tables["sp2_countries"]["budget_expense_unit_upkeep"][1] == 17
    for table in ("sp2_training_queue", "sp2_selling_units"):
        assert state.tables[table]["unit_id"].to_list() == [3]
    groups = state.tables["sp2_unit_groups"]
    assert (1 in groups["group_id"]) == (status == 10)
    if status == 10:
        assert groups["unit_count"][0] == 0
    assert state.tables["sp2_territories"]["population_15_65"].sum() == 569


@pytest.mark.parametrize(("unit", "status"), [(3, 0), (1, 4), (1, 5)])
def test_disband_refuses_foreign_deploying_and_attacking_units(unit, status):
    state = world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(status).alias("status")
    )
    order = SP2MilitaryAction(
        actor_country_id=1, player_id="me", action_type="disband_unit", unit_id=unit
    )
    before = dict(state.tables)
    assert order_blocker(state.tables, order)
    assert not execute_military_action(state, order).accepted
    assert all(table.equals(state.tables[key]) for key, table in before.items())
