"""Read-only SuperPower 2 save (.gss server / .gsc client) binary reader and decoder.

Verified against SDK 1.5.7 (Server/Source/sp2_server.cpp GServer::OnSave) and
local Steam SP2 v1.5.7 saves (usa_day0.gss / usa_day15.gss):
- Header: magic b"SP2\\x00", uint32 version (7)
- GServer::OnSave block:
    float64 clock, float64 last_speed, float64 game_time_days,
    GString server_name, int32 max_players, GString password, bool private,
    int32 min_ping, GString current_db, float64 prev_sync, float64 half_sec_clock,
    float64 five_sec_clock, float64 next_combat_time, int32 sub_reload_country
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path

import polars as pl

SP2_SAVE_MAGIC = b"SP2\x00"


class GolemBufferReader:
    """Reusable little-endian binary reader for Golem GIBuffer/GOBuffer streams."""

    def __init__(self, data: bytes, offset: int = 0) -> None:
        if not 0 <= offset <= len(data):
            raise ValueError("Buffer offset outside input")
        self._data = data
        self._pos = offset

    @property
    def pos(self) -> int:
        return self._pos

    @property
    def remaining(self) -> int:
        return len(self._data) - self._pos

    def read_bytes(self, count: int) -> bytes:
        # Negative lengths silently rewind a Python slice and desynchronize records.
        if count < 0:
            raise ValueError("Negative byte count")
        if self._pos + count > len(self._data):
            raise ValueError(
                f"Unexpected EOF reading {count} bytes at offset {self._pos} (len={len(self._data)})."
            )
        chunk = self._data[self._pos : self._pos + count]
        self._pos += count
        return chunk

    def read_u32(self) -> int:
        return int(struct.unpack("<I", self.read_bytes(4))[0])

    def read_i32(self) -> int:
        return int(struct.unpack("<i", self.read_bytes(4))[0])

    def read_i64(self) -> int:
        return int(struct.unpack("<q", self.read_bytes(8))[0])

    def read_f64(self) -> float:
        return float(struct.unpack("<d", self.read_bytes(8))[0])

    def read_bool(self) -> bool:
        return bool(self.read_bytes(1)[0])

    def read_gstring(self) -> str:
        char_count = self.read_u32()
        raw = self.read_bytes(char_count * 2)
        return raw.decode("utf-16-le", errors="replace")


@dataclass(frozen=True)
class SP2SaveHeader:
    path: Path
    kind: str  # "server" (.gss) or "client" (.gsc) or "unknown"
    size_bytes: int
    version: int
    game_time_days: float | None
    player_country_id: int | None
    is_valid: bool


@dataclass(frozen=True)
class SP2UnitDesignRecord:
    design_id: int
    name: str
    raw_fixed_payload: bytes


@dataclass(frozen=True)
class SP2UnitGroupSummary:
    group_count: int
    total_units: int
    total_waypoints: int
    end_offset: int
    next_city_count: int


@dataclass(frozen=True)
class SP2CityRecord:
    city_id: int
    population: int


@dataclass(frozen=True)
class SP2RegionSaveRecord:
    region_id: int
    owner_country_id: int
    military_owner_id: int
    original_owner_id: int
    population_15: int
    population_15_65: int
    population_65: int
    infrastructure: float
    telecom_level: float
    religion_count: int
    language_count: int
    tourism_income: float | None = None
    resource_production: tuple[float, ...] = ()
    religion_ids: tuple[int, ...] = ()
    religion_populations: tuple[int, ...] = ()
    language_ids: tuple[int, ...] = ()
    language_populations: tuple[int, ...] = ()


@dataclass(frozen=True)
class SP2ServerSaveBlock:
    version: int
    clock_seconds: float
    last_speed: float
    game_time_days: float
    server_name: str
    max_players: int
    password: str
    is_private: bool
    min_ping: int
    current_db: str
    previous_sync_update: float
    half_second_clock: float
    five_seconds_clock: float
    next_combat_iteration_time: float
    sub_reload_country_id: int
    end_offset: int
    dal_zero_date: int | None = None
    dal_unit_design_count: int | None = None


def discover_sp2_saves(install_root: Path) -> list[Path]:
    """Return all .gss and .gsc save files found in MODS/SP2/save without modifying them."""
    save_dir = Path(install_root) / "MODS" / "SP2" / "save"
    if not save_dir.is_dir():
        return []
    return sorted(
        p for p in save_dir.iterdir() if p.is_file() and p.suffix.lower() in {".gss", ".gsc"}
    )


def inspect_sp2_save(path: Path) -> SP2SaveHeader:
    """Parse an original SP2 .gss (server) or .gsc (client) save header read-only."""
    p = Path(path)
    size = p.stat().st_size
    with p.open("rb") as handle:
        head = handle.read(64)

    if len(head) < 32 or head[:4] != SP2_SAVE_MAGIC:
        return SP2SaveHeader(
            path=p,
            kind="unknown",
            size_bytes=size,
            version=0,
            game_time_days=None,
            player_country_id=None,
            is_valid=False,
        )

    (version,) = struct.unpack_from("<I", head, 4)
    ext = p.suffix.lower()
    if ext == ".gss":
        (game_time_days,) = struct.unpack_from("<d", head, 24)
        return SP2SaveHeader(
            path=p,
            kind="server",
            size_bytes=size,
            version=int(version),
            game_time_days=float(game_time_days),
            player_country_id=None,
            is_valid=True,
        )
    if ext == ".gsc":
        (country_id,) = struct.unpack_from("<I", head, 28)
        return SP2SaveHeader(
            path=p,
            kind="client",
            size_bytes=size,
            version=int(version),
            game_time_days=None,
            player_country_id=int(country_id),
            is_valid=True,
        )
    return SP2SaveHeader(
        path=p,
        kind="unknown",
        size_bytes=size,
        version=int(version),
        game_time_days=None,
        player_country_id=None,
        is_valid=True,
    )


def parse_unit_designs(
    data: bytes,
    start_offset: int,
    count: int,
) -> tuple[list[SP2UnitDesignRecord], int, int]:
    """Decode `count` GUnitDesign::Serialize records starting at start_offset.

    Verified across all 1,022 records in usa_day0.gss and usa_day15.gss:
    each record is uint32 design_id + GString name + 32-byte fixed payload.
    Returns (records, end_offset, next_unit_group_count).
    """
    reader = GolemBufferReader(data, offset=start_offset)
    records: list[SP2UnitDesignRecord] = []
    for _ in range(count):
        design_id = reader.read_u32()
        name = reader.read_gstring().strip()
        raw_fixed = reader.read_bytes(32)
        records.append(
            SP2UnitDesignRecord(
                design_id=design_id,
                name=name,
                raw_fixed_payload=raw_fixed,
            )
        )
    end_offset = reader.pos
    unit_group_count = reader.read_u32() if reader.remaining >= 4 else 0
    return records, end_offset, unit_group_count


def parse_unit_groups(
    data: bytes,
    start_offset: int,
    group_count: int,
) -> SP2UnitGroupSummary:
    """Sequentially decode `group_count` GUnitGroup + GUnitGroupEx + nested GUnit records.

    Verified across all 1,785 groups and 9,362 units in both usa_day0.gss and usa_day15.gss:
    - 42-byte group header
    - uint32 waypoint_count + waypoint_count * 16-byte path waypoints
    - 28-byte GUnitGroupEx tail (region_id, action, move_region, prev_move, last_move_val)
    - uint32 unit_count + unit_count * (13-byte unit header + fight_info if flag + 4-byte design_id)
    """
    reader = GolemBufferReader(data, offset=start_offset)
    total_units = 0
    total_waypoints = 0
    for g_idx in range(group_count):
        reader.read_bytes(46)
        waypoint_count = reader.read_u32()
        if waypoint_count > 10_000:
            raise ValueError(
                f"Invalid waypoint_count={waypoint_count} at group {g_idx}, offset {reader.pos - 4}."
            )
        if waypoint_count:
            reader.read_bytes(waypoint_count * 28)
            total_waypoints += waypoint_count
        reader.read_bytes(24)
        unit_count = reader.read_u32()
        if unit_count > 10_000:
            raise ValueError(
                f"Invalid unit_count={unit_count} at group {g_idx}, offset {reader.pos - 4}."
            )
        for u_idx in range(unit_count):
            reader.read_bytes(12)
            has_fight = reader.read_bool()
            if has_fight:
                raise ValueError(
                    f"Unsupported active fight_info at group {g_idx} unit {u_idx}, offset {reader.pos - 1}."
                )
            reader.read_u32()  # design_id
            total_units += 1
    end_offset = reader.pos
    city_count = reader.read_u32() if reader.remaining >= 4 else 0
    return SP2UnitGroupSummary(
        group_count=group_count,
        total_units=total_units,
        total_waypoints=total_waypoints,
        end_offset=end_offset,
        next_city_count=city_count,
    )


def parse_cities(
    data: bytes,
    start_offset: int,
    city_count: int,
) -> tuple[list[SP2CityRecord], int, int]:
    """Decode `city_count` (uint32 id, uint32 population) city records.

    Index 0 is a 0xFFFFFFFF sentinel; remaining 3,347 entries are real cities.
    Returns (real_cities, end_offset, next_nb_region).
    """
    reader = GolemBufferReader(data, offset=start_offset)
    cities: list[SP2CityRecord] = []
    for _ in range(city_count):
        cid = reader.read_u32()
        pop = reader.read_u32()
        if cid != 0xFFFFFFFF:
            cities.append(SP2CityRecord(city_id=cid, population=pop))
    end_offset = reader.pos
    nb_region = reader.read_u32() if reader.remaining >= 4 else 0
    return cities, end_offset, nb_region


def parse_regions(
    data: bytes,
    start_offset: int,
    nb_region: int,
) -> tuple[list[SP2RegionSaveRecord], int, int]:
    """Decode sentinel GRegion[0] (454B) and all `nb_region` real GRegion[1..nb_region] records.

    Verified across all 2,605 real regions in both usa_day0.gss and usa_day15.gss:
    each real GRegion is 448B fixed prefix (owner, orig_owner, mil_owner, pop_15, pop_15_65,
    pop_65, f32 share, f32 infra, f32 telecom, f64 tourism, 27 f64 outputs, ...) + religion map (u32 + n*12B)
    + language map (u32 + n*12B).
    Returns (regions, end_offset, next_nb_country).
    """
    reader = GolemBufferReader(data, offset=start_offset)
    reader.read_bytes(454)  # index-0 zeroed sentinel GRegion
    regions: list[SP2RegionSaveRecord] = []
    for r_id in range(1, nb_region + 1):
        prefix = reader.read_bytes(448)
        # Verified against Cyprus (cid=45) and Gaza (cid=66) pop_political_control:
        # uint32 order is (owner_id, original_owner_id, military_owner_id).
        owner, orig, mil, p15, p1565, p65, _unk, infra, telecom = struct.unpack_from(
            "<IIIqqqfff", prefix, 0
        )
        # SDK 1.5.7 sp2_region.h:134–143. Regional production precedes
        # government modifiers. Occupied regions still retain their output.
        tourism = struct.unpack_from("<d", prefix, 48)[0]
        production = struct.unpack_from("<27d", prefix, 56)
        if not math.isfinite(tourism) or not all(map(math.isfinite, production)):
            raise ValueError(f"Non-finite economic value at region {r_id}.")
        rc = reader.read_u32()
        if rc > 200:
            raise ValueError(f"Invalid religion_count={rc} at region {r_id}, offset {reader.pos - 4}.")
        religions = [struct.unpack("<iq", reader.read_bytes(12)) for _ in range(rc)]
        lc = reader.read_u32()
        if lc > 300:
            raise ValueError(f"Invalid language_count={lc} at region {r_id}, offset {reader.pos - 4}.")
        languages = [struct.unpack("<iq", reader.read_bytes(12)) for _ in range(lc)]
        for name, entries in (("religion", religions), ("language", languages)):
            if any(key <= 0 or population < 0 for key, population in entries) or len(
                {key for key, _ in entries}
            ) != len(entries):
                raise ValueError(f"Invalid {name} map at region {r_id}.")
        regions.append(
            SP2RegionSaveRecord(
                region_id=r_id,
                owner_country_id=int(owner),
                military_owner_id=int(mil),
                original_owner_id=int(orig),
                population_15=int(p15),
                population_15_65=int(p1565),
                population_65=int(p65),
                infrastructure=float(infra),
                telecom_level=float(telecom),
                religion_count=rc,
                language_count=lc,
                tourism_income=tourism,
                resource_production=production,
                religion_ids=tuple(key for key, _ in religions),
                religion_populations=tuple(pop for _, pop in religions),
                language_ids=tuple(key for key, _ in languages),
                language_populations=tuple(pop for _, pop in languages),
            )
        )
    end_offset = reader.pos
    nb_country = reader.read_u32() if reader.remaining >= 4 else 0
    return regions, end_offset, nb_country


def regions_to_polars(regions: list[SP2RegionSaveRecord]) -> pl.DataFrame:
    """Convert decoded SP2RegionSaveRecord list into a canonical Polars DataFrame."""
    if not regions:
        return pl.DataFrame(
            schema={
                "id": pl.Int64,
                "country_id": pl.Int64,
                "military_owner_id": pl.Int64,
                "original_owner_id": pl.Int64,
                "population_15": pl.Int64,
                "population_15_65": pl.Int64,
                "population_65": pl.Int64,
                "infrastructure": pl.Float64,
                "telecom_level": pl.Float64,
                "tourism_income": pl.Float64,
                "resource_production": pl.List(pl.Float64),
                "religion_ids": pl.List(pl.Int64),
                "religion_populations": pl.List(pl.Int64),
                "language_ids": pl.List(pl.Int64),
                "language_populations": pl.List(pl.Int64),
            }
        )
    return pl.DataFrame(
        {
            "id": [r.region_id for r in regions],
            "country_id": [r.owner_country_id for r in regions],
            "military_owner_id": [r.military_owner_id for r in regions],
            "original_owner_id": [r.original_owner_id for r in regions],
            "population_15": [r.population_15 for r in regions],
            "population_15_65": [r.population_15_65 for r in regions],
            "population_65": [r.population_65 for r in regions],
            "infrastructure": [r.infrastructure for r in regions],
            "telecom_level": [r.telecom_level for r in regions],
            "tourism_income": pl.Series([r.tourism_income for r in regions], dtype=pl.Float64),
            "resource_production": pl.Series(
                [r.resource_production or None for r in regions], dtype=pl.List(pl.Float64)
            ),
            **{name: pl.Series([getattr(r, name) for r in regions], dtype=pl.List(pl.Int64))
               for name in ("religion_ids", "religion_populations", "language_ids", "language_populations")},
        }
    )


def parse_server_save_block(data: bytes) -> SP2ServerSaveBlock:
    """Decode the verified GServer::OnSave block from a version 7 .gss buffer."""
    reader = GolemBufferReader(data)
    magic = reader.read_bytes(4)
    if magic != SP2_SAVE_MAGIC:
        raise ValueError(f"Invalid SP2 save magic: {magic!r}")
    version = reader.read_u32()
    clock_seconds = reader.read_f64()
    last_speed = reader.read_f64()
    game_time_days = reader.read_f64()
    server_name = reader.read_gstring()
    max_players = reader.read_i32()
    password = reader.read_gstring()
    is_private = reader.read_bool()
    min_ping = reader.read_i32()
    current_db = reader.read_gstring()
    previous_sync_update = reader.read_f64()
    half_second_clock = reader.read_f64()
    five_seconds_clock = reader.read_f64()
    next_combat_iteration_time = reader.read_f64()
    sub_reload_country_id = reader.read_i32()
    server_end = reader.pos
    dal_zero_date: int | None = None
    dal_unit_design_count: int | None = None
    if reader.remaining >= 12:
        dal_zero_date = reader.read_i64()
        dal_unit_design_count = reader.read_u32()
    return SP2ServerSaveBlock(
        version=version,
        clock_seconds=clock_seconds,
        last_speed=last_speed,
        game_time_days=game_time_days,
        server_name=server_name,
        max_players=max_players,
        password=password,
        is_private=is_private,
        min_ping=min_ping,
        current_db=current_db,
        previous_sync_update=previous_sync_update,
        half_second_clock=half_second_clock,
        five_seconds_clock=five_seconds_clock,
        next_combat_iteration_time=next_combat_iteration_time,
        sub_reload_country_id=sub_reload_country_id,
        end_offset=server_end,
        dal_zero_date=dal_zero_date,
        dal_unit_design_count=dal_unit_design_count,
    )
