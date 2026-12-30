"""Tests for GolemBufferReader and SP2 .gss GServer::OnSave deserialization (synthetic + local)."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from sp2_importer.save_importer import (
    SP2_SAVE_MAGIC,
    parse_cities,
    parse_regions,
    parse_server_save_block,
    parse_unit_designs,
    parse_unit_groups,
)


def _pack_gstring(text: str) -> bytes:
    encoded = text.encode("utf-16-le")
    return struct.pack("<I", len(text)) + encoded


def test_parse_server_save_block_synthetic() -> None:
    payload = (
        SP2_SAVE_MAGIC
        + struct.pack("<I", 7)
        + struct.pack("<ddd", 12.5, 0.0, 14.235)
        + _pack_gstring("SyntheticGame")
        + struct.pack("<i", 1)
        + _pack_gstring("")
        + struct.pack("<Bi", 0, 0)
        + _pack_gstring("data/database.gdb")
        + struct.pack("<ddddi", 10.0, 12.0, 10.0, 12.6, 0)
    )
    block = parse_server_save_block(payload)
    assert block.version == 7
    assert block.game_time_days == pytest.approx(14.235)
    assert block.server_name == "SyntheticGame"
    assert block.current_db == "data/database.gdb"
    assert block.end_offset == len(payload)


def test_parse_local_captured_usa_saves_if_present() -> None:
    save_dir = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save")
    day0_path = save_dir / "usa_day0.gss"
    day15_path = save_dir / "usa_day15.gss"
    if not (day0_path.is_file() and day15_path.is_file()):
        pytest.skip("Local captured SP2 reference saves not present.")

    day0 = parse_server_save_block(day0_path.read_bytes())
    day15 = parse_server_save_block(day15_path.read_bytes())
    assert day0.version == 7
    assert day15.version == 7
    assert day0.current_db.lower() == "data/database.gdb"
    assert day0.end_offset == 169
    assert day15.end_offset == 169
    assert day0.dal_unit_design_count == 1022
    assert day15.dal_unit_design_count == 1022
    designs0, end0, grp_count0 = parse_unit_designs(day0_path.read_bytes(), 181, 1022)
    designs15, end15, grp_count15 = parse_unit_designs(day15_path.read_bytes(), 181, 1022)
    assert len(designs0) == 1022 and len({d.design_id for d in designs0}) == 1022
    assert len(designs15) == 1022 and len({d.design_id for d in designs15}) == 1022
    assert end0 == 70439 and end15 == 70439
    assert grp_count0 == 1785 and grp_count15 == 1785

    raw0 = day0_path.read_bytes()
    raw15 = day15_path.read_bytes()
    ug0 = parse_unit_groups(raw0, end0 + 4, grp_count0)
    ug15 = parse_unit_groups(raw15, end15 + 4, grp_count15)
    assert ug0.total_units == 9362 and ug15.total_units == 9362
    assert ug0.total_waypoints == 0 and ug15.total_waypoints >= 2
    assert ug0.end_offset == 368827
    assert ug0.next_city_count == 3348 and ug15.next_city_count == 3348

    cities0, c_end0, nb_reg0 = parse_cities(raw0, ug0.end_offset + 4, ug0.next_city_count)
    cities15, c_end15, nb_reg15 = parse_cities(raw15, ug15.end_offset + 4, ug15.next_city_count)
    assert len(cities0) == 3347 and len(cities15) == 3347
    assert c_end0 == 395615
    assert nb_reg0 == 2605 and nb_reg15 == 2605

    regions0, _r_end0, nb_c0 = parse_regions(raw0, c_end0 + 4, nb_reg0)
    regions15, _r_end15, nb_c15 = parse_regions(raw15, c_end15 + 4, nb_reg15)
    assert len(regions0) == 2605 and len(regions15) == 2605
    assert nb_c0 == 194 and nb_c15 == 194
    # Verify real simulated demographic growth between day 0 and day 15!
    pop0 = sum(r.population_15 for r in regions0)
    pop15 = sum(r.population_15 for r in regions15)
    assert pop15 > pop0
    elapsed_days = day15.game_time_days - day0.game_time_days
    assert elapsed_days == pytest.approx(14.2350156, abs=1e-5)
