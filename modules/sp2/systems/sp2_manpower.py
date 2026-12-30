"""Saved recruitment allowances and infantry enrollment under political control."""

import polars as pl
from sp2.systems.region_control import synchronize_population_change
from src.shared.state import GameState

MANPOWER = "mili_manpower_available"
ADULTS = "population_15_65"
COHORTS = ("population_15", ADULTS, "population_65")
ENROLLABLE_SHARE = 0.75  # SDK 1.5.7 sp2_constants.h:851


def eligible_change(adults: pl.Expr) -> pl.Expr:
    """Truncate each region's signed REAL32 contribution before summing."""
    return (adults.cast(pl.Float32) * pl.lit(ENROLLABLE_SHARE, pl.Float32)).cast(pl.Int64)


def apply_reserve_changes(
    countries: pl.DataFrame, regions: pl.DataFrame, change: pl.Expr,
) -> pl.DataFrame:
    """Keep missing allowances unknown and preserve the country's imported baseline."""
    if MANPOWER not in countries:
        return countries
    deltas = (
        regions.select("country_id", delta=change)
        .filter((pl.col("country_id") > 0) & (pl.col("delta") != 0))
        .group_by("country_id").sum()
    )
    if deltas.is_empty():
        return countries
    delta = pl.col("id").replace_strict(
        deltas["country_id"], deltas["delta"], default=0, return_dtype=pl.Int64,
    )
    available = pl.col(MANPOWER)
    # Use a wider intermediate so overflow cannot masquerade as an exhausted pool.
    revised = (available.cast(pl.Int128) + delta).clip(lower_bound=0)
    return countries.with_columns(
        pl.when((delta != 0) & (available >= 0)).then(revised)
        .otherwise(available).cast(countries.schema[MANPOWER]).alias(MANPOWER)
    )


def _shares(rows: list[tuple[int, int, int, int]], delta: int) -> dict[int, int]:
    # SDK sp2_data_control_layer.cpp:5076–5094,5181–5204 apportions by total
    # population. Distribute whole-person remainders in stable region order
    # so small orders cannot disappear through separate truncations.
    weights = {rid: young + adults + old for rid, young, adults, old in rows}
    limits = {rid: adults for rid, _, adults, _ in rows}
    remaining = abs(delta)
    result = {}
    while remaining:
        total = sum(weights.values())
        if not total:
            return {}
        portions = {
            rid: divmod(weight * remaining, total) for rid, weight in weights.items()
        }
        extra = remaining - sum(q for q, _ in portions.values())
        largest = sorted(portions, key=lambda rid: (-portions[rid][1], rid))[:extra]
        proposed = {rid: q for rid, (q, _) in portions.items()}
        for rid in largest:
            proposed[rid] += 1
        capped = [
            rid for rid, qty in proposed.items() if delta < 0 and qty > limits[rid]
        ]
        if not capped:
            result.update(
                {rid: qty if delta > 0 else -qty for rid, qty in proposed.items()}
            )
            break
        for rid in capped:
            result[rid] = -limits[rid]
            remaining -= limits[rid]
            del weights[rid]
    return result


def adjust_manpower(state: GameState, country: int, delta: int) -> str | None:
    if not delta:
        return None
    countries = state.tables["sp2_countries"]
    regions = state.tables.get("sp2_territories")
    owner = pl.col("id") == country
    if countries.filter(owner).height != 1:
        return "Unknown recruiting country"
    # An older checkpoint can still return people from a pre-existing order.
    # It cannot establish an enrollment allowance for a new request.
    if MANPOWER in countries:
        available = countries.filter(owner)[MANPOWER].item()
        if (
            type(available) is not int
            or available + delta < 0
            or available + delta >= 2**63
        ):
            return "Insufficient or invalid military manpower"
        countries = countries.with_columns(
            pl.when(owner)
            .then(pl.lit(available + delta, dtype=pl.Int64))
            .otherwise(pl.col(MANPOWER))
            .alias(MANPOWER)
        )
    elif delta < 0:
        return "Military manpower unavailable"
    if regions is None or not {"id", "country_id", *COHORTS} <= set(regions.columns):
        return "Regional population unavailable"
    affected = regions.filter(pl.col("country_id") == country).select("id", *COHORTS)
    rows = affected.rows()
    if (
        not rows
        or not affected["id"].is_unique().all()
        or any(type(x) is not int or x < 0 for row in rows for x in row)
        or sum(row[2] for row in rows) + delta < 0
    ):
        return "Insufficient or invalid regional population"
    allocation = _shares(rows, delta)
    if not allocation:
        return "No populated home region"
    change = pl.col("id").replace_strict(allocation, default=0, return_dtype=pl.Int64)
    local = pl.col("country_id") == country
    changes = [pl.when(local).then(pl.col(ADULTS) + change).otherwise(pl.col(ADULTS)).alias(ADULTS)]
    if "resource_production" in regions:
        # SDK sp2_data_control_layer.cpp:5161–5177,5378–5387 uses the
        # regional population before enrollment or release and a REAL32 ratio.
        population = pl.sum_horizontal(*COHORTS, ignore_nulls=False)
        ratio = pl.lit(1.0, pl.Float32) + change.cast(pl.Float32) / population.clip(lower_bound=1).cast(pl.Float32)
        output = pl.col("resource_production")
        changes.append(
            pl.when(local & (change != 0) & (population > 0))
            .then(output * ratio.cast(pl.Float64)).otherwise(output)
            .cast(regions.schema["resource_production"]).alias("resource_production")
        )
    ledger = state.tables.get("sp2_country_resources")
    try:
        countries, updated, resources = synchronize_population_change(
            countries, regions.with_columns(changes), ledger, [country],
        )
    except (ValueError, pl.exceptions.PolarsError):
        return "Incomplete regional population or production"
    if resources is not None and resources is not ledger:
        state.update_table("sp2_country_resources", resources)
    if countries is not state.tables["sp2_countries"]:
        state.update_table("sp2_countries", countries)
    state.update_table("sp2_territories", updated)
    return None
