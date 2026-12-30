"""Exercise inspection through the same read-only frame as the pillar tests."""

from dataclasses import replace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.inspection_panels import CountryInformation, DataInspector, RegionInspector
from test_sp2_pillars import snapshot, ui_frame


@pytest.mark.parametrize("military", [2, 1, None, 99])
def test_inspect_political_owner_independently_of_military_control(military):
    state = snapshot()
    state.globals["sp2_country_labels"] = {"1": "A", "2": "B"}
    state.tables["sp2_territories"] = pl.DataFrame(
        {
            "id": [8],
            "country_id": [1],
            "military_owner_id": [military],
            "original_owner_id": [2],
            "infrastructure": [None],
        }
    )
    frame = replace(
        ui_frame("2", "inspector.owner"), selected_region_id=8, select_target=Mock()
    )
    assert RegionInspector().render(state, frame)
    lines = [c.args[0] for c in frame.ui.text.call_args_list]
    assert "Political owner  A" in lines
    assert "Military control  " + {1: "A", 2: "B"}.get(military, "--") in lines
    assert ("Political and military control differ" in lines) == (military == 2)
    frame.select_target.assert_called_once_with("1", True)
    frame.open_panel.assert_called_once_with("COUNTRY_MORE_INFO")
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("owners", [[1], [2, 2], []])
def test_inspector_rejects_missing_or_ambiguous_owner(owners):
    state = snapshot()
    state.tables["sp2_countries"] = pl.DataFrame({"id": owners})
    state.tables["sp2_territories"] = pl.DataFrame({"id": [8], "country_id": [2]})
    frame = replace(
        ui_frame(click="inspector.owner"), selected_region_id=8, select_target=Mock()
    )
    assert RegionInspector().render(state, frame)
    frame.select_target.assert_not_called()
    frame.open_panel.assert_not_called()


def test_country_information_shows_sdk_rates_for_the_current_target_only():
    panel = CountryInformation()
    state = snapshot()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("birth_rate", [0.0406, 0.012]),
        pl.Series("death_rate", [0.0172, None]),
    )
    for target, birth, death in (("1", "4.1%", "1.7%"), ("2", "1.2%", "--")):
        frame = replace(ui_frame(target), is_own_country=target == "1")
        assert panel.render(state, frame)
        frame.ui.window.assert_called_once()
        assert frame.ui.window.call_args.kwargs["layout_template"] == "Country_Information_Window"
        slots = frame.ui.slots.return_value
        slots.button_at.assert_not_called()
        values = {c.args[0]: c.args[1] for c in slots.text.call_args_list}
        assert values["frmPopulation/txtBirthRate"] == birth
        assert values["frmPopulation/txtDeathRate"] == death
        frame.net_client.send_action.assert_not_called()


def test_inspector_searches_hidden_columns_and_invalidates_replaced_table():
    panel = DataInspector()
    ui = ui_frame().ui
    table = pl.DataFrame(
        {
            "id": [1, 2, 3],
            **{f"column_{i}": [0, 0, 0] for i in range(19)},
            "tags": [["A.B"], ["a.b"], ["AxB"]],
        }
    )
    ui.input_text.return_value = True, "A.B"
    ui.combo.return_value = True, 1
    ui.choice.side_effect = lambda key, options, current: int(key.endswith("direction"))
    panel._dataframe(ui, table)
    assert [row[0] for row in ui.table.call_args.args[2]] == ["2", "1"]
    assert table["id"].to_list() == [1, 2, 3]
    panel._dataframe(ui, table.head(1))
    assert [row[0] for row in ui.table.call_args.args[2]] == ["1"]
    ui.input_text.return_value = True, "absent"
    panel._dataframe(ui, table)
    assert ui.table.call_args.args[2] == ()


def test_inspector_shows_public_clock_fields_and_resets_filters_on_target_change():
    panel = DataInspector()
    panel.selected, panel.page, panel.order, panel.query = "[Table] x", 1, "id", "old"
    state = snapshot()
    state.time = Mock(total_minutes=329, is_paused=True, speed_level=1)
    frame = ui_frame()
    frame.ui.combo.side_effect = lambda label, index, items, **kw: (
        True,
        items.index("[Obj] Time"),
    )
    assert panel.render(state, frame)
    assert frame.ui.table.call_args.args[2] == (
        ("total_minutes", "329"),
        ("is_paused", "True"),
        ("speed_level", "1"),
    )
    assert (panel.page, panel.order, panel.query) == (0, "", "")
    frame.net_client.send_action.assert_not_called()
