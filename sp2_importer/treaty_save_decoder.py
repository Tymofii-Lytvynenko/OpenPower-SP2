"""Modular decoder for capitals, relations, treaties, and partnership bonuses in SP2 v7 .gss saves.

Verified byte-for-byte against SDK 1.5.7 (Server/Source/sp2_data_access_layer.cpp:2721-2757)
and local Steam SP2 v1.5.7 saves (usa_day0.gss, usa_day15.gss: 114 treaties, 40 active
EconomicPartnership treaties, 195x27 m_pEconomicPartnershipBonus matrix).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

import polars as pl

from sp2_importer.save_importer import GolemBufferReader

RELATION_HISTORY_SLOTS = 20
# The v7 stream orders slots differently from SDK ETreatyConditions.
# Cross-checked against TREATY_CONDITION for all initial agreements.
_V7_SLOTS_IN_SDK_ORDER = (1, 2, 0, 3, 5, 4)
TREATY_CONDITIONS_COUNT = len(_V7_SLOTS_IN_SDK_ORDER)
RESOURCE_COUNT = 27
TREATY_TYPE_ECONOMIC_PARTNERSHIP = 6
TREATY_TYPE_COMMON_MARKET = 7


@dataclass(frozen=True)
class SP2TreatySaveRecord:
    treaty_id: int
    name: str
    name_id: int
    creator_country: int
    treaty_type: int
    is_private: bool
    is_active: bool
    side_a: tuple[int, ...]
    side_a_active: tuple[int, ...]
    side_b: tuple[int, ...]
    side_b_active: tuple[int, ...]
    conditions: tuple[int, ...]
    eligible_countries: tuple[int, ...]
    # GTreaty member sets serialized after the active lists (SDK sp2_treaty.h
    # m_vSideA/m_vSideB originals and m_vPressure). Empty in every local capture;
    # retained so IterateLossRelationsFromPressure inputs survive import.
    side_a_originals: tuple[int, ...] = ()
    side_b_originals: tuple[int, ...] = ()
    pressure_members: tuple[int, ...] = ()
    country_costs: tuple[tuple[int, float], ...] = ()


@dataclass(frozen=True)
class SP2TreatySection:
    next_treaty_id: int
    treaties: tuple[SP2TreatySaveRecord, ...]
    economic_partnership_bonus: tuple[tuple[float, ...], ...]  # [0..nb_country][0..26]
    human_development_bonus: tuple[float, ...]  # [0..nb_country]
    relation_table: tuple[float, ...]  # flat nb_country * nb_country (0-based)
    next_relation_history_time: float
    trade_embargo_pairs: tuple[tuple[int, int], ...]
    weapon_embargo_pairs: tuple[tuple[int, int], ...]
    end_offset: int
    capital_ids: tuple[int, ...] = ()
    relation_samples: tuple[bytes, ...] = ()
    pending_treaty_events: tuple[tuple[int, int], ...] = ()


def _read_u32_set(r: GolemBufferReader, label: str) -> tuple[int, ...]:
    count = r.read_u32()
    if count > 500:
        raise ValueError(f"Invalid {label} set count={count} at offset {r.pos - 4}.")
    return tuple(r.read_u32() for _ in range(count))


def _read_pending_treaty_events(
    r: GolemBufferReader, nb_country: int
) -> tuple[tuple[int, int], ...]:
    """Decode m_vCreateNewTreatyEvents (list<pair<UINT32, UINT32>>: country_id, treaty_id)."""
    count = r.read_u32()
    if count > 10_000:
        raise ValueError(
            f"Invalid m_vCreateNewTreatyEvents count={count} at offset {r.pos - 4}."
        )
    events: list[tuple[int, int]] = []
    for _ in range(count):
        ev_country = r.read_u32()
        ev_treaty = r.read_u32()
        if not 1 <= ev_country <= nb_country or ev_treaty == 0:
            raise ValueError(
                f"Invalid pending treaty event ({ev_country}, {ev_treaty}) at offset {r.pos - 8}."
            )
        events.append((ev_country, ev_treaty))
    return tuple(events)


def _read_embargo_pairs(raw: bytes, n1: int) -> tuple[tuple[int, int], ...]:
    return tuple(
        (i, j)
        for i in range(1, n1)
        for j in range(1, n1)
        if i != j and raw[i * n1 + j] != 0
    )


def parse_treaty_section(
    data: bytes,
    countries_end_offset: int,
    nb_country: int = 194,
) -> SP2TreatySection:
    """Decode capitals, relation matrices, all GTreaty records, and serialized bonus matrices."""
    r = GolemBufferReader(data, offset=countries_end_offset)

    # 1. m_vCapitalsCityID (vector<UINT32>)
    cap_count = r.read_u32()
    if cap_count > nb_country + 5:
        raise ValueError(f"Invalid capitals count={cap_count} at offset {r.pos - 4}.")
    capital_ids = tuple(r.read_u32() for _ in range(cap_count))

    # 2. m_pRelationTable (nb_country * nb_country * f32) + m_fNextRelationHistoryUpdateGameTime (f64)
    rel_flat = struct.unpack(
        f"<{nb_country * nb_country}f", r.read_bytes(nb_country * nb_country * 4)
    )
    next_rel_hist_time = r.read_f64()

    # 3. m_pRelationHistory[20] (each GSymmetricMatrix<REAL32>: u32 count, u32 dim, count*f32)
    history = []
    for slot in range(RELATION_HISTORY_SLOTS):
        cnt = r.read_u32()
        dim = r.read_u32()
        if dim != nb_country:
            raise ValueError(
                f"Expected relation history dim={nb_country} at slot {slot}, got {dim} at offset {r.pos - 4}."
            )
        if cnt != nb_country * (nb_country - 1) // 2:
            raise ValueError(f"Invalid relation history size at slot {slot}")
        history.append(r.read_bytes(cnt * 4))

    # 4. m_iNextTreatyID + m_Treaties (hash_map<UINT32, GTreaty>)
    next_treaty_id = r.read_u32()
    nb_treaties = r.read_u32()
    if nb_treaties > 10_000:
        raise ValueError(f"Invalid treaty count={nb_treaties} at offset {r.pos - 4}.")

    treaties: list[SP2TreatySaveRecord] = []
    for idx in range(nb_treaties):
        key = r.read_u32()
        tid = r.read_u32()
        if key != tid:
            raise ValueError(
                f"Treaty map key={key} != treaty_id={tid} at index {idx}, offset {r.pos - 8}."
            )
        name = r.read_gstring().strip()
        name_id = r.read_i32()
        creator = r.read_u32()
        side_a = _read_u32_set(r, "side_a")
        side_a_act = _read_u32_set(r, "side_a_active")
        side_a_orig = _read_u32_set(r, "side_a_originals")
        side_b = _read_u32_set(r, "side_b")
        side_b_act = _read_u32_set(r, "side_b_active")
        side_b_orig = _read_u32_set(r, "side_b_originals")
        pressure = _read_u32_set(r, "pressure")
        treaty_type = r.read_u32()
        is_private = r.read_bool()
        is_active = r.read_bool()
        _read_u32_set(r, "suspension_was_active")
        _read_u32_set(r, "suspension_was_not_active")
        eligible_dirty = r.read_bool()
        raw_conditions = tuple(r.read_u32() for _ in range(TREATY_CONDITIONS_COUNT))
        conditions = tuple(raw_conditions[i] for i in _V7_SLOTS_IN_SDK_ORDER)
        eligible = _read_u32_set(r, "eligible_countries") if eligible_dirty else ()
        cost_cnt = r.read_u32()
        if cost_cnt > 500:
            raise ValueError(
                f"Invalid treaty cost_cnt={cost_cnt} at treaty {tid}, offset {r.pos - 4}."
            )
        costs = tuple((r.read_u32(), r.read_f64()) for _ in range(cost_cnt))
        if len({cid for cid, _ in costs}) != cost_cnt or any(
            not 1 <= cid <= nb_country or not math.isfinite(cost) or cost < 0
            for cid, cost in costs
        ):
            raise ValueError(f"Invalid diplomacy costs for treaty {tid}")

        treaties.append(
            SP2TreatySaveRecord(
                treaty_id=tid,
                name=name,
                name_id=name_id,
                creator_country=creator,
                treaty_type=treaty_type,
                is_private=is_private,
                is_active=is_active,
                side_a=side_a,
                side_a_active=side_a_act,
                side_b=side_b,
                side_b_active=side_b_act,
                conditions=conditions,
                eligible_countries=eligible,
                side_a_originals=side_a_orig,
                side_b_originals=side_b_orig,
                pressure_members=pressure,
                country_costs=costs,
            )
        )

    # 5. m_vCreateNewTreatyEvents (SDK sp2_data_access_layer.cpp:1063, 2542, 2750)
    pending_treaty_events = _read_pending_treaty_events(r, nb_country)

    # 6. Diplomatic & embargo matrices + serialized partnership / HD bonus arrays
    n1 = nb_country + 1
    r.read_bytes(n1 * n1)  # m_pDiplomaticArray
    trade_emb_pairs = _read_embargo_pairs(r.read_bytes(n1 * n1), n1)
    weapon_emb_pairs = _read_embargo_pairs(r.read_bytes(n1 * n1), n1)

    ep_flat = struct.unpack(
        f"<{n1 * RESOURCE_COUNT}d", r.read_bytes(n1 * RESOURCE_COUNT * 8)
    )
    ep_matrix = tuple(
        tuple(ep_flat[cid * RESOURCE_COUNT : (cid + 1) * RESOURCE_COUNT])
        for cid in range(n1)
    )
    hd_bonus = tuple(struct.unpack(f"<{n1}f", r.read_bytes(n1 * 4)))

    return SP2TreatySection(
        capital_ids=capital_ids,
        next_treaty_id=next_treaty_id,
        treaties=tuple(treaties),
        economic_partnership_bonus=ep_matrix,
        human_development_bonus=hd_bonus,
        relation_table=rel_flat,
        next_relation_history_time=next_rel_hist_time,
        relation_samples=tuple(history),
        trade_embargo_pairs=trade_emb_pairs,
        weapon_embargo_pairs=weapon_emb_pairs,
        end_offset=r.pos,
        pending_treaty_events=pending_treaty_events,
    )


def treaties_to_polars(
    section: SP2TreatySection, *, include_costs: bool = False
) -> pl.DataFrame:
    """Export decoded runtime treaties into a canonical Polars DataFrame."""
    frame = pl.DataFrame(
        {
            "treaty_id": [t.treaty_id for t in section.treaties],
            "name": [t.name for t in section.treaties],
            "treaty_type": [t.treaty_type for t in section.treaties],
            "is_active": [t.is_active for t in section.treaties],
            "is_private": [t.is_private for t in section.treaties],
            "side_a_active": [list(t.side_a_active) for t in section.treaties],
            "side_b_active": [list(t.side_b_active) for t in section.treaties],
            "side_a_suspended": [
                sorted(set(t.side_a) - set(t.side_a_active)) for t in section.treaties
            ],
            "side_b_suspended": [
                sorted(set(t.side_b) - set(t.side_b_active)) for t in section.treaties
            ],
            "side_a_originals": [list(t.side_a_originals) for t in section.treaties],
            "side_b_originals": [list(t.side_b_originals) for t in section.treaties],
            "pressure_members": [list(t.pressure_members) for t in section.treaties],
            "conditions": [list(t.conditions) for t in section.treaties],
            "eligible_countries": [
                list(t.eligible_countries) for t in section.treaties
            ],
        }
    )
    if not include_costs:
        return frame
    return frame.with_columns(
        pl.Series(
            "cost_country_ids",
            [[c for c, _ in t.country_costs] for t in section.treaties],
            dtype=pl.List(pl.Int64),
        ),
        pl.Series(
            "country_costs",
            [[v for _, v in t.country_costs] for t in section.treaties],
            dtype=pl.List(pl.Float64),
        ),
    )


def relations_to_polars(
    section: SP2TreatySection, nb_country: int = 194
) -> pl.DataFrame:
    """Export all unique bilateral country pairs (194*193/2 = 18,721 rows) to Polars.

    SDK GDataAccessLayerServer populates the lower triangle (row > col, i.e. idx_max * N + idx_min);
    the upper triangle in m_pRelationTable is uninitialized heap memory.
    """
    ca: list[int] = []
    cb: list[int] = []
    rels: list[float] = []
    tbl = section.relation_table
    for i in range(1, nb_country + 1):
        for j in range(i + 1, nb_country + 1):
            ca.append(i)
            cb.append(j)
            rels.append(float(tbl[(j - 1) * nb_country + (i - 1)]))
    return pl.DataFrame({"country_a": ca, "country_b": cb, "relation": rels})
