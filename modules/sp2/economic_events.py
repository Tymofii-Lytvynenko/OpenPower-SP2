"""Deterministic Free Play economic events at country callback boundaries."""

from collections.abc import Sequence
from functools import lru_cache
from typing import NamedTuple, cast

import polars as pl
from sp2.country_indicators import country_flag
from sp2.systems.random_event_catalog import (
    ALL_EVENT_COLUMNS,
    FULL_RANDOM_EVENT_CATALOG,
    apply_random_event,
)
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_RESEARCH_PARTNERSHIP,
)
from sp2.systems.sp2_random_events import (
    ECONOMIC_EVENT_CATALOG,
    SeededRandomSource,
    apply_economic_random_event,
    daily_economic_event_rates,
    real32,
    select_weighted_economic_event,
)
from src.shared.state import GameState

EVENT_COLUMNS = {
    "RANDOM_STOCKCRASH": "stock_market_crash",
    "RANDOM_ECO_DEP": "economic_depression",
    "RANDOM_ECO_BOOM": "economic_boom",
    "RANDOM_POOR_HARV": "poor_harvest",
    "RANDOM_BOUNT_HARV": "bountiful_harvest",
    "RANDOM_LIVESTOCK": "livestock_epidemic",
    "RANDOM_RES_ORE": "resource_discovery_ore",
    "RANDOM_RES_ENERGY": "resource_discovery_energy",
    "RANDOM_WEALTH": "resource_discovery_wealth",
}
_PARTNERSHIPS = (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_RESEARCH_PARTNERSHIP,
)
_COHORTS = ("population_15", "population_15_65", "population_65")
_DRAW_ORDER = tuple(
    key for key in ECONOMIC_EVENT_CATALOG if key in EVENT_COLUMNS.values()
)
_EXTRA_EVENT_ORDER = tuple(
    ev for ev in ALL_EVENT_COLUMNS.values() if ev not in EVENT_COLUMNS.values()
)


@lru_cache(maxsize=1024)
def _daily_rates(probabilities: tuple[float, ...]) -> tuple[tuple[str, float], ...]:
    # Installed rates repeat across regions and callbacks. Cache only this
    # pure conversion so previews and restored worlds always consume the same draws.
    return tuple(
        daily_economic_event_rates(zip(_DRAW_ORDER, probabilities, strict=True))
    )


def economic_partners(treaties: pl.DataFrame | None, country: int) -> list[int]:
    """SDK sp2_world_behavior.cpp:4424–4445 unions active side A once."""
    if treaties is None or not {"is_active", "treaty_type", "side_a_active"} <= set(
        treaties.columns
    ):
        return []
    result: set[int] = set()
    for active, kind, members in treaties.select(
        "is_active", "treaty_type", "side_a_active"
    ).iter_rows():
        if active and kind in _PARTNERSHIPS and members and country in members:
            result.update(members)
    return sorted(result - {country})


class EventDraw(NamedTuple):
    country: int
    day: float
    region: int
    event: str
    discovery_roll: float | None


def _region_populations(
    rows: list[tuple[object, ...]],
) -> tuple[list[int | None], dict[int, int]]:
    totals_by_cid: dict[int, int] = {}
    pops: list[int | None] = []
    for row in rows:
        cid = cast(int, row[0])
        p1, p2, p3 = (
            cast(int | None, row[2]),
            cast(int | None, row[3]),
            cast(int | None, row[4]),
        )
        if p1 is not None and p2 is not None and p3 is not None:
            pop = p1 + p2 + p3
            pops.append(pop)
            totals_by_cid[cid] = totals_by_cid.get(cid, 0) + pop
        else:
            pops.append(None)
    return pops, totals_by_cid


def event_draws(
    state: GameState, turns: Sequence[tuple[int, float]]
) -> list[EventDraw]:
    """Preview without consuming randomness or advancing the session clock."""
    regions = state.tables.get("sp2_territories")
    if (
        not turns
        or regions is None
        or not {*EVENT_COLUMNS.values(), *_COHORTS} <= set(regions.columns)
    ):
        return []
    countries = state.tables["sp2_countries"]
    c_need = ["id", "last_iteration"]
    if "activated" in countries.columns:
        c_need.append("activated")
    c_proj = countries.select(c_need)
    active = c_proj.filter(country_flag(c_proj, "activated", missing=True))
    active_rows = cast(
        list[tuple[int, float]], active.select("id", "last_iteration").iter_rows()
    )
    previous: dict[int, float] = dict(active_rows)
    times = {country: day for country, day in turns if country in previous}
    if not times:
        return []
    selected = (
        regions.select("country_id", "id", *_COHORTS, *_DRAW_ORDER)
        .filter(pl.col("country_id").is_in(list(times)))
        .sort("id")
    )
    if selected.is_empty():
        return []
    rows = cast(list[tuple[object, ...]], selected.rows())
    pops, totals_by_cid = _region_populations(rows)
    # One independent stream per scheduled hour. A preview, frame split or
    # restore must leave the next draw identical. Native RNG parity is unknown.
    streams = {
        cid: SeededRandomSource((2001 << 32) + round(day * 24))
        for cid, day in times.items()
    }
    events: list[EventDraw] = []
    for row, pop in zip(rows, pops, strict=True):
        cid = cast(int, row[0])
        region = cast(int, row[1])
        probabilities = cast(tuple[float | None, ...], row[5:])
        total = totals_by_cid.get(cid, 0)
        if not pop or not total or None in probabilities:
            continue
        clean_probs = cast(tuple[float, ...], probabilities)
        share = real32(real32(pop) / real32(total))
        choice = select_weighted_economic_event(
            _daily_rates(clean_probs), share, times[cid] - previous[cid], streams[cid]
        )
        if choice:
            roll = (
                streams[cid].uniform_unit()
                if ECONOMIC_EVENT_CATALOG[choice].discoveries
                else None
            )
            events.append(EventDraw(cid, times[cid], region, choice, roll))
    return sorted(events, key=lambda item: (item.day, item.region))


def _extra_event_draws(
    state: GameState,
    times: dict[int, float],
    previous: dict[int, float],
) -> list[EventDraw]:
    """Evaluate Acts of Nature, Demography, Environment, and Politics events when columns exist."""
    regions = state.tables.get("sp2_territories")
    if regions is None:
        return []
    present = tuple(ev for ev in _EXTRA_EVENT_ORDER if ev in regions.columns)
    if not present:
        return []
    countries = state.tables["sp2_countries"]
    env_ratios: dict[int, float] = {}
    if "budget_expense_ratio_environ" in countries.columns:
        for cid, ratio in cast(
            list[tuple[int, float | None]],
            countries.select("id", "budget_expense_ratio_environ").iter_rows(),
        ):
            env_ratios[cid] = max(0.0, min(1.0, float(ratio or 0.0)))
    selected = (
        regions.select("country_id", "id", *_COHORTS, *present)
        .filter(pl.col("country_id").is_in(list(times)))
        .sort("id")
    )
    if selected.is_empty():
        return []
    rows = cast(list[tuple[object, ...]], selected.rows())
    pops, totals_by_cid = _region_populations(rows)
    streams = {
        cid: SeededRandomSource((4001 << 32) + round(day * 24))
        for cid, day in times.items()
    }
    draws: list[EventDraw] = []
    for row, pop in zip(rows, pops, strict=True):
        cid = cast(int, row[0])
        region = cast(int, row[1])
        total = totals_by_cid.get(cid, 0)
        if not pop or not total:
            continue
        share = real32(real32(pop) / real32(total))
        env_mod = max(0.1, 1.0 - 0.5 * env_ratios.get(cid, 0.5))
        probs = [
            (
                ev,
                float(val)
                * (
                    env_mod
                    if FULL_RANDOM_EVENT_CATALOG[ev].category == "environment"
                    else 1.0
                ),
            )
            for ev, val in zip(present, row[5:], strict=True)
            if isinstance(val, (int, float)) and float(val) > 0.0
        ]
        if not probs:
            continue
        choice = select_weighted_economic_event(
            daily_economic_event_rates(probs),
            share,
            times[cid] - previous[cid],
            streams[cid],
        )
        if choice:
            spec = FULL_RANDOM_EVENT_CATALOG[choice]
            roll = streams[cid].uniform_unit() if spec.var_dead > 0.0 else None
            draws.append(EventDraw(cid, times[cid], region, choice, roll))
    return draws


def apply_turn_events(state: GameState, turns: Sequence[tuple[int, float]]) -> None:
    if not turns or not state.globals.get("sp2_hourly_callbacks"):
        return
    econ = event_draws(state, turns[:1])
    countries = state.tables.get("sp2_countries")
    extra: list[EventDraw] = []
    if countries is not None and {"id", "last_iteration"} <= set(countries.columns):
        active = countries.filter(country_flag(countries, "activated", missing=True))
        previous = dict(
            cast(
                list[tuple[int, float]],
                active.select("id", "last_iteration").iter_rows(),
            )
        )
        times = {country: day for country, day in turns[:1] if country in previous}
        if times:
            extra = _extra_event_draws(state, times, previous)
    for country, day, region, event, roll in [*econ, *extra]:
        spec = FULL_RANDOM_EVENT_CATALOG[event]
        partners = (
            economic_partners(state.tables.get("sp2_treaties"), country)
            if spec.friend_resource_pct or spec.friend_wealth_pct
            else []
        )
        apply_random_event(
            state,
            event,
            country,
            partners,
            region_id=region,
            discovery_roll=roll if spec.discoveries else None,
            casualty_roll=roll if spec.var_dead > 0.0 else None,
        )
        history = state.globals.get("sp2_economic_events", [])
        record = {
            "hour": round(day * 24),
            "country": country,
            "region": region,
            "event": event,
            "partners": len(partners),
        }
        state.globals["sp2_economic_events"] = [*history[-99:], record]
