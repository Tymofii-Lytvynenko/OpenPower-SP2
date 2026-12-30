from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import patch

import polars as pl
from sp2.battle_observer import _counts, render_observer


class UI:
    def __init__(self, opened=True):
        self.opened = opened
        self.values = {}
        self.tables = {}

    def viewport_width(self):
        return 800

    def viewport_height(self):
        return 600

    @contextmanager
    def window(self, *args, **kwargs):
        yield self.opened

    def slots(self, root):
        return self

    def text(self, path, value, **kwargs):
        self.values[kwargs.get("test_id", path)] = value

    def table(self, name, columns, rows, **kwargs):
        self.tables[name] = rows


def test_observer_counts_sides_and_close():
    ui = UI()
    state = SimpleNamespace(tables={}, globals={})
    frame = SimpleNamespace(ui=ui)
    arena = {"attacker_countries": [2, 3], "defender_countries": [1]}
    counts = {"attacker": [1, 2, 3, 4], "defender": [5, 6, 7, 8]}
    with (
        patch("sp2.battle_observer._counts", return_value=counts),
        patch(
            "sp2.battle_observer.country_label", side_effect=lambda state, cid: str(cid)
        ),
    ):
        assert render_observer(state, frame, arena)
    assert ui.tables["battle.observer.attacker"] == (("2",), ("3",))
    assert ui.values["battle.observer.count.defender.I"] == "5"
    assert ui.values["battle.observer.count.attacker.N"] == "4"
    ui.opened = False
    assert not render_observer(state, frame, arena)


def test_observer_missing_data():
    ui = UI()
    assert render_observer(
        SimpleNamespace(tables={}, globals={}), SimpleNamespace(ui=ui), {}
    )
    assert ui.values["battle.observer.count.attacker.I"] == "—"


def test_counts_use_live_formations_and_reject_missing_links():
    tables = {
        "sp2_arena_unit_positions": pl.DataFrame(
            {
                "arena_id": [9, 9, 9],
                "country_id": [1, 2, 3],
                "unit_type_id": [1, 3, 1],
                "side": ["defender", "attacker", "attacker"],
            }
        ),
        "sp2_unit_groups": pl.DataFrame(
            {
                "group_id": [11, 12, 13],
                "owner_id": [1, 2, 3],
                "region_id": [7, 7, 7],
                "status": [5, 5, 5],
            }
        ),
        "sp2_units": pl.DataFrame(
            {
                "group_id": [11, 12, 13],
                "owner_id": [1, 2, 3],
                "design_id": [1, 3, 1],
                "qty": [10, 4, 7],
            }
        ),
        "sp2_unit_designs": pl.DataFrame(
            {"design_id": [1, 3], "unit_type_id": [1, 3], "cost": [1, 2]}
        ),
        "sp2_unit_type_defs": pl.DataFrame({"id": [1, 3], "category": [0, 1]}),
    }
    state = SimpleNamespace(tables=tables)
    arena = {"arena_id": 9, "region_id": 7}
    assert _counts(state, arena) == {
        "defender": [10, 0, 0, 0],
        "attacker": [7, 4, 0, 0],
    }
    tables["sp2_unit_designs"] = tables["sp2_unit_designs"].filter(
        pl.col("design_id") != 3
    )
    assert _counts(state, arena) is None
