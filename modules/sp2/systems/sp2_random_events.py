"""Modular economic random-event definitions, selection, execution, and controlled replay for SP2.

Verified against SDK 1.5.7:
- sp2_constants.h L1234-1266: economic resource, treasury and approval deltas.
- sp2_world_behavior.cpp L2104-2158: RandomEvents(country_id) probability gate
  `rng < (region_event_prob / 30.0) * region_percentage_value * days_spent`.
- sp2_world_behavior.cpp L2612-2650: ExecuteRandomEvent target & economic-friends mutations.

Design separation:
1. Event definitions (`SP2EconomicEventSpec`, `ECONOMIC_EVENT_CATALOG`) are pure data.
2. Randomness (`IRandomSource`, `SeededRandomSource`) is injectable and checkpoint-serializable.
3. Execution (`apply_economic_random_event`) mutates GameState deterministically.
4. Reference-testing replay (`SP2ControlledEventReplay`) is strictly opt-in for differential
   verification and never hardcoded into normal gameplay.
"""

from __future__ import annotations

import random
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from struct import pack, unpack
from typing import Any, Protocol

import polars as pl
from sp2.systems.sp2_budget_system import REVENUE_COLUMNS
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.treasury import balance_field
from src.shared.state import GameState


@dataclass(frozen=True)
class SP2EconomicEventSpec:
    event_id: str
    target_resource_pct: float = 0.0
    friend_resource_pct: float = 0.0
    target_wealth_pct: float = 0.0
    friend_wealth_pct: float = 0.0
    target_approval_delta: float = 0.0
    target_stability_delta: float = 0.0
    region_rates: tuple[tuple[str, float], ...] = ()
    discoveries: tuple[tuple[float, str, float], ...] = ()
    cash_bonus: float = 0.0


# SDK 1.5.7 sp2_constants.h:1234–1266 and sp2_world_behavior.cpp:2407–2528.
ECONOMIC_EVENT_CATALOG: dict[str, SP2EconomicEventSpec] = {
    "stock_market_crash": SP2EconomicEventSpec(
        event_id="stock_market_crash",
        target_resource_pct=-0.02,
        friend_resource_pct=-0.01,
        target_wealth_pct=0.0,
        friend_wealth_pct=0.0,
        target_approval_delta=-0.10,
    ),
    "economic_depression": SP2EconomicEventSpec(
        event_id="economic_depression",
        target_resource_pct=-0.04,
        friend_resource_pct=-0.01,
        target_wealth_pct=-0.01,
        friend_wealth_pct=-0.005,
        target_approval_delta=-0.10,
    ),
    "economic_boom": SP2EconomicEventSpec(
        event_id="economic_boom",
        target_resource_pct=0.06,
        friend_resource_pct=0.02,
        target_wealth_pct=0.02,
        friend_wealth_pct=0.01,
        target_approval_delta=0.10,
    ),
    "poor_harvest": SP2EconomicEventSpec(
        "poor_harvest",
        region_rates=(
            ("cereals", -0.05),
            ("meat", -0.02),
            ("dairy", -0.02),
            ("veg_fruits", -0.02),
        ),
    ),
    "bountiful_harvest": SP2EconomicEventSpec(
        "bountiful_harvest",
        region_rates=(("cereals", 0.06), ("meat", 0.03), ("dairy", 0.03)),
    ),
    "livestock_epidemic": SP2EconomicEventSpec(
        "livestock_epidemic",
        target_wealth_pct=-0.005,
        target_approval_delta=-0.05,
        region_rates=(("meat", -0.04), ("dairy", -0.02)),
    ),
    "resource_discovery_ore": SP2EconomicEventSpec(
        "resource_discovery_ore",
        target_approval_delta=0.07,
        discoveries=(
            (0.4, "minerals", 10_000_000),
            (0.8, "iron_steel", 20_000_000),
            (1.0, "prec_stones", 1_000_000),
        ),
    ),
    "resource_discovery_energy": SP2EconomicEventSpec(
        "resource_discovery_energy",
        target_approval_delta=0.07,
        discoveries=(
            (0.6, "electricity", 10_000_000),
            (1.0, "fossile_fuels", 15_000_000),
        ),
    ),
    "resource_discovery_wealth": SP2EconomicEventSpec(
        "resource_discovery_wealth",
        target_approval_delta=0.07,
        cash_bonus=100_000_000,
    ),
    # Verified domestic political / demographic events (sp2_constants.h L1257-1289).
    "anti_global_protest": SP2EconomicEventSpec(
        event_id="anti_global_protest",
        target_resource_pct=0.0,
        friend_resource_pct=0.0,
        target_wealth_pct=0.0,
        friend_wealth_pct=0.0,
        target_approval_delta=-0.10,
        target_stability_delta=-0.10,
    ),
    "epidemic": SP2EconomicEventSpec(
        event_id="epidemic",
        target_resource_pct=0.0,
        friend_resource_pct=0.0,
        target_wealth_pct=0.0,
        friend_wealth_pct=0.0,
        target_approval_delta=-0.10,
    ),
    "famine": SP2EconomicEventSpec(
        event_id="famine",
        target_resource_pct=0.0,
        friend_resource_pct=0.0,
        target_wealth_pct=0.0,
        friend_wealth_pct=0.0,
        target_approval_delta=-0.15,
    ),
}


class IRandomSource(Protocol):
    """Injectable RNG contract for deterministic testing and checkpoint persistence."""

    def uniform_unit(self) -> float:
        """Return a float in [0.0, 1.0)."""

    def export_state(self) -> dict[str, Any]:
        """Export JSON-safe RNG state for deterministic save/load continuation."""

    def import_state(self, data: Mapping[str, Any]) -> None:
        """Restore previously exported RNG state."""


class SeededRandomSource:
    """Deterministic Mersenne Twister RNG source with JSON-safe checkpoint serialization."""

    def __init__(self, seed: int = 2001) -> None:
        self._seed = int(seed)
        self._rng = random.Random(self._seed)

    def uniform_unit(self) -> float:
        return self._rng.random()

    def export_state(self) -> dict[str, Any]:
        version, internal_state, gauss_next = self._rng.getstate()
        return {
            "seed": self._seed,
            "version": int(version),
            "internal_state": list(internal_state),
            "gauss_next": gauss_next,
        }

    def import_state(self, data: Mapping[str, Any]) -> None:
        self._seed = int(data.get("seed", self._seed))
        version = int(data["version"])
        internal_state = tuple(int(x) for x in data["internal_state"])
        gauss_next = data.get("gauss_next")
        self._rng.setstate((version, internal_state, gauss_next))


def real32(value: float) -> float:
    return unpack("<f", pack("<f", value))[0]


def select_economic_event(
    region_event_probs: Mapping[str, float],
    region_percentage_value: float,
    days_spent: float,
    rng: IRandomSource,
) -> str | None:
    """Evaluate SDK RandomEvents() economy branch (sp2_world_behavior.cpp L2150-2157).

    Returns the first triggered event_id in catalog order, or None if none fires.
    """
    probabilities = ((key, region_event_probs.get(key, 0.0)) for key in ECONOMIC_EVENT_CATALOG)
    return select_weighted_economic_event(
        daily_economic_event_rates(probabilities), region_percentage_value, days_spent, rng,
    )


def daily_economic_event_rates(
    probabilities: Iterable[tuple[str, float]],
) -> Iterable[tuple[str, float]]:
    for event_id, probability in probabilities:
        prob = float(probability)
        if prob <= 0.0:
            continue
        yield event_id, real32(real32(prob) / 30.0)


def select_weighted_economic_event(
    rates: Iterable[tuple[str, float]],
    region_percentage_value: float,
    days_spent: float,
    rng: IRandomSource,
) -> str | None:
    """Consume draws in catalog order using the rounded daily rates."""
    if days_spent <= 0.0 or region_percentage_value <= 0.0:
        return None
    share, days = real32(region_percentage_value), real32(days_spent)
    for event_id, rate in rates:
        weight = real32(rate * share)
        threshold = real32(weight * days)
        if rng.uniform_unit() < threshold:
            return event_id
    return None


def _regional_effects(
    regions: pl.DataFrame, resources: pl.DataFrame | None, multiplier: pl.Expr
) -> pl.DataFrame:
    # SDK sp2_data_control_layer.cpp:4509–4544. A proportional loss has
    # a floor of one per political region, but only for positive supply.
    fields = [key + "_export_desired" for key in SP2_RESOURCE_PREFIXES]
    if resources is None or not {"id", *fields} <= set(resources.columns):
        return regions
    joined = regions.join(
        resources.select("id", *fields),
        left_on="country_id",
        right_on="id",
        how="left",
        maintain_order="left",
    ).with_columns(multiplier.alias("_scale"))
    raw = pl.col("resource_production")
    scale = pl.col("_scale")
    values = []
    for i, field in enumerate(fields):
        volume = raw.list.get(i, null_on_oob=True)
        values.append(
            pl.when(pl.col(field) > 0)
            .then(
                pl.when(scale < 1)
                .then((volume * scale).clip(lower_bound=1.0))
                .otherwise(volume * scale)
            )
            .otherwise(volume)
        )
    return regions.with_columns(
        joined.select(
            pl.when((scale != 1.0) & (raw.list.len() == len(fields)))
            .then(pl.concat_list(values))
            .otherwise(raw)
            .alias("resource_production")
        )["resource_production"]
    )


def _local_output(
    regions: pl.DataFrame | None,
    spec: SP2EconomicEventSpec,
    country: int,
    region: int | None,
    roll: float | None,
) -> pl.DataFrame:
    if regions is None or region is None:
        raise ValueError("Regional event requires a political region")
    match = (pl.col("id") == region) & (pl.col("country_id") == country)
    raw = regions.filter(match)["resource_production"]
    if len(raw) != 1 or raw[0] is None or len(raw[0]) != len(SP2_RESOURCE_PREFIXES):
        raise ValueError(
            "Regional event needs a complete production vector for the owner"
        )
    volumes = raw[0].to_list()
    for key, fraction in spec.region_rates:
        index = SP2_RESOURCE_PREFIXES.index(key)
        volumes[index] = max(0.0, volumes[index] * (1.0 + real32(fraction)))
    if spec.discoveries:
        if roll is None or not 0 <= roll < 1:
            raise ValueError("Discovery needs an explicit resource draw")
        for threshold, key, amount in spec.discoveries:
            if roll < threshold:
                volumes[SP2_RESOURCE_PREFIXES.index(key)] += amount
                break
    return regions.with_columns(
        pl.when(match)
        .then(pl.lit(volumes, dtype=raw.dtype))
        .otherwise(pl.col("resource_production"))
        .alias("resource_production")
    )


def apply_economic_random_event(
    state: GameState,
    event_id: str,
    target_country_id: int,
    friend_country_ids: Iterable[int] = (),
    *,
    region_id: int | None = None,
    discovery_roll: float | None = None,
) -> None:
    """Apply an economic random event's verified resource and wealth effects to GameState."""
    spec = ECONOMIC_EVENT_CATALOG.get(event_id)
    if spec is None:
        raise ValueError(f"Unknown SP2 economic random event: {event_id!r}")

    friends = {
        int(cid) for cid in friend_country_ids if int(cid) != int(target_country_id)
    }
    target_mult = 1.0 + real32(spec.target_resource_pct)
    friend_mult = 1.0 + real32(spec.friend_resource_pct)

    def multiplier(key: str) -> pl.Expr:
        return (
            pl.when(pl.col(key).cast(pl.Int64) == int(target_country_id))
            .then(target_mult)
            .when(pl.col(key).cast(pl.Int64).is_in(list(friends)))
            .then(friend_mult)
            .otherwise(1.0)
        )

    regions = state.tables.get("sp2_territories")
    if spec.region_rates or spec.discoveries:
        state.update_table(
            "sp2_territories",
            _local_output(regions, spec, target_country_id, region_id, discovery_roll),
        )
    if (
        (target_mult != 1 or friend_mult != 1)
        and regions is not None
        and "resource_production" in regions
        and "country_id" in regions
    ):
        state.update_table(
            "sp2_territories",
            _regional_effects(
                regions,
                state.tables.get("sp2_country_resources"),
                multiplier("country_id"),
            ),
        )
    resources = state.tables.get("sp2_country_resources")
    if (
        (target_mult != 1 or friend_mult != 1)
        and resources is not None
        and not resources.is_empty()
        and "id" in resources.columns
    ):
        mult_expr = multiplier("id")
        updates = [
            (pl.col(f"{pfx}_export_desired").cast(pl.Float64) * mult_expr)
            .clip(lower_bound=0.0)
            .alias(f"{pfx}_export_desired")
            for pfx in SP2_RESOURCE_PREFIXES
            if f"{pfx}_export_desired" in resources.columns
        ]
        if updates:
            state.update_table("sp2_country_resources", resources.with_columns(updates))

    countries = state.tables.get("sp2_countries")
    if countries is not None and not countries.is_empty() and "id" in countries.columns:
        c_updates: list[pl.Expr] = []
        balance = balance_field(countries.columns)
        if balance and spec.cash_bonus:
            c_updates.append(
                pl.when(pl.col("id") == target_country_id)
                .then(pl.col(balance) + spec.cash_bonus)
                .otherwise(pl.col(balance))
                .alias(balance)
            )
        if (
            balance
            and set(REVENUE_COLUMNS) <= set(countries.columns)
            and (spec.target_wealth_pct != 0.0 or spec.friend_wealth_pct != 0.0)
        ):
            # SDK sp2_world_behavior.cpp:2648–2672 charges annual revenues.
            # Scaling a negative cash balance would reward a depression.
            fraction = (
                pl.when(pl.col("id").cast(pl.Int64) == int(target_country_id))
                .then(real32(spec.target_wealth_pct))
                .when(pl.col("id").cast(pl.Int64).is_in(list(friends)))
                .then(real32(spec.friend_wealth_pct))
                .otherwise(0.0)
            )
            revenues = pl.sum_horizontal(*REVENUE_COLUMNS, ignore_nulls=False)
            c_updates.append(
                (pl.col(balance) + (revenues * fraction).fill_null(0.0)).alias(balance)
            )
        if "gvt_approval" in countries.columns and spec.target_approval_delta != 0.0:
            c_updates.append(
                pl.when(pl.col("id").cast(pl.Int64) == int(target_country_id))
                .then(
                    (
                        pl.col("gvt_approval").cast(pl.Float64)
                        + spec.target_approval_delta
                    ).clip(0.0, 1.0)
                )
                .otherwise(pl.col("gvt_approval").cast(pl.Float64))
                .alias("gvt_approval")
            )
        if "gvt_stability" in countries.columns and spec.target_stability_delta != 0.0:
            c_updates.append(
                pl.when(pl.col("id").cast(pl.Int64) == int(target_country_id))
                .then(
                    (
                        pl.col("gvt_stability").cast(pl.Float64)
                        + spec.target_stability_delta
                    ).clip(0.0, 1.0)
                )
                .otherwise(pl.col("gvt_stability").cast(pl.Float64))
                .alias("gvt_stability")
            )
        if c_updates:
            state.update_table("sp2_countries", countries.with_columns(c_updates))


@dataclass(frozen=True)
class SP2ControlledEventTrigger:
    """Reference-testing-only trigger executed right before `trigger_before_country_id` iterates."""

    trigger_before_country_id: int
    event_id: str
    target_country_id: int
    friend_country_ids: tuple[int, ...] = ()


def run_with_controlled_event_replay(
    state: GameState,
    scheduled_countries: Sequence[tuple[int, float]],
    triggers: Sequence[SP2ControlledEventTrigger],
    demographics_system: Any,
    economy_system: Any,
) -> None:
    """Reference-testing harness that interleaves controlled events at exact SDK RandomEvents() points.

    Strictly for behavioral verification (replaying an inferred original-game event at its exact
    iteration boundary). Never called by normal gameplay scheduling.
    """
    trigger_map: dict[int, list[SP2ControlledEventTrigger]] = {}
    for trig in triggers:
        trigger_map.setdefault(int(trig.trigger_before_country_id), []).append(trig)

    # Split scheduled_countries into contiguous batches around trigger boundaries so
    # pre-event countries sync BEFORE the event and post-event countries sync AFTER it.
    batch: list[tuple[int, float]] = []
    for cid, iter_time in scheduled_countries:
        if cid in trigger_map:
            if batch:
                state.globals["sp2_scheduled_countries"] = batch
                demographics_system.update(state, 1.0)
                economy_system.update(state, 1.0)
                batch = []
            for trig in trigger_map[cid]:
                apply_economic_random_event(
                    state,
                    trig.event_id,
                    trig.target_country_id,
                    trig.friend_country_ids,
                )
        batch.append((cid, iter_time))

    if batch:
        state.globals["sp2_scheduled_countries"] = batch
        demographics_system.update(state, 1.0)
        economy_system.update(state, 1.0)
