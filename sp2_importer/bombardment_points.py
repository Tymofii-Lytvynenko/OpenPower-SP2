"""Optional regional offshore positions from a player's local SP2 installation."""

from math import isfinite
from pathlib import Path
from struct import Struct

import polars as pl

from sp2_importer.combat_data_parser import extract_file_from_glm

_COUNT = Struct("<I")
_REGION = Struct("<II")
_POINT = Struct("<ff")
_SCHEMA = {"region_id": pl.Int64, "longitude": pl.Float64, "latitude": pl.Float64}


def parse_bombardment_points(data: bytes, region_count: int) -> pl.DataFrame:
    """The v7 companion file reserves index zero and serializes regions 1 through N."""
    if len(data) < _COUNT.size or _COUNT.unpack_from(data)[0] != region_count + 1:
        raise ValueError("Bombardment map does not match the region count")
    offset = _COUNT.size
    rows = []
    for expected in range(1, region_count + 1):
        if offset + _REGION.size > len(data):
            raise ValueError("Truncated bombardment region")
        region, count = _REGION.unpack_from(data, offset)
        offset += _REGION.size
        if region != expected or count > (len(data) - offset) // _POINT.size:
            raise ValueError("Invalid bombardment region or point count")
        for _ in range(count):
            x, y = _POINT.unpack_from(data, offset)
            offset += _POINT.size
            if not (isfinite(x) and isfinite(y) and -180 <= x <= 180 and -90 <= y <= 90):
                raise ValueError("Invalid offshore coordinates")
            rows.append((region, x, y))
    if offset != len(data):
        raise ValueError("Unexpected trailing bombardment data")
    return pl.DataFrame(rows, schema=_SCHEMA, orient="row")


def load_bombardment_points(mod: Path, region_count: int) -> pl.DataFrame:
    # SDK 1.5.7 sp2_constants.h:1149 and sp2_data_access_layer.h:784–785.
    loose = mod / "data" / "military" / "bombard.bin"
    raw = loose.read_bytes() if loose.is_file() else extract_file_from_glm(
        mod / "sp2.glm", "./data/military/", "bombard.bin"
    )
    if raw is None:
        return pl.DataFrame(schema=_SCHEMA)
    return parse_bombardment_points(raw, region_count)
