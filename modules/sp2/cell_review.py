"""Foreign research opportunities on the existing country schedule."""

from math import isfinite

import polars as pl
from sp2.cell_effects import research_gap
from sp2.treasury import balance_field
from src.shared.state import GameState


def rivals(state: GameState, actors: set[int]) -> dict[int, int]:
    countries = state.tables["sp2_countries"]
    relations = state.tables.get("sp2_relations")
    if (
        not actors or relations is None or "activated" not in countries
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
        or not relations.schema["relation"].is_float()
    ):
        return {}
    a, b = pl.col("country_a"), pl.col("country_b")
    eligible = relations.filter(
        (a.is_in(actors) | b.is_in(actors)) & (a != b)
        & pl.col("relation").is_between(-100.0, -60.0, closed="left")
    ).select(a, b)
    if eligible.is_empty():
        return {}
    active = set(countries["id"].filter(countries["activated"]))
    result: dict[int, int] = {}
    # SDK 1.5.7 sp2_ai.cpp:3602-3623 never updates the running minimum.
    # Its ascending scan therefore retains the last eligible country.
    for left, right in eligible.iter_rows():
        if left in active and right in active:
            if left in actors:
                result[left] = max(result.get(left, 0), right)
            if right in actors:
                result[right] = max(result.get(right, 0), left)
    return result


def can_prepare(state: GameState, actor: int, target: int) -> bool:
    countries = state.tables["sp2_countries"]
    balance = balance_field(countries.columns)
    if balance is None:
        return False
    money = countries[balance].filter(countries["id"] == actor).item()
    return money is not None and isfinite(money) and research_gap(state.tables, actor, target)
