from struct import pack_into

import pytest

from sp2_importer.save_importer import parse_regions, regions_to_polars


def test_v7_regional_income_and_production_do_not_consume_identity_maps():
    data = bytearray(454 + 448 + 8 + 12 + 4)
    pack_into("<IIIqqqfff", data, 454, 2, 3, 5, 1, 2, 3, 0.5, 0.75, 0.125)
    output = tuple(2.0**i + 0.0625 for i in range(27))
    pack_into("<28d", data, 454 + 48, 100.125, *output)
    pack_into("<IIqII", data, 454 + 448, 1, 5, 6, 0, 194)
    regions, end, count = parse_regions(bytes(data), 0, 1)
    assert count == 194 and end == len(data) - 4
    (region,) = regions
    assert region.tourism_income == 100.125 and region.resource_production == output
    assert region.religion_count == 1 and region.language_count == 0
    assert region.owner_country_id == 2 and region.military_owner_id == 5
    table = regions_to_polars(regions)
    assert table.schema == regions_to_polars([]).schema
    assert table["tourism_income"].item() == 100.125
    assert table["resource_production"].to_list() == [list(output)]
    pack_into("<d", data, 454 + 56, float("nan"))
    with pytest.raises(ValueError, match="Non-finite economic value"):
        parse_regions(bytes(data), 0, 1)
