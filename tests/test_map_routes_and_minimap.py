"""Tests for SP2 unit route overlays (UnitRouteOverlay) and Mini_Map focus bindings."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.client_presentation import contribute_client_presentation
from sp2.map_navigation import country_focus_point, map_point, navigation_menu
from sp2.map_routes import selected_group_routes
from sp2.systems.offshore import BOMBARD_REGION
from sp2.systems.sp2_diplomacy import TREATY_ALLIANCE
from sp2.systems.sp2_group_merge import MERGE_WITH
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_MOVING,
    STATUS_PARKED,
)
from src.shared.state import GameState


def _sample_state() -> GameState:
    return GameState(
        globals={"sp2_player_country_id": 1},
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3, 4],
                    "name": ["Alpha", "Beta", "Gamma", "Delta"],
                    "code": ["ALP", "BET", "GAM", "DEL"],
                    "capital_id": [10, 0, 0, 0],
                }
            ),
            "sp2_cities": pl.DataFrame(
                {
                    "id": [10, 20],
                    "region_id": [101, 102],
                    "longitude": [-77.0, 2.35],
                    "latitude": [38.9, 48.85],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [101, 102, 103],
                    "country_id": [1, 2, 3],
                }
            ),
            "sp2_regions": pl.DataFrame(
                {
                    "id": [101, 102, 103, 0, 0],
                    "node_index": [0, 1, 2, 10, 11],
                    "longitude": [-75.0, 2.0, 10.0, -30.0, -15.0],
                    "latitude": [40.0, 48.0, 50.0, 35.0, 36.0],
                }
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "treaty_type": [TREATY_ALLIANCE],
                    "is_active": [True],
                    "side_a_active": [[1, 2]],
                    "side_b_active": [[]],
                }
            ),
            "sp2_wars": pl.DataFrame(
                {
                    "war_id": [1],
                    "is_active": [True],
                    "attacking_side": [[1]],
                    "defending_side": [[3]],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [100, 200, 300, 400, 500],
                    "owner_id": [1, 2, 3, 4, 1],
                    "region_id": [101, 102, 103, 0, 101],
                    "longitude": [-75.0, 2.0, 10.0, -40.0, -75.0],
                    "latitude": [40.0, 48.0, 50.0, 34.0, 40.0],
                    "status": [
                        STATUS_PARKED,
                        STATUS_MOVING,
                        STATUS_ATTACKING,
                        STATUS_MOVING,
                        STATUS_MOVING,
                    ],
                    "path_waypoints": [[102, 103], [101], [101], [0, 0], []],
                    "path_node_ids": [[1, 2], [0], [0], [10, 11], []],
                    "move_city_id": [None, None, None, None, None],
                    "action_at_dest": [0, MERGE_WITH, 0, BOMBARD_REGION, 0],
                    "attack_country_id": [0, 0, 1, 0, 0],
                    "merge_longitude": [None, -74.5, None, None, None],
                    "merge_latitude": [None, 40.5, None, None, None],
                    "attack_longitude": [None, None, -76.0, None, None],
                    "attack_latitude": [None, None, 39.5, None, None],
                }
            ),
        },
    )


def test_selected_group_routes_covers_land_naval_affiliations_and_overrides() -> None:
    state = _sample_state()
    routes = selected_group_routes(
        state, frozenset({"100", "200", "300", "400", "500"})
    )
    by_id = {route.unit_id: route for route in routes}

    # Group 500 has empty waypoints and must not emit a degenerate route.
    assert set(by_id) == {"100", "200", "300", "400"}

    # Own parked group queued to move across two land nodes.
    r100 = by_id["100"]
    assert r100.affiliation == "own"
    assert r100.action_label == "Move"
    assert r100.status_label == "Preparing"
    assert r100.waypoints == ((-75.0, 40.0), (2.0, 48.0), (10.0, 50.0))

    # Allied group merging with exact terminal coordinates.
    r200 = by_id["200"]
    assert r200.affiliation == "allied"
    assert r200.action_label == "Merge"
    assert r200.status_label == "In transit"
    assert r200.waypoints == ((2.0, 48.0), (-74.5, 40.5))

    # Hostile group attacking with exact terminal attack coordinates.
    r300 = by_id["300"]
    assert r300.affiliation == "hostile"
    assert r300.action_label == "Attack"
    assert r300.waypoints == ((10.0, 50.0), (-76.0, 39.5))

    # Neutral fleet traversing water nodes (region_id == 0) via path_node_ids.
    r400 = by_id["400"]
    assert r400.affiliation == "neutral"
    assert r400.action_label == "Bombard"
    assert r400.waypoints == ((-40.0, 34.0), (-30.0, 35.0), (-15.0, 36.0))


def test_country_focus_point_prefers_capital_then_falls_back_to_territory() -> None:
    state = _sample_state()
    # Country 1 has capital city 10 at (-77.0, 38.9).
    cap = country_focus_point(state, "1")
    assert cap is not None
    assert cap[0] == pytest.approx((-77.0 + 180.0) / 360.0)
    assert cap[1] == pytest.approx((90.0 - 38.9) / 180.0)

    # Country 2 has no capital_id (0), so it falls back to territory 102 at (2.0, 48.0).
    fallback = country_focus_point(state, "2")
    assert fallback is not None
    assert fallback[0] == pytest.approx((2.0 + 180.0) / 360.0)
    assert fallback[1] == pytest.approx((90.0 - 48.0) / 180.0)

    assert country_focus_point(state, "not-an-id") is None


def test_camera_shortcuts_preserve_player_and_ignore_unusable_coordinates() -> None:
    from unittest.mock import Mock

    state = _sample_state()
    frame = Mock()
    frame.ui.menu_item.side_effect = lambda label, test_id: test_id == "map.center.home"
    navigation_menu(state, frame, 102)
    frame.focus_point.assert_called_once_with(*country_focus_point(state, "1"))
    frame.select_target.assert_not_called()
    frame.net_client.send_action.assert_not_called()
    state.tables["sp2_regions"] = pl.DataFrame({
        "id": [102, 102], "longitude": [float("nan"), 90.0], "latitude": [0.0, 45.0],
    })
    assert map_point(state, region=102) == (0.75, 0.25)
    frame.ui.menu_item.side_effect = lambda label, test_id: test_id == "map.center.region"
    navigation_menu(state, frame, 102)
    frame.focus_point.assert_called_with(0.75, 0.25)
    del state.tables["sp2_territories"]
    assert country_focus_point(state, "2") is None


def test_sp2_map_presentation_wires_unit_routes_and_country_focus() -> None:
    contribution = contribute_client_presentation()
    assert contribution.ui is not None
    presentation = contribution.ui.map_presentation
    assert presentation is not None
    assert presentation.unit_routes is selected_group_routes
    assert presentation.country_focus is country_focus_point
