"""The globe exposes only controllable groups from the current snapshot."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.map_groups import deployed_groups, move_selected
from test_military_programs import world
from test_sp2_pillars import ui_frame


def deployed_world():
    state = world()
    state.globals.update(sp2_player_country_id=1, sp2_player_id="me")
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("longitude", [1.5, 2.5, 3.5]),
        pl.Series("latitude", [-1.0, 10.0, 0.0]),
    )
    state.tables["sp2_units"] = pl.DataFrame(
        {"group_id": [1, 1, 2, 3], "owner_id": [1, 1, 1, 2], "qty": [1, 2, 3, 4]}
    )
    return state


def test_map_strength_keeps_the_four_branches_and_ignores_dead_units():
    state = deployed_world()
    state.tables["sp2_units"] = pl.DataFrame({
        "group_id": [1] * 6, "owner_id": [1] * 6,
        "design_id": [10, 11, 12, 13, 10, 99], "qty": [2, 3, 5, 7, 11, 0],
    })
    state.tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [10, 11, 12, 13], "unit_type_id": [1, 2, 3, 4]})
    state.tables["sp2_unit_type_defs"] = pl.DataFrame({"id": [1, 2, 3, 4], "category": [0, 1, 2, 3]})
    assert deployed_groups(state).select(
        "strength", "infantry_count", "ground_count", "naval_count", "air_count"
    ).rows() == [(28, 13, 3, 7, 5)]


@pytest.mark.parametrize("broken", ["missing", "design", "type", "nuclear", "unknown"])
def test_incomplete_design_links_keep_marker_without_misclassifying_strength(broken):
    state = deployed_world()
    tables = state.tables
    tables["sp2_units"] = tables["sp2_units"].with_columns(pl.Series("design_id", [10, 11, 10, 10]))
    tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [10, 11], "unit_type_id": [5, 6]})
    tables["sp2_unit_type_defs"] = pl.DataFrame({"id": [5, 6], "category": [1, 4 if broken == "nuclear" else 2]})
    if broken == "missing":
        del tables["sp2_unit_type_defs"]
    elif broken == "unknown":
        tables["sp2_unit_designs"] = tables["sp2_unit_designs"].head(1)
    elif broken in {"design", "type"}:
        name = "sp2_unit_designs" if broken == "design" else "sp2_unit_type_defs"
        tables[name] = tables[name].vstack(tables[name].tail(1))
    rows = deployed_groups(state).select("id", "strength", "infantry_count", "ground_count", "naval_count", "air_count")
    assert rows.row(0) == ("1", 3, None, None, None, None)
    if broken != "missing":
        assert rows.row(1) == ("2", 3, 0, 3, 0, 0)


def test_move_while_inspecting_foreign_country():
    state = deployed_world()
    frame = replace(ui_frame(target="2"), selected_unit_id="1", selected_region_id=2)
    frame.ui.menu_item.return_value = True
    markers = deployed_groups(state)
    assert markers.select("id", "owner", "strength").rows() == [
        ("1", "1", 3),
        ("2", "1", 3),
    ]
    move_selected(state, frame)
    frame.ui.menu_item.assert_called_once_with("Move", test_id="map.move_selected")
    frame.net_client.send_action.assert_called_once()
    action = frame.net_client.send_action.call_args.args[0]
    assert (
        action.player_id,
        action.actor_country_id,
        action.group_id,
        action.target_region_id,
    ) == ("me", 1, 1, 2)
    assert action.action_type == "move_unit_group"
    frame.ui.close_popup.assert_not_called()


@pytest.mark.parametrize(
    "column, value",
    [
        ("status", 10),
        ("deploy_due_day", 3.5),
        ("region_id", 0),
        ("longitude", float("nan")),
        ("latitude", -91.0),
        ("group_id", 1),
    ],
)
def test_no_invalid_markers(column, value):
    state = deployed_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(value).alias(column)
    )
    assert deployed_groups(state).is_empty()


@pytest.mark.parametrize("owners", [[], [1, 2], [None, 1], [2, 2]])
def test_missing_or_mixed_roster(owners):
    state = deployed_world()
    state.tables["sp2_units"] = pl.DataFrame(
        {"group_id": [1] * len(owners), "owner_id": owners, "qty": [1] * len(owners)},
        schema={"group_id": pl.Int64, "owner_id": pl.Int64, "qty": pl.Int64},
    )
    assert deployed_groups(state).is_empty()


@pytest.mark.parametrize(
    "principal, group, region",
    [
        ("other", "1", 2),
        ("me", "3", 2),
        ("me", "1", 1),
        ("me", None, 2),
        ("me", "1", 0),
    ],
)
def test_no_unauthorized_or_stale_actions(principal, group, region):
    state = deployed_world()
    frame = replace(ui_frame(), selected_unit_id=group, selected_region_id=region)
    frame.net_client.player_id = principal
    move_selected(state, frame)
    frame.ui.menu_item.assert_not_called()
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize(
    "selection,expected",
    [(("2", "1"), [1, 2]), (("1", "3"), []), (("1", "999"), []), (("2",), [])],
)
def test_earth_menu_only_routes_a_current_owned_selection(selection, expected):
    state = deployed_world()
    frame = replace(
        ui_frame(target="2"),
        selected_unit_id="1",
        selected_unit_ids=frozenset(selection),
        selected_region_id=71,
    )
    frame.ui.menu_item.return_value = True
    move_selected(state, frame)
    actions = [call.args[0] for call in frame.net_client.send_action.call_args_list]
    assert [a.group_id for a in actions] == expected
    assert all(a.actor_country_id == 1 and a.target_region_id == 71 for a in actions)
    frame.ui.close_popup.assert_not_called()


def test_sdk_status_distinguishes_deployment_and_combat():
    state = deployed_world()
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.Series("status", [4, 5, 0])
    )
    assert deployed_groups(state).select("id", "readiness_status").rows() == [
        ("2", "attacking")
    ]
    frame = replace(ui_frame(), selected_unit_id="2", selected_region_id=2)
    move_selected(state, frame)
    frame.ui.menu_item.assert_not_called()
