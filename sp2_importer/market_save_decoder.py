"""Read active production orders and the used-equipment market from a v7 save."""

import struct
from dataclasses import dataclass
from math import isfinite

import polars as pl

from sp2_importer.save_importer import GolemBufferReader

# SDK 1.5.7 Server/Include/sp2_unit_productor.h. Last notification time
# can be uninitialized, and the UI activity flag is recomputed on allocation.
_REQUEST = struct.Struct("<IIIfIII f4xf B3xI")
_FIELDS = {
    "request_id": pl.Int64, "builder_country_id": pl.Int64,
    "destination_country_id": pl.Int64, "design_id": pl.Int64,
    "qty_wanted": pl.Int64, "qty_shipped": pl.Int64, "qty_accumulated": pl.Float64,
    "days_in_production": pl.Float64, "production_speed": pl.Int64,
    "priority": pl.Int64, "bonus_from_tech": pl.Float64,
}


@dataclass(frozen=True)
class ProductionMarket:
    listings: pl.DataFrame
    requests: pl.DataFrame
    next_id: int
    remaining: dict[str, float]
    producer_offset: int


def _producer(data: bytes, day: float, countries: int) -> tuple[GolemBufferReader, int]:
    # GUnitProductor::OnSave follows variable-length movement and battle data.
    # Its final iteration time, next request ID and country count precede the queues.
    if not isfinite(day) or day < 0 or countries < 1:
        raise ValueError("Invalid SP2 producer clock or country count")
    clock = struct.pack("<d", day)
    offset = data.find(clock)
    start = None
    while offset >= 0 and offset + 16 <= len(data):
        next_id, size = struct.unpack_from("<II", data, offset + 8)
        if size == countries and next_id > 0:
            if start is not None:
                raise ValueError("Ambiguous SP2 producer checkpoint")
            start = offset + 16, next_id
        offset = data.find(clock, offset + 1)
    if start is None:
        raise ValueError("Missing SP2 producer checkpoint")
    return GolemBufferReader(data, start[0]), start[1]


def sale_listings(
    data: bytes, day: float, countries: int, reserve_ids: pl.Series,
) -> pl.DataFrame:
    """Cross-check GDataControlLayer's sale set against the independently read roster."""
    return production_market(data, day, countries, reserve_ids).listings


def production_market(
    data: bytes, day: float, countries: int, reserve_ids: pl.Series,
) -> ProductionMarket:
    """Keep the saved per-builder order, including imports ahead of local work."""
    reader, next_id = _producer(data, day, countries)
    producer_offset = reader.pos - struct.calcsize("<dII")
    rows = []
    seen: set[int] = set()
    remaining: dict[str, float] = {}

    def skip_records(width: int) -> None:
        reader.read_bytes(reader.read_u32() * width)

    # SDK sp2_unit_productor.cpp:721–753. Only the active queue is authoritative.
    # The status list can lag and includes orders shown to the paying country.
    for country in range(1, countries + 1):
        records = reader.read_bytes(reader.read_u32() * _REQUEST.size)
        for request in _REQUEST.iter_unpack(records):
            rid, wanted, shipped, credit, design, builder, buyer, age, bonus, speed, priority = request
            if (
                not 0 < rid < next_id or rid in seen or not design
                or builder != country or not 1 <= buyer <= countries
                or not 0 <= shipped <= credit <= wanted or shipped >= wanted or credit - shipped > 1
                or not isfinite(age) or age < 0 or not 0 < bonus <= 5
                or speed > 3 or priority > 3
            ):
                raise ValueError(f"Invalid production request {rid} in builder queue {country}")
            seen.add(rid)
            rows.append((rid, builder, buyer, design, wanted, shipped, credit, age, speed, priority, bonus))
        if reader.read_bytes(1)[0] > 1:
            raise ValueError("Invalid production status flag")
        skip_records(32)
        capacity = struct.unpack("<f", reader.read_bytes(4))[0]
        if not 0 <= capacity <= 1:
            raise ValueError("Invalid production capacity")
        remaining[str(country)] = capacity

    # GGameObjectiveEvaluator stores two country vectors and a vector of
    # pairs. GDataControlLayer then stores nuclear news and casualty totals.
    for width in (4, 4, 8, 4, 12):
        skip_records(width)
    size = reader.read_u32()
    if size > len(reserve_ids):
        raise ValueError("More sale listings than reserve units")
    listed = pl.Series("unit_id", [reader.read_u32() for _ in range(size)], dtype=pl.Int64)
    if listed.n_unique() != size or not listed.is_in(reserve_ids.implode()).all():
        raise ValueError("Duplicate or non-reserve sale listing")
    # The following combat planner vector includes the zero country.
    if not isfinite(reader.read_f64()) or reader.read_u32() != countries + 1:
        raise ValueError("Invalid boundary after SP2 sale listings")
    # The original hash set has no listing IDs. Stable local IDs support
    # subsequent removals and additions through the existing market handler.
    listings = pl.DataFrame(
        {"id": range(1, size + 1), "unit_id": listed.sort()}, schema={"id": pl.Int64, "unit_id": pl.Int64},
    )
    return ProductionMarket(
        listings, pl.DataFrame(rows, schema=_FIELDS, orient="row"), next_id, remaining, producer_offset,
    )
