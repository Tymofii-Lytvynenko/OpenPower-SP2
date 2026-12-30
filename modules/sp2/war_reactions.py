"""Declaration-time and scheduled defensive participation, SDK 1.5.7 sp2_ai.cpp:497–594."""

from math import isfinite
from struct import Struct
from typing import Any

import polars as pl
from sp2.authority import foreign_principal
from sp2.systems.sp2_diplomacy import active_allies
from sp2.treaty_conditions import build_country_geo_index
from sp2.treaty_finance import current_budgets
from sp2.war_positions import Position, current_wars
from src.shared.state import GameState

_FLOAT = Struct("<f")


def _single(value: float) -> float:
    return _FLOAT.unpack(_FLOAT.pack(value))[0]


def _observed(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value)


def _support(
    country: dict[str, Any],
    defender: dict[str, Any],
    affinity: float,
    allied: bool,
    same_region: bool,
    stronger: bool,
    budget: tuple[float, float] | None,
) -> bool:
    # Every item contributes nonnegative points. An unavailable strategic
    # valuation cannot prove superiority or undo an already sufficient score.
    points = 2 * int(allied) + int(affinity > 30) + int(same_region) + int(stronger)
    rank = defender.get("economic_rank")
    if type(rank) is int and 0 < rank <= 15:
        points += 1
    stability = country.get("gvt_stability")
    if _observed(stability) and _single(stability) > _single(0.4):
        points += 1
    if budget is not None and budget[0] > budget[1] * _single(0.8):
        points += 1
    model = country.get("country_economic_model")
    other = defender.get("country_economic_model")
    if (
        _observed(model)
        and _observed(other)
        and abs(_single(model - other)) <= _single(0.1)
    ):
        points += 1
    return points > 3


def _ties(relations: pl.DataFrame, parties: list[int]) -> dict[tuple[int, int], float]:
    """Missing or ambiguous observations cannot justify an intervention."""
    a, b = pl.col("country_a"), pl.col("country_b")
    pairs = relations.filter(a.is_in(parties) | b.is_in(parties)).select(
        pl.min_horizontal(a, b).alias("a"), pl.max_horizontal(a, b).alias("b"), "relation",
    )
    pairs = pairs.filter(
        ~pl.struct("a", "b").is_duplicated(), pl.col("relation").is_between(-100, 100),
    )
    return {(a, b): _single(value) for a, b, value in pairs.iter_rows()}


def record_opposition(
    state: GameState, actor: int, new_enemies: list[int], values: dict[int, float] | None,
) -> None:
    """SDK sp2_data_control_layer.cpp:1848–1866, 7889–7894. One observation per declaring country."""
    observations = dict(state.globals.get("sp2_war_opposition", {}))
    state.globals["sp2_war_opposition"] = observations
    observations.pop(str(actor), None)
    countries = state.tables.get("sp2_countries")
    relations = state.tables.get("sp2_relations")
    if (
        values is None or countries is None or not {"id", "activated"} <= set(countries.columns)
        or relations is None or not {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        return
    pairs = _ties(relations, [actor])
    active = set(countries.filter("activated")["id"])
    if actor not in active or not set(new_enemies) <= active:
        return
    # Project the bilateral shock before the declaration publishes its tables.
    total = 0.0
    for cid in sorted(active - {actor}):
        relation = -100.0 if cid in new_enemies else pairs.get((min(cid, actor), max(cid, actor)))
        if relation is not None and relation < -80.0:
            total = _single(total + _single(values.get(cid, 0.0)))
    observations[str(actor)] = total


def defensive_volunteers(
    state: GameState, attackers: list[int], defender: int, values: dict[int, float] | None,
    *, scheduled: set[int] | None = None,
) -> list[int]:
    """A declaration snapshots hostile strength. Later reviews use live coalition and relation data."""
    countries = state.tables.get("sp2_countries")
    relations = state.tables.get("sp2_relations")
    level = state.globals.get("sp2_ai_aggressiveness", 0.5)
    if (
        state.globals.get("sp2_foreign_management") is not True
        or not _observed(level) or not 0 <= level <= 1
        or values is None or not attackers
        or countries is None or not {"id", "activated"} <= set(countries.columns)
        or relations is None or not {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        return []
    active = {row["id"]: row for row in countries.filter("activated").iter_rows(named=True)}
    attacker = attackers[0]
    if defender not in active or not set(attackers) <= active.keys():
        return []
    pairs = _ties(relations, [*attackers, defender])

    def relation(a: int, b: int) -> float | None:
        return pairs.get((min(a, b), max(a, b)))

    opposition_value = state.globals.get("sp2_war_opposition", {}).get(str(attacker))
    if opposition_value is None or not _observed(opposition_value) or opposition_value < 0:
        return []
    level = _single(level)
    threshold = _single(-90.0 + _single(20 * level))
    fraction = _single(_single(0.3) + _single(_single(1 - level) * _single(0.65)))
    combined = 0.0
    ordered = sorted(attackers)
    for member in ordered:
        combined = _single(combined + _single(values.get(member, 0.0)))
    if opposition_value <= _single(combined * fraction):
        return []
    allies = active_allies(state.tables.get("sp2_treaties"), defender)
    candidates = []
    eligible = active.keys() - {*attackers, defender}
    if scheduled is not None:
        eligible &= scheduled
    for cid in sorted(eligible):
        affinity = relation(cid, defender)
        if affinity is None:
            continue
        adjusted = _single(affinity + (50.0 if cid in allies else 0.0))
        if adjusted < 40:
            continue
        total = 0.0
        for member in ordered:
            observed = relation(cid, member)
            if observed is None:
                break
            total = _single(total + observed)
        else:
            mean = _single(total / len(ordered))
            if (
                mean <= threshold and _single(mean - adjusted) <= -80
                and foreign_principal(state, cid) is not None
            ):
                candidates.append((cid, affinity))
    if not candidates:
        return []
    _, regions = build_country_geo_index(state.tables.get("sp2_territories"))
    budgets = current_budgets(countries)
    return [
        cid
        for cid, affinity in candidates
        if _support(
            active[cid], active[defender], affinity, cid in allies,
            bool(regions.get(cid, set()) & regions.get(defender, set())),
            _single(values.get(cid, 0.0)) > _single(values.get(attacker, 0.0)),
            budgets.get(cid),
        )
    ]


def scheduled_interventions(state: GameState, values: dict[int, float] | None) -> list[Position]:
    """SDK sp2_ai.cpp:627–730. Only nonparticipants can volunteer on their turn."""
    if values is None or not state.globals.get("sp2_war_opposition"):
        return []
    turns = {cid: round(day * 1440) for cid, day in state.globals.get("sp2_scheduled_countries", ())}
    entries = []
    for war in current_wars(state):
        if war.get("attacker_wants_peace") is True and war.get("defender_wants_peace") is True:
            continue
        participants = set(war["attacking_side"] + war["defending_side"])
        candidates = {
            cid for cid, minute in turns.items()
            if cid not in participants and war["declared_minute"] <= minute <= state.time.total_minutes
        }
        if not candidates:
            continue
        master = war["master_attacking"]
        attackers = [master, *(cid for cid in war["attacking_side"] if cid != master)]
        volunteers = defensive_volunteers(state, attackers, war["master_defending"], values, scheduled=candidates)
        for actor in volunteers:
            principal = foreign_principal(state, actor)
            if principal:
                entries.append(Position(principal, actor, war["war_id"], False))
    return entries
