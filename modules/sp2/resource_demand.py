"""Demand and automatic orders at country synchronization and market opening."""

from functools import lru_cache

import numpy as np
import polars as pl


def _regional_demand_numpy(inputs: pl.DataFrame) -> dict[str, np.ndarray]:
    """NumPy implementation of SDK IterateDemand (avoids ~95 Polars Series collects/day)."""
    l_pop = inputs["_pop_pol"].to_numpy().astype(np.float64, copy=False)
    l_pov = inputs["_pov"].to_numpy().astype(np.float64, copy=False)
    l_hdi = inputs["_hdi"].to_numpy().astype(np.float64, copy=False)
    l_temp = l_pop * (1.0 - l_pov) * l_hdi
    primary_specs: dict[str, tuple[float, float]] = {
        "meat": (498.2, 30.0),
        "veg_fruits": (764.3, 40.0),
        "dairy": (830.9, 25.0),
        "tobacco": (143.49, 4.0),
        "drugs": (95.18, 5.0),
        "minerals": (567.25, 30.0),
        "fossile_fuels": (1142.7, 40.0),
        "prec_stones": (35.2, 0.8),
        "hh_comm": (1198.0, 10.0),
        "hh_appl": (685.05, 7.0),
        "vehicules": (826.15, 15.0),
        "luxury_comm": (247.4, 0.8),
        "construction": (6473.3, 130.0),
        "health_care": (11158.28, 30.0),
        "retail": (1456.18, 260.0),
        "legal_serv": (2739.6, 25.0),
    }
    demand: dict[str, np.ndarray] = {
        k: (l_temp * c_hdi + l_pop * c_pop)
        for k, (c_hdi, c_pop) in primary_specs.items()
    }
    demand["cereals"] = (
        (l_temp * 592.46 + l_pop * 75.0) * 0.94
        + 0.01 * demand["dairy"]
        + 0.05 * demand["meat"]
    )
    demand["wood_paper"] = (l_temp * 183.88 + l_pop * 10.0) * 0.96 + 0.04 * demand[
        "construction"
    ]
    demand["plastics"] = (
        (l_temp * 615.9 + l_pop * 10.0) * 0.97
        + 0.01 * demand["luxury_comm"]
        + 0.02 * demand["hh_comm"]
    )
    demand["fabrics"] = (
        (l_temp * 1338.8 + l_pop * 75.0) * 0.94
        + 0.01 * demand["hh_comm"]
        + 0.05 * demand["luxury_comm"]
    )
    demand["pharma"] = (l_temp * 128.97 + l_pop * 5.0) * 0.96 + 0.04 * demand[
        "health_care"
    ]
    demand["chemicals"] = (
        (l_temp * 1517.0 + l_pop * 40.0) * 0.95
        + 0.01 * demand["luxury_comm"]
        + 0.02 * demand["hh_comm"]
        + 0.01 * demand["plastics"]
        + 0.01 * demand["pharma"]
    )
    demand["machinery"] = (
        (l_temp * 413.81 + l_pop * 12.0) * 0.84
        + 0.05 * demand["construction"]
        + 0.03 * demand["fossile_fuels"]
        + 0.02 * demand["wood_paper"]
        + 0.05 * demand["minerals"]
        + 0.01 * demand["prec_stones"]
    )
    demand["electricity"] = (
        (l_temp * 1401.75 + l_pop * 35.0) * 0.78
        + 0.02 * demand["wood_paper"]
        + 0.04 * demand["plastics"]
        + 0.02 * demand["fabrics"]
        + 0.01 * demand["chemicals"]
        + 0.02 * demand["pharma"]
        + 0.04 * demand["hh_appl"]
        + 0.02 * demand["vehicules"]
        + 0.02 * demand["machinery"]
        + 0.01 * demand["hh_comm"]
        + 0.02 * demand["luxury_comm"]
    )
    demand["iron_steel"] = (
        (l_temp * 1078.88 + l_pop * 50.0) * 0.82
        + 0.04 * demand["hh_appl"]
        + 0.04 * demand["vehicules"]
        + 0.04 * demand["machinery"]
        + 0.06 * demand["construction"]
    )
    demand["engineering"] = (l_temp * 2687.87 + l_pop * 20.0) * 0.98 + 0.02 * demand[
        "construction"
    ]
    demand["market_ad"] = (l_temp * 1349.0 + l_pop * 8.0) * 0.98 + 0.02 * demand[
        "retail"
    ]
    return demand


def regional_demand(inputs: pl.DataFrame) -> dict[str, pl.Series]:
    """SDK IterateDemand for the population still under domestic control."""
    return {
        k: pl.Series(k, arr, dtype=pl.Float64)
        for k, arr in _regional_demand_numpy(inputs).items()
    }


def demand_columns(
    resources: pl.DataFrame,
    inputs: pl.DataFrame,
    due: pl.Series,
) -> list[pl.Expr | pl.Series]:
    # Quantities are raw. The ledger holds the effective demand after applying
    # the government modifier once, even across consecutive synchronizations.
    fields = set(resources.columns)
    due_mask = due.fill_null(False).to_numpy()
    modifier = inputs["_demand_factor"].to_numpy().astype(np.float64, copy=False)
    demand_map = _regional_demand_numpy(inputs)
    present = [
        (prefix, prefix + "_import_desired")
        for prefix in demand_map
        if prefix + "_import_desired" in fields
    ]
    if not present:
        return []
    # Fast path when all rows are due (common case for due-country slices):
    # emit Series directly without per-column Polars when/then expressions.
    if bool(due_mask.all()):
        return [
            pl.Series(
                key, np.maximum(0.0, demand_map[prefix]) * modifier, dtype=pl.Float64
            )
            for prefix, key in present
        ]
    old_mat = resources.select(
        pl.col([key for _, key in present]).cast(pl.Float64)
    ).to_numpy()
    updates: list[pl.Expr | pl.Series] = []
    for col_i, (prefix, key) in enumerate(present):
        adjusted = np.maximum(0.0, demand_map[prefix]) * modifier
        merged = np.where(due_mask, adjusted, old_mat[:, col_i])
        updates.append(pl.Series(key, merged, dtype=pl.Float64))
    return updates


def refresh_demand(
    resources: pl.DataFrame, countries: pl.DataFrame | None
) -> pl.DataFrame:
    """Use the supplied active countries' current controlled population and living standards."""
    required = {
        "id",
        "pop_political_control",
        "pop_in_poverty",
        "human_development",
        "demand_factor",
    }
    if countries is None or not required.issubset(countries.columns):
        return resources
    active = (
        countries.filter(pl.col("activated")) if "activated" in countries else countries
    )
    inputs = resources.select("id").join(
        active.select(
            pl.col("id").cast(resources.schema["id"]),
            pl.col("pop_political_control").cast(pl.Float64).alias("_pop_pol"),
            pl.col("pop_in_poverty").cast(pl.Float64).alias("_pov"),
            pl.col("human_development").cast(pl.Float64).alias("_hdi"),
            pl.col("demand_factor").cast(pl.Float64).alias("_demand_factor"),
        ),
        on="id",
        how="left",
        maintain_order="left",
        validate="m:1",
    )
    # An unmatched ledger row must retain its observations.
    due = inputs.select(pl.all_horizontal(pl.all().is_not_null())).to_series()
    return resources.with_columns(demand_columns(resources, inputs, due))


@lru_cache(maxsize=32)
def _automatic_columns(prefixes: tuple[str, ...]) -> tuple[pl.Expr, ...]:
    updates = []
    for prefix in prefixes:
        balance = pl.col(prefix + "_export_desired") - pl.col(
            prefix + "_import_desired"
        )
        automatic = ~pl.col(prefix + "_gvt_ctrl") | pl.col(prefix + "_meet_consumption")
        for suffix, amount in (("_export_order", balance), ("_import_order", -balance)):
            key = prefix + suffix
            updates.append(
                pl.when(pl.col("_sync_order") & automatic)
                .then(amount.clip(lower_bound=0.0))
                .otherwise(pl.col(key))
                .alias(key)
            )
    return tuple(updates)


def automatic_orders(
    resources: pl.DataFrame,
    prefixes: tuple[str, ...],
    due: pl.Series,
) -> pl.DataFrame:
    """Publish national shortages and surpluses without changing fills or manual requests."""
    fields = set(resources.columns)
    complete = tuple(
        p
        for p in prefixes
        if all(
            p + suffix in fields
            for suffix in (
                "_export_desired",
                "_import_desired",
                "_gvt_ctrl",
                "_meet_consumption",
                "_import_order",
                "_export_order",
            )
        )
    )
    if not complete:
        return resources
    if resources.is_empty():
        return resources
    # Vectorized NumPy path avoids compiling 54 Polars expressions across wide ledgers.
    due_mask = due.fill_null(False).to_numpy()[:, None]
    exp_d = (
        resources.select([p + "_export_desired" for p in complete])
        .to_numpy()
        .astype(np.float64, copy=False)
    )
    imp_d = (
        resources.select([p + "_import_desired" for p in complete])
        .to_numpy()
        .astype(np.float64, copy=False)
    )
    gvt_c = (
        resources.select([p + "_gvt_ctrl" for p in complete])
        .to_numpy()
        .astype(bool, copy=False)
    )
    meet = (
        resources.select([p + "_meet_consumption" for p in complete])
        .to_numpy()
        .astype(bool, copy=False)
    )
    old_eo = (
        resources.select([p + "_export_order" for p in complete])
        .to_numpy()
        .astype(np.float64, copy=False)
    )
    old_io = (
        resources.select([p + "_import_order" for p in complete])
        .to_numpy()
        .astype(np.float64, copy=False)
    )
    auto = due_mask & (~gvt_c | meet)
    balance = exp_d - imp_d
    new_eo = np.where(auto, np.maximum(0.0, balance), old_eo)
    new_io = np.where(auto, np.maximum(0.0, -balance), old_io)
    updates: list[pl.Series] = []
    for idx, prefix in enumerate(complete):
        eo_key = prefix + "_export_order"
        io_key = prefix + "_import_order"
        updates.append(pl.Series(eo_key, new_eo[:, idx], dtype=resources[eo_key].dtype))
        updates.append(pl.Series(io_key, new_io[:, idx], dtype=resources[io_key].dtype))
    return resources.with_columns(updates)
