"""Authoritative SP2 government-type transitions, election override, and Coup d'Etat.

Verified against SDK 1.5.7:
- Server/Source/sp2_data_control_layer.cpp:531-650 (GDataControlLayer::ChangeGovernmentType):
  * MultiPartyDemocracy (9) downgrades to SinglePartyDemocracy (8) when <= 1 democratic party.
  * Democracies (8, 9) schedule NextElection 4 years ahead.
  * Non-anarchy changes reduce gvt_stability by c_fStabilityLossGvtType (-0.20) unless
    exiting Anarchy, update party legality/in_power status, and shift bilateral relations
    by (-Relation(other, prev) + Relation(other, new)).
- Server/Source/sp2_data_control_layer.cpp:6457-6511 (ECovertActionsMissionType::CoupEtat):
  * In democracies (8, 9), replaces ruling democratic party with highest-percentage
    opposition democratic party (banning prior leader in single-party democracy).
  * Adds c_fRelationBonusCoupEtat (+50.0) between target and attacker.

Evidence boundary:
- RelationBetweenGovernmentType resides in compiled common_lib.lib; OpenPower-SP2 uses
  a symmetric matrix built strictly from the 6 verified SDK constants in
  sp2_constants.h:791-796 (Same=+10, SameMonarchy=+15, Close=+5, Neutral=0, Far=-10,
  VeryFar=-20).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import cast

import polars as pl
from sp2.authority import authorized
from sp2.calendar_dates import next_election_day
from sp2.systems.sp2_politics_system import (
    GVT_ANARCHY,
    GVT_MULTI_PARTY_DEMOCRACY,
    GVT_SINGLE_PARTY_DEMOCRACY,
)
from sp2.systems.sp2_random_events import real32
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GAME_EPOCH, GameState

GVT_THEOCRACY = 4
GVT_MILITARY_DICTATORSHIP = 5
GVT_MONARCHY = 6
GVT_COMMUNIST = 7
PLAYABLE_GOVERNMENTS: tuple[int, ...] = (
    GVT_THEOCRACY,
    GVT_MILITARY_DICTATORSHIP,
    GVT_MONARCHY,
    GVT_COMMUNIST,
    GVT_SINGLE_PARTY_DEMOCRACY,
    GVT_MULTI_PARTY_DEMOCRACY,
)
STABILITY_LOSS_GVT_TYPE = -0.20  # SDK sp2_constants.h:820
STABILITY_LOSS_ELECTION_OVERRIDE = -0.05
RELATION_BONUS_COUP_ETAT = 50.0  # SDK sp2_covert_actions_cell.h:64

# SDK sp2_constants.h:791-796
_REL_SAME = 10.0
_REL_SAME_MONARCHY = 15.0
_REL_CLOSE = 5.0
_REL_NEUTRAL = 0.0
_REL_FAR = -10.0
_REL_VERY_FAR = -20.0

_GVT_RELATIONS: dict[tuple[int, int], float] = {
    (GVT_THEOCRACY, GVT_THEOCRACY): _REL_SAME,
    (GVT_THEOCRACY, GVT_MILITARY_DICTATORSHIP): _REL_NEUTRAL,
    (GVT_THEOCRACY, GVT_MONARCHY): _REL_CLOSE,
    (GVT_THEOCRACY, GVT_COMMUNIST): _REL_VERY_FAR,
    (GVT_THEOCRACY, GVT_SINGLE_PARTY_DEMOCRACY): _REL_FAR,
    (GVT_THEOCRACY, GVT_MULTI_PARTY_DEMOCRACY): _REL_VERY_FAR,
    (GVT_MILITARY_DICTATORSHIP, GVT_MILITARY_DICTATORSHIP): _REL_SAME,
    (GVT_MILITARY_DICTATORSHIP, GVT_MONARCHY): _REL_NEUTRAL,
    (GVT_MILITARY_DICTATORSHIP, GVT_COMMUNIST): _REL_FAR,
    (GVT_MILITARY_DICTATORSHIP, GVT_SINGLE_PARTY_DEMOCRACY): _REL_FAR,
    (GVT_MILITARY_DICTATORSHIP, GVT_MULTI_PARTY_DEMOCRACY): _REL_VERY_FAR,
    (GVT_MONARCHY, GVT_MONARCHY): _REL_SAME_MONARCHY,
    (GVT_MONARCHY, GVT_COMMUNIST): _REL_VERY_FAR,
    (GVT_MONARCHY, GVT_SINGLE_PARTY_DEMOCRACY): _REL_NEUTRAL,
    (GVT_MONARCHY, GVT_MULTI_PARTY_DEMOCRACY): _REL_CLOSE,
    (GVT_COMMUNIST, GVT_COMMUNIST): _REL_SAME,
    (GVT_COMMUNIST, GVT_SINGLE_PARTY_DEMOCRACY): _REL_FAR,
    (GVT_COMMUNIST, GVT_MULTI_PARTY_DEMOCRACY): _REL_VERY_FAR,
    (GVT_SINGLE_PARTY_DEMOCRACY, GVT_SINGLE_PARTY_DEMOCRACY): _REL_SAME,
    (GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY): _REL_CLOSE,
    (GVT_MULTI_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY): _REL_SAME,
}


@dataclass
class ConstitutionalAction(GameAction):
    """Change constitutional government type or trigger an early election override."""

    actor_country_id: int = 0
    gvt_type: int | None = None
    override_election: bool = False


@dataclass(frozen=True)
class ConstitutionalResult:
    accepted: bool
    reason: str


def relation_between_government_type(gvt_a: int, gvt_b: int) -> float:
    """Symmetric ideological affinity built from SDK sp2_constants.h:791-796."""
    lo, hi = (gvt_a, gvt_b) if gvt_a <= gvt_b else (gvt_b, gvt_a)
    return _GVT_RELATIONS.get((lo, hi), _REL_NEUTRAL)


def _game_day(state: GameState) -> float:
    raw = cast(object, state.globals.get("sp2_game_time_days", 0.0))
    return float(raw) if isinstance(raw, (int, float)) else 0.0


def _select_leading_party(
    parties: pl.DataFrame, country_id: int, gvt_type: int
) -> int | None:
    own = parties.filter(pl.col("country_id") == country_id)
    if own.is_empty():
        return None
    matching = own.filter(pl.col("gvt_type") == gvt_type)
    pool = matching if not matching.is_empty() else own
    ordered = pool.sort(["percentage", "party_id"], descending=[True, False])
    return cast(list[int], ordered["party_id"].to_list())[0]


def _update_parties_for_regime(state: GameState, country_id: int, new_gvt: int) -> None:
    parties = state.tables.get("sp2_parties")
    if parties is None or not {
        "party_id",
        "country_id",
        "gvt_type",
        "status",
        "in_power",
        "percentage",
    } <= set(parties.columns):
        return
    leader_id = _select_leading_party(parties, country_id, new_gvt)
    if leader_id is None:
        return

    is_own = pl.col("country_id") == country_id
    is_leader = pl.col("party_id") == leader_id
    is_dem_regime = new_gvt in (GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY)
    is_dem_party = pl.col("gvt_type").is_in(
        [GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY]
    )

    new_status = (
        pl.when(is_own & (is_leader | (new_gvt == GVT_MULTI_PARTY_DEMOCRACY)))
        .then(pl.lit(1, dtype=parties.schema["status"]))
        .when(is_own)
        .then(pl.lit(2, dtype=parties.schema["status"]))
        .otherwise(pl.col("status"))
        .alias("status")
    )
    if is_dem_regime:
        new_in_power = (
            pl.when(is_own & is_dem_party)
            .then(is_leader)
            .otherwise(pl.col("in_power"))
            .alias("in_power")
        )
    else:
        new_in_power = (
            pl.when(is_own)
            .then(is_leader)
            .otherwise(pl.col("in_power"))
            .alias("in_power")
        )
    state.update_table("sp2_parties", parties.with_columns([new_status, new_in_power]))


def _shift_diplomatic_relations(
    state: GameState, country_id: int, prev_gvt: int, new_gvt: int
) -> None:
    relations = state.tables.get("sp2_relations")
    countries = state.tables.get("sp2_countries")
    if (
        relations is None
        or countries is None
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
        or not {"id", "gvt_type"} <= set(countries.columns)
    ):
        return
    active = (
        countries.filter(pl.col("activated"))
        if "activated" in countries.columns
        else countries
    )
    cids = cast(list[int], active["id"].to_list())
    gvts = cast(list[int | None], active["gvt_type"].to_list())
    deltas: dict[int, float] = {}
    for other_id, other_gvt in zip(cids, gvts, strict=True):
        if other_id == country_id or type(other_gvt) is not int:
            continue
        delta = relation_between_government_type(
            other_gvt, new_gvt
        ) - relation_between_government_type(other_gvt, prev_gvt)
        if delta != 0.0:
            deltas[other_id] = delta
    if not deltas:
        return

    a, b = pl.col("country_a"), pl.col("country_b")
    partner = (
        pl.when(a == country_id)
        .then(b)
        .when(b == country_id)
        .then(a)
        .otherwise(pl.lit(-1, dtype=relations.schema["country_a"]))
    )
    shift = partner.replace_strict(deltas, default=0.0, return_dtype=pl.Float64)
    updated = (
        (pl.col("relation").cast(pl.Float64) + shift)
        .clip(-100.0, 100.0)
        .cast(relations.schema["relation"])
        .alias("relation")
    )
    state.update_table("sp2_relations", relations.with_columns(updated))


def _resolve_effective_gvt(
    state: GameState, country_id: int, prev_gvt: int, new_gvt_type: int
) -> tuple[int | None, str]:
    if new_gvt_type != GVT_MULTI_PARTY_DEMOCRACY:
        return new_gvt_type, ""
    parties = state.tables.get("sp2_parties")
    if parties is None or not {"country_id", "gvt_type"} <= set(parties.columns):
        return new_gvt_type, ""
    dem_count = parties.filter(
        (pl.col("country_id") == country_id)
        & (pl.col("gvt_type") == GVT_MULTI_PARTY_DEMOCRACY)
    ).height
    if dem_count > 1:
        return new_gvt_type, ""
    if prev_gvt == GVT_SINGLE_PARTY_DEMOCRACY:
        return None, "Requires at least two democratic parties"
    return GVT_SINGLE_PARTY_DEMOCRACY, ""


def change_government_type(
    state: GameState, country_id: int, new_gvt_type: int
) -> tuple[bool, str]:
    """Apply SDK GDataControlLayer::ChangeGovernmentType transitions."""
    if new_gvt_type not in (GVT_ANARCHY, *PLAYABLE_GOVERNMENTS):
        return False, "Invalid government type"
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "gvt_type"} <= set(countries.columns):
        return False, "Missing country table"
    match = pl.col("id") == country_id
    selected = countries.filter(match)
    if selected.height != 1:
        return False, "Country not found"
    if "activated" in selected.columns and selected["activated"].item() is not True:
        return False, "Inactive country"

    prev_gvt = cast(list[int], selected["gvt_type"].to_list())[0]
    if prev_gvt == new_gvt_type:
        return True, "Unchanged"
    effective_gvt, err = _resolve_effective_gvt(
        state, country_id, prev_gvt, new_gvt_type
    )
    if effective_gvt is None:
        return False, err

    updates: list[pl.Expr] = [
        pl.when(match)
        .then(pl.lit(effective_gvt, dtype=countries.schema["gvt_type"]))
        .otherwise(pl.col("gvt_type"))
        .alias("gvt_type")
    ]
    if (
        effective_gvt in (GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY)
        and "next_election" in countries.columns
    ):
        cur_day = _game_day(state)
        updates.append(
            pl.when(match)
            .then(
                pl.lit(
                    next_election_day(cur_day, GAME_EPOCH.year),
                    dtype=countries.schema["next_election"],
                )
            )
            .otherwise(pl.col("next_election"))
            .alias("next_election")
        )
    if (
        effective_gvt != GVT_ANARCHY
        and prev_gvt != GVT_ANARCHY
        and "gvt_stability" in countries.columns
    ):
        cur_stab = float(
            cast(list[float | None], selected["gvt_stability"].to_list())[0] or 0.0
        )
        new_stab = max(0.0, min(1.0, real32(cur_stab + STABILITY_LOSS_GVT_TYPE)))
        updates.append(
            pl.when(match)
            .then(pl.lit(new_stab, dtype=countries.schema["gvt_stability"]))
            .otherwise(pl.col("gvt_stability"))
            .alias("gvt_stability")
        )
    state.update_table("sp2_countries", countries.with_columns(updates))

    if effective_gvt != GVT_ANARCHY:
        _update_parties_for_regime(state, country_id, effective_gvt)
        _shift_diplomatic_relations(state, country_id, prev_gvt, effective_gvt)
    return True, "Government type changed"


def _refresh_election_winner(state: GameState, country_id: int) -> None:
    parties = state.tables.get("sp2_parties")
    if parties is None or not {
        "party_id",
        "country_id",
        "gvt_type",
        "status",
        "in_power",
        "percentage",
    } <= set(parties.columns):
        return
    eligible = parties.filter(
        (pl.col("country_id") == country_id)
        & (pl.col("status") == 1)
        & pl.col("gvt_type").is_in(
            [GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY]
        )
    ).sort(["percentage", "party_id"], descending=[True, False])
    if eligible.is_empty():
        return
    winner = cast(list[int], eligible["party_id"].to_list())[0]
    is_own = pl.col("country_id") == country_id
    state.update_table(
        "sp2_parties",
        parties.with_columns(
            pl.when(is_own)
            .then(pl.col("party_id") == winner)
            .otherwise(pl.col("in_power"))
            .alias("in_power")
        ),
    )


def override_election(state: GameState, country_id: int) -> tuple[bool, str]:
    """Call an immediate election in a democracy not under martial law."""
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "gvt_type"} <= set(countries.columns):
        return False, "Missing country table"
    match = pl.col("id") == country_id
    selected = countries.filter(match)
    if selected.height != 1:
        return False, "Country not found"
    if "activated" in selected.columns and selected["activated"].item() is not True:
        return False, "Inactive country"
    gvt_type = cast(list[int], selected["gvt_type"].to_list())[0]
    if gvt_type not in (GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY):
        return False, "Elections require a democracy"
    if (
        "martial_law" in selected.columns
        and cast(list[bool | None], selected["martial_law"].to_list())[0] is True
    ):
        return False, "Elections suspended under martial law"

    cur_day = _game_day(state)
    updates: list[pl.Expr] = []
    if "next_election" in countries.columns:
        updates.append(
            pl.when(match)
            .then(
                pl.lit(
                    next_election_day(cur_day, GAME_EPOCH.year),
                    dtype=countries.schema["next_election"],
                )
            )
            .otherwise(pl.col("next_election"))
            .alias("next_election")
        )
    if "gvt_stability" in countries.columns:
        cur_stab = float(
            cast(list[float | None], selected["gvt_stability"].to_list())[0] or 0.0
        )
        new_stab = max(
            0.0, min(1.0, real32(cur_stab + STABILITY_LOSS_ELECTION_OVERRIDE))
        )
        updates.append(
            pl.when(match)
            .then(pl.lit(new_stab, dtype=countries.schema["gvt_stability"]))
            .otherwise(pl.col("gvt_stability"))
            .alias("gvt_stability")
        )
    if updates:
        state.update_table("sp2_countries", countries.with_columns(updates))
    _refresh_election_winner(state, country_id)
    return True, "Election held"


def apply_coup_etat_effect(
    state: GameState, actor_country_id: int, target_country_id: int
) -> None:
    """SDK sp2_data_control_layer.cpp:6457-6511 Coup d'Etat execution effects."""
    if actor_country_id == target_country_id:
        return
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "gvt_type"} <= set(countries.columns):
        return
    selected = countries.filter(pl.col("id") == target_country_id)
    if selected.height != 1:
        return
    gvt_type = cast(list[int], selected["gvt_type"].to_list())[0]
    parties = state.tables.get("sp2_parties")
    if (
        gvt_type in (GVT_SINGLE_PARTY_DEMOCRACY, GVT_MULTI_PARTY_DEMOCRACY)
        and parties is not None
        and {
            "party_id",
            "country_id",
            "gvt_type",
            "status",
            "in_power",
            "percentage",
        }
        <= set(parties.columns)
    ):
        _swap_coup_party(state, parties, target_country_id, gvt_type)

    relations = state.tables.get("sp2_relations")
    if relations is not None and {"country_a", "country_b", "relation"} <= set(
        relations.columns
    ):
        a, b = pl.col("country_a"), pl.col("country_b")
        pair = ((a == actor_country_id) & (b == target_country_id)) | (
            (a == target_country_id) & (b == actor_country_id)
        )
        updated = (
            pl.when(pair)
            .then(
                (pl.col("relation").cast(pl.Float64) + RELATION_BONUS_COUP_ETAT).clip(
                    -100.0, 100.0
                )
            )
            .otherwise(pl.col("relation").cast(pl.Float64))
            .cast(relations.schema["relation"])
            .alias("relation")
        )
        state.update_table("sp2_relations", relations.with_columns(updated))


def _swap_coup_party(
    state: GameState,
    parties: pl.DataFrame,
    target_country_id: int,
    gvt_type: int,
) -> None:
    dem_parties = parties.filter(
        (pl.col("country_id") == target_country_id)
        & (pl.col("gvt_type") == GVT_MULTI_PARTY_DEMOCRACY)
    )
    if dem_parties.is_empty():
        return
    opposition = dem_parties.filter(~pl.col("in_power")).sort(
        ["percentage", "party_id"], descending=[True, False]
    )
    if opposition.is_empty():
        return
    new_leader = cast(list[int], opposition["party_id"].to_list())[0]
    is_target = (pl.col("country_id") == target_country_id) & (
        pl.col("gvt_type") == GVT_MULTI_PARTY_DEMOCRACY
    )
    is_new = pl.col("party_id") == new_leader
    was_in_power = is_target & pl.col("in_power")

    new_status = (
        pl.when(is_target & is_new)
        .then(pl.lit(1, dtype=parties.schema["status"]))
        .when(was_in_power & (gvt_type == GVT_SINGLE_PARTY_DEMOCRACY))
        .then(pl.lit(2, dtype=parties.schema["status"]))
        .otherwise(pl.col("status"))
        .alias("status")
    )
    new_in_power = (
        pl.when(is_target).then(is_new).otherwise(pl.col("in_power")).alias("in_power")
    )
    state.update_table("sp2_parties", parties.with_columns([new_status, new_in_power]))


@atomic
def execute_constitutional(
    state: GameState, action: ConstitutionalAction
) -> ConstitutionalResult:
    """Authoritative entry point for constitutional regime changes and election overrides."""
    actor = action.actor_country_id
    if type(actor) is not int or actor <= 0:
        return ConstitutionalResult(False, "Invalid country")
    if not authorized(state, action.player_id, actor):
        return ConstitutionalResult(False, "Unauthorized actor")
    if type(action.override_election) is not bool:
        return ConstitutionalResult(False, "Invalid override flag")
    has_gvt = action.gvt_type is not None
    if has_gvt and action.override_election:
        return ConstitutionalResult(
            False, "Submit regime change and override separately"
        )
    if not has_gvt and not action.override_election:
        return ConstitutionalResult(False, "No constitutional change requested")
    if action.override_election:
        ok, msg = override_election(state, actor)
        return ConstitutionalResult(ok, msg)
    if type(action.gvt_type) is not int or action.gvt_type not in PLAYABLE_GOVERNMENTS:
        return ConstitutionalResult(False, "Unsupported government type")
    ok, msg = change_government_type(state, actor, action.gvt_type)
    return ConstitutionalResult(ok, msg)
