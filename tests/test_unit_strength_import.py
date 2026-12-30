"""Keep total HP and the number of surviving units distinct at the BYOD boundary."""

from dataclasses import replace

import polars as pl
import pytest

from sp2_importer.military_save_decoder import (
    SP2UnitDesignSemantic,
    SP2UnitSemantic,
    units_to_polars,
)

DESIGN = SP2UnitDesignSemantic(5, "Scout", 1, 6, (), display_type_id=9)
UNIT = SP2UnitSemantic(1, 3, 1, hp=201, training=2, design_id=5)


def test_unit_word_is_health_and_residual_damage_survives_conversion():
    definitions = [{"id": 6, "hp": 5}, {"id": 9, "hp": 100}]
    saved = [
        replace(UNIT, unit_id=index, hp=hp)
        for index, hp in enumerate((201, 200, 99, 0), 1)
    ]
    rows = units_to_polars(saved, [DESIGN], definitions)
    assert rows["qty"].dtype == rows["hp"].dtype == pl.Int64
    assert rows.select("hp", "qty").rows() == [(201, 3), (200, 2), (99, 1), (0, 0)]
    assert rows["training"].to_list() == [2] * 4


@pytest.mark.parametrize(
    "designs,definitions",
    [
        ([], [{"id": 9, "hp": 100}]),
        ([DESIGN], []),
        ([DESIGN], [{"id": 9, "hp": 0}]),
        ([DESIGN], [{"id": 9, "hp": False}]),
        ([DESIGN], [{"id": 6, "hp": 5}]),
        ([DESIGN, DESIGN], [{"id": 9, "hp": 100}]),
        ([DESIGN], [{"id": 9, "hp": 100}, {"id": 9, "hp": 50}]),
    ],
)
def test_missing_or_ambiguous_health_is_not_an_implicit_one(designs, definitions):
    with pytest.raises(ValueError):
        units_to_polars([UNIT], designs, definitions)
