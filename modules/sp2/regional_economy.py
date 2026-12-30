"""Regional production and tourism for a scheduled country callback."""

from functools import lru_cache
from typing import cast

import numpy as np
import numpy.typing as npt
import polars as pl
from sp2.country_indicators import country_flag, production_modifiers
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.treaty_access import active_war_pairs


def war_status(countries: pl.DataFrame, wars: pl.DataFrame | None) -> pl.Expr:
    if wars is not None:
        participants = sorted({a for a, _ in active_war_pairs(wars)})
        return pl.col("id").is_in(participants)
    return country_flag(countries, "is_at_war")


def _sdk_literal(value: float) -> pl.Expr:
    # The SDK promotes single-precision literals to REAL64 before arithmetic.
    return pl.lit(value, pl.Float32).cast(pl.Float64)


def _tourism_basis(income: pl.Expr) -> pl.Expr:
    # The threshold triggers a budget-dependent replacement, not a hard cap.
    raw = pl.col("resource_production")
    total = raw.list.eval(pl.element().cum_sum()).list.last()
    return pl.when(income > total * _sdk_literal(0.01)).then(total * _sdk_literal(0.05))


def exposed_tourism(territories: pl.DataFrame | None) -> dict[int, float]:
    """Current annual receipts per unit of funding where the threshold binds."""
    if territories is None or not {
        "id",
        "country_id",
        "military_owner_id",
        "tourism_income",
        "resource_production",
    }.issubset(territories.columns):
        return {}
    rows = (
        territories.filter(pl.col("country_id") == pl.col("military_owner_id"))
        .select(
            "id", "country_id", _tourism_basis(pl.col("tourism_income")).alias("basis")
        )
        .drop_nulls()
        .sort("id")
        .group_by("country_id")
        .agg(pl.col("basis").cum_sum().last())
    )
    return dict(rows.iter_rows())


@lru_cache(maxsize=1)
def tourism_income() -> pl.Expr:
    """SDK sp2_world_behavior.cpp:795–841, before resource growth."""
    previous = pl.col("tourism_income")
    frequency = pl.col("_freq").cast(pl.Float32).cast(pl.Float64)
    score = (
        _sdk_literal(0.15) * pl.col("_inf_ratio")
        + 0.5 * pl.col("_tour_ratio")
        + _sdk_literal(0.35) * pl.col("_stab")
    )
    factor = (score * _sdk_literal(0.4) + _sdk_literal(0.8)) * (
        pl.when(pl.col("_at_war")).then(0.5).otherwise(1.0)
    )
    candidate = (
        pl.when((previous == 0) & (factor > 1))
        .then(factor * frequency / 10.0)
        .otherwise(previous + (previous * factor - previous) * frequency)
        .clip(lower_bound=0.0)
    )
    raw = pl.col("resource_production")
    return (
        pl.when(
            (frequency > 0)
            & factor.is_finite()
            & (raw.list.len() == len(SP2_RESOURCE_PREFIXES))
            & raw.list.eval(pl.element().is_finite().fill_null(False)).list.all()
        )
        .then(pl.coalesce(_tourism_basis(candidate) * pl.col("_tour_ratio"), candidate))
        .otherwise(previous)
        .alias("tourism_income")
    )


def tourism_income_numpy(due_frame: pl.DataFrame) -> pl.Series:
    """Bit-exact NumPy equivalent of tourism_income() (avoids Polars list.eval)."""
    # Preserve Polars null semantics (not NaN) for incomplete synthetic holdings.
    if due_frame["tourism_income"].null_count() > 0:
        return due_frame.select(tourism_income())["tourism_income"]
    n_res = len(SP2_RESOURCE_PREFIXES)
    prev = cast(
        npt.NDArray[np.float64], due_frame["tourism_income"].cast(pl.Float64).to_numpy()
    )
    freq = (
        cast(npt.NDArray[np.float64], due_frame["_freq"].to_numpy())
        .astype(np.float32)
        .astype(np.float64)
    )
    inf_r = cast(
        npt.NDArray[np.float64], due_frame["_inf_ratio"].cast(pl.Float64).to_numpy()
    )
    tour_r = cast(
        npt.NDArray[np.float64], due_frame["_tour_ratio"].cast(pl.Float64).to_numpy()
    )
    stab = cast(npt.NDArray[np.float64], due_frame["_stab"].cast(pl.Float64).to_numpy())
    at_war = cast(
        npt.NDArray[np.bool_],
        due_frame["_at_war"].cast(pl.Boolean).fill_null(False).to_numpy(),
    )

    c015 = float(np.float32(0.15))
    c035 = float(np.float32(0.35))
    c040 = float(np.float32(0.4))
    c080 = float(np.float32(0.8))
    c001 = float(np.float32(0.01))
    c005 = float(np.float32(0.05))

    score = c015 * inf_r + 0.5 * tour_r + c035 * stab
    war_scale = np.where(at_war, 0.5, 1.0)
    factor = (score * c040 + c080) * war_scale
    start_cond = np.logical_and(np.equal(prev, 0.0), np.greater(factor, 1.0))
    candidate = np.where(
        start_cond,
        factor * freq / 10.0,
        prev + (prev * factor - prev) * freq,
    )
    candidate = np.maximum(0.0, candidate)

    raw_s = due_frame["resource_production"]
    len_ok = (raw_s.list.len() == n_res).fill_null(False).to_numpy()
    result = prev.copy()
    if len_ok.any():
        if len_ok.all():
            vols = raw_s.list.to_array(n_res).to_numpy().astype(np.float64, copy=False)
            finite_vols = np.isfinite(vols).all(axis=1)
            totals = np.add.accumulate(vols, axis=1)[:, -1]
        else:
            sub_vols = (
                raw_s.filter(pl.Series(len_ok))
                .list.to_array(n_res)
                .to_numpy()
                .astype(np.float64, copy=False)
            )
            finite_vols = np.zeros(len(prev), dtype=bool)
            finite_vols[len_ok] = np.isfinite(sub_vols).all(axis=1)
            totals = np.zeros(len(prev), dtype=np.float64)
            totals[len_ok] = np.add.accumulate(sub_vols, axis=1)[:, -1]
        apply_mask = (freq > 0.0) & np.isfinite(factor) & finite_vols
        if apply_mask.any():
            capped = np.where(
                candidate[apply_mask] > totals[apply_mask] * c001,
                totals[apply_mask] * c005 * tour_r[apply_mask],
                candidate[apply_mask],
            )
            result[apply_mask] = capped
    return pl.Series("tourism_income", result, dtype=pl.Float64)


def regional_production(
    territories: pl.DataFrame | None,
    countries: pl.DataFrame,
    resources: pl.DataFrame,
    rates: list[pl.Expr],
    *,
    precomputed_growth: pl.DataFrame | None = None,
) -> tuple[pl.DataFrame | None, pl.DataFrame | None]:
    """Return updated raw volumes and effective national supply for complete holdings."""
    if (
        territories is None
        or not {
            "id",
            "country_id",
            "military_owner_id",
            "resource_production",
        }.issubset(territories.columns)
        or "production_factor" not in countries
        or (precomputed_growth is None and len(rates) != len(SP2_RESOURCE_PREFIXES))
    ):
        return territories, None

    if precomputed_growth is not None:
        due_ids = precomputed_growth["id"].to_list()
        growth = precomputed_growth.join(
            production_modifiers(countries, scheduled=due_ids), on="id", how="inner"
        )
    else:
        growth = (
            resources.lazy()
            .filter(pl.col("_freq") > 0)
            .select("id", pl.col("_freq").cast(pl.Float32).cast(pl.Float64), *rates)
            .collect()
            .join(production_modifiers(countries), on="id", how="inner")
        )
    if growth.is_empty():
        return territories, None
    n_res = len(SP2_RESOURCE_PREFIXES)
    due_rows = territories.select(
        "id", "country_id", "military_owner_id", "resource_production"
    ).join(growth, left_on="country_id", right_on="id", how="inner")
    if due_rows.is_empty():
        return territories, None

    # Validate fixed-length finite production vectors in Arrow/NumPy on ONLY the
    # due rows (avoids Polars `list.eval` across thousands of untouched regions).
    valid_len = (due_rows["resource_production"].list.len() == n_res) & due_rows[
        "military_owner_id"
    ].is_not_null()
    if not valid_len.all():
        bad_cids = set(due_rows.filter(~valid_len)["country_id"].to_list())
        due_rows = due_rows.filter(~pl.col("country_id").is_in(list(bad_cids)))
        if due_rows.is_empty():
            return territories, None

    regions = due_rows.sort("id")
    # Zero-copy Arrow FixedSizeList -> NumPy 2D conversion (~0.08 ms vs Python to_list).
    volumes = (
        regions["resource_production"]
        .list.to_array(n_res)
        .to_numpy()
        .astype(np.float64, copy=False)
    )
    finite_rows = np.isfinite(volumes).all(axis=1)
    if not finite_rows.all():
        bad_cids = set(regions.filter(pl.Series(~finite_rows))["country_id"].to_list())
        keep_mask = ~regions["country_id"].is_in(list(bad_cids))
        regions = regions.filter(keep_mask)
        if regions.is_empty():
            return territories, None
        volumes = volumes[keep_mask.to_numpy()]

    rate_matrix = (
        regions.select(SP2_RESOURCE_PREFIXES).to_numpy().astype(np.float64, copy=False)
    )
    freq_vec = regions["_freq"].to_numpy().astype(np.float64, copy=False)[:, None]
    grow_mask = (volumes >= 1.0) & ~np.isnan(rate_matrix)
    grown = np.where(
        grow_mask,
        np.maximum(1.0, volumes + volumes * rate_matrix * freq_vec),
        volumes,
    )
    supply = _controlled_supply_numpy(regions, grown, n_res)
    # Arrow-native FixedSizeList -> List(Float64) + left join avoids materializing
    # 2,600+ untouched region vectors into Python (~2 ms vs ~45 ms).
    patch = pl.DataFrame(
        {
            "id": regions["id"],
            "_updated": pl.Series("_updated", grown).cast(
                territories.schema["resource_production"]
            ),
        }
    )
    updated = (
        territories.join(patch, on="id", how="left")
        .with_columns(
            pl.coalesce("_updated", pl.col("resource_production")).alias(
                "resource_production"
            )
        )
        .drop("_updated")
    )
    return updated, supply


def _controlled_supply_numpy(
    regions: pl.DataFrame, grown: npt.NDArray[np.float64], n_res: int
) -> pl.DataFrame:
    """Aggregate complete regions in ascending ID order with exact float64 order."""
    cids = cast(list[int], regions["country_id"].to_list())
    mil_owners = cast(list[int], regions["military_owner_id"].to_list())
    factors = cast(list[float], regions["_factor"].to_list())
    # Regions are already sorted by ascending `id`. Accumulate row-by-row in
    # that exact order to match Polars `cum_sum().last()` bit-for-bit.
    sums: dict[int, npt.NDArray[np.float64]] = {}
    factor_by_cid: dict[int, float] = {}
    for row_idx, cid in enumerate(cids):
        acc = sums.get(cid)
        if acc is None:
            acc = np.zeros(n_res, dtype=np.float64)
            sums[cid] = acc
            factor_by_cid[cid] = float(factors[row_idx])
        if cid == mil_owners[row_idx]:
            np.add(acc, cast(npt.NDArray[np.float64], grown[row_idx]), out=acc)
    out_ids = list(sums.keys())
    matrix = np.vstack([sums[cid] * factor_by_cid[cid] for cid in out_ids])
    return pl.DataFrame(
        {
            "id": pl.Series("id", out_ids, dtype=regions.schema["country_id"]),
            **{
                prefix + "_live": pl.Series(
                    prefix + "_live", matrix[:, idx], dtype=pl.Float64
                )
                for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES)
            },
        }
    )


@lru_cache(maxsize=1)
def _growth_volumes() -> pl.Expr:
    volumes = []
    for index, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        volume = pl.col("resource_production").list.get(index)
        rate = pl.col(prefix)
        volumes.append(
            pl.when((volume >= 1.0) & rate.is_not_null())
            .then((volume + volume * rate * pl.col("_freq")).clip(lower_bound=1.0))
            .otherwise(volume)
        )
    return pl.concat_list(volumes).alias("resource_production")


def controlled_supply(regions: pl.DataFrame) -> pl.DataFrame:
    """Aggregate complete regions in ID order with the current production factor."""
    return (
        regions.group_by("country_id")
        .agg(_supply_totals())
        .rename({"country_id": "id"})
    )


@lru_cache(maxsize=1)
def _supply_totals() -> tuple[pl.Expr, ...]:
    totals = []
    held = pl.col("country_id") == pl.col("military_owner_id")
    for index, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        volume = pl.col("resource_production").list.get(index)
        controlled = pl.when(held).then(volume).otherwise(0.0)
        totals.append(
            (controlled.cum_sum().last() * pl.col("_factor").first()).alias(
                prefix + "_live"
            )
        )
    return tuple(totals)
