from types import SimpleNamespace
from unittest.mock import Mock, patch

import polars as pl
from sp2.battle_map import battle_markers
from sp2.battle_window import BattleOverview


def snapshot():
    return SimpleNamespace(
        globals={"sp2_player_country_id": 5},
        tables={
            "sp2_combat_arenas": pl.DataFrame(
                {
                    "arena_id": [7, 8],
                    "region_id": [10, 10],
                    "is_active": [True, False],
                    "attacker_countries": [[3, 5], [3]],
                    "defender_countries": [[2], [2]],
                    "rounds_resolved": [2, 4],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [4, 3, 2, 1],
                    "owner_id": [5, 2, 3, 2],
                    "region_id": [10, 10, 9, 10],
                    "status": [5, 2, 1, 4],
                    "longitude": [179.0, -179.0, 80.0, 80.0],
                    "latitude": [20.0, 30.0, 50.0, 5.0],
                }
            ),
        },
    )


def test_contact_midpoint_is_local_across_date_line_and_needs_both_positions():
    state = snapshot()
    markers = battle_markers(state)
    assert markers.select("id", "anchor_latitude", "anchor_longitude").rows() == [
        ("7", 25, -180)
    ]
    state.tables["sp2_unit_groups"] = state.tables["sp2_unit_groups"].with_columns(
        pl.lit(float("nan")).alias("longitude")
    )
    assert battle_markers(state).is_empty()


def test_saved_contact_still_needs_two_live_sides_and_legacy_estimates_are_read_only():
    state = snapshot()
    groups = state.tables["sp2_unit_groups"]
    arenas = state.tables["sp2_combat_arenas"].with_columns(
        pl.Series("longitude", [0.0, None]), pl.Series("latitude", [0.0, None])
    )
    state.tables["sp2_combat_arenas"] = arenas
    assert battle_markers(state).select("anchor_longitude", "anchor_latitude").rows() == [(0, 0)]
    state.tables["sp2_unit_groups"] = groups.filter(pl.col("group_id") != 4)
    assert battle_markers(state).is_empty()
    state.tables["sp2_unit_groups"] = groups
    legacy = arenas.with_columns(pl.lit(None, dtype=pl.Float64).alias("longitude"))
    state.tables["sp2_combat_arenas"] = legacy
    assert battle_markers(state).select("anchor_longitude", "anchor_latitude").rows() == [(-180, 25)]
    assert state.tables["sp2_combat_arenas"] is legacy


def test_actor_not_inspected_country_controls_the_window_and_stale_hits_do_nothing():
    state = snapshot()
    frame = Mock(target_tag="2", activated_battle_id="8")
    panel = BattleOverview()
    panel.activate(state, frame)
    frame.open_panel.assert_not_called()
    frame.activated_battle_id = "7"
    panel.activate(state, frame)
    frame.open_panel.assert_called_once_with("BATTLE_OVERVIEW")
    assert panel.selected == 7 and panel.ally == 5 and panel.observer is None
    other = snapshot()
    other.globals["sp2_player_country_id"] = 9
    panel.activate(other, frame)
    assert panel.observer == 7 and panel.selected is None
    with patch("sp2.battle_window.render_observer", return_value=True) as show:
        assert panel.render(other, frame)
        show.assert_called_once()
        other.tables["sp2_combat_arenas"] = other.tables["sp2_combat_arenas"].tail(1)
        assert not panel.render(other, frame)
        show.assert_called_once()
    assert panel.observer is None
    frame.net_client.send_action.assert_not_called()


def test_ambiguous_arena_cannot_be_picked():
    state = snapshot()
    arena = state.tables["sp2_combat_arenas"].head(1)
    state.tables["sp2_combat_arenas"] = pl.concat([arena, arena])
    assert battle_markers(state).is_empty()
    frame = Mock(activated_battle_id="7")
    BattleOverview().activate(state, frame)
    frame.open_panel.assert_not_called()
