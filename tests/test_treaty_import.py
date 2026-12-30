"""Guard the two BYOD key translations used by treaty eligibility."""

from struct import pack

import pytest

from sp2_importer.gdb_adapter import region_metadata
from sp2_importer.treaty_save_decoder import parse_treaty_section


def test_geography_and_name_skip_missing_region_ids(tmp_path):
    table = tmp_path / "REGION.tsv"
    assert region_metadata(table) == ({}, {})
    table.write_text(
        "ID\tREGION_ID\tCONTINENT\tGEO_GROUP\tREGION_NAME\n"
        "110\t110\t2\t1\t505\n111\t112\t3\t5\t506\n",
        encoding="utf-8-sig",
    )
    assert region_metadata(table) == (
        {110: (2, 1), 112: (3, 5)},
        {"110": 505, "112": 506},
    )
    with table.open("a", encoding="utf-8") as stream:
        stream.write("112\t112\t2\t5\t507\n")
    with pytest.raises(ValueError, match="Duplicate REGION_ID 112"):
        region_metadata(table)
    table.write_text("ID\tCONTINENT_ID\tGEO_GROUP_ID\n1\t2\t3\n")
    with pytest.raises(ValueError, match="REGION_ID"):
        region_metadata(table)


def test_v7_condition_slots_and_country_costs_share_one_record():
    # One country, an empty relation history and one agreement. Different
    # values at each swapped slot expose a second or missing translation.
    payload = (
        pack("<Ifd", 0, 0, 0)
        + pack("<II", 0, 1) * 20
        + pack("<7I", 2, 1, 1, 1, 0, 0, 1)
        + bytes(7 * 4)
        + pack("<I??II?", 6, False, True, 0, 0, True)
        + pack("<6I", 4, 18, 2, 5, 1, 3)
        + pack("<IIIIdI", 1, 1, 1, 1, 12345.125, 0)
        + bytes(3 * 4 + 2 * 27 * 8 + 2 * 4)
    )
    section = parse_treaty_section(payload, 0, nb_country=1)
    assert section.end_offset == len(payload)
    (treaty,) = section.treaties
    assert treaty.conditions == (18, 2, 4, 5, 3, 1)
    assert treaty.eligible_countries == (1,)
    assert treaty.country_costs == ((1, 12345.125),)
