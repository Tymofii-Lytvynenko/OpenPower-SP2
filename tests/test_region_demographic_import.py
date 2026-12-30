from struct import pack, pack_into

import polars as pl
import pytest

from sp2_importer.save_importer import (
    SP2RegionSaveRecord,
    parse_regions,
    regions_to_polars,
)


def region_data(religions, languages):
    prefix = bytearray(454 + 448)
    pack_into("<IIIqqqfff", prefix, 454, 2, 3, 5, 1, 2, 3, 0.5, 0.75, 0.125)
    maps = b""
    for entries in (religions, languages):
        maps += pack("<I", len(entries))
        maps += b"".join(pack("<iq", key, value) for key, value in entries)
    return bytes(prefix) + maps + pack("<I", 194)


def test_region_maps_preserve_ids_counts_and_offsets():
    raw = region_data([(5, 2**35), (9, 0)], [(61, 123)])
    regions, end, count = parse_regions(raw, 0, 1)
    assert (end, count) == (len(raw) - 4, 194)
    table = regions_to_polars(regions)
    assert table.schema == regions_to_polars([]).schema
    assert table["religion_ids"].to_list() == [[5, 9]]
    assert table["religion_populations"].to_list() == [[2**35, 0]]
    assert table["language_ids"].to_list() == [[61]]
    assert table["language_populations"].dtype == pl.List(pl.Int64)


@pytest.mark.parametrize("entries", [[(1, -1)], [(1, 1), (1, 2)], [(0, 1)]])
def test_invalid_map_is_rejected(entries):
    with pytest.raises(ValueError, match="Invalid religion map"):
        parse_regions(region_data(entries, []), 0, 1)


def test_missing_optional_fields_remain_compatible():
    region = SP2RegionSaveRecord(1, 2, 2, 2, 1, 2, 3, 0.0, 0.0, 0, 0)
    assert regions_to_polars([region])["religion_ids"].to_list() == [[]]
