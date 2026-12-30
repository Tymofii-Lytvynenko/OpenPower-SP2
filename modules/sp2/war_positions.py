"""Foreign principals' peace positions. SDK 1.5.7 sp2_ai.cpp lines 405–495, 627–747."""

from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import NotRequired, TypedDict, cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.field_values import FIELD_CATEGORIES, valued_units
from sp2.systems.sp2_random_events import SeededRandomSource, real32
from sp2.treaty_finance import current_budgets
from src.shared.state import GameState

_DAY = 1440


class War(TypedDict):
    war_id: int
    declared_minute: int
    master_attacking: int
    master_defending: int
    attacking_side: list[int]
    defending_side: list[int]
    attacker_wants_peace: NotRequired[bool]
    defender_wants_peace: NotRequired[bool]


def scheduled_turns(state: GameState) -> dict[int, int]:
    scheduled = cast(
        Sequence[tuple[int, float]], state.globals.get("sp2_scheduled_countries", ())
    )
    return {cid: round(day * _DAY) for cid, day in scheduled}


@dataclass(frozen=True)
class Position:
    principal: str
    country: int
    war_id: int
    peace: bool


@dataclass(frozen=True)
class Forces:
    total: dict[int, float]
    field: dict[int, float]


def forces(tables: Mapping[str, pl.DataFrame]) -> Forces | None:
    prices = valued_units(tables)
    if prices is None:
        return None
    return force_totals(prices)


def force_totals(prices: pl.DataFrame) -> Forces:
    by_type: dict[int, dict[int, float]] = {}
    for cid, category, value in prices.select(
        "owner_id", "category", "value"
    ).iter_rows():
        totals = by_type.setdefault(cid, {})
        totals[category] = totals.get(category, 0.0) + value
    all_units, field = {}, {}
    for cid, values in by_type.items():
        all_units[cid] = real32(sum(values.values()))
        air, ground, infantry = (
            real32(values.get(key, 0.0)) for key in FIELD_CATEGORIES
        )
        field[cid] = real32(real32(air + ground) + infantry)
    return Forces(all_units, field)


def _total(countries: list[int], values: dict[int, float]) -> float:
    result = 0.0
    for cid in sorted(countries):
        result = real32(result + values.get(cid, 0.0))
    return result


def defensive_peace(
    war: War, values: Forces, regions: pl.DataFrame | None
) -> bool | None:
    defenders = _total(war["defending_side"], values.field)
    attackers = _total(war["attacking_side"], values.field)
    if defenders <= 1 or real32(attackers / defenders) > 100:
        return True
    if regions is None or not {"country_id", "military_owner_id"} <= set(
        regions.columns
    ):
        return None
    controlled = regions.filter(pl.col("country_id") == war["master_defending"])[
        "military_owner_id"
    ]
    if controlled.is_empty() or controlled.null_count() or (controlled <= 0).any():
        return None
    return not controlled.is_in(war["attacking_side"]).any()


def objective_achieved(
    defender: int, attackers: list[int], regions: pl.DataFrame | None
) -> bool:
    """The primary defender's territory is wholly controlled by the attacking side."""
    if regions is None or not {"country_id", "military_owner_id"} <= set(
        regions.columns
    ):
        return False
    controlled = regions.filter(pl.col("country_id") == defender)["military_owner_id"]
    return bool(
        len(controlled)
        and not controlled.null_count()
        and controlled.is_in(attackers).all()
    )


def strength_level(own: float, enemies: float) -> float:
    """SDK sp2_enemies_no_military.cpp lines 13–39."""
    if not enemies:
        return 1.0
    ratio = real32(own / enemies)
    if ratio >= 5:
        return 1.0
    if ratio >= 1:
        return real32(real32(0.25 * ratio) - 0.25)
    if ratio >= real32(0.2):
        return real32(real32(1.25 * ratio) - 1.25)
    return -1.0


def money_level(revenue: float, expense: float) -> float:
    """SDK sp2_have_money.cpp lines 13–32. The ratio is REAL64."""
    if not expense:
        return 1.0
    ratio = revenue / expense
    if ratio >= 2:
        return 1.0
    if ratio >= 1:
        return real32(real32(ratio) - 1.0)
    return real32(2 * ratio - 2) if ratio >= 0.5 else -1.0


def commitment_score(
    countries: pl.DataFrame,
    actor: int,
    own: float,
    opposition: float,
) -> float | None:
    """Compare projected coalitions at launch and committed sides during a war."""
    if "gvt_stability_expected" not in countries:
        return None
    stability = cast(
        float | None,
        countries.filter(pl.col("id") == actor)["gvt_stability_expected"].item(),
    )
    budget = current_budgets(countries).get(actor)
    if budget is None or stability is None or not 0 <= stability <= 1:
        return None
    strength = real32(real32(strength_level(own, opposition) + 1) * 0.5)
    money = real32(real32(money_level(*budget) + 1) * 0.5)
    stability = real32(real32(real32(2 * real32(stability) - 1) + 1) * 0.5)
    score = real32(real32(strength * 0.5) + real32(money * real32(0.3)))
    return real32(score + real32(stability * real32(0.2)))


def _observed_relations(state: GameState, actor: int, active: set[int]) -> bool:
    pairs = state.tables.get("sp2_relations")
    if pairs is None or not {"country_a", "country_b", "relation"} <= set(
        pairs.columns
    ):
        return False
    a, b = pl.col("country_a"), pl.col("country_b")
    rows = pairs.filter((a == actor) ^ (b == actor)).select(
        pl.when(a == actor).then(b).otherwise(a), "relation"
    )
    seen: set[int] = set()
    for other, relation in cast(Iterator[tuple[int, float | None]], rows.iter_rows()):
        if other in active:
            if (
                other in seen
                or relation is None
                or not isfinite(relation)
                or abs(relation) > 100
            ):
                return False
            seen.add(other)
    return seen == active - {actor}


def offensive_peace(
    state: GameState,
    war: War,
    values: Forces,
    active: set[int],
    minute: int,
) -> bool | None:
    actor = war["master_attacking"]
    if not _observed_relations(state, actor, active):
        return None
    score = commitment_score(
        state.tables["sp2_countries"],
        actor,
        _total(war["attacking_side"], values.total),
        _total(war["defending_side"], values.total),
    )
    if score is None:
        return None
    # GQuick is unavailable. Key this private stream by the decision, so a
    # zero budget or strength factor cannot repeat one draw for every war.
    seed = (minute << 64) | (war["war_id"] << 32) | actor
    return real32(SeededRandomSource(seed).uniform_unit()) > score


def _new_occupations(
    before: pl.DataFrame | None, after: pl.DataFrame | None
) -> set[tuple[int, int]]:
    """SDK sp2_data_control_layer.cpp lines 4391–4402, at military settlement."""
    fields = {"id", "country_id", "military_owner_id"}
    if (
        before is after
        or before is None
        or after is None
        or not fields <= set(before.columns)
        or not fields <= set(after.columns)
    ):
        return set()
    old = dict(before.select("id", "military_owner_id").iter_rows())
    return {
        (holder, owner)
        for rid, owner, holder in cast(
            Iterator[tuple[int, int, int]],
            after.select("id", "country_id", "military_owner_id").iter_rows(),
        )
        if rid in old and old[rid] != holder and owner != holder
    }


def current_wars(state: GameState) -> list[War]:
    """Only active, dated wars with distinct participants and known principals are reviewable."""
    wars = state.tables.get("sp2_wars")
    countries = state.tables.get("sp2_countries")
    if (
        state.globals.get("sp2_foreign_management") is not True
        or state.time.is_paused
        or wars is None
        or not {
            "war_id",
            "declared_minute",
            "is_active",
            "attacking_side",
            "defending_side",
            "master_attacking",
            "master_defending",
        }
        <= set(wars.columns)
        or not wars["is_active"].any()
        or wars["war_id"].n_unique() != wars.height
        or countries is None
        or not {"id", "activated"} <= set(countries.columns)
    ):
        return []
    active = set(countries.filter("activated")["id"])
    valid: list[War] = []
    for war in cast(
        Iterator[War],
        wars.filter(pl.col("is_active")).sort("war_id").iter_rows(named=True),
    ):
        start = war["declared_minute"]
        if (
            type(start) is not int
            or start < 0
            or type(war["war_id"]) is not int
            or war["war_id"] <= 0
        ):
            continue
        attacking, defending = war["attacking_side"], war["defending_side"]
        if (
            not attacking
            or not defending
            or war["master_attacking"] not in attacking
            or war["master_defending"] not in defending
            or len(set(attacking + defending)) != len(attacking + defending)
            or not set(attacking + defending) <= active
        ):
            continue
        valid.append(war)
    return valid


def confirmed_entries(
    state: GameState, entries: tuple[Position, ...]
) -> list[Position]:
    """Only a committed entry may authorize support on this update."""
    if not entries:
        return []
    wars = {war["war_id"]: war for war in current_wars(state)}
    turns = scheduled_turns(state)
    return [
        entry
        for entry in entries
        if (war := wars.get(entry.war_id)) is not None
        and not entry.peace
        and entry.country in war["defending_side"]
        and entry.country != war["master_defending"]
        and war["declared_minute"]
        <= turns.get(entry.country, -1)
        <= state.time.total_minutes
        and foreign_principal(state, entry.country) == entry.principal
    ]


def _peace_decision(
    state: GameState,
    war: War,
    values: Forces | None,
    active: set[int],
    minute: int,
    side: str,
    lost: bool,
) -> bool | None:
    age = minute - war["declared_minute"]
    if lost:
        return False
    if age > 1825 * _DAY:
        return True
    if side == "attacker" and age < 31 * _DAY:
        return False
    if values is None:
        return None
    regions = state.tables.get("sp2_territories")
    if side == "defender":
        return defensive_peace(war, values, regions)
    peace = offensive_peace(state, war, values, active, minute)
    if peace is not None and objective_achieved(
        war["master_defending"], war["attacking_side"], regions
    ):
        return True
    return peace


def review_positions(
    state: GameState,
    previous_regions: pl.DataFrame | None = None,
    *,
    include_continuing: bool = False,
) -> list[Position]:
    """Include unchanged fighting decisions for procurement and reserve planning."""
    wars = current_wars(state)
    if not wars:
        return []
    turns = scheduled_turns(state)
    losses = _new_occupations(previous_regions, state.tables.get("sp2_territories"))
    if not turns and not losses:
        return []
    active = set(state.tables["sp2_countries"].filter("activated")["id"])
    orders = []
    values = None
    for war in wars:
        start = war["declared_minute"]
        for side in ("attacker", "defender"):
            actor = (
                war["master_attacking"]
                if side == "attacker"
                else war["master_defending"]
            )
            lost = side == "defender" and (war["master_attacking"], actor) in losses
            minute = state.time.total_minutes if lost else turns.get(actor)
            if minute is None or not start <= minute <= state.time.total_minutes:
                continue
            principal = foreign_principal(state, actor)
            previous = (
                war.get("attacker_wants_peace")
                if side == "attacker"
                else war.get("defender_wants_peace")
            )
            if principal is None or type(previous) is not bool:
                continue
            if values is None:
                values = forces(state.tables)
            peace = _peace_decision(state, war, values, active, minute, side, lost)
            if peace is not None and (
                previous != peace or (include_continuing and not peace)
            ):
                orders.append(Position(principal, actor, war["war_id"], peace))
    # If both principals reverse positions together, withdraw stale consent first.
    return sorted(orders, key=lambda order: (order.peace, order.war_id, order.country))
