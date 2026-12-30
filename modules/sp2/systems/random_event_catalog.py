"""Complete SP2 SDK 1.5.7 34-event ERandomEvents catalog (5 categories).

Verified against SDK 1.5.7:
- includes/common_lib/sp2_constants.h L93-145 (ERandomEvents::Enum)
- includes/common_lib/sp2_constants.h L1168-1290 (exact event parameters)
- Server/Source/sp2_world_behavior.cpp L2217-2705 (ExecuteRandomEvent)
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import cast

import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_random_events import (
    ECONOMIC_EVENT_CATALOG,
    apply_economic_random_event,
    real32,
)
from sp2.treasury import balance_field
from src.shared.state import GameState

_POP_COHORTS = ("population_15", "population_15_65", "population_65")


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
    category: str = "economy"
    min_dead: int = 0
    var_dead: float = 0.0
    cost_per_dead: float = 0.0
    infra_pct: float = 0.0
    pop_boom_pct: float = 0.0
    region_all_resource_pct: float = 0.0
    neighbor_relation_delta: float = 0.0


# Exact DATABASE.GDB REGION table columns for all 34 ERandomEvents.
ALL_EVENT_COLUMNS: dict[str, str] = {
    # Acts of Nature (18)
    "RANDOM_AVALANCHE": "avalanche",
    "RANDOM_BLIZZARD": "blizzard",
    "RANDOM_COLDWAVE": "cold_wave",
    "RANDOM_CYCLONE": "cyclone",
    "RANDOM_DROUGHT": "drought",
    "RANDOM_EARTHQUAKE": "earthquake",
    "RANDOM_FLOOD": "flood",
    "RANDOM_HEATWAVE": "heat_wave",
    "RANDOM_HURRICANE": "hurricane",
    "RANDOM_INSECTS": "insect_infestation",
    "RANDOM_LANDSLIDE": "landslide",
    "RANDOM_STORM": "storm",
    "RANDOM_TIDALWAVE": "tidal_wave",
    "RANDOM_TORNADO": "tornado",
    "RANDOM_TSUNAMI": "tsunami",
    "RANDOM_TYPHOON": "typhoon",
    "RANDOM_VOLCANIC": "volcanic_eruption",
    "RANDOM_WILDFIRE": "wild_fire",
    # Economy (9)
    "RANDOM_STOCKCRASH": "stock_market_crash",
    "RANDOM_ECO_DEP": "economic_depression",
    "RANDOM_ECO_BOOM": "economic_boom",
    "RANDOM_POOR_HARV": "poor_harvest",
    "RANDOM_BOUNT_HARV": "bountiful_harvest",
    "RANDOM_LIVESTOCK": "livestock_epidemic",
    "RANDOM_RES_ORE": "resource_discovery_ore",
    "RANDOM_RES_ENERGY": "resource_discovery_energy",
    "RANDOM_WEALTH": "resource_discovery_wealth",
    # Demography (3)
    "RANDOM_EPIDEMIC": "epidemic",
    "RANDOM_POP_BOOM": "population_boom",
    "RANDOM_FAMINE": "famine",
    # Environment (3)
    "RANDOM_NUCLEAR": "nuclear_meltdown",
    "RANDOM_CHEMICAL": "chemical_spill",
    "RANDOM_INDUSTRIAL": "industrial_accident",
    # Politics (1)
    "RANDOM_ANTIGLOBAL": "anti_global_protest",
}


# All 34 SDK 1.5.7 random events with verified sp2_constants.h values.
FULL_RANDOM_EVENT_CATALOG: dict[str, SP2EconomicEventSpec] = {
    # --- Economy (9) ---
    "stock_market_crash": SP2EconomicEventSpec(
        event_id="stock_market_crash",
        target_resource_pct=-0.02,
        friend_resource_pct=-0.01,
        target_approval_delta=-0.10,
        category="economy",
    ),
    "economic_depression": SP2EconomicEventSpec(
        event_id="economic_depression",
        target_resource_pct=-0.04,
        friend_resource_pct=-0.01,
        target_wealth_pct=-0.01,
        friend_wealth_pct=-0.005,
        target_approval_delta=-0.10,
        category="economy",
    ),
    "economic_boom": SP2EconomicEventSpec(
        event_id="economic_boom",
        target_resource_pct=0.06,
        friend_resource_pct=0.02,
        target_wealth_pct=0.02,
        friend_wealth_pct=0.01,
        target_approval_delta=0.10,
        category="economy",
    ),
    "poor_harvest": SP2EconomicEventSpec(
        event_id="poor_harvest",
        region_rates=(
            ("cereals", -0.05),
            ("meat", -0.02),
            ("dairy", -0.02),
            ("veg_fruits", -0.02),
        ),
        category="economy",
    ),
    "bountiful_harvest": SP2EconomicEventSpec(
        event_id="bountiful_harvest",
        region_rates=(("cereals", 0.06), ("meat", 0.03), ("dairy", 0.03)),
        category="economy",
    ),
    "livestock_epidemic": SP2EconomicEventSpec(
        event_id="livestock_epidemic",
        target_wealth_pct=-0.005,
        target_approval_delta=-0.05,
        region_rates=(("meat", -0.04), ("dairy", -0.02)),
        category="economy",
    ),
    "resource_discovery_ore": SP2EconomicEventSpec(
        event_id="resource_discovery_ore",
        target_approval_delta=0.07,
        discoveries=(
            (0.4, "minerals", 10_000_000.0),
            (0.8, "iron_steel", 20_000_000.0),
            (1.0, "prec_stones", 1_000_000.0),
        ),
        category="economy",
    ),
    "resource_discovery_energy": SP2EconomicEventSpec(
        event_id="resource_discovery_energy",
        target_approval_delta=0.07,
        discoveries=(
            (0.6, "electricity", 10_000_000.0),
            (1.0, "fossile_fuels", 15_000_000.0),
        ),
        category="economy",
    ),
    "resource_discovery_wealth": SP2EconomicEventSpec(
        event_id="resource_discovery_wealth",
        target_approval_delta=0.07,
        cash_bonus=100_000_000.0,
        category="economy",
    ),
    # --- Politics (1) ---
    "anti_global_protest": SP2EconomicEventSpec(
        event_id="anti_global_protest",
        target_approval_delta=-0.10,
        target_stability_delta=-0.10,
        category="politics",
    ),
    # --- Demography (3) ---
    "epidemic": SP2EconomicEventSpec(
        event_id="epidemic",
        target_approval_delta=-0.10,
        min_dead=50,
        var_dead=500.0,
        cost_per_dead=-1_000_000.0,
        category="demography",
    ),
    "famine": SP2EconomicEventSpec(
        event_id="famine",
        target_approval_delta=-0.15,
        region_rates=(
            ("cereals", -0.05),
            ("meat", -0.05),
            ("dairy", -0.05),
            ("veg_fruits", -0.05),
        ),
        min_dead=10,
        var_dead=50.0,
        category="demography",
    ),
    "population_boom": SP2EconomicEventSpec(
        event_id="population_boom",
        pop_boom_pct=0.02,
        category="demography",
    ),
    # --- Environment (3) ---
    "nuclear_meltdown": SP2EconomicEventSpec(
        event_id="nuclear_meltdown",
        region_rates=(("electricity", -0.05),),
        cash_bonus=-500_000_000.0,
        neighbor_relation_delta=-5.0,
        category="environment",
    ),
    "chemical_spill": SP2EconomicEventSpec(
        event_id="chemical_spill",
        region_rates=(("electricity", -0.02), ("chemicals", -0.02)),
        cash_bonus=-250_000_000.0,
        category="environment",
    ),
    "industrial_accident": SP2EconomicEventSpec(
        event_id="industrial_accident",
        region_rates=(("electricity", -0.02), ("chemicals", -0.02)),
        cash_bonus=-50_000_000.0,
        category="environment",
    ),
    # --- Acts of Nature (18) ---
    "avalanche": SP2EconomicEventSpec(
        event_id="avalanche",
        min_dead=5,
        var_dead=5.0,
        category="acts_of_nature",
    ),
    "blizzard": SP2EconomicEventSpec(
        event_id="blizzard",
        region_rates=(("cereals", -0.02), ("meat", -0.02)),
        min_dead=10,
        var_dead=10.0,
        cost_per_dead=-100_000.0,
        category="acts_of_nature",
    ),
    "cold_wave": SP2EconomicEventSpec(
        event_id="cold_wave",
        region_rates=(("cereals", -0.02), ("meat", -0.02)),
        category="acts_of_nature",
    ),
    "cyclone": SP2EconomicEventSpec(
        event_id="cyclone",
        region_rates=(("cereals", -0.02),),
        min_dead=5,
        var_dead=5.0,
        cost_per_dead=-1_000_000.0,
        infra_pct=-0.05,
        category="acts_of_nature",
    ),
    "drought": SP2EconomicEventSpec(
        event_id="drought",
        region_rates=(("cereals", -0.02), ("meat", -0.02)),
        cash_bonus=-5_000_000.0,
        category="acts_of_nature",
    ),
    "earthquake": SP2EconomicEventSpec(
        event_id="earthquake",
        min_dead=10,
        var_dead=1000.0,
        cost_per_dead=-1_000_000.0,
        region_all_resource_pct=-0.02,
        category="acts_of_nature",
    ),
    "flood": SP2EconomicEventSpec(
        event_id="flood",
        region_rates=(("cereals", -0.02), ("meat", -0.02)),
        min_dead=2,
        var_dead=10.0,
        cost_per_dead=-1_000_000.0,
        category="acts_of_nature",
    ),
    "heat_wave": SP2EconomicEventSpec(
        event_id="heat_wave",
        min_dead=2,
        var_dead=10.0,
        cost_per_dead=-100_000.0,
        category="acts_of_nature",
    ),
    "hurricane": SP2EconomicEventSpec(
        event_id="hurricane",
        region_rates=(("cereals", -0.02),),
        min_dead=5,
        var_dead=5.0,
        cost_per_dead=-1_000_000.0,
        infra_pct=-0.05,
        category="acts_of_nature",
    ),
    "insect_infestation": SP2EconomicEventSpec(
        event_id="insect_infestation",
        region_rates=(("cereals", -0.05), ("meat", -0.02)),
        cash_bonus=-2_500_000.0,
        category="acts_of_nature",
    ),
    "landslide": SP2EconomicEventSpec(
        event_id="landslide",
        min_dead=2,
        var_dead=10.0,
        cost_per_dead=-100_000.0,
        infra_pct=-0.02,
        category="acts_of_nature",
    ),
    "storm": SP2EconomicEventSpec(
        event_id="storm",
        min_dead=0,
        var_dead=2.0,
        cost_per_dead=-1_000_000.0,
        infra_pct=-0.02,
        category="acts_of_nature",
    ),
    "tidal_wave": SP2EconomicEventSpec(
        event_id="tidal_wave",
        min_dead=50,
        var_dead=500.0,
        cost_per_dead=-1_000_000.0,
        category="acts_of_nature",
    ),
    "tornado": SP2EconomicEventSpec(
        event_id="tornado",
        min_dead=5,
        var_dead=5.0,
        cost_per_dead=-1_000_000.0,
        category="acts_of_nature",
    ),
    "tsunami": SP2EconomicEventSpec(
        event_id="tsunami",
        min_dead=25,
        var_dead=250.0,
        cost_per_dead=-1_000_000.0,
        category="acts_of_nature",
    ),
    "typhoon": SP2EconomicEventSpec(
        event_id="typhoon",
        region_rates=(("cereals", -0.02),),
        min_dead=5,
        var_dead=25.0,
        cost_per_dead=-1_000_000.0,
        infra_pct=-0.05,
        category="acts_of_nature",
    ),
    "volcanic_eruption": SP2EconomicEventSpec(
        event_id="volcanic_eruption",
        min_dead=0,
        var_dead=20.0,
        category="acts_of_nature",
    ),
    "wild_fire": SP2EconomicEventSpec(
        event_id="wild_fire",
        region_rates=(("wood_paper", -0.05),),
        min_dead=1,
        var_dead=10.0,
        cost_per_dead=-100_000.0,
        category="acts_of_nature",
    ),
}


def _apply_population_delta(
    state: GameState,
    country_id: int,
    region_id: int | None,
    *,
    dead: int,
    boom_pct: float,
) -> int:
    """Apply SDK RemovePopulationFromRegion / AddPopulationToRegion and return net deaths."""
    regions = state.tables.get("sp2_territories")
    if (
        regions is None
        or region_id is None
        or not {"id", "country_id", *_POP_COHORTS} <= set(regions.columns)
    ):
        return max(0, dead)
    match = (pl.col("id") == region_id) & (pl.col("country_id") == country_id)
    hit = regions.filter(match)
    if hit.height != 1:
        return max(0, dead)
    row = hit.row(0, named=True)
    cohorts = [int(cast(int, row[c] or 0)) for c in _POP_COHORTS]
    total = sum(cohorts)
    if total <= 0:
        return 0
    net_delta = -min(total, max(0, dead)) + int(boom_pct * float(total))
    if net_delta == 0:
        return 0
    scale = max(0.0, float(total + net_delta) / float(total))
    updated_cohorts = [max(0, int(round(c * scale))) for c in cohorts]
    actual_delta = sum(updated_cohorts) - total
    state.update_table(
        "sp2_territories",
        regions.with_columns(
            [
                pl.when(match)
                .then(pl.lit(val, dtype=regions.schema[col]))
                .otherwise(pl.col(col))
                .alias(col)
                for col, val in zip(_POP_COHORTS, updated_cohorts, strict=True)
            ]
        ),
    )
    countries = state.tables.get("sp2_countries")
    if countries is not None and "population" in countries.columns:
        state.update_table(
            "sp2_countries",
            countries.with_columns(
                pl.when(pl.col("id") == country_id)
                .then(
                    (pl.col("population").cast(pl.Int64) + actual_delta).clip(
                        lower_bound=0
                    )
                )
                .otherwise(pl.col("population").cast(pl.Int64))
                .cast(countries.schema["population"])
                .alias("population")
            ),
        )
    return max(0, -actual_delta)


def _apply_region_resource_loss(
    state: GameState,
    spec: SP2EconomicEventSpec,
    country_id: int,
    region_id: int | None,
) -> None:
    regions = state.tables.get("sp2_territories")
    if (
        regions is None
        or region_id is None
        or "resource_production" not in regions.columns
        or (not spec.region_rates and spec.region_all_resource_pct == 0.0)
    ):
        return
    match = (pl.col("id") == region_id) & (pl.col("country_id") == country_id)
    raw = regions.filter(match)["resource_production"]
    if len(raw) != 1:
        return
    first = cast(pl.Series | None, raw[0])
    if first is None or len(first) != len(SP2_RESOURCE_PREFIXES):
        return
    volumes = [float(v) for v in cast(list[float], first.to_list())]
    if spec.region_all_resource_pct != 0.0:
        scale = 1.0 + real32(spec.region_all_resource_pct)
        volumes = [max(0.0, v * scale) for v in volumes]
    for key, fraction in spec.region_rates:
        idx = SP2_RESOURCE_PREFIXES.index(key)
        volumes[idx] = max(0.0, volumes[idx] * (1.0 + real32(fraction)))
    state.update_table(
        "sp2_territories",
        regions.with_columns(
            pl.when(match)
            .then(pl.lit(volumes, dtype=raw.dtype))
            .otherwise(pl.col("resource_production"))
            .alias("resource_production")
        ),
    )


def _apply_region_infrastructure_loss(
    state: GameState,
    spec: SP2EconomicEventSpec,
    country_id: int,
    region_id: int | None,
) -> None:
    if spec.infra_pct == 0.0 or region_id is None:
        return
    regions = state.tables.get("sp2_territories")
    if regions is None or not {"id", "country_id", "infrastructure"} <= set(
        regions.columns
    ):
        return
    match = (pl.col("id") == region_id) & (pl.col("country_id") == country_id)
    scale = 1.0 + real32(spec.infra_pct)
    state.update_table(
        "sp2_territories",
        regions.with_columns(
            pl.when(match)
            .then((pl.col("infrastructure").cast(pl.Float64) * scale).clip(0.0, 1.0))
            .otherwise(pl.col("infrastructure").cast(pl.Float64))
            .cast(regions.schema["infrastructure"])
            .alias("infrastructure")
        ),
    )


def _apply_neighbor_relation_penalty(
    state: GameState, country_id: int, region_id: int | None, delta: float
) -> None:
    if delta == 0.0 or region_id is None:
        return
    regions = state.tables.get("sp2_regions")
    adj = state.tables.get("sp2_region_adjacency")
    territories = state.tables.get("sp2_territories")
    relations = state.tables.get("sp2_relations")
    if (
        regions is None
        or adj is None
        or territories is None
        or relations is None
        or not {"id", "node_index"} <= set(regions.columns)
        or not {"source_id", "target_id"} <= set(adj.columns)
        or not {"country_a", "country_b", "relation"} <= set(relations.columns)
    ):
        return
    node_rows = regions.filter(pl.col("id") == region_id)
    if node_rows.height != 1:
        return
    node_idx = int(cast(int, node_rows["node_index"].item()))
    neighbor_nodes = set(
        cast(
            list[int],
            adj.filter(pl.col("source_id") == node_idx)["target_id"].to_list(),
        )
    ) | set(
        cast(
            list[int],
            adj.filter(pl.col("target_id") == node_idx)["source_id"].to_list(),
        )
    )
    if not neighbor_nodes:
        return
    neighbor_rids = cast(
        list[int],
        regions.filter(pl.col("node_index").is_in(list(neighbor_nodes)))[
            "id"
        ].to_list(),
    )
    neighbor_cids = {
        int(cid)
        for cid in cast(
            list[int | None],
            territories.filter(pl.col("id").is_in(neighbor_rids))[
                "country_id"
            ].to_list(),
        )
        if cid is not None and int(cid) != country_id
    }
    if not neighbor_cids:
        return
    a, b = pl.col("country_a"), pl.col("country_b")
    touches = ((a == country_id) & b.is_in(list(neighbor_cids))) | (
        (b == country_id) & a.is_in(list(neighbor_cids))
    )
    state.update_table(
        "sp2_relations",
        relations.with_columns(
            pl.when(touches)
            .then((pl.col("relation").cast(pl.Float64) + delta).clip(-100.0, 100.0))
            .otherwise(pl.col("relation").cast(pl.Float64))
            .cast(relations.schema["relation"])
            .alias("relation")
        ),
    )


def _apply_country_event_deltas(
    state: GameState,
    spec: SP2EconomicEventSpec,
    country_id: int,
    actual_dead: int,
) -> None:
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty() or "id" not in countries.columns:
        return
    updates: list[pl.Expr] = []
    match = pl.col("id").cast(pl.Int64) == int(country_id)
    balance = balance_field(countries.columns)
    direct_cash = spec.cash_bonus + (float(actual_dead) * spec.cost_per_dead)
    if balance and direct_cash != 0.0:
        updates.append(
            pl.when(match)
            .then(pl.col(balance) + direct_cash)
            .otherwise(pl.col(balance))
            .alias(balance)
        )
    if spec.infra_pct != 0.0 and "infrastructure" in countries.columns:
        scale = 1.0 + real32(spec.infra_pct)
        updates.append(
            pl.when(match)
            .then((pl.col("infrastructure").cast(pl.Float64) * scale).clip(0.0, 1.0))
            .otherwise(pl.col("infrastructure").cast(pl.Float64))
            .cast(countries.schema["infrastructure"])
            .alias("infrastructure")
        )
    if spec.target_approval_delta != 0.0 and "gvt_approval" in countries.columns:
        updates.append(
            pl.when(match)
            .then(
                (
                    pl.col("gvt_approval").cast(pl.Float64) + spec.target_approval_delta
                ).clip(0.0, 1.0)
            )
            .otherwise(pl.col("gvt_approval").cast(pl.Float64))
            .alias("gvt_approval")
        )
    if spec.target_stability_delta != 0.0 and "gvt_stability" in countries.columns:
        updates.append(
            pl.when(match)
            .then(
                (
                    pl.col("gvt_stability").cast(pl.Float64)
                    + spec.target_stability_delta
                ).clip(0.0, 1.0)
            )
            .otherwise(pl.col("gvt_stability").cast(pl.Float64))
            .alias("gvt_stability")
        )
    if updates:
        state.update_table("sp2_countries", countries.with_columns(updates))


def apply_random_event(
    state: GameState,
    event_id: str,
    target_country_id: int,
    friend_country_ids: Iterable[int] = (),
    *,
    region_id: int | None = None,
    discovery_roll: float | None = None,
    casualty_roll: float | None = None,
) -> None:
    """Apply any of the 34 SDK ERandomEvents to GameState deterministically."""
    spec = FULL_RANDOM_EVENT_CATALOG.get(event_id)
    if spec is None:
        raise ValueError(f"Unknown SP2 random event: {event_id!r}")
    if spec.category == "economy" and event_id in ECONOMIC_EVENT_CATALOG:
        apply_economic_random_event(
            state,
            event_id,
            target_country_id,
            friend_country_ids,
            region_id=region_id,
            discovery_roll=discovery_roll,
        )
        return

    raw_dead = spec.min_dead + int(
        (casualty_roll if casualty_roll is not None else 0.0) * spec.var_dead
    )
    actual_dead = 0
    if raw_dead > 0 or spec.pop_boom_pct != 0.0:
        actual_dead = _apply_population_delta(
            state,
            target_country_id,
            region_id,
            dead=raw_dead,
            boom_pct=spec.pop_boom_pct,
        )
    _apply_region_resource_loss(state, spec, target_country_id, region_id)
    _apply_region_infrastructure_loss(state, spec, target_country_id, region_id)
    _apply_country_event_deltas(state, spec, target_country_id, actual_dead)
    _apply_neighbor_relation_penalty(
        state, target_country_id, region_id, spec.neighbor_relation_delta
    )
