"""Modular SuperPower 2 treaty condition decoding and eligibility evaluation.

Verified against SDK 1.5.7:
- includes/common_lib/sp2_treaty.h L53-155 (ETreatyConditions & EConditionStatus* enums)
- includes/common_lib/sp2_constants.h L434-467, L774-776 (EContinent, EGeoGroups, research ratios)
- Server/Source/sp2_data_control_layer.cpp L4550-4833 (CountryCanJoinThoseConditions,
  ExecuteSuspension, CountryCanJoinTreaty)
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

import polars as pl


class TreatySnapshot(Protocol):
    @property
    def tables(self) -> Mapping[str, pl.DataFrame]: ...


# ETreatyConditions slot indices (sp2_treaty.h L53-65)
COND_GEOGRAPHIC_PROXIMITY = 0
COND_MILITARY_STRENGTH = 1
COND_ECONOMIC_STRENGTH = 2
COND_POLITICAL_SIMILITUDE = 3
COND_RESEARCH_LEVEL = 4
COND_RELATIONS_NOT_AT_WAR = 5
TREATY_CONDITIONS_COUNT = 6

DEFAULT_TREATY_CONDITIONS: tuple[int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0)

# EConditionStatusRank -> maximum allowed 1-based rank (sp2_data_control_layer.cpp L4557-4597)
RANK_CONDITION_LIMITS: dict[int, int] = {
    1: 10,  # Top10
    2: 25,  # Top25
    3: 50,  # Top50
    4: 100,  # Top100
}

# EConditionStatusPolitical -> allowed EGovernmentType values (sp2_data_control_layer.cpp L4602-4633)
POLITICAL_CONDITION_GVT_TYPES: dict[int, frozenset[int]] = {
    1: frozenset({8, 9}),  # AllDemocracies (SinglePartyDemocracy, MultiPartyDemocracy)
    2: frozenset({7}),  # Communism
    3: frozenset({5}),  # MilitaryDictatorship
    4: frozenset({6}),  # Monarchy
    5: frozenset({9}),  # MultiParty
    6: frozenset({8}),  # SingleParty
    7: frozenset({4}),  # Theocracy
}

# EConditionStatusResearch -> minimum budget_expense_ratio_research (sp2_constants.h L774-776)
RESEARCH_CONDITION_MIN_RATIO: dict[int, float] = {
    1: 0.25,  # Low
    2: 0.50,  # Average
    3: 0.75,  # High
}

# EConditionStatusGeo -> EContinent (1..5) or EGeoGroups (1..14) (sp2_data_control_layer.cpp L4672-4712)
GEO_CONDITION_CONTINENT: dict[int, int] = {
    1: 1,  # America
    2: 2,  # Europe
    3: 3,  # Asia
    4: 4,  # Oceania
    5: 5,  # Africa
}

GEO_CONDITION_GEOGROUP: dict[int, int] = {
    6: 1,  # WesternEurope
    7: 2,  # CentralAmerica
    8: 3,  # SouthernAmerica
    9: 4,  # EasternEurope
    10: 5,  # EasternAsia
    11: 6,  # FarEast
    12: 7,  # MiddleEast
    13: 8,  # NorthernAfrica
    14: 9,  # WesternAfrica
    15: 10,  # EasternAfrica
    16: 11,  # SouthernAfrica
    17: 12,  # PacificIslands
    18: 13,  # NorthernAmerica
    19: 14,  # SouthernOceania
}

# EConditionStatusRelation (sp2_treaty.h L147-155)
RELATION_CONDITION_NO_LIMIT = 0
RELATION_CONDITION_NOT_AT_WAR = 1

_SLOT_MAX_VALUES: tuple[int, ...] = (19, 4, 4, 7, 3, 1)


@dataclass(frozen=True)
class DecodedTreatyConditions:
    """Typed view of the 6-slot SP2 treaty condition vector."""

    geographic_proximity: int = 0
    military_strength: int = 0
    economic_strength: int = 0
    political_similitude: int = 0
    research_level: int = 0
    relations_not_at_war: int = 0

    @property
    def has_any(self) -> bool:
        return any(
            (
                self.geographic_proximity,
                self.military_strength,
                self.economic_strength,
                self.political_similitude,
                self.research_level,
                self.relations_not_at_war,
            )
        )

    def as_tuple(self) -> tuple[int, int, int, int, int, int]:
        return (
            self.geographic_proximity,
            self.military_strength,
            self.economic_strength,
            self.political_similitude,
            self.research_level,
            self.relations_not_at_war,
        )


def normalize_conditions(
    conditions: Sequence[int] | None,
    *,
    strict: bool = True,
) -> tuple[int, int, int, int, int, int]:
    """Validate and normalize a 6-slot treaty condition vector.

    When strict=False (used for serialized .gss treaty records), out-of-range enum
    values are preserved without raising so evaluation matches SDK C++ switch
    fallthrough semantics (unrecognized values act as NoLimit).
    """
    if conditions is None:
        return DEFAULT_TREATY_CONDITIONS
    if len(conditions) != TREATY_CONDITIONS_COUNT:
        raise ValueError(
            f"Expected {TREATY_CONDITIONS_COUNT} treaty condition slots, got {len(conditions)}."
        )
    out: list[int] = []
    for slot, raw in enumerate(conditions):
        if type(raw) is not int:
            raise ValueError(
                f"Condition slot {slot} must be int, got {type(raw).__name__}."
            )
        if raw < 0 or (strict and raw > _SLOT_MAX_VALUES[slot]):
            raise ValueError(
                f"Condition slot {slot} value {raw} out of range [0, {_SLOT_MAX_VALUES[slot]}]."
            )
        out.append(raw)
    return (out[0], out[1], out[2], out[3], out[4], out[5])


def decode_conditions(
    conditions: Sequence[int] | None,
    *,
    strict: bool = True,
) -> DecodedTreatyConditions:
    """Decode a validated 6-slot condition sequence into a typed record."""
    c = normalize_conditions(conditions, strict=strict)
    return DecodedTreatyConditions(
        geographic_proximity=c[COND_GEOGRAPHIC_PROXIMITY],
        military_strength=c[COND_MILITARY_STRENGTH],
        economic_strength=c[COND_ECONOMIC_STRENGTH],
        political_similitude=c[COND_POLITICAL_SIMILITUDE],
        research_level=c[COND_RESEARCH_LEVEL],
        relations_not_at_war=c[COND_RELATIONS_NOT_AT_WAR],
    )


def build_country_geo_index(
    territories: pl.DataFrame | None,
) -> tuple[dict[int, set[int]], dict[int, set[int]]]:
    """Map country_id -> sets of controlled continent IDs and geo_group IDs."""
    continents_by_country: dict[int, set[int]] = {}
    geogroups_by_country: dict[int, set[int]] = {}
    if territories is None or territories.is_empty():
        return continents_by_country, geogroups_by_country

    owner_col = (
        "country_id"
        if "country_id" in territories.columns
        else ("owner_id" if "owner_id" in territories.columns else None)
    )
    if owner_col is None:
        return continents_by_country, geogroups_by_country

    cont_col = (
        "continent_id"
        if "continent_id" in territories.columns
        else ("continent" if "continent" in territories.columns else None)
    )
    geo_col = (
        "geo_group_id"
        if "geo_group_id" in territories.columns
        else ("geo_group" if "geo_group" in territories.columns else None)
    )
    if cont_col is None and geo_col is None:
        return continents_by_country, geogroups_by_country

    agg_exprs: list[pl.Expr] = []
    if cont_col is not None:
        agg_exprs.append(
            pl.col(cont_col).drop_nulls().cast(pl.Int64).unique().alias("_conts")
        )
    if geo_col is not None:
        agg_exprs.append(
            pl.col(geo_col).drop_nulls().cast(pl.Int64).unique().alias("_geos")
        )

    grouped = (
        territories.filter(pl.col(owner_col).is_not_null())
        .group_by(pl.col(owner_col).cast(pl.Int64).alias("_owner"))
        .agg(agg_exprs)
    )
    for row in grouped.iter_rows(named=True):
        cid = int(row["_owner"])
        if cont_col is not None:
            continents_by_country[cid] = set(row["_conts"])
        if geo_col is not None:
            geogroups_by_country[cid] = set(row["_geos"])
    return continents_by_country, geogroups_by_country


def _meets_rank_limit(rank_value: object, slot: int) -> bool:
    if slot not in RANK_CONDITION_LIMITS:
        return True
    if not isinstance(rank_value, int | float):
        return False
    rank = int(rank_value)
    return 0 < rank <= RANK_CONDITION_LIMITS[slot]


def _meets_geo_condition(
    slot: int,
    country_continents: Collection[int],
    country_geogroups: Collection[int],
) -> bool:
    if slot in GEO_CONDITION_CONTINENT:
        return GEO_CONDITION_CONTINENT[slot] in country_continents
    if slot in GEO_CONDITION_GEOGROUP:
        return GEO_CONDITION_GEOGROUP[slot] in country_geogroups
    return True


def _meets_hostility_condition(
    cid: int,
    member_countries: Collection[int],
    hostile_pairs: Collection[tuple[int, int]],
) -> bool:
    for member in member_countries:
        m = int(member)
        if m != cid and ((cid, m) in hostile_pairs or (m, cid) in hostile_pairs):
            return False
    return True


def country_meets_treaty_conditions(
    country_row: Mapping[str, Any],
    conditions: Sequence[int] | None,
    *,
    member_countries: Collection[int] = (),
    hostile_pairs: Collection[tuple[int, int]] = (),
    country_continents: Collection[int] = (),
    country_geogroups: Collection[int] = (),
    check_for_relations: bool = True,
    decoded_conditions: DecodedTreatyConditions | None = None,
) -> bool:
    """Evaluate SDK GDataControlLayer::CountryCanJoinThoseConditions for one country."""
    if not bool(country_row.get("activated", True)):
        return False
    decoded = (
        decoded_conditions
        if decoded_conditions is not None
        else decode_conditions(conditions, strict=False)
    )
    if not _meets_rank_limit(
        country_row.get("military_rank"), decoded.military_strength
    ):
        return False
    if not _meets_rank_limit(
        country_row.get("economic_rank"), decoded.economic_strength
    ):
        return False
    if decoded.political_similitude in POLITICAL_CONDITION_GVT_TYPES:
        gvt_type = country_row.get("gvt_type")
        if (
            gvt_type is None
            or int(cast(int, gvt_type))
            not in POLITICAL_CONDITION_GVT_TYPES[decoded.political_similitude]
        ):
            return False
    if decoded.research_level in RESEARCH_CONDITION_MIN_RATIO:
        ratio = country_row.get("budget_expense_ratio_research")
        if (
            ratio is None
            or float(cast(float, ratio))
            < RESEARCH_CONDITION_MIN_RATIO[decoded.research_level]
        ):
            return False
    if (
        check_for_relations
        and decoded.relations_not_at_war == RELATION_CONDITION_NOT_AT_WAR
        and not _meets_hostility_condition(
            int(cast(int, country_row["id"])), member_countries, hostile_pairs
        )
    ):
        return False
    return _meets_geo_condition(
        decoded.geographic_proximity, country_continents, country_geogroups
    )


def eligibility_rows(countries: pl.DataFrame) -> list[dict[str, Any]]:
    """Only materialize fields read by country_meets_treaty_conditions."""
    fields = (
        "id",
        "activated",
        "military_rank",
        "economic_rank",
        "gvt_type",
        "budget_expense_ratio_research",
    )
    projection = countries.select([name for name in fields if name in countries])
    return sorted(projection.to_dicts(), key=lambda row: int(row["id"]))


def _index_rank_slots(
    active_pairs: list[tuple[int, int]],
    raw_ranks: list[int | None] | None,
) -> dict[int, frozenset[int]]:
    buckets: dict[int, set[int]] = {k: set() for k in RANK_CONDITION_LIMITS}
    if raw_ranks is not None:
        for cid, idx in active_pairs:
            val = raw_ranks[idx]
            if val is not None and 0 < val <= 100:
                for slot, limit in RANK_CONDITION_LIMITS.items():
                    if val <= limit:
                        buckets[slot].add(cid)
    return {k: frozenset(v) for k, v in buckets.items()}


def _index_political_slots(
    active_pairs: list[tuple[int, int]],
    gvt_raw: list[int | None] | None,
) -> dict[int, frozenset[int]]:
    buckets: dict[int, set[int]] = {k: set() for k in POLITICAL_CONDITION_GVT_TYPES}
    if gvt_raw is not None:
        for cid, idx in active_pairs:
            gt = gvt_raw[idx]
            if gt is not None:
                for slot, allowed in POLITICAL_CONDITION_GVT_TYPES.items():
                    if gt in allowed:
                        buckets[slot].add(cid)
    return {k: frozenset(v) for k, v in buckets.items()}


def _index_research_slots(
    active_pairs: list[tuple[int, int]],
    res_raw: list[float | None] | None,
) -> dict[int, frozenset[int]]:
    buckets: dict[int, set[int]] = {k: set() for k in RESEARCH_CONDITION_MIN_RATIO}
    if res_raw is not None:
        for cid, idx in active_pairs:
            rv = res_raw[idx]
            if rv is not None and rv >= 0.25:
                for slot, min_r in RESEARCH_CONDITION_MIN_RATIO.items():
                    if rv >= min_r:
                        buckets[slot].add(cid)
    return {k: frozenset(v) for k, v in buckets.items()}


def _index_geo_slots(
    active_pairs: list[tuple[int, int]],
    geo_index: tuple[Mapping[int, Collection[int]], Mapping[int, Collection[int]]],
) -> dict[int, frozenset[int]]:
    buckets: dict[int, set[int]] = {
        **{k: set() for k in GEO_CONDITION_CONTINENT},
        **{k: set() for k in GEO_CONDITION_GEOGROUP},
    }
    continents_by_country, geogroups_by_country = geo_index
    for cid, _ in active_pairs:
        conts = continents_by_country.get(cid)
        if conts:
            for slot, req_cont in GEO_CONDITION_CONTINENT.items():
                if req_cont in conts:
                    buckets[slot].add(cid)
        geos = geogroups_by_country.get(cid)
        if geos:
            for slot, req_geo in GEO_CONDITION_GEOGROUP.items():
                if req_geo in geos:
                    buckets[slot].add(cid)
    return {k: frozenset(v) for k, v in buckets.items()}


class EligibilityIndex:
    """Pre-indexed per-slot country sets for O(1) set-intersection treaty eligibility."""

    def __init__(
        self,
        countries: pl.DataFrame,
        geo_index: tuple[Mapping[int, Collection[int]], Mapping[int, Collection[int]]],
    ) -> None:
        cols = set(countries.columns)
        cids_raw = cast(list[int], countries["id"].cast(pl.Int64).to_list())
        if "activated" in cols:
            act_raw = cast(list[bool | None], countries["activated"].to_list())
            active_pairs = sorted(
                (cid, idx)
                for idx, (cid, flag) in enumerate(zip(cids_raw, act_raw, strict=True))
                if bool(flag if flag is not None else True)
            )
        else:
            active_pairs = sorted((cid, idx) for idx, cid in enumerate(cids_raw))

        mil_raw = (
            cast(list[int | None], countries["military_rank"].cast(pl.Int64).to_list())
            if "military_rank" in cols
            else None
        )
        econ_raw = (
            cast(list[int | None], countries["economic_rank"].cast(pl.Int64).to_list())
            if "economic_rank" in cols
            else None
        )
        gvt_raw = (
            cast(list[int | None], countries["gvt_type"].cast(pl.Int64).to_list())
            if "gvt_type" in cols
            else None
        )
        res_raw = (
            cast(
                list[float | None],
                countries["budget_expense_ratio_research"].cast(pl.Float64).to_list(),
            )
            if "budget_expense_ratio_research" in cols
            else None
        )

        self._active_sorted: list[int] = [cid for cid, _ in active_pairs]
        self._active_set: frozenset[int] = frozenset(self._active_sorted)
        self._geo = _index_geo_slots(active_pairs, geo_index)
        self._mil = _index_rank_slots(active_pairs, mil_raw)
        self._econ = _index_rank_slots(active_pairs, econ_raw)
        self._pol = _index_political_slots(active_pairs, gvt_raw)
        self._res = _index_research_slots(active_pairs, res_raw)

    def matching_countries(
        self, conds: tuple[int, int, int, int, int, int]
    ) -> list[int]:
        """Return sorted country IDs satisfying slots 0..4 (relation-independent)."""
        result: frozenset[int] | None = None
        for slot_val, lookup in (
            (conds[COND_GEOGRAPHIC_PROXIMITY], self._geo),
            (conds[COND_MILITARY_STRENGTH], self._mil),
            (conds[COND_ECONOMIC_STRENGTH], self._econ),
            (conds[COND_POLITICAL_SIMILITUDE], self._pol),
            (conds[COND_RESEARCH_LEVEL], self._res),
        ):
            if slot_val in lookup:
                allowed = lookup[slot_val]
                result = allowed if result is None else (result & allowed)
                if not result:
                    return []
        if result is None:
            return list(self._active_sorted)
        return sorted(result)


def compute_eligible_countries(
    state: TreatySnapshot,
    conditions: Sequence[int] | None,
    member_countries: Collection[int],
    *,
    hostile_pairs: Collection[tuple[int, int]] = (),
    check_for_relations: bool = True,
    is_punctual: bool = False,
    country_rows: Sequence[Mapping[str, Any]] | None = None,
    geo_index: tuple[Mapping[int, Collection[int]], Mapping[int, Collection[int]]]
    | None = None,
) -> list[int]:
    """Deterministically compute sorted eligible country IDs for a treaty."""
    if country_rows is None:
        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty() or "id" not in countries.columns:
            return []
        rows: Sequence[Mapping[str, Any]] = eligibility_rows(countries)
    else:
        rows = country_rows

    if is_punctual:
        return [int(r["id"]) for r in rows if bool(r.get("activated", True))]

    decoded = decode_conditions(conditions, strict=False)
    continents_by_country: Mapping[int, Collection[int]] = {}
    geogroups_by_country: Mapping[int, Collection[int]] = {}
    if decoded.geographic_proximity != 0:
        if geo_index is not None:
            continents_by_country, geogroups_by_country = geo_index
        else:
            continents_by_country, geogroups_by_country = build_country_geo_index(
                state.tables.get("sp2_territories")
            )

    normalized = decoded.as_tuple()
    eligible: list[int] = []
    for row in rows:
        cid = int(row["id"])
        if country_meets_treaty_conditions(
            row,
            normalized,
            member_countries=member_countries,
            hostile_pairs=hostile_pairs,
            country_continents=continents_by_country.get(cid, ()),
            country_geogroups=geogroups_by_country.get(cid, ()),
            check_for_relations=check_for_relations,
            decoded_conditions=decoded,
        ):
            eligible.append(cid)
    return eligible
