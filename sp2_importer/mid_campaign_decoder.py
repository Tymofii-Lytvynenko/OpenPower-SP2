"""Mid-campaign SP2 v7 save decoders: objectives, launched nukes, and combat arenas.

Verified against SDK 1.5.7:
- Server/Source/sp2_data_access_layer.cpp L2781-2815 (m_PlayerObjectives, m_vGameObjectives, m_LaunchedNukes)
- includes/common_lib/sp2_nuclear_missile.h L165-190 (GLaunchedNuke)
- includes/common_lib/sp2_arena_info.h L45-160 (GArenaInfo, GActorInfo, GUnitTypeCbtInfo)
- includes/SDK/golem_combat_arena.h L38-112 (SDK::Combat::GArena)
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl

from sp2_importer.military_save_decoder import SP2UnitGroupSemantic
from sp2_importer.save_importer import GolemBufferReader

# GNuclearMissile v7 stream order (verified in country_save_decoder.py):
# missile_id (u32), design_id (u32), owner_id (u32), qty (u32), lon (f32), lat (f32),
# from_sub (bool), attached_sub_id (u32) = 29 bytes.
_NUKE_MISSILE = struct.Struct("<IIIIffBI")
# GLaunchedNuke trailing fields: launch_clock (f64), hit_clock (f64),
# target_lon (f32), target_lat (f32), interception_clock (f64),
# amds_intercepted (u8), amds_launched (u8) = 34 bytes.
_NUKE_FLIGHT = struct.Struct("<ddff dBB")

# Verified byte-for-byte on live GArena in usa_10.07_2002_war_canada.gss (1,038 bytes):
# GArenaInfo header: arena_id (u32), lon (f32), lat (f32), furthest_atk (f32),
# furthest_def (f32), winner_side (u32), region_id (u32) = 28 bytes.
_ARENA_HEADER = struct.Struct("<IffffII")
# GActorInfo header: max_frontline (u8), country_id (u16), side (u8), type_count (u32) = 8 bytes.
_ACTOR_HEADER = struct.Struct("<BHBI")
# GUnitTypeCbtInfo v7 wire record: action (u8), position (u8), units_value (f32), qty (u32) = 10 bytes.
_UNIT_TYPE_CBT = struct.Struct("<BBfI")

_SIDE_LABELS = {0: "attacker", 1: "defender"}


@dataclass(frozen=True)
class SP2LaunchedNukeRecord:
    sort_key_day: float
    missile_id: int
    design_id: int
    attacker_country_id: int
    qty: int
    origin_longitude: float
    origin_latitude: float
    from_sub: bool
    sub_id: int
    launch_day: float
    hit_day: float
    target_longitude: float
    target_latitude: float
    interception_day: float
    amds_intercepted: int
    amds_launched: int


@dataclass(frozen=True)
class SP2ObjectivesAndNukes:
    player_objective_count: int
    game_objective_count: int
    launched_nukes: tuple[SP2LaunchedNukeRecord, ...]
    first_nuker_country_id: int
    first_nuke_date_raw: int
    end_offset: int


@dataclass(frozen=True)
class SP2ArenaActorPosition:
    arena_id: int
    country_id: int
    unit_type_id: int
    side: str
    position: float
    action: str
    is_retreating: bool
    last_movement_day: float


@dataclass(frozen=True)
class SP2CombatArenaRecord:
    arena_id: int
    longitude: float
    latitude: float
    region_id: int
    fighting_group_ids: tuple[int, ...]
    attacker_countries: tuple[int, ...]
    defender_countries: tuple[int, ...]
    attacker_losses: tuple[int, ...]
    defender_losses: tuple[int, ...]
    winner_side: int
    actor_positions: tuple[SP2ArenaActorPosition, ...]


def _skip_game_objective(r: GolemBufferReader) -> None:
    """Skip one GGameObjective::Serialize record (type, value, timeout, id, title, buffer)."""
    _otype = r.read_u32()
    r.read_bytes(4)  # m_fValueToReach (f32)
    _timeout = r.read_f64()
    _oid = r.read_u32()
    _title = r.read_gstring()
    buf_len = r.read_u32()
    if buf_len > 1_000_000:
        raise ValueError(f"Invalid GGameObjective buffer length {buf_len}")
    if buf_len:
        r.read_bytes(buf_len)


def _read_launched_nuke(r: GolemBufferReader) -> SP2LaunchedNukeRecord:
    sort_key = r.read_f64()
    mid, did, owner, qty, olon, olat, from_sub, sub_id = cast(
        tuple[int, int, int, int, float, float, int, int],
        _NUKE_MISSILE.unpack(r.read_bytes(_NUKE_MISSILE.size)),
    )
    launch_day, hit_day, tlon, tlat, intercept_day, intercepted, launched_mask = cast(
        tuple[float, float, float, float, float, int, int],
        _NUKE_FLIGHT.unpack(r.read_bytes(_NUKE_FLIGHT.size)),
    )
    if (
        not isfinite(launch_day)
        or not isfinite(hit_day)
        or not isfinite(tlon)
        or not isfinite(tlat)
    ):
        raise ValueError(f"Invalid launched nuke record for missile {mid}")
    return SP2LaunchedNukeRecord(
        sort_key_day=float(sort_key),
        missile_id=int(mid),
        design_id=int(did),
        attacker_country_id=int(owner),
        qty=int(qty),
        origin_longitude=float(olon),
        origin_latitude=float(olat),
        from_sub=bool(from_sub),
        sub_id=int(sub_id),
        launch_day=float(launch_day),
        hit_day=float(hit_day),
        target_longitude=float(tlon),
        target_latitude=float(tlat),
        interception_day=float(intercept_day) if isfinite(intercept_day) else 0.0,
        amds_intercepted=int(intercepted),
        amds_launched=int(launched_mask),
    )


def parse_objectives_and_nukes(
    data: bytes, annexations_end: int
) -> SP2ObjectivesAndNukes:
    """Decode m_PlayerObjectives, m_vGameObjectives, and m_LaunchedNukes after m_AnnexedRegions."""
    r = GolemBufferReader(data, offset=annexations_end)
    player_map_cnt = r.read_u32()
    if player_map_cnt > 1000:
        raise ValueError(f"Invalid m_PlayerObjectives count={player_map_cnt}")
    player_obj_total = 0
    for _ in range(player_map_cnt):
        _player_id = r.read_u32()
        obj_cnt = r.read_u32()
        if obj_cnt > 1000:
            raise ValueError(f"Invalid player objective list count={obj_cnt}")
        for _ in range(obj_cnt):
            _skip_game_objective(r)
        player_obj_total += obj_cnt

    game_obj_cnt = r.read_u32()
    if game_obj_cnt > 1000:
        raise ValueError(f"Invalid m_vGameObjectives count={game_obj_cnt}")
    for _ in range(game_obj_cnt):
        _skip_game_objective(r)

    nuke_cnt = r.read_u32()
    if nuke_cnt > 10_000:
        raise ValueError(f"Invalid m_LaunchedNukes count={nuke_cnt}")
    nukes = tuple(_read_launched_nuke(r) for _ in range(nuke_cnt))
    first_nuker = r.read_u32()
    first_nuke_date = r.read_i64()
    return SP2ObjectivesAndNukes(
        player_objective_count=player_obj_total,
        game_objective_count=game_obj_cnt,
        launched_nukes=nukes,
        first_nuker_country_id=first_nuker,
        first_nuke_date_raw=first_nuke_date,
        end_offset=r.pos,
    )


def launched_nukes_to_polars(
    nukes: Sequence[SP2LaunchedNukeRecord],
    *,
    nearest_region_by_pos: dict[tuple[float, float], tuple[int, int]] | None = None,
) -> pl.DataFrame:
    """Project decoded GLaunchedNuke records into the authoritative sp2_launched_nukes schema."""
    lookup = nearest_region_by_pos or {}
    rows: list[dict[str, object]] = []
    for nuke in nukes:
        target_cid, target_rid = lookup.get(
            (nuke.target_longitude, nuke.target_latitude), (0, 0)
        )
        rows.append(
            {
                "missile_id": nuke.missile_id,
                "attacker_country_id": nuke.attacker_country_id,
                "target_country_id": target_cid,
                "target_region_id": target_rid,
                "qty": max(1, nuke.qty),
                "launch_day": nuke.launch_day,
                "hit_day": nuke.hit_day,
                "amds_launched_mask": nuke.amds_launched,
                "interception_day": nuke.interception_day,
            }
        )
    schema = {
        "missile_id": pl.Int64,
        "attacker_country_id": pl.Int64,
        "target_country_id": pl.Int64,
        "target_region_id": pl.Int64,
        "qty": pl.Int64,
        "launch_day": pl.Float64,
        "hit_day": pl.Float64,
        "amds_launched_mask": pl.Int64,
        "interception_day": pl.Float64,
    }
    return pl.DataFrame(rows, schema=schema)


def _read_actor_positions(
    r: GolemBufferReader, arena_id: int
) -> list[SP2ArenaActorPosition]:
    actor_cnt = r.read_u32()
    if actor_cnt > 500:
        raise ValueError(f"Invalid arena {arena_id} actor count={actor_cnt}")
    positions: list[SP2ArenaActorPosition] = []
    for _ in range(actor_cnt):
        _max_frontline, cid, side_enum, type_cnt = cast(
            tuple[int, int, int, int],
            _ACTOR_HEADER.unpack(r.read_bytes(_ACTOR_HEADER.size)),
        )
        if type_cnt > 64:
            raise ValueError(
                f"Invalid arena {arena_id} actor {cid} unit_type count={type_cnt}"
            )
        side = _SIDE_LABELS.get(side_enum, "attacker")
        for idx in range(type_cnt):
            action_enum, pos_u8, _val, qty = cast(
                tuple[int, int, float, int],
                _UNIT_TYPE_CBT.unpack(r.read_bytes(_UNIT_TYPE_CBT.size)),
            )
            if qty > 0:
                positions.append(
                    SP2ArenaActorPosition(
                        arena_id=arena_id,
                        country_id=cid,
                        unit_type_id=idx + 1,
                        side=side,
                        position=float(pos_u8),
                        action="defending" if action_enum == 1 else "attacking",
                        is_retreating=False,
                        last_movement_day=0.0,
                    )
                )
    return positions


def parse_combat_arenas(
    r: GolemBufferReader, arena_count: int
) -> tuple[SP2CombatArenaRecord, ...]:
    """Decode `arena_count` v7 GArena / SP2::GArenaInfo records from GUnitMover::OnSave."""
    if arena_count > 1000:
        raise ValueError(f"Invalid combat arena count={arena_count}")
    arenas: list[SP2CombatArenaRecord] = []
    for _ in range(arena_count):
        (
            arena_id,
            lon,
            lat,
            _furthest_atk,
            _furthest_def,
            winner_side,
            region_id,
        ) = cast(
            tuple[int, float, float, float, float, int, int],
            _ARENA_HEADER.unpack(r.read_bytes(_ARENA_HEADER.size)),
        )
        # 3 combat sides (Attacker, Defender, CantDetermine) x 5 unit categories.
        losses = struct.unpack("<15I", r.read_bytes(60))
        actor_positions = _read_actor_positions(r, arena_id)

        ug_cnt = r.read_u32()
        if ug_cnt > 10_000:
            raise ValueError(f"Invalid arena {arena_id} unit_group_ids count={ug_cnt}")
        _info_gids = tuple(r.read_u32() for _ in range(ug_cnt))
        atk_cnt = r.read_u32()
        if atk_cnt > 500:
            raise ValueError(f"Invalid arena {arena_id} attacker count={atk_cnt}")
        attackers = tuple(
            int(v) for (v,) in struct.iter_unpack("<H", r.read_bytes(atk_cnt * 2))
        )
        def_cnt = r.read_u32()
        if def_cnt > 500:
            raise ValueError(f"Invalid arena {arena_id} defender count={def_cnt}")
        defenders = tuple(
            int(v) for (v,) in struct.iter_unpack("<H", r.read_bytes(def_cnt * 2))
        )
        fg_cnt = r.read_u32()
        if fg_cnt > 10_000:
            raise ValueError(f"Invalid arena {arena_id} fighting group count={fg_cnt}")
        fighting_groups = tuple(r.read_u32() for _ in range(fg_cnt))
        arenas.append(
            SP2CombatArenaRecord(
                arena_id=arena_id,
                longitude=float(lon),
                latitude=float(lat),
                region_id=region_id,
                fighting_group_ids=fighting_groups,
                attacker_countries=attackers,
                defender_countries=defenders,
                attacker_losses=tuple(int(v) for v in losses[:4]),
                defender_losses=tuple(int(v) for v in losses[5:9]),
                winner_side=winner_side,
                actor_positions=tuple(actor_positions),
            )
        )
    return tuple(arenas)


def arenas_to_polars(
    arenas: Sequence[SP2CombatArenaRecord],
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Project decoded GArena records into sp2_combat_arenas and sp2_arena_unit_positions."""
    arena_rows = [
        {
            "arena_id": a.arena_id,
            "region_id": a.region_id,
            "attacker_country_id": a.attacker_countries[0]
            if a.attacker_countries
            else 0,
            "defender_country_id": a.defender_countries[0]
            if a.defender_countries
            else 0,
            "attacker_countries": list(a.attacker_countries),
            "defender_countries": list(a.defender_countries),
            "attacker_participants": list(a.attacker_countries),
            "defender_participants": list(a.defender_countries),
            "attacker_losses": list(a.attacker_losses),
            "defender_losses": list(a.defender_losses),
            "rounds_resolved": 0,
            "casualties_attacker": sum(a.attacker_losses),
            "casualties_defender": sum(a.defender_losses),
            "is_active": True,
            "winner_country_id": 0,
            "longitude": a.longitude,
            "latitude": a.latitude,
            "fleet_ids": sorted(a.fighting_group_ids) if a.region_id == 0 else [],
        }
        for a in sorted(arenas, key=lambda item: item.arena_id)
    ]
    pos_rows = [
        {
            "arena_id": p.arena_id,
            "country_id": p.country_id,
            "unit_type_id": p.unit_type_id,
            "side": p.side,
            "position": p.position,
            "action": p.action,
            "is_retreating": p.is_retreating,
            "strategy_id": 0,
            "last_movement_day": p.last_movement_day,
        }
        for a in sorted(arenas, key=lambda item: item.arena_id)
        for p in a.actor_positions
    ]
    arenas_df = pl.DataFrame(
        arena_rows,
        schema={
            "arena_id": pl.Int64,
            "region_id": pl.Int64,
            "attacker_country_id": pl.Int64,
            "defender_country_id": pl.Int64,
            "attacker_countries": pl.List(pl.Int64),
            "defender_countries": pl.List(pl.Int64),
            "attacker_participants": pl.List(pl.Int64),
            "defender_participants": pl.List(pl.Int64),
            "attacker_losses": pl.List(pl.Int64),
            "defender_losses": pl.List(pl.Int64),
            "rounds_resolved": pl.Int64,
            "casualties_attacker": pl.Int64,
            "casualties_defender": pl.Int64,
            "is_active": pl.Boolean,
            "winner_country_id": pl.Int64,
            "longitude": pl.Float64,
            "latitude": pl.Float64,
            "fleet_ids": pl.List(pl.Int64),
        },
    )
    positions_df = pl.DataFrame(
        pos_rows,
        schema={
            "arena_id": pl.Int64,
            "country_id": pl.Int64,
            "unit_type_id": pl.Int64,
            "side": pl.Utf8,
            "position": pl.Float64,
            "action": pl.Utf8,
            "is_retreating": pl.Boolean,
            "strategy_id": pl.Int64,
            "last_movement_day": pl.Float64,
        },
    )
    return arenas_df, positions_df


def _waypoint_regions(group: SP2UnitGroupSemantic) -> list[int]:
    """Extract ordered non-zero region waypoints distinct from the group's starting region."""
    seen: list[int] = []
    for pt in group.waypoints:
        rid = pt.region_id
        if rid > 0 and rid != group.region_id and (not seen or seen[-1] != rid):
            seen.append(rid)
    if (
        not seen
        and group.move_region_id > 0
        and group.move_region_id != group.region_id
    ):
        seen.append(group.move_region_id)
    return seen


def _remaining_move_days(group: SP2UnitGroupSemantic, game_time_days: float) -> float:
    if not group.waypoints:
        return 0.0
    total_dist = group.waypoints[-1].distance
    if group.path_speed > 0.0 and isfinite(group.path_speed) and isfinite(total_dist):
        total_days = total_dist / group.path_speed
        elapsed = max(0.0, game_time_days - group.path_start_time)
        return max(0.1, total_days - elapsed)
    return 1.0


def _region_owner_lookup(territories: pl.DataFrame | None) -> dict[int, int]:
    if territories is None or not {"id", "country_id"} <= set(territories.columns):
        return {}
    return {
        int(rid): int(cid)
        for rid, cid in cast(
            list[tuple[int, int | None]],
            territories.select("id", "country_id").iter_rows(),
        )
        if cid is not None
    }


def project_mid_campaign_group_orders(
    groups_df: pl.DataFrame,
    territories_df: pl.DataFrame | None,
    groups: Sequence[SP2UnitGroupSemantic],
    bombarding_groups: Sequence[int],
    game_time_days: float,
) -> pl.DataFrame:
    """Attach moving waypoints, active offshore bombardments, and arena IDs when present."""
    if groups_df.is_empty():
        return groups_df
    by_gid = {g.group_id: g for g in groups}
    ordered_gids = cast(list[int], groups_df["group_id"].cast(pl.Int64).to_list())
    bombard_set = set(bombarding_groups)
    has_moving = any(g.waypoints for g in groups)
    has_bombard = any(
        gid in bombard_set and by_gid[gid].region_to_bombard > 0
        for gid in ordered_gids
        if gid in by_gid
    )
    has_arenas = any(g.arena_info_id > 0 for g in groups)

    additions: list[pl.Series] = []
    if has_moving:
        additions.append(
            pl.Series(
                "path_waypoints",
                [
                    _waypoint_regions(by_gid[gid]) if gid in by_gid else []
                    for gid in ordered_gids
                ],
                dtype=pl.List(pl.Int64),
            )
        )
        additions.append(
            pl.Series(
                "move_days_remaining",
                [
                    _remaining_move_days(by_gid[gid], game_time_days)
                    if gid in by_gid
                    else 0.0
                    for gid in ordered_gids
                ],
                dtype=pl.Float64,
            )
        )
    if has_bombard:
        owner_by_region = _region_owner_lookup(territories_df)
        b_regions: list[int] = []
        atk_cids: list[int] = []
        atk_lons: list[float | None] = []
        atk_lats: list[float | None] = []
        for gid in ordered_gids:
            rec = by_gid.get(gid)
            if rec is not None and gid in bombard_set and rec.region_to_bombard > 0:
                b_regions.append(rec.region_to_bombard)
                atk_cids.append(owner_by_region.get(rec.region_to_bombard, 0))
                atk_lons.append(rec.longitude)
                atk_lats.append(rec.latitude)
            else:
                b_regions.append(0)
                atk_cids.append(0)
                atk_lons.append(None)
                atk_lats.append(None)
        additions.extend(
            [
                pl.Series("bombard_region_id", b_regions, dtype=pl.Int64),
                pl.Series("attack_country_id", atk_cids, dtype=pl.Int64),
                pl.Series("attack_longitude", atk_lons, dtype=pl.Float64),
                pl.Series("attack_latitude", atk_lats, dtype=pl.Float64),
            ]
        )
    if has_arenas:
        additions.append(
            pl.Series(
                "arena_id",
                [
                    by_gid[gid].arena_info_id if gid in by_gid else 0
                    for gid in ordered_gids
                ],
                dtype=pl.Int64,
            )
        )
    return groups_df.with_columns(additions) if additions else groups_df


def _nearest_target_region(
    lon: float,
    lat: float,
    region_coords: Sequence[tuple[int, int, float, float]],
) -> tuple[int, int]:
    if not region_coords:
        return 0, 0
    best_cid, best_rid = 0, 0
    best_dist = float("inf")
    for cid, rid, rlon, rlat in region_coords:
        dx = rlon - lon
        dy = rlat - lat
        d2 = dx * dx + dy * dy
        if d2 < best_dist:
            best_dist = d2
            best_cid, best_rid = cid, rid
    return best_cid, best_rid


def resolve_launched_nukes_table(
    nukes: Sequence[SP2LaunchedNukeRecord],
    regions_df: pl.DataFrame | None,
    territories_df: pl.DataFrame | None,
) -> pl.DataFrame:
    """Project launched nukes and resolve target coordinates against the region graph."""
    owner_by_region = _region_owner_lookup(territories_df)
    coords: list[tuple[int, int, float, float]] = []
    if regions_df is not None and {"id", "longitude", "latitude"} <= set(
        regions_df.columns
    ):
        for rid, rlon, rlat in cast(
            list[tuple[int, float, float]],
            regions_df.filter(pl.col("id") > 0)
            .unique(subset=["id"], keep="first")
            .select("id", "longitude", "latitude")
            .iter_rows(),
        ):
            coords.append((owner_by_region.get(rid, 0), rid, rlon, rlat))
    lookup = {
        (nuke.target_longitude, nuke.target_latitude): _nearest_target_region(
            nuke.target_longitude, nuke.target_latitude, coords
        )
        for nuke in nukes
    }
    return launched_nukes_to_polars(nukes, nearest_region_by_pos=lookup)
