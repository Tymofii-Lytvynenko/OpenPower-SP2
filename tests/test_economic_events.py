"""Economic events, scheduling and the existing Event_Log bindings."""

from contextlib import nullcontext
from ctypes import c_float
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.economic_events import (
    EVENT_COLUMNS,
    apply_turn_events,
    economic_partners,
    event_draws,
)
from sp2.service_records import NewsPanel
from sp2.systems.sp2_random_events import apply_economic_random_event
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from test_regional_economy import scenario


def event_world():
    state = scenario()
    state.globals["sp2_hourly_callbacks"] = True
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        available_money=pl.Series([-300.0, 500.0]),
        budget_revenue_tax=500.0,
        budget_revenue_exports=200.0,
        budget_revenue_imf=100.0,
        gvt_approval=0.5,
        last_iteration=0.0,
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        **{key: 0.0 for key in EVENT_COLUMNS.values() if key != "economic_depression"},
        economic_depression=pl.when(pl.col("id") == 2).then(1000.0).otherwise(0.0),
    )
    state.tables["sp2_treaties"] = pl.DataFrame(
        {
            "is_active": [True, True, False, True, True],
            "treaty_type": [6, 7, 15, 15, 4],
            "side_a_active": [[1, 2], [1, 2], [2, 3], [3, 4], [2, 4]],
        }
    )
    return state


def test_depression_costs_are_based_on_income_even_in_debt():
    state = event_world()
    assert economic_partners(state.tables["sp2_treaties"], 2) == [1]
    assert economic_partners(state.tables["sp2_treaties"], 3) == [4]
    apply_turn_events(state, [(2, 1.0)])
    countries = state.tables["sp2_countries"]
    assert countries["available_money"].to_list() == [
        -300 - 809 * c_float(0.005).value,
        500 - 807 * c_float(0.01).value,
    ]
    assert countries["gvt_approval"].to_list() == pytest.approx([0.5, 0.4])
    assert state.globals["sp2_economic_events"] == [
        {
            "hour": 24,
            "country": 2,
            "region": 2,
            "event": "economic_depression",
            "partners": 1,
        }
    ]
    raw = state.tables["sp2_territories"]["resource_production"].list.first()
    assert raw.to_list() == [
        100 * (1 - c_float(0.01).value),
        50 * (1 - c_float(0.01).value),
        1,
        1,
    ]


def test_production_floor_excludes_unaffected_countries_and_zero_supply():
    state = event_world()
    state.tables["sp2_country_resources"] = state.tables[
        "sp2_country_resources"
    ].with_columns(cereals_export_desired=0.0)
    apply_economic_random_event(state, "stock_market_crash", 1)
    raw = state.tables["sp2_territories"]["resource_production"]
    assert raw.list.first().to_list() == [100, 50, 1, 0.5]
    assert raw.list.last().to_list() == [
        100 * (1 - c_float(0.02).value),
        50 * (1 - c_float(0.02).value),
        1,
        1,
    ]


def test_preview_is_stable_and_cuts_before_next_event():
    state = event_world()
    cursor = SP2SchedulerSystem()
    initial = cursor.export_persistent_state()
    assert cursor.batch_stop(state, 1440) == 60
    turns = [(1, 1 / 24), (2, 3 / 24)]
    expected = [(2, 3 / 24, 2, "economic_depression", None)]
    assert event_draws(state, turns) == expected
    assert event_draws(state, turns[1:]) == expected
    assert cursor.export_persistent_state() == initial
    assert "sp2_economic_events" not in state.globals
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        activated=False
    )
    assert not event_draws(state, turns)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].drop(
        "economic_boom"
    )
    assert not event_draws(state, turns)


def test_event_location_tracks_key_across_insertions_and_filtering():
    state = event_world()
    state.globals["sp2_player_country_id"] = 1
    apply_turn_events(state, [(2, 1.0)])
    state.tables["sp2_regions"] = pl.DataFrame(
        {"id": [2, 44], "longitude": [90.0, 0.0], "latitude": [45.0, 0.0]}
    )
    frame = Mock()
    frame.ui.viewport_width.return_value = 1280
    frame.ui.viewport_height.return_value = 720
    frame.ui.window.return_value = nullcontext(True)
    slots = frame.ui.slots.return_value
    slots.toggle.return_value = False, True
    slots.button.side_effect = [False, True, True]
    row = Mock()
    row.hitbox.side_effect = [True, False, False]

    def render_rows(anchor, template, keys, draw):
        for index in range(len(keys)):
            draw(index, row)

    frame.ui.row_list.side_effect = render_rows
    panel = NewsPanel()
    assert panel.render(state, frame)
    assert frame.ui.window.call_args.kwargs["frameless"]
    assert frame.ui.row_list.call_args.args[2] == ("economy.24.2",)
    frame.ui.image_at.assert_called_once_with("lstEventLogItem/frmCountry/picFlag", "2")
    records = state.globals["sp2_economic_events"]
    records.append({**records[0], "hour": 25, "region": 44})
    assert panel.render(state, frame)
    frame.focus_point.assert_called_once_with(0.75, 0.25)
    slots.toggle.side_effect = [
        (False, True),
        (True, False),
        (False, True),
        (False, True),
    ]
    assert panel.render(state, frame)
    assert slots.button.call_args.kwargs["enabled"] is False
    frame.focus_point.assert_called_once()
    frame.select_target.assert_not_called()
    state.tables.pop("sp2_regions")
    slots.toggle.side_effect = None
    row.hitbox.side_effect = None
    row.hitbox.return_value = True
    slots.button.side_effect = None
    slots.button.return_value = True
    assert NewsPanel().render(state, frame)
    assert slots.button.call_args.kwargs["enabled"] is False
    frame.focus_point.assert_called_once()


@pytest.mark.parametrize(
    ("event", "rates"),
    [
        ("poor_harvest", [-0.05, -0.02, -0.02, -0.02]),
        ("bountiful_harvest", [0.06, 0, 0.03, 0.03]),
        ("livestock_epidemic", [0, 0, -0.04, -0.02]),
    ],
)
def test_agricultural_events_are_regional_and_do_not_spill_to_partners(event, rates):
    state = event_world()
    regions = state.tables["sp2_territories"]
    state.tables["sp2_territories"] = regions.with_columns(
        economic_depression=0.0,
        **{event: pl.when(pl.col("id") == 44).then(1000.0).otherwise(0.0)},
    )
    apply_turn_events(state, [(1, 1.0)])
    changed = state.tables["sp2_territories"]["resource_production"]
    assert (
        changed[0].to_list()
        == [100 * (1 + c_float(x).value) for x in rates] + [100.0] * 23
    )
    assert changed[1:].equals(regions["resource_production"][1:])
    assert state.globals["sp2_economic_events"][0]["partners"] == 0
    loss = 809 * c_float(0.005).value if event == "livestock_epidemic" else 0.0
    assert state.tables["sp2_countries"]["available_money"].to_list() == [
        -300 - loss,
        500,
    ]


@pytest.mark.parametrize(
    ("kind", "roll", "index", "gain"),
    [
        ("ore", 0.399, 9, 10_000_000),
        ("ore", 0.4, 10, 20_000_000),
        ("ore", 0.8, 11, 1_000_000),
        ("energy", 0.59, 6, 10_000_000),
        ("energy", 0.6, 7, 15_000_000),
    ],
)
def test_resource_discovery_adds_one_resource_to_one_region(kind, roll, index, gain):
    state = event_world()
    original = state.tables["sp2_territories"]
    event = "resource_discovery_" + kind
    apply_economic_random_event(state, event, 1, region_id=44, discovery_roll=roll)
    expected = [100.0] * 27
    expected[index] += gain
    changed = state.tables["sp2_territories"]["resource_production"]
    assert changed[0].to_list() == expected
    assert changed[1:].equals(original["resource_production"][1:])
    assert state.tables["sp2_countries"]["gvt_approval"].to_list() == pytest.approx(
        [0.57, 0.5]
    )


def test_wealth_is_fixed_and_bad_discoveries_cannot_change_the_wrong_country():
    state = event_world()
    before = dict(state.tables)
    with pytest.raises(ValueError, match="owner"):
        apply_economic_random_event(
            state, "resource_discovery_ore", 2, region_id=44, discovery_roll=0.1
        )
    for key, table in state.tables.items():
        assert table.equals(before[key])
    apply_economic_random_event(state, "resource_discovery_wealth", 2, region_id=2)
    assert state.tables["sp2_countries"]["available_money"].to_list() == [
        -300,
        100_000_500,
    ]
    assert state.tables["sp2_territories"].equals(before["sp2_territories"])
