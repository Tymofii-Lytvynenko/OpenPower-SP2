"""Third-country responses to offensive declarations, SDK 1.5.7 sp2_data_control_layer.cpp:4859–4950."""

from collections.abc import Sequence

import polars as pl
from sp2.ai_options import DEFAULT_LEVEL, KEY
from sp2.systems.treaty_access import active_allies
from src.shared.state import GameState


def _ties(pairs: pl.DataFrame, country: int, name: str) -> pl.DataFrame:
    a, b = pl.col("country_a"), pl.col("country_b")
    rows = pairs.filter((a == country) ^ (b == country)).select(
        pl.when(a == country).then(b).otherwise(a).alias("id"),
        pl.col("relation").cast(pl.Float32).alias(name),
    )
    return rows.filter(pl.col("id").is_unique() & pl.col(name).is_between(-100, 100))


def _strength(rank: pl.Expr, count: int) -> pl.Expr:
    # A Float32 column divided by a scalar can round the reciprocal first
    # (177/193 in Polars 1.36.1). Round the quotient once before squaring.
    share = ((count - rank).cast(pl.Float64) / (count - 1)).cast(pl.Float32)
    return share * share


def _response(count: int, level: float) -> pl.Expr:
    # Round at the same arithmetic boundaries as the SDK's REAL32 intermediates.
    current, ideology = pl.col("current"), pl.col("ideology")
    sympathy = pl.col("sympathy") + pl.when(pl.col("allied")).then(10).otherwise(0).cast(pl.Float32) + 100
    weight = pl.when(ideology >= 0.5).then(ideology * 2).otherwise(ideology + 0.5)
    difference = current + 100 - sympathy * 2
    surprise = (pl.col("prior") + 100) * _strength(pl.col("economic_rank"), count)
    change = (difference * weight - surprise) * _strength(pl.col("target_rank"), count)
    change = pl.when(change > 0).then(change * pl.lit(0.1, dtype=pl.Float32)).otherwise(change)
    change = pl.when(pl.col("nearby")).then(change).otherwise(change * 0.5)
    scale = pl.lit(level, dtype=pl.Float32) + 0.5
    return (current + change * scale).clip(-100, 100).alias("updated")


def _observers(state: GameState, target: int, attackers: Sequence[int]) -> pl.DataFrame | None:
    countries = state.tables["sp2_countries"]
    parties = state.tables["sp2_parties"]
    regions = state.tables["sp2_territories"]
    leaders = parties.select(
        pl.col("country_id").alias("id"), pl.col("party_id").alias("leader_party_id"),
        pl.col("political_ideology").cast(pl.Float32).alias("ideology"),
    )
    # Several imported parties per country can carry in_power. Only the actual leader ID identifies one.
    leaders = leaders.filter(
        pl.struct("id", "leader_party_id").is_unique(),
        pl.col("leader_party_id") > 0,
        pl.col("ideology").is_between(0, 1),
    )
    active = countries.filter(pl.col("activated") & pl.col("economic_rank").is_between(1, countries.height))
    defender = active.filter(pl.col("id") == target)
    if defender.height != 1:
        return None
    groups = regions.filter(pl.col("country_id") == target)["geo_group_id"]
    if groups.is_empty() or groups.null_count():
        return None
    missing = regions.filter(pl.col("geo_group_id").is_null())["country_id"].drop_nulls()
    shared = regions.filter(pl.col("geo_group_id").is_in(groups.implode()))["country_id"]
    allies = active_allies(state.tables["sp2_treaties"], target)
    return (
        active.select("id", "leader_party_id", "economic_rank")
        .filter(~pl.col("id").is_in([*attackers, target]))
        .join(leaders, on=["id", "leader_party_id"])
        .filter(pl.col("id").is_in(regions["country_id"].implode()))
        .filter(~pl.col("id").is_in(missing.implode()))
        .with_columns(
            pl.col("id").is_in(shared.implode()).alias("nearby"),
            pl.col("id").is_in(sorted(allies)).alias("allied"),
            pl.lit(defender["economic_rank"].item()).alias("target_rank"),
        )
    )


def apply_declaration(state: GameState, attacker: int, target: int, attackers: Sequence[int]) -> None:
    """Take a pre-hostility snapshot. Never fill missing pairs, rulers or geographical observations."""
    required = (
        ("sp2_countries", {"id", "activated", "economic_rank", "leader_party_id"}),
        ("sp2_parties", {"country_id", "party_id", "political_ideology"}),
        ("sp2_territories", {"country_id", "geo_group_id"}),
        ("sp2_treaties", {"treaty_type", "is_active", "side_a_active"}),
        ("sp2_relations", {"country_a", "country_b", "relation"}),
    )
    if any(key not in state.tables or not fields.issubset(state.tables[key].columns) for key, fields in required):
        return
    countries = state.tables["sp2_countries"]
    level = state.globals.get(KEY, DEFAULT_LEVEL)
    if (
        countries.height < 3 or countries["id"].n_unique() != countries.height
        or countries.filter((pl.col("id") == attacker) & pl.col("activated")).is_empty()
        or type(level) not in (int, float) or not 0 <= level <= 1
    ):
        return
    observers = _observers(state, target, attackers)
    if observers is None or observers.is_empty():
        return
    pairs = state.tables["sp2_relations"]
    current = _ties(pairs, attacker, "current")
    prior = current.filter(pl.col("id") == target)
    if prior.height != 1:
        return
    changes = (
        observers.join(current, on="id").join(_ties(pairs, target, "sympathy"), on="id")
        .with_columns(pl.lit(prior["current"].item(), dtype=pl.Float32).alias("prior"))
        .select("id", _response(countries.height, level))
    )
    if changes.is_empty():
        return
    a, b = pl.col("country_a"), pl.col("country_b")
    partner = pl.when(a == attacker).then(b).when(b == attacker).then(a)
    # Only the observed relation changes. Preserve pair orientation, ordering and expected relations.
    relation = partner.replace_strict(
        changes["id"], changes["updated"], default=pl.col("relation"), return_dtype=pairs.schema["relation"]
    )
    state.update_table("sp2_relations", pairs.with_columns(relation.alias("relation")))
