"""Mid-campaign SP2 v7 .gss import tests (synthetic binary decoders + live wartime save)."""

from __future__ import annotations

import math
import struct
from datetime import datetime
from pathlib import Path

import polars as pl
import pytest
from sp2.registration import contribute
from sp2.simulation import advance
from sp2.systems.sp2_military_status import (
    STATUS_READY,
)
from sp2.world_provider import _apply_mid_campaign_overlays, build_sp2_world
from src.engine.simulator import Engine
from src.shared.state import GameState

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.mid_campaign_decoder import (
    SP2ArenaActorPosition,
    SP2CombatArenaRecord,
    SP2LaunchedNukeRecord,
    SP2ObjectivesAndNukes,
    arenas_to_polars,
    launched_nukes_to_polars,
    parse_combat_arenas,
    parse_objectives_and_nukes,
)
from sp2_importer.military_save_decoder import (
    SP2PathWaypoint,
    SP2UnitGroupSemantic,
    SP2WarRecord,
    SP2WarSection,
    parse_unit_groups_and_units_semantic,
    parse_wars_section,
    wars_to_polars,
)
from sp2_importer.save_importer import GolemBufferReader
from sp2_importer.treaty_save_decoder import parse_treaty_section
from sp2_importer.unit_activity import unit_activity_full

# ---------------------------------------------------------------------------
# Binary packing helpers for deterministic synthetic tests
# ---------------------------------------------------------------------------


def _pack_group_blob(
    *,
    gid: int = 10,
    owner_id: int = 1,
    lon: float = -75.0,
    lat: float = 45.0,
    status: int = STATUS_READY,
    region_to_bombard: int = 0,
    arena_info_id: int = 0,
    waypoints: list[tuple[float, float, float, int]] | None = None,
    speed: float = 1000.0,
    start_time: float = 425.0,
    reg_id: int = 100,
    act_dest: int = 0,
    move_reg: int = 0,
    with_fight_info: bool = False,
) -> bytes:
    buf = bytearray()
    hdr = bytearray(46)
    struct.pack_into("<IIff", hdr, 0, gid, owner_id, lon, lat)
    hdr[16] = status
    struct.pack_into("<H", hdr, 20, region_to_bombard)
    struct.pack_into("<I", hdr, 38, arena_info_id)
    buf.extend(hdr)

    pts = waypoints or []
    buf.extend(struct.pack("<I", len(pts)))
    if pts:
        for dist, plon, plat, prid in pts:
            buf.extend(struct.pack("<fffI", dist, plon, plat, prid))
        buf.extend(
            struct.pack("<6f", 1.0 / speed, speed, start_time, 0.0, 0.0, pts[-1][0])
        )

    buf.extend(struct.pack("<IIIId", reg_id, act_dest, move_reg, 0, 0.0))
    buf.extend(struct.pack("<I", 1))  # 1 unit
    buf.extend(struct.pack("<III", 500, 1000, 2))
    if with_fight_info:
        buf.extend(struct.pack("<B", 1))
        buf.extend(struct.pack("<ddiBB2x", 425.1, 425.2, 4, 1, 0))
    else:
        buf.extend(struct.pack("<B", 0))
    buf.extend(struct.pack("<I", 7))  # design_id
    buf.extend(struct.pack("<I", 0))  # next_city_count
    return bytes(buf)


def _pack_war_section() -> bytes:
    buf = bytearray()
    buf.extend(struct.pack("<I", 2))  # next_war_id
    # m_Wars: 2 hostile pairs (32, 184), (17, 184)
    buf.extend(struct.pack("<I", 2))
    buf.extend(struct.pack("<HH", 32, 184))
    buf.extend(struct.pack("<HH", 17, 184))
    # m_CurrentWars: 1 active GWar
    buf.extend(struct.pack("<I", 1))
    buf.extend(struct.pack("<I", 1))  # map key
    buf.extend(struct.pack("<III", 1, 184, 32))  # id, master_atk, master_def
    buf.extend(struct.pack("<II", 1, 184))  # attacking_side = [184]
    buf.extend(struct.pack("<III", 2, 17, 32))  # defending_side = [17, 32]
    buf.extend(struct.pack("<q", 643442010778))  # 2001-12-12 16:36:05.8
    buf.extend(struct.pack("<BB", 1, 0))  # atk_wants_peace=True, def_wants_peace=False
    return bytes(buf)


def _pack_arena_blob(arena_id: int = 77, region_id: int = 328) -> bytes:
    """Pack one v7 GArena matching verified usa_10.07_2002_war_canada.gss layout."""
    buf = bytearray()
    buf.extend(struct.pack("<IffffII", arena_id, -75.5, 45.2, 40.0, 60.0, 2, region_id))
    buf.extend(struct.pack("<15I", 1, 2, 0, 0, 0, 3, 1, 0, 0, 0, 0, 0, 0, 0, 0))
    # 1 actor (USA 184, side=0 attacker, 2 unit types)
    buf.extend(struct.pack("<I", 1))
    buf.extend(struct.pack("<BHBI", 0, 184, 0, 2))
    buf.extend(struct.pack("<BBfI", 0, 35, 50_000.0, 10))
    buf.extend(struct.pack("<BBfI", 1, 100, 0.0, 0))
    # unit_group_ids, attackers, defenders, fighting_groups
    buf.extend(struct.pack("<III", 2, 101, 202))
    buf.extend(struct.pack("<IH", 1, 184))
    buf.extend(struct.pack("<IH", 1, 32))
    buf.extend(struct.pack("<III", 2, 101, 202))
    return bytes(buf)


# ---------------------------------------------------------------------------
# 1. Synthetic unit tests (always run, zero BYOD dependency)
# ---------------------------------------------------------------------------


def test_parse_moving_bombarding_and_fighting_group_records() -> None:
    blob = _pack_group_blob(
        gid=42,
        owner_id=184,
        region_to_bombard=328,
        arena_info_id=77,
        waypoints=[(0.0, -80.0, 44.0, 100), (500.0, -79.0, 45.0, 328)],
        speed=250.0,
        start_time=424.0,
        act_dest=4,
        move_reg=328,
        with_fight_info=True,
    )
    groups, units, _end, _next_cities = parse_unit_groups_and_units_semantic(blob, 0, 1)
    assert len(groups) == 1
    g = groups[0]
    assert g.group_id == 42
    assert g.region_to_bombard == 328
    assert g.arena_info_id == 77
    assert g.waypoint_count == 2
    assert len(g.waypoints) == 2
    assert g.waypoints[-1].region_id == 328
    assert g.path_speed == pytest.approx(250.0)
    assert len(units) == 1
    assert units[0].fight_info is not None
    assert units[0].fight_info.missile_count == 4
    assert units[0].fight_info.must_reload_missiles is True
    assert units[0].fight_info.will_never_hit is False


def test_parse_wars_section_and_wars_to_polars() -> None:
    raw = _pack_war_section()
    sec = parse_wars_section(raw, 0)
    assert sec.next_war_id == 2
    assert sec.war_count == 2
    assert sec.active_war_count == 1
    assert sec.war_pairs == ((32, 184), (17, 184))
    assert len(sec.wars) == 1
    war = sec.wars[0]
    assert war.war_id == 1
    assert war.master_attacking == 184
    assert war.master_defending == 32
    assert war.attacking_side == (184,)
    assert war.defending_side == (17, 32)
    assert war.attacker_wants_peace is True
    assert war.defender_wants_peace is False

    df = wars_to_polars(sec.wars, datetime(2001, 1, 1))
    assert df.height == 1
    row = df.row(0, named=True)
    assert row["war_id"] == 1
    assert row["declared_minute"] > 400_000
    assert row["is_active"] is True
    assert row["defending_side"] == [17, 32]


def test_parse_treaty_section_decodes_pending_treaty_events() -> None:
    nb = 2
    n1 = nb + 1
    buf = bytearray()
    # 1. capitals vector (nb + 1)
    buf.extend(struct.pack("<I", n1))
    buf.extend(struct.pack(f"<{n1}I", 0, 10, 20))
    # 2. relation table (nb * nb float32) + next_history_time (f64)
    buf.extend(struct.pack(f"<{nb * nb}f", 0.0, 50.0, 50.0, 0.0))
    buf.extend(struct.pack("<d", 10.0))
    # 3. 20 relation history slots (each GSymmetricMatrix<REAL32>: cnt, dim, cnt*f32)
    sym_cnt = nb * (nb - 1) // 2
    for _ in range(20):
        buf.extend(struct.pack("<II", sym_cnt, nb))
        buf.extend(struct.pack(f"<{sym_cnt}f", *([0.0] * sym_cnt)))
    # 4. treaties: next_id=5, count=0
    buf.extend(struct.pack("<II", 5, 0))
    # 5. m_vCreateNewTreatyEvents: 1 pending event (country=1, treaty=4)
    buf.extend(struct.pack("<III", 1, 1, 4))
    # 6. diplomatic + embargo matrices + ep_bonus + hd_bonus
    buf.extend(bytes(n1 * n1 * 3))
    buf.extend(bytes(n1 * 27 * 8))
    buf.extend(bytes(n1 * 4))

    section = parse_treaty_section(bytes(buf), 0, nb_country=nb)
    assert section.pending_treaty_events == ((1, 4),)


def test_parse_objectives_and_launched_nukes() -> None:
    buf = bytearray()
    # m_PlayerObjectives: 1 player with 1 objective
    buf.extend(struct.pack("<II", 1, 1))
    buf.extend(struct.pack("<I", 1))
    buf.extend(struct.pack("<IfdIII", 2, 0.0, -1.0, 8, 0, 0))
    # m_vGameObjectives: 0
    buf.extend(struct.pack("<I", 0))
    # m_LaunchedNukes: 1 in-flight nuke
    buf.extend(struct.pack("<I", 1))
    buf.extend(struct.pack("<d", 427.0))
    buf.extend(struct.pack("<IIIIffBI", 9001, 55, 184, 2, -95.0, 38.0, 0, 0))
    buf.extend(struct.pack("<ddff dBB", 425.5, 427.0, -75.7, 45.4, 426.6, 0, 1))
    buf.extend(struct.pack("<Iq", 184, 643442010778))

    parsed = parse_objectives_and_nukes(bytes(buf), 0)
    assert parsed.player_objective_count == 1
    assert parsed.game_objective_count == 0
    assert parsed.first_nuker_country_id == 184
    assert len(parsed.launched_nukes) == 1
    nuke = parsed.launched_nukes[0]
    assert nuke.missile_id == 9001
    assert nuke.attacker_country_id == 184
    assert nuke.qty == 2
    assert nuke.amds_launched == 1

    df = launched_nukes_to_polars(
        parsed.launched_nukes,
        nearest_region_by_pos={
            (nuke.target_longitude, nuke.target_latitude): (32, 328)
        },
    )
    assert df.height == 1
    assert df.row(0, named=True)["target_country_id"] == 32
    assert df.row(0, named=True)["target_region_id"] == 328


def test_unit_activity_full_accepts_nan_deployment_bombarding_and_arenas() -> None:
    buf = bytearray()
    # Reserve anchor for 2 countries: [2, 10, 20]
    buf.extend(struct.pack("<3I", 2, 10, 20))
    # m_vGroupsInDeployement: 2 countries, country 1 has 0, country 2 has 1 group (gid=30, due=NaN)
    buf.extend(struct.pack("<II", 2, 0))
    buf.extend(struct.pack("<I", 1))
    buf.extend(struct.pack("<I4xd", 30, math.nan))
    # m_ListOfUnitsInTraining: 0
    buf.extend(struct.pack("<I", 0))
    # m_BombardingGroups: [1616]
    buf.extend(struct.pack("<II", 1, 1616))
    # Arenas: 1 active arena
    buf.extend(struct.pack("<I", 1))
    buf.extend(_pack_arena_blob(arena_id=77, region_id=328))

    reserves = pl.DataFrame({"owner_id": [1, 2], "group_id": [10, 20]})
    deploying = pl.DataFrame({"owner_id": [2], "group_id": [30]})
    available = pl.DataFrame(
        schema={"unit_id": pl.Int64, "owner_id": pl.Int64, "training": pl.Int64}
    )
    activity = unit_activity_full(
        bytes(buf),
        end=len(buf),
        day=425.5,
        countries=2,
        reserves=reserves,
        deploying=deploying,
        available=available,
    )
    assert activity.deadlines == {30: 0.0}
    assert activity.bombarding_groups == (1616,)
    assert len(activity.arenas) == 1
    assert activity.arenas[0].arena_id == 77
    assert activity.arenas[0].region_id == 328

    arenas_df, pos_df = arenas_to_polars(activity.arenas)
    assert arenas_df.height == 1
    assert pos_df.height == 1
    assert pos_df.row(0, named=True)["position"] == pytest.approx(35.0)

    # Direct combat arena parser matches boundary cleanly.
    r = GolemBufferReader(_pack_arena_blob(arena_id=88, region_id=400))
    parsed = parse_combat_arenas(r, 1)
    assert parsed[0].arena_id == 88
    assert r.remaining == 0


def test_mid_campaign_projections_noop_on_peaceful_and_populate_on_wartime() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame({"id": [32, 184], "activated": [True, True]}),
            "sp2_territories": pl.DataFrame(
                {"id": [328], "country_id": [32], "military_owner_id": [32]}
            ),
            "sp2_regions": pl.DataFrame(
                {
                    "node_index": [0],
                    "id": [328],
                    "longitude": [-75.7],
                    "latitude": [45.4],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [1616],
                    "owner_id": [184],
                    "longitude": [-80.0],
                    "latitude": [51.0],
                    "status": [STATUS_READY],
                    "region_id": [0],
                    "action_at_dest": [4],
                    "move_region_id": [0],
                    "waypoint_count": [1],
                    "unit_count": [1],
                }
            ),
        }
    )
    # Peaceful no-op keeps tables untouched.
    _apply_mid_campaign_overlays(
        state,
        SP2WarSection(1, 0, 0, 0),
        None,
        [],
        [],
        0.0,
        SP2ObjectivesAndNukes(0, 0, (), 0, 0, 0),
        (),
        (),
        {},
    )
    assert "sp2_wars" not in state.tables
    assert "bombard_region_id" not in state.tables["sp2_unit_groups"].columns

    # Wartime projection populates sp2_wars, is_at_war, bombardment, waypoints, nukes, arenas.
    wars = SP2WarSection(
        next_war_id=2,
        war_count=1,
        active_war_count=1,
        end_offset=0,
        war_pairs=((32, 184),),
        wars=(SP2WarRecord(1, 184, 32, (184,), (32,), 0, False, False),),
    )
    group_rec = SP2UnitGroupSemantic(
        group_id=1616,
        owner_id=184,
        longitude=-80.0,
        latitude=51.0,
        status=STATUS_READY,
        region_id=0,
        action_at_dest=4,
        move_region_id=328,
        prev_move_region_id=0,
        last_move_value=0.0,
        waypoint_count=1,
        unit_count=1,
        region_to_bombard=328,
        arena_info_id=77,
        waypoints=(SP2PathWaypoint(500.0, -79.0, 50.0, 328),),
        path_speed=250.0,
        path_start_time=425.0,
    )
    nuke_rec = SP2LaunchedNukeRecord(
        427.0,
        9001,
        55,
        184,
        1,
        -95.0,
        38.0,
        False,
        0,
        425.5,
        427.0,
        -75.7,
        45.4,
        0.0,
        0,
        0,
    )
    arena_rec = SP2CombatArenaRecord(
        77,
        -75.7,
        45.4,
        328,
        (1616,),
        (184,),
        (32,),
        (0, 0, 0, 0),
        (0, 0, 0, 0),
        2,
        (
            SP2ArenaActorPosition(
                77, 184, 1, "attacker", 50.0, "attacking", False, 425.5
            ),
        ),
    )
    _apply_mid_campaign_overlays(
        state,
        wars,
        datetime(2001, 1, 1),
        [group_rec],
        [1616],
        425.5,
        SP2ObjectivesAndNukes(0, 0, (nuke_rec,), 184, 0, 0),
        (arena_rec,),
        [(184, 9)],
        {"starting_year": 2001},
    )
    assert state.tables["sp2_wars"].height == 1
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, True]
    g = state.tables["sp2_unit_groups"].row(0, named=True)
    assert g["bombard_region_id"] == 328
    assert g["attack_country_id"] == 32
    assert g["path_waypoints"] == [328]
    assert g["arena_id"] == 77
    assert state.tables["sp2_launched_nukes"].height == 1
    assert state.tables["sp2_combat_arenas"].height == 1
    assert state.tables["sp2_arena_unit_positions"].height == 1
    assert state.globals["sp2_first_nuker"] == 184
    assert state.globals["sp2_pending_treaty_events"] == [
        {"country_id": 184, "treaty_id": 9}
    ]


# ---------------------------------------------------------------------------
# 2. Live BYOD wartime save integration test (usa_02.08_2002_war_canada.gss)
# ---------------------------------------------------------------------------


def test_live_byod_wartime_save_usa_war_canada_loads_and_simulates() -> None:
    install = discover_sp2_installation()
    if install is None:
        pytest.skip("Local SP2 BYOD installation not available")
    save_path = (
        Path(install.root) / "MODS" / "SP2" / "save" / "usa_02.08_2002_war_canada.gss"
    )
    if not save_path.is_file():
        pytest.skip("Local wartime save usa_02.08_2002_war_canada.gss not present")

    state = build_sp2_world(save_path, install_root=install.root)
    assert float(state.globals["sp2_game_time_days"]) == pytest.approx(
        425.525, abs=0.05
    )
    assert "sp2_wars" in state.tables
    wars = state.tables["sp2_wars"]
    assert wars.height == 1
    war = wars.row(0, named=True)
    assert war["master_attacking"] == 184
    assert war["master_defending"] == 32
    assert 32 in war["defending_side"]
    assert len(war["defending_side"]) == 14

    groups = state.tables["sp2_unit_groups"]
    assert groups.filter(pl.col("bombard_region_id") == 328).height == 3
    assert groups.filter(pl.col("waypoint_count") > 0).height == 23
    assert state.tables["sp2_world_meta"]["starting_year"].item() == 2001
    assert "sp2_server_config" in state.globals

    # Advance live wartime simulation by 3 full days without error.
    engine = Engine(dev_mode=True)
    engine.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    advance(engine, state, 3 * 1440)
    assert float(state.globals["sp2_game_time_days"]) == pytest.approx(428.525, abs=0.1)
    assert state.tables["sp2_wars"].height == 1


def test_live_byod_active_battle_save_usa_oct_2002_loads_and_simulates() -> None:
    install = discover_sp2_installation()
    if install is None:
        pytest.skip("Local SP2 BYOD installation not available")
    save_path = (
        Path(install.root) / "MODS" / "SP2" / "save" / "usa_10.07_2002_war_canada.gss"
    )
    if not save_path.is_file():
        pytest.skip(
            "Local active-battle save usa_10.07_2002_war_canada.gss not present"
        )

    state = build_sp2_world(save_path, install_root=install.root)
    assert float(state.globals["sp2_game_time_days"]) == pytest.approx(
        555.326, abs=0.05
    )
    assert state.tables["sp2_wars"].height == 1
    assert "sp2_combat_arenas" in state.tables
    arenas = state.tables["sp2_combat_arenas"]
    assert arenas.height == 1
    arena = arenas.row(0, named=True)
    assert arena["arena_id"] == 1
    assert arena["attacker_country_id"] == 184
    assert arena["casualties_attacker"] == 431
    assert arena["casualties_defender"] == 667
    assert len(arena["fleet_ids"]) == 10
    assert state.tables["sp2_arena_unit_positions"].height >= 10
    assert state.tables["sp2_unit_groups"].filter(pl.col("arena_id") == 1).height == 10

    # Advance live active-battle save by 3 full days without error.
    engine = Engine(dev_mode=True)
    engine.register_systems(
        [
            factory()
            for feature in contribute().features
            for factory in feature.system_specs
        ]
    )
    advance(engine, state, 3 * 1440)
    assert float(state.globals["sp2_game_time_days"]) == pytest.approx(558.326, abs=0.1)
