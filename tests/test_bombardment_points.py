"""Structural tests for the optional local offshore map."""

from struct import pack

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sp2_importer.bombardment_points import (
    load_bombardment_points,
    parse_bombardment_points,
)


def _binary():
    return pack("<IIIffIIIIffff", 4, 1, 1, -179.5, 45, 2, 0, 3, 2, 5, 1, 5.5, 1.5)


def test_only_observed_points_are_imported_in_source_order(tmp_path):
    assert load_bombardment_points(tmp_path, 3).is_empty()
    loose = tmp_path / "data/military/bombard.bin"
    loose.parent.mkdir(parents=True)
    loose.write_bytes(_binary())
    points = load_bombardment_points(tmp_path, 3)
    assert points.rows() == [(1, -179.5, 45.0), (3, 5.0, 1.0), (3, 5.5, 1.5)]
    with pytest.raises(ValueError, match="region count"):
        load_bombardment_points(tmp_path, 2)


@settings(derandomize=True, deadline=None)
@given(st.integers(0, len(_binary()) - 1))
def test_reject_any_truncation(length):
    with pytest.raises(ValueError):
        parse_bombardment_points(_binary()[:length], 3)


@pytest.mark.parametrize("offset, replacement", [
    (4, pack("<I", 0)), (8, pack("<I", 0xFFFFFFFF)), (12, pack("<f", float("nan"))),
    (16, pack("<f", -91)), (12, pack("<f", 181)), (16, pack("<f", float("inf"))),
    (20, pack("<I", 1)), (len(_binary()), b"extra"),
])
def test_no_partial_table_for_invalid_map(offset, replacement):
    data = bytearray(_binary())
    data[offset:offset + len(replacement)] = replacement
    with pytest.raises(ValueError):
        parse_bombardment_points(bytes(data), 3)
