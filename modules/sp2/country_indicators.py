"""Country totals synchronized at the end of a scheduled regional update."""

from typing import cast

import numpy as np
import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES

_COHORTS = ("population_15", "population_15_65", "population_65")


def country_flag(
    countries: pl.DataFrame, key: str, *, missing: bool = False
) -> pl.Expr:
    """Read save booleans, numeric flags and Firebird CHAR(1) values."""
    if key not in countries:
        return pl.lit(missing)
    dtype = countries.schema[key]
    flag = pl.col(key)
    if dtype == pl.Boolean:
        return flag.fill_null(False)
    if dtype.is_numeric():
        return flag.fill_null(0) != 0
    return (
        flag.cast(pl.String)
        .str.strip_chars()
        .str.to_uppercase()
        .is_in(["T", "TRUE", "1", "Y"])
        .fill_null(False)
    )


def production_modifiers(
    countries: pl.DataFrame, scheduled: list[int] | None = None
) -> pl.DataFrame:
    # SDK sp2_country_data_holder.cpp:83–86 and sp2_general_event_handler.cpp:264–272.
    cols = ["id", "production_factor"]
    if "activated" in countries.columns:
        cols.append("activated")
    if "gvt_type" in countries.columns and "gvt_approval" in countries.columns:
        cols.extend(["gvt_type", "gvt_approval"])
    base = countries.select(cols)
    if scheduled is not None:
        base = base.filter(pl.col("id").is_in(scheduled))
    factor = pl.col("production_factor")
    if "gvt_type" in base.columns and "gvt_approval" in base.columns:
        factor = (
            pl.when(pl.col("gvt_type") == 1)
            .then(pl.col("gvt_approval") / 2)
            .otherwise(factor)
        )
    return (
        base.filter(country_flag(base, "activated", missing=True))
        .select("id", factor.alias("_factor"))
        .drop_nulls()
    )


def regional_totals(
    territories: pl.DataFrame | None, scheduled: list[int]
) -> pl.DataFrame | None:
    if territories is None or not {"country_id", *_COHORTS}.issubset(
        territories.columns
    ):
        return None
    # Project only scalar demographic/infra/tourism columns BEFORE filtering so
    # Polars never copies 5 giant nested List columns across 2,600+ rows.
    need = [
        "country_id",
        *_COHORTS,
        *(
            opt
            for opt in (
                "id",
                "military_owner_id",
                "tourism_income",
                "infrastructure",
                "telecom_level",
            )
            if opt in territories.columns
        ),
    ]
    regions = territories.select(need).filter(pl.col("country_id").is_in(scheduled))
    if regions.is_empty():
        return None
    if "id" in regions:
        regions = regions.sort("id")
    population = pl.col(_COHORTS[0]) + pl.col(_COHORTS[1]) + pl.col(_COHORTS[2])
    controlled = population
    if "military_owner_id" in regions:
        controlled = (
            pl.when(pl.col("country_id") == pl.col("military_owner_id"))
            .then(population)
            .otherwise(0)
        )
    aggregates = {
        "population": population.sum(),
        "pop_political_control": controlled.sum(),
        **{key.replace("population_", "pop_"): pl.col(key).sum() for key in _COHORTS},
    }
    if "tourism_income" in regions and "military_owner_id" in regions:
        held = pl.col("country_id") == pl.col("military_owner_id")
        income = pl.when(held).then(pl.col("tourism_income")).otherwise(0.0)
        aggregates["budget_revenue_tourism"] = pl.when(
            held.is_not_null().all() & income.is_not_null().all()
        ).then(income.cum_sum().last())
    # SDK SynchronizeWithRegions (sp2_country_data_holder.cpp:120–233).
    # Occupation affects controlled production, but all political regions
    # contribute to infrastructure and telecom in ascending region order.
    count = population.sum()
    for key in ("infrastructure", "telecom_level"):
        if key in regions:
            weight = population.cast(pl.Float32) / count.cast(pl.Float32)
            contribution = weight * pl.col(key).cast(pl.Float32)
            aggregates[key] = (
                pl.when(pl.col(key).is_null().any())
                .then(None)
                .when(count > 0)
                .then(contribution.cum_sum().last())
                .otherwise(0.0)
            )
    return (
        regions.group_by("country_id")
        .agg(**aggregates, _complete=population.is_not_null().all())
        .filter("_complete")
        .drop("_complete")
        .rename({"country_id": "id"})
    )


def apply_regional_totals(
    countries: pl.DataFrame, totals: pl.DataFrame | None
) -> pl.DataFrame:
    if totals is None or totals.is_empty():
        return countries
    keys = [key for key in totals.columns if key != "id" and key in countries.columns]
    if not keys:
        return countries
    # Direct Series.scatter on active due rows avoids a full 111-col Polars join.
    c_ids = cast(list[int], countries["id"].to_list())
    c_pos = {cid: idx for idx, cid in enumerate(c_ids)}
    if "activated" in countries.columns:
        active_flags = cast(
            list[bool],
            countries.select(
                country_flag(countries, "activated", missing=True).alias("_a")
            )["_a"].to_list(),
        )
    else:
        active_flags = [True] * countries.height

    t_ids = cast(list[int], totals["id"].to_list())
    matched_c: list[int] = []
    matched_t: list[int] = []
    for t_idx, cid in enumerate(t_ids):
        pos = c_pos.get(cid)
        if pos is not None and active_flags[pos]:
            matched_c.append(pos)
            matched_t.append(t_idx)
    if not matched_c:
        return countries

    sub_totals = totals[matched_t]
    idx_s = pl.Series(matched_c, dtype=pl.UInt32)
    updates: list[pl.Series] = []
    for key in keys:
        vals = sub_totals[key]
        dtype = countries[key].dtype
        if vals.null_count() == 0:
            updates.append(countries[key].scatter(idx_s, vals.cast(dtype)).alias(key))
        else:
            valid_mask = vals.is_not_null()
            if valid_mask.any():
                updates.append(
                    countries[key]
                    .scatter(
                        idx_s.filter(valid_mask), vals.filter(valid_mask).cast(dtype)
                    )
                    .alias(key)
                )
    return countries.with_columns(updates) if updates else countries


def _annual_gdp_growth(current: pl.Expr) -> pl.Expr:
    # SDK sp2_world_behavior.cpp:1560,1633,1690–1695. GDP is REAL64, but
    # the relative change and reciprocal year fraction are REAL32.
    previous = pl.col("gdp_value")
    years = pl.col("_freq").cast(pl.Float32)
    change = ((current - previous) / previous).cast(pl.Float32)
    rate = change * (pl.lit(1.0, dtype=pl.Float32) / years)
    return (
        pl.when(previous.is_finite() & current.is_finite() & years.is_finite())
        .then(pl.when((previous > 0) & (years > 0)).then(rate).otherwise(0.0))
        .cast(pl.Float64)
    )


def _scatter_masked_f64(
    series: pl.Series,
    idx_s: pl.Series,
    values: np.ndarray,
    valid: np.ndarray,
    alias: str,
) -> pl.Series | None:
    if not bool(valid.any()):
        return None
    if bool(valid.all()):
        return series.scatter(idx_s, pl.Series(values, dtype=pl.Float64)).alias(alias)
    mask = pl.Series(valid)
    return series.scatter(
        idx_s.filter(mask), pl.Series(values[valid], dtype=pl.Float64)
    ).alias(alias)


def _match_active_due_rows(
    countries: pl.DataFrame, due_res: pl.DataFrame
) -> tuple[list[int], list[int]]:
    c_ids = cast(list[int], countries["id"].to_list())
    c_pos = {cid: idx for idx, cid in enumerate(c_ids)}
    if "activated" in countries.columns:
        active_flags = cast(
            list[bool],
            countries.select(
                country_flag(countries, "activated", missing=True).alias("_a")
            )["_a"].to_list(),
        )
    else:
        active_flags = [True] * countries.height

    matched_c: list[int] = []
    matched_r: list[int] = []
    for r_idx, cid in enumerate(cast(list[int], due_res["id"].to_list())):
        pos = c_pos.get(cid)
        if pos is not None and active_flags[pos]:
            matched_c.append(pos)
            matched_r.append(r_idx)
    return matched_c, matched_r


def _gdp_output_updates(
    countries: pl.DataFrame,
    matched_c: list[int],
    idx_s: pl.Series,
    out_sums: np.ndarray,
    valid_out: np.ndarray,
    sub_res: pl.DataFrame,
    want_growth: bool,
) -> tuple[pl.DataFrame, list[pl.Series]]:
    updates: list[pl.Series] = []
    c_sub = countries[matched_c]
    econ_act = c_sub["economic_activity"].to_numpy().astype(np.float64, copy=False)
    new_gdp = np.maximum(0.0, out_sums + 0.5 * econ_act)
    valid_gdp = ~np.isnan(new_gdp)
    for col, vals, mask in (
        ("gdp_value_base", out_sums, valid_out),
        ("gdp_value", new_gdp, valid_gdp),
    ):
        patched = _scatter_masked_f64(countries[col], idx_s, vals, mask, col)
        if patched is not None:
            updates.append(patched)
    if want_growth:
        if "gdp_growth" not in countries.columns:
            countries = countries.with_columns(
                pl.lit(None, pl.Float64).alias("gdp_growth")
            )
        prev_gdp = c_sub["gdp_value"].to_numpy().astype(np.float64, copy=False)
        years = sub_res["_freq"].to_numpy().astype(np.float32)
        finite = np.isfinite(prev_gdp) & np.isfinite(new_gdp) & np.isfinite(years)
        growth = np.zeros(len(matched_c), dtype=np.float64)
        pos_mask = finite & (prev_gdp > 0.0) & (years > 0.0)
        if bool(pos_mask.any()):
            change = (
                (new_gdp[pos_mask] - prev_gdp[pos_mask]) / prev_gdp[pos_mask]
            ).astype(np.float32)
            growth[pos_mask] = (change * (np.float32(1.0) / years[pos_mask])).astype(
                np.float64
            )
        patched = _scatter_masked_f64(
            countries["gdp_growth"], idx_s, growth, finite, "gdp_growth"
        )
        if patched is not None:
            updates.append(patched)
    return countries, updates


def _build_output_scatter_updates(
    countries: pl.DataFrame,
    matched_c: list[int],
    idx_s: pl.Series,
    sub_res: pl.DataFrame,
    output_cols: list[str],
    want_output_tot: bool,
    want_gdp: bool,
    want_growth: bool,
) -> tuple[pl.DataFrame, list[pl.Series]]:
    """Compute resource_production_total and GDP/growth scatter Series for due countries."""
    updates: list[pl.Series] = []
    out_sums = np.add.accumulate(
        sub_res.select(pl.col(output_cols).cast(pl.Float64)).to_numpy(), axis=1
    )[:, -1]
    valid_out = ~np.isnan(out_sums)
    if want_output_tot:
        patched = _scatter_masked_f64(
            countries["resource_production_total"],
            idx_s,
            out_sums,
            valid_out,
            "resource_production_total",
        )
        if patched is not None:
            updates.append(patched)
    if want_gdp:
        countries, gdp_updates = _gdp_output_updates(
            countries, matched_c, idx_s, out_sums, valid_out, sub_res, want_growth
        )
        updates.extend(gdp_updates)
    return countries, updates


def synchronize_output(
    countries: pl.DataFrame, resources: pl.DataFrame, scheduled: list[int]
) -> pl.DataFrame:
    """Refresh country aggregates from the already modifier-adjusted resource rows."""
    demand_cols = [f"{prefix}_import_desired" for prefix in SP2_RESOURCE_PREFIXES]
    output_cols = [f"{prefix}_export_desired" for prefix in SP2_RESOURCE_PREFIXES]
    r_cols, c_cols = set(resources.columns), set(countries.columns)
    want_demand = (
        all(col in r_cols for col in demand_cols) and "resource_demand_total" in c_cols
    )
    has_output = all(col in r_cols for col in output_cols)
    want_output_tot = has_output and "resource_production_total" in c_cols
    want_gdp = has_output and {
        "gdp_value_base",
        "gdp_value",
        "economic_activity",
    }.issubset(c_cols)
    want_growth = want_gdp and "_freq" in r_cols
    if not (want_demand or want_output_tot or want_gdp):
        return countries

    select_cols: list[str] = ["id"]
    if want_demand:
        select_cols.extend(demand_cols)
    if want_output_tot or want_gdp:
        select_cols.extend(output_cols)
    if want_growth:
        select_cols.append("_freq")
    due_res = resources.select(select_cols).filter(pl.col("id").is_in(scheduled))
    matched_c, matched_r = (
        _match_active_due_rows(countries, due_res)
        if not due_res.is_empty()
        else ([], [])
    )
    if not matched_c:
        if want_growth and "gdp_growth" not in c_cols:
            return countries.with_columns(pl.lit(None, pl.Float64).alias("gdp_growth"))
        return countries

    sub_res = due_res[matched_r]
    idx_s = pl.Series(matched_c, dtype=pl.UInt32)
    updates: list[pl.Series] = []
    if want_demand:
        dem_sums = np.add.accumulate(
            sub_res.select(pl.col(demand_cols).cast(pl.Float64)).to_numpy(), axis=1
        )[:, -1]
        patched = _scatter_masked_f64(
            countries["resource_demand_total"],
            idx_s,
            dem_sums,
            ~np.isnan(dem_sums),
            "resource_demand_total",
        )
        if patched is not None:
            updates.append(patched)
    if want_output_tot or want_gdp:
        countries, out_updates = _build_output_scatter_updates(
            countries,
            matched_c,
            idx_s,
            sub_res,
            output_cols,
            want_output_tot,
            want_gdp,
            want_growth,
        )
        updates.extend(out_updates)
    return countries.with_columns(updates) if updates else countries
