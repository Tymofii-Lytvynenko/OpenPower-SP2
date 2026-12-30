"""Immediate consequences of changing entry or exit permissions."""

import polars as pl
from sp2.political_news import publish_border
from sp2.political_stability import PoliticalPolicyError, relative_stability
from src.shared.state import GameState


def _relations(
    countries: pl.DataFrame, pairs: pl.DataFrame | None, actor: int, field: str, closed: bool,
) -> pl.DataFrame:
    if (
        pairs is None or not {"country_a", "country_b", "relation"} <= set(pairs.columns)
        or not pairs.schema["relation"].is_float()
        or not all(pairs.schema[key].is_integer() for key in ("country_a", "country_b"))
    ):
        raise PoliticalPolicyError("Border relations unavailable")
    peers = countries.filter(pl.col("id") != actor)
    a, b = pl.col("country_a"), pl.col("country_b")
    other = pl.when(a == actor).then(b).when(b == actor).then(a)
    touched = (a == actor) | (b == actor)
    observed = pairs.filter(touched)
    if (
        peers[field].null_count() or peers["id"].null_count() or peers["id"].n_unique() != peers.height
        or observed.height != peers.height
        or observed.select(other.n_unique()).item() != peers.height
        or not observed.select(other.is_in(peers["id"].implode()).fill_null(False).all()).item()
        or not observed["relation"].is_between(-100, 100).fill_null(False).all()
    ):
        raise PoliticalPolicyError("Incomplete border relations")
    # SDK sp2_data_control_layer.cpp:1229–1336 compares the new policy
    # with each peer and clamps each change before the next law.
    same = peers.filter(pl.col(field) == closed)["id"]
    shift = pl.when(other.is_in(same.implode())).then(5).otherwise(-5)
    relation = pl.col("relation")
    return pairs.with_columns(
        pl.when(touched).then((relation.cast(pl.Float32) + shift).clip(-100, 100))
        .otherwise(relation).cast(pairs.schema["relation"]).alias("relation")
    )


def change_border(state: GameState, selected: pl.DataFrame, field: str, closed: bool) -> str:
    actor = selected["id"].item()
    if "activated" in selected and selected["activated"].item() is not True:
        raise PoliticalPolicyError("Inactive country")
    if selected.schema[field] != pl.Boolean or selected[field].item() is None:
        raise PoliticalPolicyError("Border policy unavailable")
    if selected[field].item() == closed:
        return "Unchanged"
    countries = state.tables["sp2_countries"]
    match = pl.col("id") == actor
    updates = [pl.when(match).then(closed).otherwise(pl.col(field)).alias(field)]
    if field == "emigration_closed":
        stability = relative_stability(selected.row(0, named=True), -0.05 if closed else -0.01)
        updates.append(
            pl.when(match).then(stability).otherwise(pl.col("gvt_stability"))
            .cast(countries.schema["gvt_stability"]).alias("gvt_stability")
        )
    relations = _relations(countries, state.tables.get("sp2_relations"), actor, field, closed)
    state.update_table("sp2_countries", countries.with_columns(updates))
    state.update_table("sp2_relations", relations)
    capital = selected["capital_id"].item() if "capital_id" in selected else None
    return publish_border(state, actor, field, closed, capital)
