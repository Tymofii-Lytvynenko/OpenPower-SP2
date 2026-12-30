"""Thematic map legend layout, SDK ranking and local presentation selection."""

from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
from sp2.client_presentation import _context_actions, owner_color, region_colors
from sp2.inspection import inspect_sp2_country_economy
from sp2.map_modes import GRADIENT, ThematicMaps, country_ranking, rank_color
from sp2.politics_ui_diplomacy import Proposal, Relations
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES


def snapshot():
    return SimpleNamespace(
        globals={
            "sp2_country_labels": {"2": "Country Two (TWO)"},
            "sp2_player_country_id": 1,
        },
        tables={
            "sp2_territories": pl.DataFrame(
                {"id": [1, 2, 3, 4], "country_id": [1, 2, 2, 3]}
            ),
            "sp2_countries": pl.DataFrame(
                {
                    "id": [3, 1, 4, 2, 5, 6],
                    "activated": [True, True, False, True, True, True],
                    "gvt_approval": [0.25, 0.25, 1.0, 0.8, -1.0, None],
                    "economic_rank": [1, 3, 4, 2, 0, None],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [40.0]}
            ),
        },
    )


def test_sdk_country_order_and_control():
    state = snapshot()
    assert country_ranking(state, "gvt_approval") == (2, 3, 1)
    assert country_ranking(state, "economic_rank") == (3, 2, 1)
    assert not country_ranking(state, "human_development")
    maps = ThematicMaps(region_colors)
    assert maps.colors(state)[1] == owner_color(1)
    maps.mode = "approval"
    assert maps.colors(state) == {
        1: rank_color(1 / 3),
        2: (255, 0, 0),
        3: (255, 0, 0),
        4: rank_color(2 / 3),
    }
    assert GRADIENT[0] == (255, 0, 0) and GRADIENT[-1] == (0, 0, 255)


def test_gdp_growth_uses_signed_rates_and_excludes_missing_observations():
    state = snapshot()
    countries = state.tables["sp2_countries"].with_columns(
        pl.Series("code", ["C", "A", "D", "B", "E", "F"])
    )
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.gdp_growth"
    maps = ThematicMaps(region_colors)
    state.tables["sp2_countries"] = countries.with_columns(
        pl.Series("gdp_growth", [None, -1.0, 5.0, float("nan"), None, None])
    )
    maps.menu(state, frame)
    assert maps.mode == "political"
    assert inspect_sp2_country_economy(state, "C").gdp_growth is None
    state.tables["sp2_countries"] = countries.with_columns(
        pl.Series("gdp_growth", [-2.0, -0.25, 5.0, 0.05, -1.0, None]),
        pl.Series("gdp_value", [500, 400, 300, 200, 100, 0]),
    )
    maps.menu(state, frame)
    assert maps.mode == "gdp_growth"
    assert inspect_sp2_country_economy(state, "C").gdp_growth == -2.0
    keys = [key for key, _ in frame.ui.submenu.call_args.args[1]]
    assert keys.index("map.thematic.gdp_growth") == keys.index("map.thematic.gdp") + 1
    assert country_ranking(state, "gdp_growth") == (2, 1, 3)
    assert maps.colors(state)[4] == rank_color(1 / 3)
    frame.ui.ranked_legend.return_value = None
    maps.legend(state, frame, 1)
    title, rows, _ = frame.ui.ranked_legend.call_args.args
    assert title == "GDP Growth"
    assert [row[0] for row in rows] == ["2", "1", "3"]


def test_geographic_keeps_every_pick_id_and_restores_political_colors():
    state = snapshot()
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.geographic"
    maps.menu(state, frame)
    assert frame.ui.submenu.call_args.args[1][0] == ("map.thematic.geographic", "Geographic")
    assert maps.overlay_key() == ("geographic", None)
    assert maps.colors(state) == dict.fromkeys([1, 2, 3, 4], (0, 0, 0, 0))
    maps.legend(state, frame, 2)
    frame.ui.ranked_legend.assert_not_called()
    frame.select_target.assert_not_called()
    frame.ui.submenu.return_value = "map.thematic.political"
    maps.menu(state, frame)
    assert frame.ui.submenu.call_args.kwargs["selected"] == "map.thematic.geographic"
    assert maps.colors(state) == region_colors(state)


def test_empire_combines_control_and_treaties_without_inventing_foreign_relations():
    state = snapshot()
    state.tables["sp2_territories"] = pl.DataFrame({
        "id": list(range(1, 10)),
        "country_id": [1, 1, 2, 2, 3, 5, 6, 1, 3],
        "military_owner_id": [1, 2, 1, 2, 3, 5, 6, None, 2],
    })
    state.tables["sp2_treaties"] = pl.DataFrame({
        "treaty_type": [0, 2, 0],
        "is_active": [True, True, False],
        "side_a_active": [[1, 2, 3, 4], [1], [1, 6]],
        "side_b_active": [[], [5], []],
    })
    state.tables["sp2_wars"] = pl.DataFrame({
        "attacking_side": [[3]], "defending_side": [[1]], "is_active": [True],
    })
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.empire"
    frame.ui.ranked_legend.return_value = "2"
    maps.menu(state, frame)
    assert list(dict(frame.ui.submenu.call_args.args[1]))[:3] == [
        "map.thematic.geographic", "map.thematic.empire", "map.thematic.political",
    ]
    maps.legend(state, frame, 1)
    assert maps.overlay_key() == ("empire", 1)
    colors = maps.colors(state)
    assert colors == {
        1: (129, 185, 117, 200), 2: (218, 220, 97, 200),
        3: (213, 129, 62, 200), 4: (121, 149, 175, 200),
        5: (142, 28, 37, 200), 6: (129, 195, 194, 200),
        7: (0, 0, 0, 0), 8: (0, 0, 0, 0), 9: (142, 28, 37, 200),
    }
    title, rows, palette, labels = frame.ui.ranked_legend.call_args.args
    assert title == "Empire" and labels == ("ALLY", "SELECTED", "ENEMY")
    assert palette == (colors[4][:3], colors[1][:3], colors[5][:3])
    assert [row[0] for row in rows] == ["1", "2"]
    assert rows[0][3:] == (None, True) and rows[1][3:] == (40.0, False)
    frame.select_target.assert_called_once_with("2", False)
    frame.ui.ranked_legend.return_value = None
    maps.legend(state, frame, 2)
    assert maps.overlay_key() == ("empire", 2)
    assert maps.colors(state)[4] == colors[1]
    assert state.globals["sp2_player_country_id"] == 1
    frame.net_client.send_action.assert_not_called()


def test_missing_military_control_hides_empire_and_preserves_picking():
    state = snapshot()
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.empire"
    maps.menu(state, frame)
    assert maps.mode == "political"
    maps.mode = "empire"
    assert maps.colors(state) == region_colors(state)
    maps.legend(state, frame, 1)
    frame.ui.ranked_legend.assert_not_called()


def test_original_submenu_and_ranking_only_inspect_a_country():
    state = snapshot()
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.approval"
    frame.ui.ranked_legend.return_value = "2"
    maps = ThematicMaps(region_colors)
    maps.menu(state, frame)
    items = dict(frame.ui.submenu.call_args.args[1])
    assert frame.ui.submenu.call_args.kwargs["selected"] == "map.thematic.political"
    assert set(items) == {
        "map.thematic.geographic",
        "map.thematic.political",
        "map.thematic.relations",
        "map.thematic.approval",
        "map.thematic.economic_rank",
    }
    maps.legend(state, frame, 1)
    title, rows, colors = frame.ui.ranked_legend.call_args.args
    assert title == "Government Approval" and colors == GRADIENT
    assert rows[0] == ("2", "TWO", "Country Two", 40.0, False)
    assert rows[-1][-1] is True
    frame.select_target.assert_called_once_with("2", False)
    frame.net_client.send_action.assert_not_called()
    assert state.globals["sp2_player_country_id"] == 1
    frame.ui.submenu.return_value = "map.thematic.political"
    maps.menu(state, frame)
    maps.legend(state, frame, 1)
    assert frame.ui.ranked_legend.call_count == 1
    assert maps.colors(state) == region_colors(state)


def test_production_submenu_ranks_controlled_regions_and_lists_effective_country_supply():
    state = snapshot()
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.production.cereals"
    frame.ui.ranked_legend.return_value = None
    maps.menu(state, frame)
    assert maps.mode == "political"
    assert not frame.ui.submenu.call_args.kwargs["children"]
    state.globals["sp2_resource_labels"] = {"cereals": "Grain"}
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [1, 2, 3, 3]),
        pl.Series(
            "resource_production",
            [
                [10.0] * 27,
                [20.0] * 26 + [1.0],
                [900.0] * 27,
                [100.0] * 27,
            ],
        ),
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("production_factor", [1.0, 1.0, 1.0, 0.25, 1.0, 1.0]),
        pl.Series("gvt_type", [1, 9, 9, 9, 9, 9]),
    )
    state.tables["sp2_country_resources"] = pl.DataFrame(
        {
            "id": [1, 2, 3, 4],
            **{
                key + "_export_desired": [4.0, 9.0, 8.0, 100.0]
                for key in SP2_RESOURCE_PREFIXES
            },
        }
    )
    maps.menu(state, frame)
    items = frame.ui.submenu.call_args.kwargs["children"]["map.thematic.production"]
    assert items[0] == ("map.thematic.production.cereals", "Grain")
    assert len(items) == 27 and items[-1][0] == "map.thematic.production.market_ad"
    assert maps.overlay_key() == ("production.cereals", None)
    # Effective regional volumes are 10, 5, 0 (occupied) and 12.5 (anarchy).
    assert maps.colors(state) == {
        1: rank_color(0.75),
        2: rank_color(0.5),
        3: rank_color(0.25),
        4: rank_color(1.0),
    }
    maps.legend(state, frame, 1)
    title, rows, gradient = frame.ui.ranked_legend.call_args.args
    assert title == "Resource: Grain" and gradient == GRADIENT
    assert [row[0] for row in rows] == ["2", "3", "1"]
    frame.ui.submenu.return_value = "map.thematic.production"
    maps.menu(state, frame)
    assert maps.mode == "production.cereals"
    assert frame.ui.submenu.call_args.kwargs["selected"] == items[0][0]
    for key, _ in items:
        frame.ui.submenu.return_value = key
        maps.menu(state, frame)
        assert maps.overlay_key() == (key.removeprefix("map.thematic."), None)
        assert len(maps.colors(state)) == 4
    frame.net_client.send_action.assert_not_called()
    frame.select_target.assert_not_called()
    state.tables.pop("sp2_country_resources")
    assert maps.colors(state) == region_colors(state)


def test_density_globe_uses_land_and_legend_averages_total_area_by_region(tmp_path):
    from sp2.world_provider import region_areas

    table = tmp_path / "REGION.tsv"
    table.write_text(
        "ID\tREGION_ID\tAREA_WATER\tARABLE_LAND\tFOREST_LAND\tPARKS_LAND\tNOT_USED_LAND\n"
        "1\t4\t0\t0\t0\t0\t0\n"
        "2\t1\t90\t1\t2\t3\t4\n"
        "3\t2\t0\t5\t5\t5\t5\n"
        "4\t3\t0\t1\t0\t0\t0\n",
        encoding="utf-8",
    )
    areas = region_areas(table)
    assert areas.filter(pl.col("id") == 1).row(0, named=True) == {
        "id": 1, "area_land": 10.0, "area_water": 90.0, "area_total": 100.0,
    }
    state = snapshot()
    state.tables["sp2_territories"] = (
        state.tables["sp2_territories"]
        .join(areas, on="id", how="left")
        .with_columns(
            pl.Series("population_15", [100, 20, 4, 40]),
            population_15_65=0,
            population_65=0,
        )
    )
    maps = ThematicMaps(region_colors)
    maps.mode = "density"
    assert maps.colors(state) == {
        1: rank_color(1),
        2: rank_color(1 / 3),
        3: rank_color(2 / 3),
        4: owner_color(3),
    }
    assert country_ranking(state, "density") == (2, 1)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].drop("area_total")
    assert maps.colors(state) == region_colors(state)


def test_resource_balance_ranks_surplus_and_shortfall_without_market_flows():
    state = snapshot()
    state.tables["sp2_country_resources"] = pl.DataFrame(
        {
            "id": [1, 2, 3, 4],
            "cereals_export": [0.0, 0.0, 900.0, 1.0],
            **{
                key + "_export_desired": [10.0, 9.0, 1.0, 30.0]
                for key in SP2_RESOURCE_PREFIXES
            },
            **{
                key + "_import_desired": [8.0, 5.0, 5.0, 1.0]
                for key in SP2_RESOURCE_PREFIXES
            },
        }
    )
    assert country_ranking(state, "balance") == (2, 1, 3)
    state.tables["sp2_country_resources"] = state.tables["sp2_country_resources"].drop(
        "market_ad_import_desired"
    )
    assert not country_ranking(state, "balance")


def test_context_targets_clicked_region_and_political_owner_without_orders():
    state = snapshot()
    frame = Mock(selected_unit_id=None, selected_region_id=3)
    frame.ui.menu_item.side_effect = lambda _, test_id: test_id == "map.inspect"
    maps = ThematicMaps(region_colors)
    _context_actions(state, frame, maps, Relations(), Proposal())
    frame.select_region.assert_called_once_with(3)
    frame.open_panel.assert_called_once_with("INSPECTOR")
    frame.select_target.assert_not_called()
    frame.ui.menu_item.side_effect = lambda _, test_id: (
        test_id == "map.open.country_more_info"
    )
    _context_actions(state, frame, maps, Relations(), Proposal())
    frame.select_target.assert_called_once_with("2", False)
    frame.open_panel.assert_called_with("COUNTRY_MORE_INFO")
    frame.select_region.assert_called_once_with(3)
    frame.net_client.send_action.assert_not_called()
    assert state.globals["sp2_player_country_id"] == 1


def test_relation_mode_uses_inspected_country_and_observed_pairs():
    state = snapshot()
    maps = ThematicMaps(region_colors)
    maps.mode = "relations"
    frame = Mock()
    frame.ui.ranked_legend.return_value = None
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [100.0, -100.0]}
    )
    maps.legend(state, frame, 2)
    title, rows, colors, labels = frame.ui.ranked_legend.call_args.args
    assert title == "Diplomatic Relations" and labels == ("GOOD", "BAD")
    assert colors[0] == (82, 205, 68) and colors[-1] == (204, 0, 0)
    assert [r[0] for r in rows] == ["2", "1", "3"] and rows[0][3] is None
    assert maps.colors(state) == {
        1: colors[0],
        2: (242, 226, 186),
        3: (242, 226, 186),
        4: colors[-1],
    }
    key = maps.overlay_key()
    maps.legend(state, frame, 1)
    assert maps.overlay_key() != key
    assert maps.colors(state)[4] == owner_color(3)
    assert state.globals["sp2_player_country_id"] == 1


def test_regional_population_ranks_territories_and_lists_country_totals():
    state = snapshot()
    maps = ThematicMaps(region_colors)
    maps.mode = "population"
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("population_15", [9, 6, 5, None]),
        pl.lit(0).alias("population_15_65"),
        pl.lit(1).alias("population_65"),
    )
    assert maps.colors(state) == {
        1: rank_color(1),
        2: rank_color(2 / 3),
        3: rank_color(1 / 3),
        4: owner_color(3),
    }
    assert country_ranking(state, "population") == (2, 1)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("population_65", [1, 1, None, 1])
    )
    assert country_ranking(state, "population") == (1,)
    state.tables["sp2_territories"] = state.tables["sp2_territories"].drop(
        "population_65"
    )
    assert maps.colors(state) == region_colors(state)
