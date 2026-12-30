"""Saved strategic stacks and the SDK Earth strength overlay."""

import struct
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.client_presentation import region_colors
from sp2.map_modes import ThematicMaps, country_ranking, rank_color
from sp2.military_panels import _strategic
from sp2.world_provider import _validate_imported_missiles
from test_map_modes import snapshot

from sp2_importer.country_save_decoder import (
    SP2MissileSaveRecord,
    _read_missiles,
    missiles_to_polars,
)
from sp2_importer.save_importer import GolemBufferReader


def test_counted_v7_lists_preserve_alignment_without_position_fields():
    ground = struct.pack("<5IffBI", 1, 4, 19, 2, 3, 0.0, 0.0, 0, 0)
    attached = struct.pack("<5IffBI", 1, 5, 17, 2, 8, 0.0, 0.0, 1, 74)
    reader = GolemBufferReader(ground + attached + b"NEXT")
    rows = _read_missiles(reader, 2, submarine=False) + _read_missiles(
        reader, 2, submarine=True
    )
    assert reader.read_bytes(4) == b"NEXT"
    assert rows == (
        SP2MissileSaveRecord(4, 19, 2, 3, False, 0),
        SP2MissileSaveRecord(5, 17, 2, 8, True, 74),
    )
    table = missiles_to_polars([SimpleNamespace(missiles=rows)])
    assert missiles_to_polars([]).schema == table.schema
    assert table.columns == [
        "missile_id",
        "design_id",
        "country_id",
        "quantity",
        "from_sub",
        "sub_id",
    ]
    with pytest.raises(ValueError, match="Duplicate"):
        missiles_to_polars([SimpleNamespace(missiles=rows * 2)])
    with pytest.raises(ValueError, match="EOF"):
        _read_missiles(GolemBufferReader(ground[:-1]), 2, submarine=False)


@pytest.mark.parametrize(
    "record",
    [
        (0, 19, 2, 3, 0, 0),
        (4, 0, 2, 3, 0, 0),
        (4, 19, 3, 3, 0, 0),
        (4, 19, 2, 0, 0, 0),
        (4, 19, 2, 3, 1, 0),
        (4, 19, 2, 3, 0, 74),
    ],
)
def test_malformed_roster_is_not_published(record):
    reader = GolemBufferReader(struct.pack("<5I8xBI", 1, *record))
    with pytest.raises(ValueError, match="Invalid missile roster"):
        _read_missiles(reader, 2, submarine=False)


def strategic_snapshot():
    state = snapshot()
    state.tables["sp2_missiles"] = pl.DataFrame(
        {
            "country_id": [1, 1, 2, 4],
            "design_id": [7, 8, 7, 8],
            "quantity": [1, 1, 3, 40],
            "from_sub": [False, True, False, True],
        }
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame(
        {
            "design_id": [7, 8],
            "unit_type_id": [20, 18],
            "missile_damage": [1, 2],
        }
    )
    state.tables["sp2_unit_type_characteristics"] = pl.DataFrame(
        {
            "unit_type_id": [18, 20],
            "level": [2, 1],
            "missile_damage": [3.0, 1.0],
        }
    )
    return state


@pytest.mark.parametrize("key", ["unit_id", "owner_id", "design_id"])
def test_import_requires_matching_carrier_and_design(key):
    state = strategic_snapshot()
    roster = state.tables["sp2_missiles"].filter(pl.col("country_id") == 1)
    state.tables["sp2_missiles"] = roster.with_columns(pl.Series("sub_id", [0, 52]))
    carrier = pl.DataFrame({"unit_id": [52], "owner_id": [1], "design_id": [8]})
    state.tables["sp2_units"] = carrier
    _validate_imported_missiles(state)
    state.tables["sp2_units"] = carrier.with_columns((pl.col(key) + 1).alias(key))
    with pytest.raises(ValueError, match="carrier"):
        _validate_imported_missiles(state)
    state.tables["sp2_unit_designs"] = state.tables["sp2_unit_designs"].head(1)
    with pytest.raises(ValueError, match="design"):
        _validate_imported_missiles(state)


def test_relative_strength_uses_both_rosters_and_quantity_without_changing_actor():
    state = strategic_snapshot()
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.nuclear"
    frame.ui.ranked_legend.return_value = None
    maps.menu(state, frame)
    assert frame.ui.submenu.call_args.args[1][-1] == (
        "map.thematic.nuclear",
        "Nuclear Strength",
    )
    assert maps.overlay_key() == ("nuclear", None)
    assert country_ranking(state, "nuclear") == (1, 2)
    assert maps.colors(state) == {
        1: (255, 0, 0, 200),
        2: (*rank_color(0.5), 200),
        3: (*rank_color(0.5), 200),
        4: (0, 0, 0, 0),
    }
    maps.legend(state, frame, 2)
    title, rows, _ = frame.ui.ranked_legend.call_args.args
    assert title == "Nuclear Strength (est.)"
    assert [row[0] for row in rows] == ["1", "2"]
    assert state.globals["sp2_player_country_id"] == 1
    frame.net_client.send_action.assert_not_called()
    frame.target_tag = "2"
    slots = Mock()
    _strategic(state, frame, slots)
    slots.text_at.assert_any_call(
        "frmInner/frmAttackType/cboAttackType", "3", test_id="strategic.inventory.quantity"
    )


@pytest.mark.parametrize(
    "issue", ["old", "empty", "missing", "duplicate", "negative", "nan"]
)
def test_unavailable_strength_never_uses_research_or_partial_rankings(issue):
    state = strategic_snapshot()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1.0).alias("nuclear_ready")
    )
    weights = state.tables["sp2_unit_type_characteristics"]
    if issue == "old":
        del state.tables["sp2_missiles"]
    elif issue == "empty":
        state.tables["sp2_missiles"] = state.tables["sp2_missiles"].clear()
    elif issue == "missing":
        state.tables["sp2_unit_type_characteristics"] = weights.head(1)
    elif issue == "duplicate":
        state.tables["sp2_unit_type_characteristics"] = pl.concat([weights, weights])
    elif issue == "negative":
        state.tables["sp2_missiles"] = state.tables["sp2_missiles"].with_columns(
            pl.lit(-1).alias("quantity")
        )
    else:
        state.tables["sp2_unit_type_characteristics"] = weights.with_columns(
            pl.lit(float("nan")).alias("missile_damage")
        )
    maps = ThematicMaps(region_colors)
    frame = Mock()
    frame.ui.submenu.return_value = "map.thematic.nuclear"
    maps.menu(state, frame)
    assert "map.thematic.nuclear" not in dict(frame.ui.submenu.call_args.args[1])
    assert maps.mode == "political"
    assert not country_ranking(state, "nuclear")
