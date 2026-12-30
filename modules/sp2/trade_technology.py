"""Whole-level research sharing through bilateral trade."""

from collections.abc import Sequence
from math import isfinite

import polars as pl
from sp2.research_orders import BRANCHES, METRICS
from sp2.systems.sp2_random_events import real32

Technology = tuple[int, int, int]
RESEARCH = "sp2_country_research"
TRACKS = tuple(f"max_{branch}_{metric.lower()}" for branch in BRANCHES for metric in METRICS)
# SDK 1.5.7 sp2_constants.h:328-339 uses float literals in a REAL64 array.
# GetTechValues is declared but not defined in the SDK. Only quote the
# target level's reference cost, independently of actual cash settlement.
REFERENCE_COSTS = tuple(real32(billions * 1e9) for billions in (48.75, 60, 78, 97.5, 195, 390, 780, 1560, 3120, 6240))


def valid_technologies(items: object) -> bool:
    if not isinstance(items, (list, tuple)) or len(items) > len(TRACKS):
        return False
    seen: set[tuple[int, int]] = set()
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) != 3 or any(type(n) is not int for n in item):
            return False
        category, metric, level = item
        if not (1 <= category <= len(BRANCHES) and 0 <= metric < len(METRICS) and 1 <= level <= len(REFERENCE_COSTS)):
            return False
        if (category, metric) in seen:
            return False
        seen.add((category, metric))
    return True


def track(category: int, metric: int) -> str:
    return TRACKS[(category - 1) * len(METRICS) + metric]


def maxima(research: pl.DataFrame | None, country: int) -> dict[str, int]:
    # SDK GEconomicEventHandler::HandleGetTechnologiesValues floors both
    # sides' levels. Missing or ambiguous data cannot grant a level.
    if research is None or "id" not in research:
        return {}
    row = research.filter(pl.col("id") == country)
    if row.height != 1:
        return {}
    return {
        key: int(value)
        for key, value in row.row(0, named=True).items()
        if key in TRACKS and type(value) in (float, int) and isfinite(value) and 0 <= value <= len(REFERENCE_COSTS)
    }


def levels(source: dict[str, int], target: dict[str, int], category: int, metric: int) -> range:
    field = track(category, metric)
    if field not in source or field not in target:
        return range(0)
    return range(target[field] + 1, source[field] + 1)


def research_updates(
    research: pl.DataFrame | None, proposer: int, recipient: int,
    give: Sequence[Technology], request: Sequence[Technology],
) -> list[pl.Expr] | None:
    """Compute both directions against the same snapshot before writing either."""
    if not give and not request:
        return []
    if research is None:
        return None
    left = maxima(research, proposer)
    right = maxima(research, recipient)
    updates = []
    for source, target, receiver, items in ((left, right, recipient, give), (right, left, proposer, request)):
        for category, metric, level in items:
            if level not in levels(source, target, category, metric):
                return None
            field = track(category, metric)
            # SDK sp2_economic_event_handler.cpp:275-295. A level is shared,
            # never removed from the supplier or applied to the whole branch.
            updates.append(
                pl.when(pl.col("id") == receiver).then(pl.lit(level))
                .otherwise(pl.col(field)).cast(research.schema[field]).alias(field)
            )
    return updates
