"""Check the installed unit-list renderer for every country without changing the live principal."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import polars as pl
from sp2 import military_panels
from sp2.interactive import start
from sp2.military_ui_units import DesignSelection, Inventory
from sp2.unit_list import UNIT_ROW
from src.server.session import headless_services
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from test_sp2_pillars import ui_frame


class RenderedRow:
    def __init__(self, key):
        self.key = key
        self.labels = {}

    def button_at(self, slot, _caption, key, **kwargs):
        assert key == self.key and slot == "txtType"
        assert kwargs["size"] == (UNIT_ROW.width, UNIT_ROW.height)
        return False

    def text_at(self, slot, value, **_kwargs):
        assert slot not in self.labels
        self.labels[slot] = value


def _inspect_designs(state, frame, inventory, design, rows, drawn, reference):
    # SDK sp2_unit_list_window_new.cpp:142–156 excludes personnel from design inspection.
    # Drive the sorted row indices reported by the renderer, independently of the table order.
    seen = set()
    text = frame.ui.slots.return_value.text_at
    assert len(rows) == len(drawn)
    with patch("sp2.military_ui_units.monotonic", return_value=100.0):
        for index, uid in enumerate(drawn):
            expected_id, kind, name = reference[uid]
            previous = inventory.selection.design_id
            frame.open_panel.reset_mock()
            selected = inventory.select_rows(frame, rows, index)
            assert [item["unit_id"] for item in selected] == [uid]
            frame.open_panel.assert_not_called()
            assert inventory.selection.design_id == previous
            inventory.select_rows(frame, rows, index)
            if kind == 1:
                frame.open_panel.assert_not_called()
                assert inventory.selection.design_id == previous
                continue
            frame.open_panel.assert_called_once_with("UNIT_DESIGN")
            assert inventory.selection.design_id == expected_id
            if expected_id in seen:
                continue
            seen.add(expected_id)
            text.reset_mock()
            assert design.render(state, frame)
            labels = [
                call.args[1] for call in text.call_args_list
                if call.kwargs.get("test_id") == "unit_design.detail.selected"
            ]
            assert labels == [name], (uid, expected_id, labels, name)
    return len(seen)


def _render(state, country, reference=None):
    drawn = {}

    def capture(anchor, layout, keys, draw):
        assert anchor == "Unit_List_Window_New/frmInner/frmList/frmList" and layout == UNIT_ROW
        for index, key in enumerate(keys):
            uid = int(key.removeprefix("unit_list.view_design."))
            assert uid not in drawn
            row = RenderedRow(key)
            draw(index, row)
            drawn[uid] = row.labels

    inventory = Inventory(DesignSelection())
    windows = {p.id: p.factory() for p in military_panels.panels(unit_list=inventory)}
    frame = ui_frame(str(country))
    frame.ui.row_list.side_effect = capture
    with patch.object(inventory, "select_rows", wraps=inventory.select_rows) as select:
        assert windows["UNIT_LIST"].render(state, frame)
    frame.open_panel.assert_not_called()
    count = 0
    if reference is not None and drawn:
        rows = select.call_args.args[1]
        count = _inspect_designs(state, frame, inventory, windows["UNIT_DESIGN"], rows, drawn, reference)
    frame.net_client.send_action.assert_not_called()
    return drawn, count


def test_all_country_list_rows(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    state = start(SessionRequest(tmp_path, None, PLAYER, "2"), services).state
    t = state.tables
    ids = t["sp2_countries"].filter("activated")["id"].to_list()
    assert len(ids) == 194
    sold = set(t["sp2_selling_units"]["unit_id"])
    labels = state.globals["sp2_unit_type_labels"]
    actual = {}
    empty = 0
    reviewed = 0
    reference = {
        uid: (did, kind, name) for uid, did, kind, name in t["sp2_units"].select(
            "unit_id", "design_id"
        ).join(t["sp2_unit_designs"].select("design_id", "display_type_id", "name"),
               on="design_id", validate="m:1").iter_rows()
    }
    for owner in ids:
        # A separate read-only view for each owner. Never change the server's
        # player ID, controller grants or underlying tables.
        view = replace(state, globals={**state.globals, "sp2_player_country_id": owner})
        rows, count = _render(view, owner, reference)
        reviewed += count
        assert set(rows) == set(t["sp2_units"].filter(pl.col("owner_id") == owner)["unit_id"])
        assert actual.keys().isdisjoint(rows)
        actual.update(rows)
        empty += int(not rows)
        if owner != 2:
            assert _render(state, owner) == ({}, 0)
    assert state.globals["sp2_player_country_id"] == 2
    expected = t["sp2_units"].join(
        t["sp2_unit_designs"].select("design_id", "name", "display_type_id", "cost"), on="design_id"
    ).join(
        t["sp2_unit_groups"].select("owner_id", "group_id", "longitude", "latitude"),
        on=["owner_id", "group_id"],
    )
    assert len(actual) == expected.height == t["sp2_units"].height
    for unit in expected.iter_rows(named=True):
        uid = unit["unit_id"]
        line = actual[uid]
        assert line["txtType"] == labels[str(unit["display_type_id"])]
        assert line["txtName"] == unit["name"]
        assert line["txtQty"] == f"{unit['qty']:,}"
        assert line["txtValue"] == f"{unit['cost']:,.0f}"
        assert line["txtPosition"] == f"{unit['longitude']:.2f} / {unit['latitude']:.2f}"
        assert line["picTraining"] == str(unit["training"])
        assert line.get("picSell") == ("$" if uid in sold else None)
        assert line["txtStatus"] != "N/A" and line["txtUpkeep"] != "N/A"
    print("ROSTER ROWS", len(ids), len(actual), "empty", empty, "listed", len(sold))
    print("ROSTER DESIGNS", reviewed, "owner/design pairs", sum(r[1] == 1 for r in reference.values()), "personnel")
