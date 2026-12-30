"""Semantic binary decoder for SP2 v7 military records (designs, groups, units, waypoints, wars).

Verified across all 1,022 GUnitDesign, 1,785 GUnitGroup/GUnitGroupEx, 9,362 GUnit, and
m_CurrentWars records in usa_day0.gss and usa_day15.gss (SDK 1.5.7 GDataAccessLayerServer::OnSave).
"""

from __future__ import annotations

import struct
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import cast

import polars as pl

from sp2_importer.design_prices import DESIGN_FIELDS, design_price
from sp2_importer.save_importer import GolemBufferReader

# SDK 1.5.7 GUnitPathPoint: distance (f32), lon (f32), lat (f32), region_id (u32).
_WAYPOINT = struct.Struct("<fffI")
# SDK 1.5.7 GUnitPath tail: speed_inv, speed, start_time, start_dist, prot_start, prot_end.
_PATH_TAIL = struct.Struct("<6f")
# SDK 1.5.7 GFightingInformation: last_action_clock, no_more_missiles_clock, missile_count,
# must_reload_missiles, will_never_hit + 2-byte MSVC struct alignment padding (24 bytes,
# verified byte-for-byte on 30 fighting units in usa_10.07_2002_war_canada.gss).
_FIGHT_INFO = struct.Struct("<ddiBB2x")


@dataclass(frozen=True)
class SP2PathWaypoint:
    distance: float
    longitude: float
    latitude: float
    region_id: int


@dataclass(frozen=True)
class SP2UnitFightInfo:
    last_action_clock: float
    no_more_missiles_clock: float
    missile_count: int
    must_reload_missiles: bool
    will_never_hit: bool


@dataclass(frozen=True)
class SP2UnitDesignSemantic:
    design_id: int
    name: str
    designer_id: int
    unit_type: int
    spec_levels: tuple[int, ...]
    display_type_id: int | None = None


@dataclass(frozen=True)
class SP2UnitGroupSemantic:
    group_id: int
    owner_id: int
    longitude: float
    latitude: float
    status: int
    region_id: int
    action_at_dest: int
    move_region_id: int
    prev_move_region_id: int
    last_move_value: float
    waypoint_count: int
    unit_count: int
    region_to_bombard: int = 0
    arena_info_id: int = 0
    waypoints: tuple[SP2PathWaypoint, ...] = ()
    path_speed: float = 0.0
    path_start_time: float = 0.0


@dataclass(frozen=True)
class SP2UnitSemantic:
    unit_id: int
    group_id: int
    owner_id: int
    hp: int
    training: int
    design_id: int
    fight_info: SP2UnitFightInfo | None = None


@dataclass(frozen=True)
class SP2WarRecord:
    war_id: int
    master_attacking: int
    master_defending: int
    attacking_side: tuple[int, ...]
    defending_side: tuple[int, ...]
    start_date_raw: int
    attacker_wants_peace: bool
    defender_wants_peace: bool


@dataclass(frozen=True)
class SP2WarSection:
    next_war_id: int
    war_count: int
    active_war_count: int
    end_offset: int
    war_pairs: tuple[tuple[int, int], ...] = ()
    wars: tuple[SP2WarRecord, ...] = ()


def parse_unit_designs_semantic(
    data: bytes,
    start_offset: int,
    count: int,
) -> tuple[list[SP2UnitDesignSemantic], int, int]:
    """Decode `count` GUnitDesign records with semantic designer_id, unit_type, and spec levels."""
    r = GolemBufferReader(data, offset=start_offset)
    designs: list[SP2UnitDesignSemantic] = []
    for _ in range(count):
        did = r.read_u32()
        name = r.read_gstring().strip()
        payload = r.read_bytes(32)
        unit_type = int(payload[5])
        designer_id = int(struct.unpack_from("<I", payload, 6)[0])
        # The contiguous slice included model pieces and omitted armor and countermeasures.
        specs = tuple(payload[offset] for offset in DESIGN_FIELDS.values())
        designs.append(
            SP2UnitDesignSemantic(
                design_id=did,
                name=name,
                designer_id=designer_id,
                unit_type=unit_type,
                spec_levels=specs,
                # The legacy simulation field above reads countermeasures.
                # Preserve its semantics while projecting DESIGN.TYPE_ID for UI.
                display_type_id=payload[28],
            )
        )
    end_offset = r.pos
    next_group_count = r.read_u32() if r.remaining >= 4 else 0
    return designs, end_offset, next_group_count


def _read_group_path(
    r: GolemBufferReader, g_idx: int
) -> tuple[int, tuple[SP2PathWaypoint, ...], float, float]:
    wpc = r.read_u32()
    if wpc > 10_000:
        raise ValueError(
            f"Invalid waypoint_count={wpc} at group {g_idx}, offset {r.pos - 4}."
        )
    if not wpc:
        return 0, (), 0.0, 0.0
    raw_pts = r.read_bytes(wpc * _WAYPOINT.size)
    waypoints = tuple(
        SP2PathWaypoint(float(dist), float(lon), float(lat), int(rid))
        for dist, lon, lat, rid in cast(
            Iterator[tuple[float, float, float, int]], _WAYPOINT.iter_unpack(raw_pts)
        )
    )
    _spd_inv, speed, start_time, _start_dist, _pstart, _pend = cast(
        tuple[float, float, float, float, float, float],
        _PATH_TAIL.unpack(r.read_bytes(_PATH_TAIL.size)),
    )
    return wpc, waypoints, float(speed), float(start_time)


def _read_group_units(
    r: GolemBufferReader, g_idx: int, gid: int, owner_id: int
) -> list[SP2UnitSemantic]:
    uc = r.read_u32()
    if uc > 10_000:
        raise ValueError(
            f"Invalid unit_count={uc} at group {g_idx}, offset {r.pos - 4}."
        )
    result: list[SP2UnitSemantic] = []
    for _ in range(uc):
        uid, hp, training = struct.unpack("<III", r.read_bytes(12))
        has_fight = r.read_bool()
        fight_info: SP2UnitFightInfo | None = None
        if has_fight:
            lac, nmmc, mc, reload_flag, never_hit = cast(
                tuple[float, float, int, int, int],
                _FIGHT_INFO.unpack(r.read_bytes(_FIGHT_INFO.size)),
            )
            fight_info = SP2UnitFightInfo(
                last_action_clock=float(lac),
                no_more_missiles_clock=float(nmmc),
                missile_count=int(mc),
                must_reload_missiles=bool(reload_flag),
                will_never_hit=bool(never_hit),
            )
        design_id = r.read_u32()
        result.append(
            SP2UnitSemantic(
                unit_id=uid,
                group_id=gid,
                owner_id=owner_id,
                hp=hp,
                training=training,
                design_id=design_id,
                fight_info=fight_info,
            )
        )
    return result


def parse_unit_groups_and_units_semantic(
    data: bytes,
    start_offset: int,
    group_count: int,
) -> tuple[list[SP2UnitGroupSemantic], list[SP2UnitSemantic], int, int]:
    """Decode all GUnitGroup, GUnitGroupEx, GUnitPath waypoints, and nested GUnit records."""
    r = GolemBufferReader(data, offset=start_offset)
    groups: list[SP2UnitGroupSemantic] = []
    units: list[SP2UnitSemantic] = []
    for g_idx in range(group_count):
        hdr = r.read_bytes(46)
        gid, owner_id, lon, lat = struct.unpack_from("<IIff", hdr, 0)
        status = int(hdr[16])
        region_to_bombard = int(struct.unpack_from("<H", hdr, 20)[0])
        arena_info_id = int(struct.unpack_from("<I", hdr, 38)[0])

        wpc, waypoints, path_speed, path_start_time = _read_group_path(r, g_idx)

        ex = r.read_bytes(24)
        reg_id, act_dest, move_reg, prev_move_reg, last_move_val = struct.unpack(
            "<IIIId", ex
        )
        group_units = _read_group_units(r, g_idx, gid, owner_id)
        units.extend(group_units)
        groups.append(
            SP2UnitGroupSemantic(
                group_id=gid,
                owner_id=owner_id,
                longitude=float(lon),
                latitude=float(lat),
                status=status,
                region_id=reg_id,
                action_at_dest=act_dest,
                move_region_id=move_reg,
                prev_move_region_id=prev_move_reg,
                last_move_value=float(last_move_val),
                waypoint_count=wpc,
                unit_count=len(group_units),
                region_to_bombard=region_to_bombard,
                arena_info_id=arena_info_id,
                waypoints=waypoints,
                path_speed=path_speed,
                path_start_time=path_start_time,
            )
        )
    end_offset = r.pos
    next_city_count = r.read_u32() if r.remaining >= 4 else 0
    return groups, units, end_offset, next_city_count


def _read_war_record(r: GolemBufferReader, expected_key: int) -> SP2WarRecord:
    """Decode one GWar::Serialize entry (verified byte-for-byte on usa_02.08_2002_war_canada.gss)."""
    wid = r.read_u32()
    if wid == 0 or wid != expected_key:
        raise ValueError(f"Mismatched GWar ID {wid} vs map key {expected_key}")
    master_attacking = r.read_u32()
    master_defending = r.read_u32()
    atk_cnt = r.read_u32()
    if atk_cnt > 500:
        raise ValueError(f"Invalid war attacking_side count={atk_cnt} for war {wid}")
    attacking_side = tuple(r.read_u32() for _ in range(atk_cnt))
    def_cnt = r.read_u32()
    if def_cnt > 500:
        raise ValueError(f"Invalid war defending_side count={def_cnt} for war {wid}")
    defending_side = tuple(r.read_u32() for _ in range(def_cnt))
    start_date_raw = r.read_i64()
    attacker_wants_peace = r.read_bool()
    defender_wants_peace = r.read_bool()
    return SP2WarRecord(
        war_id=wid,
        master_attacking=master_attacking,
        master_defending=master_defending,
        attacking_side=attacking_side,
        defending_side=defending_side,
        start_date_raw=start_date_raw,
        attacker_wants_peace=attacker_wants_peace,
        defender_wants_peace=defender_wants_peace,
    )


def parse_wars_section(data: bytes, treaties_end_offset: int) -> SP2WarSection:
    """Decode m_iNextWarID, m_Wars (<HH> hostile pairs), and m_CurrentWars (GWar records)."""
    r = GolemBufferReader(data, offset=treaties_end_offset)
    next_war_id = r.read_u32()
    wars_count = r.read_u32()
    if wars_count > 50_000:
        raise ValueError(f"Invalid m_Wars count={wars_count} at offset {r.pos - 4}.")
    war_pairs = tuple(
        (int(a), int(b))
        for a, b in struct.iter_unpack("<HH", r.read_bytes(wars_count * 4))
    )
    cur_wars_count = r.read_u32()
    if cur_wars_count > 1000:
        raise ValueError(
            f"Invalid m_CurrentWars count={cur_wars_count} at offset {r.pos - 4}."
        )
    wars: list[SP2WarRecord] = []
    for _ in range(cur_wars_count):
        key = r.read_u32()
        wars.append(_read_war_record(r, key))
    return SP2WarSection(
        next_war_id=next_war_id,
        war_count=wars_count,
        active_war_count=cur_wars_count,
        end_offset=r.pos,
        war_pairs=war_pairs,
        wars=tuple(wars),
    )


def _decode_packed_date_minute(raw_date: int, epoch: datetime) -> int:
    """Convert packed GDateTime (tenths of second, fixed 31-day slots) to elapsed minutes."""
    if raw_date <= 0:
        return 0
    slot, remainder = divmod(raw_date, 864_000)
    year, month_day = divmod(slot, 12 * 31)
    month, day = divmod(month_day, 31)
    try:
        dt = datetime(year, month + 1, day + 1) + timedelta(
            milliseconds=remainder * 100
        )
    except (ValueError, OverflowError):
        return 0
    return max(0, round((dt - epoch) / timedelta(minutes=1)))


def wars_to_polars(
    wars: Sequence[SP2WarRecord], epoch: datetime | None = None
) -> pl.DataFrame:
    """Project decoded GWar records into the authoritative sp2_wars schema."""
    base_epoch = epoch or datetime(2001, 1, 1)
    ordered = sorted(wars, key=lambda w: w.war_id)
    return pl.DataFrame(
        {
            "war_id": [w.war_id for w in ordered],
            "declared_minute": [
                _decode_packed_date_minute(w.start_date_raw, base_epoch)
                for w in ordered
            ],
            "master_attacking": [w.master_attacking for w in ordered],
            "master_defending": [w.master_defending for w in ordered],
            "attacker_wants_peace": [w.attacker_wants_peace for w in ordered],
            "defender_wants_peace": [w.defender_wants_peace for w in ordered],
            "attacking_side": [list(w.attacking_side) for w in ordered],
            "defending_side": [list(w.defending_side) for w in ordered],
            "is_active": [True for _ in ordered],
        },
        schema={
            "war_id": pl.Int64,
            "declared_minute": pl.Int64,
            "master_attacking": pl.Int64,
            "master_defending": pl.Int64,
            "attacker_wants_peace": pl.Boolean,
            "defender_wants_peace": pl.Boolean,
            "attacking_side": pl.List(pl.Int64),
            "defending_side": pl.List(pl.Int64),
            "is_active": pl.Boolean,
        },
    )


def parse_annexations_with_offset(
    data: bytes, wars_end: int, countries: int, regions: int
) -> tuple[dict[int, tuple[int, float]], int]:
    """Read outstanding region IDs, controllers, game-day deadlines, and section end offset."""
    # SDK DAL OnSave:2772–2778, golem_buffer.h:283–295 and
    # sp2_data_access_layer.h:94–100. Country validity includes slot zero.
    reader = GolemBufferReader(data, wars_end)
    reader.read_bytes(countries + 1)
    count = reader.read_u32()
    if count > regions:
        raise ValueError("Invalid annexation count")
    result: dict[int, tuple[int, float]] = {}
    for _ in range(count):
        key, holder, region = reader.read_u32(), reader.read_u32(), reader.read_u32()
        deadline = reader.read_f64()
        if (
            not 0 < key <= regions
            or key != region
            or region in result
            or not 0 < holder <= countries
            or not isfinite(deadline)
            or not 0 <= deadline * 1440 < 2**63
        ):
            raise ValueError("Invalid annexation record")
        result[region] = (holder, deadline)
    return result, reader.pos


def parse_annexations(
    data: bytes, wars_end: int, countries: int, regions: int
) -> dict[int, tuple[int, float]]:
    """Read outstanding region IDs, controllers and absolute game-day deadlines."""
    result, _end = parse_annexations_with_offset(data, wars_end, countries, regions)
    return result


def unit_designs_to_polars(
    designs: list[SP2UnitDesignSemantic], *, infantry_value: float | None = None
) -> pl.DataFrame:
    frame = pl.DataFrame(
        {
            "design_id": [d.design_id for d in designs],
            "name": [d.name for d in designs],
            "designer_id": [d.designer_id for d in designs],
            "unit_type": [d.unit_type for d in designs],
            "display_type_id": [d.display_type_id for d in designs],
        }
    )

    if infantry_value is None:
        return frame
    return frame.with_columns(
        pl.col("display_type_id").alias("unit_type_id"),
        pl.Series(
            "cost",
            [
                design_price(d.display_type_id or 0, d.spec_levels, infantry_value)
                for d in designs
            ],
        ),
        *(
            pl.Series(name, [d.spec_levels[i] for d in designs])
            for i, name in enumerate(DESIGN_FIELDS)
        ),
    )


def unit_groups_to_polars(groups: list[SP2UnitGroupSemantic]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "group_id": [g.group_id for g in groups],
            "owner_id": [g.owner_id for g in groups],
            "longitude": [g.longitude for g in groups],
            "latitude": [g.latitude for g in groups],
            "status": [g.status for g in groups],
            "region_id": [g.region_id for g in groups],
            "action_at_dest": [g.action_at_dest for g in groups],
            "move_region_id": [g.move_region_id for g in groups],
            "waypoint_count": [g.waypoint_count for g in groups],
            "unit_count": [g.unit_count for g in groups],
        }
    )


def units_to_polars(
    units: list[SP2UnitSemantic],
    designs: list[SP2UnitDesignSemantic],
    definitions: list[dict],
) -> pl.DataFrame:
    # SDK sp2_unit_productor.cpp:345–366 and sp2_combat_arena.cpp:894–900.
    # The v7 word is aggregate HP. Preserve the remainder on a damaged unit.
    health = {row["id"]: row["hp"] for row in definitions}
    by_design = {d.design_id: health.get(d.display_type_id) for d in designs}
    if len(health) != len(definitions) or len(by_design) != len(designs):
        raise ValueError("Ambiguous military design or unit type")
    quantities = []
    for unit in units:
        per_unit = by_design.get(unit.design_id)
        if type(per_unit) is not int or per_unit <= 0:
            raise ValueError(f"Missing positive unit HP for design {unit.design_id}")
        quantities.append((unit.hp + per_unit - 1) // per_unit)
    return pl.DataFrame(
        {
            "unit_id": [u.unit_id for u in units],
            "group_id": [u.group_id for u in units],
            "owner_id": [u.owner_id for u in units],
            "hp": pl.Series([u.hp for u in units], dtype=pl.Int64),
            "qty": pl.Series(quantities, dtype=pl.Int64),
            "training": [u.training for u in units],
            "design_id": [u.design_id for u in units],
        }
    )
