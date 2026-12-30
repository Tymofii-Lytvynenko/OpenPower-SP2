"""Vectorized Polars CountryIterate economic passes for OpenPower-SP2.

Verified against SDK 1.5.7 Server/Source/sp2_world_behavior.cpp:
- Iterate_Telecom_Level (L769-780): telecom += (expected - telecom) * (dt_days / 1460.0)
- Iterate_Infrastructure (L782-793): infra += (expected - infra) * (dt_days / 1460.0)
- Iterate_Tourism (L795-835): score = 0.15*infra_ratio + 0.50*tourism_ratio + 0.35*stability;
    factor = score * 0.4 + 0.8
- Iterate_Production (L845-895): tax_mod = tax^2 - 2*tax + 0.75; budget_mod for env/edu sectors
- CountryIterate (L1678–1695) uses national demand and measures GDP growth after production.
- Updates country.last_iteration ONLY AFTER all CountryIterate passes complete.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from typing import Any, ClassVar, cast

import numpy as np
import numpy.typing as npt
import polars as pl
from sp2.country_indicators import (
    apply_regional_totals,
    regional_totals,
    synchronize_output,
)
from sp2.regional_economy import (
    regional_production,
    tourism_income,
    tourism_income_numpy,
    war_status,
)
from sp2.resource_demand import (
    _regional_demand_numpy,
    automatic_orders,
    demand_columns,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_treaty_bonuses import economic_partnership_matrix
from sp2.treasury import refresh_income_tax
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import (
    SYSTEM_STATE_CHECKPOINT,
    export_declared_checkpoint_state,
)

DAYS_PER_YEAR = 365.0
TELECOM_ITERATION_PERIOD_DAYS = 1460.0
INFRA_ITERATION_PERIOD_DAYS = 1460.0
# Verified against SDK 1.5.7 includes/common_lib/sp2_constants.h L403-432 (all 27 resources).
SP2_RESOURCE_YEARLY_GAIN: tuple[float, ...] = (
    0.01,
    0.01,
    0.01,
    0.01,
    0.01,
    0.01,  # Cereals .. Drugs
    0.02,
    0.02,  # Electricity, Fossil Fuels
    0.01,
    0.01,
    0.01,
    0.01,  # Wood/Paper .. Precious Stones
    0.10,
    0.10,
    0.10,
    0.10,  # Fabrics .. Pharma
    0.13,
    0.13,
    0.13,
    0.13,
    0.13,  # Appliances .. Luxury
    0.16,
    0.16,
    0.16,
    0.16,
    0.16,
    0.16,  # Construction .. Marketing
)


@lru_cache(maxsize=512)
def _production_expressions(
    idx: int, *, taxed: bool, public: bool, partnered: bool, check_demand: bool
) -> tuple[pl.Expr, pl.Expr]:
    """Compile only column references and constants, never values from a game session."""
    prefix = SP2_RESOURCE_PREFIXES[idx]
    export = prefix + "_export_desired"
    raw = pl.col(export).cast(pl.Float64).fill_null(0.0)
    due = pl.col("_freq").is_not_null() & (pl.col("_freq") > 0.0)
    # Older checkpoints lack regional volumes and still need aggregate population loss.
    previous, current = pl.col("_old_pop_pol"), pl.col("_pop_pol")
    ratio = (
        pl.when((previous > 0.0) & (current > 0.0) & (current < previous))
        .then(current / previous)
        .otherwise(1.0)
    )
    production = pl.when(due).then(raw * ratio).otherwise(raw)
    tax = pl.col("_gtax")
    if taxed:
        tax = pl.col(prefix + "_taxes").cast(pl.Float64).fill_null(0.0) + tax
    tax_mod = (tax * tax) - (2.0 * tax) + 0.75
    budget_mod = pl.lit(1.0)
    if idx <= 5:
        budget_mod = 0.5 + pl.col("_env_r")
    elif idx >= 21:
        budget_mod = 0.5 + pl.col("_edu_r")
    public_mod = pl.lit(1.0)
    if public:
        controlled = pl.col(prefix + "_gvt_ctrl").cast(pl.Boolean).fill_null(False)
        public_mod = pl.when(controlled).then(0.6).otherwise(1.0)
    partnership_mod = pl.lit(1.0)
    if partnered:
        partnership_mod = 1.0 + pl.col(prefix + "_partnership_bonus").cast(
            pl.Float64
        ).fill_null(0.0)
    growth = (
        SP2_RESOURCE_YEARLY_GAIN[idx]
        * (pl.col("_ehealth") * 2.0)
        * tax_mod
        * budget_mod
        * partnership_mod
        * pl.when(pl.col("_child_labor")).then(1.1).otherwise(1.0)
        * public_mod
    )
    # SDK Iterate_Production L866–867 permits growth during a global or local shortage.
    demand_gate = regional_gate = pl.lit(True)
    if check_demand:
        demand = pl.col(prefix + "_import_desired").cast(pl.Float64).fill_null(0.0)
        demand_gate = production < demand
        regional_gate = raw < demand
    regional = pl.when(regional_gate).then(growth).alias(prefix)
    aggregate = (
        pl.when(due & (production >= 1.0) & demand_gate)
        .then(
            (production + production * growth * pl.col("_freq")).clip(lower_bound=1.0)
        )
        .otherwise(production)
        .alias(export)
    )
    return regional, aggregate


def _global_shortages(resources: pl.DataFrame, fields: set[str]) -> set[str]:
    pairs = [
        (prefix + "_export_desired", prefix + "_import_desired")
        for prefix in SP2_RESOURCE_PREFIXES
        if prefix + "_export_desired" in fields and prefix + "_import_desired" in fields
    ]
    if not pairs:
        return set()
    columns = [name for pair in pairs for name in pair]
    sums = resources.select(pl.col(columns).cast(pl.Float64).fill_null(0.0).sum()).row(
        0
    )
    return {
        export for i, (export, _) in enumerate(pairs) if sums[2 * i] < sums[2 * i + 1]
    }


def _production_plan(
    resources: pl.DataFrame,
    fields: set[str],
    *,
    shortages: set[str] | None = None,
) -> tuple[list[pl.Expr], list[pl.Expr]]:
    # Take the market snapshot after demand updates and before any supply writes.
    resolved_shortages = (
        _global_shortages(resources, fields) if shortages is None else shortages
    )
    regional, aggregate = [], []
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        export = prefix + "_export_desired"
        if export not in fields:
            continue
        rate, fallback = _production_expressions(
            idx,
            taxed=prefix + "_taxes" in fields,
            public=prefix + "_gvt_ctrl" in fields,
            partnered=prefix + "_partnership_bonus" in fields,
            check_demand=prefix + "_import_desired" in fields
            and export not in resolved_shortages,
        )
        regional.append(rate)
        aggregate.append(fallback)
    return regional, aggregate


def _extract_optional_resource_matrix(
    r_due: pl.DataFrame,
    fields: set[str],
    suffix: str,
    *,
    base: npt.NDArray[np.float64] | None = None,
    fill_value: float = 0.0,
) -> npt.NDArray[np.float64]:
    """Extract an (n_rows, 27) float matrix for a resource column suffix, handling sparse schemas."""
    n_rows = r_due.height
    n_res = len(SP2_RESOURCE_PREFIXES)
    cols = [f"{p}{suffix}" for p in SP2_RESOURCE_PREFIXES if f"{p}{suffix}" in fields]
    if len(cols) == n_res:
        mat = cast(
            npt.NDArray[np.float64],
            r_due.select(pl.col(cols).cast(pl.Float64).fill_null(0.0)).to_numpy(),
        )
        return mat + base if base is not None else mat + fill_value
    if not cols:
        return (
            np.broadcast_to(base, (n_rows, n_res))
            if base is not None
            else np.full((n_rows, n_res), fill_value, dtype=np.float64)
        )
    out = (
        np.broadcast_to(base, (n_rows, n_res)).copy()
        if base is not None
        else np.full((n_rows, n_res), fill_value, dtype=np.float64)
    )
    present_mat = cast(
        npt.NDArray[np.float64],
        r_due.select(pl.col(cols).cast(pl.Float64).fill_null(0.0)).to_numpy(),
    )
    col_map = {c: i for i, c in enumerate(cols)}
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        pos = col_map.get(prefix + suffix)
        if pos is not None:
            out[:, idx] = (
                present_mat[:, pos] + base[:, 0]
                if base is not None
                else fill_value + present_mat[:, pos]
            )
    return out


def _extract_public_mod_matrix(
    r_due: pl.DataFrame,
    fields: set[str],
) -> npt.NDArray[np.float64]:
    """Return 0.6 for government-controlled resources and 1.0 otherwise."""
    n_rows = r_due.height
    n_res = len(SP2_RESOURCE_PREFIXES)
    gvt_cols = [
        f"{p}_gvt_ctrl" for p in SP2_RESOURCE_PREFIXES if f"{p}_gvt_ctrl" in fields
    ]
    if len(gvt_cols) == n_res:
        ctrl_mat = r_due.select(
            pl.col(gvt_cols).cast(pl.Boolean).fill_null(False)
        ).to_numpy()
        return np.where(ctrl_mat, 0.6, 1.0)
    public_mod = np.ones((n_rows, n_res), dtype=np.float64)
    if not gvt_cols:
        return public_mod
    ctrl_mat = r_due.select(
        pl.col(gvt_cols).cast(pl.Boolean).fill_null(False)
    ).to_numpy()
    col_map = {c: i for i, c in enumerate(gvt_cols)}
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        pos = col_map.get(prefix + "_gvt_ctrl")
        if pos is not None:
            public_mod[:, idx] = np.where(ctrl_mat[:, pos], 0.6, 1.0)
    return public_mod


def _mask_non_shortage_growth(
    growth: npt.NDArray[np.float64],
    raw: npt.NDArray[np.float64],
    r_due: pl.DataFrame,
    fields: set[str],
    shortages: set[str],
) -> None:
    """Zero out (NaN-mask) regional growth where neither global nor local shortage exists."""
    dem_cols = [f"{p}_import_desired" for p in SP2_RESOURCE_PREFIXES]
    if all(c in fields for c in dem_cols):
        demand_mat = cast(
            npt.NDArray[np.float64],
            r_due.select(pl.col(dem_cols).cast(pl.Float64).fill_null(0.0)).to_numpy(),
        )
        for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
            if (prefix + "_export_desired") not in shortages:
                growth[:, idx] = np.where(
                    raw[:, idx] < demand_mat[:, idx], growth[:, idx], np.nan
                )
        return
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        dcol = prefix + "_import_desired"
        if dcol in fields and (prefix + "_export_desired") not in shortages:
            demand = cast(
                npt.NDArray[np.float64],
                r_due[dcol].cast(pl.Float64).fill_null(0.0).to_numpy(),
            )
            growth[:, idx] = np.where(raw[:, idx] < demand, growth[:, idx], np.nan)


def _due_growth_frame(
    r_due: pl.DataFrame,
    fields: set[str],
    shortages: set[str],
) -> pl.DataFrame:
    """Compute per-country 27-resource regional growth rates in NumPy on due rows only."""
    n_rows = r_due.height
    n_res = len(SP2_RESOURCE_PREFIXES)
    # Extract scalar country modifiers in one batched select (avoids per-Series
    # PyLazyFrame.collect overhead).
    scalars = r_due.select(
        pl.col("_freq").cast(pl.Float32).cast(pl.Float64).alias("_f"),
        pl.col("_ehealth").cast(pl.Float64).fill_null(0.5).alias("_eh"),
        pl.col("_gtax").cast(pl.Float64).fill_null(0.0).alias("_gt"),
        pl.col("_env_r").cast(pl.Float64).fill_null(0.5).alias("_env"),
        pl.col("_edu_r").cast(pl.Float64).fill_null(0.5).alias("_edu"),
        pl.col("_child_labor").cast(pl.Boolean).fill_null(False).alias("_cl"),
    )
    freq = cast(npt.NDArray[np.float64], scalars["_f"].to_numpy())
    ehealth = cast(npt.NDArray[np.float64], scalars["_eh"].to_numpy())[:, None]
    gtax = cast(npt.NDArray[np.float64], scalars["_gt"].to_numpy())[:, None]
    env_r = cast(npt.NDArray[np.float64], scalars["_env"].to_numpy())
    edu_r = cast(npt.NDArray[np.float64], scalars["_edu"].to_numpy())
    child_mod = np.where(scalars["_cl"].to_numpy(), 1.1, 1.0)[:, None]

    exp_cols = [f"{p}_export_desired" for p in SP2_RESOURCE_PREFIXES]
    raw = cast(
        npt.NDArray[np.float64],
        r_due.select(pl.col(exp_cols).cast(pl.Float64).fill_null(0.0)).to_numpy(),
    )
    tax = _extract_optional_resource_matrix(r_due, fields, "_taxes", base=gtax)
    tax_mod = (tax * tax) - (2.0 * tax) + 0.75

    budget_mod = np.ones((n_rows, n_res), dtype=np.float64)
    budget_mod[:, :6] = (0.5 + env_r)[:, None]
    budget_mod[:, 21:] = (0.5 + edu_r)[:, None]

    public_mod = _extract_public_mod_matrix(r_due, fields)
    partner_mod = _extract_optional_resource_matrix(
        r_due, fields, "_partnership_bonus", fill_value=1.0
    )
    gains = np.asarray(SP2_RESOURCE_YEARLY_GAIN, dtype=np.float64)[None, :]
    growth = (
        gains
        * (ehealth * 2.0)
        * tax_mod
        * budget_mod
        * partner_mod
        * child_mod
        * public_mod
    )
    _mask_non_shortage_growth(growth, raw, r_due, fields, shortages)

    cols: dict[str, pl.Series] = {
        "id": r_due["id"],
        "_freq": pl.Series("_freq", freq, dtype=pl.Float64),
    }
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        cols[prefix] = pl.Series(prefix, growth[:, idx], dtype=pl.Float64)
    return pl.DataFrame(cols)


def _fast_shortages_after_demand(
    resources: pl.DataFrame,
    r_due_before: pl.DataFrame,
    r_due_after: pl.DataFrame,
    fields: set[str],
    touched_demand: set[str],
) -> set[str]:
    """Compute post-demand global shortages without cloning the 325-col resources table."""
    pairs = [
        (prefix + "_export_desired", prefix + "_import_desired")
        for prefix in SP2_RESOURCE_PREFIXES
        if prefix + "_export_desired" in fields and prefix + "_import_desired" in fields
    ]
    if not pairs:
        return set()
    exp_cols = [e for e, _ in pairs]
    dem_cols = [d for _, d in pairs]
    base_sums = resources.select(
        pl.col([*exp_cols, *dem_cols]).cast(pl.Float64).fill_null(0.0).sum()
    ).row(0)
    n = len(pairs)
    exp_sums = list(base_sums[:n])
    dem_sums = list(base_sums[n:])
    if touched_demand and not r_due_after.is_empty():
        old_due = r_due_before.select(
            pl.col(dem_cols).cast(pl.Float64).fill_null(0.0).sum()
        ).row(0)
        new_due = r_due_after.select(
            pl.col(dem_cols).cast(pl.Float64).fill_null(0.0).sum()
        ).row(0)
        for i in range(n):
            dem_sums[i] = dem_sums[i] - old_due[i] + new_due[i]
    return {exp_cols[i] for i in range(n) if exp_sums[i] < dem_sums[i]}


def _to_float64_matrix(frame: pl.DataFrame, cols: list[str]) -> npt.NDArray[np.float64]:
    """Extract float64 NumPy matrix without redundant casts when already non-null Float64."""
    if all(frame[c].dtype == pl.Float64 and frame[c].null_count() == 0 for c in cols):
        return cast(npt.NDArray[np.float64], frame.to_numpy())
    return cast(
        npt.NDArray[np.float64],
        frame.select(pl.col(cols).cast(pl.Float64).fill_null(0.0)).to_numpy(),
    )


def _to_bool_matrix(frame: pl.DataFrame, cols: list[str]) -> npt.NDArray[np.bool_]:
    """Extract bool NumPy matrix without redundant casts when already non-null Boolean."""
    if all(frame[c].dtype == pl.Boolean and frame[c].null_count() == 0 for c in cols):
        return cast(npt.NDArray[np.bool_], frame.to_numpy())
    return cast(
        npt.NDArray[np.bool_],
        frame.select(pl.col(cols).cast(pl.Boolean).fill_null(False)).to_numpy(),
    )


def _compute_due_partner_mod(
    state: GameState,
    resources: pl.DataFrame,
    exp_cols: list[str],
    all_ids: list[int],
    due_row_idxs: list[int],
) -> npt.NDArray[np.float64]:
    """Compute (n_due, 27) economic partnership multiplier when not pre-materialized."""
    n_res = len(SP2_RESOURCE_PREFIXES)
    treaties_tbl = state.tables.get("sp2_treaties")
    if treaties_tbl is None or treaties_tbl.is_empty():
        return np.ones((len(due_row_idxs), n_res), dtype=np.float64)
    t_specs = treaties_tbl.select("treaty_type", "is_active", "side_a_active").rows()
    prod_np = _to_float64_matrix(resources.select(exp_cols), exp_cols)
    bonuses = economic_partnership_matrix(t_specs, all_ids, prod_np)
    return 1.0 + np.asarray([bonuses[pos] for pos in due_row_idxs], dtype=np.float64)


def _compute_shortages_numpy(
    resources: pl.DataFrame,
    exp_cols: list[str],
    imp_cols: list[str],
    imp_before: npt.NDArray[np.float64],
    imp_mat: npt.NDArray[np.float64],
) -> set[str]:
    """Compute post-demand global shortages via O(1) NumPy delta sum."""
    n_res = len(exp_cols)
    all_ei_df = resources.select([*exp_cols, *imp_cols])
    ei_cols = all_ei_df.columns
    if all(
        all_ei_df[c].dtype == pl.Float64 and all_ei_df[c].null_count() == 0
        for c in ei_cols
    ):
        ei_sums = cast(npt.NDArray[np.float64], all_ei_df.to_numpy()).sum(axis=0)
        exp_sums = cast(list[float], ei_sums[:n_res].tolist())
        imp_sums = cast(list[float], ei_sums[n_res:].tolist())
    else:
        base_sums = cast(
            tuple[float, ...],
            all_ei_df.select(pl.all().cast(pl.Float64).fill_null(0.0).sum()).row(0),
        )
        exp_sums = list(base_sums[:n_res])
        imp_sums = list(base_sums[n_res:])
    old_due_imp = cast(list[float], imp_before.sum(axis=0).tolist())
    new_due_imp = cast(list[float], imp_mat.sum(axis=0).tolist())
    return {
        exp_cols[i]
        for i in range(n_res)
        if exp_sums[i] < (imp_sums[i] - old_due_imp[i] + new_due_imp[i])
    }


def _build_due_growth_df_numpy(
    params_aligned: pl.DataFrame,
    freq: npt.NDArray[np.float64],
    due_only_list: list[int],
    due_ids: list[int],
    id_dtype: pl.DataType,
    exp_cols: list[str],
    exp_mat: npt.NDArray[np.float64],
    imp_mat: npt.NDArray[np.float64],
    tax_mat: npt.NDArray[np.float64],
    gvt_mat: npt.NDArray[np.bool_],
    partner_mod: npt.NDArray[np.float64],
    shortages: set[str],
) -> pl.DataFrame:
    """Compute due-row regional growth rate DataFrame directly from loaded NumPy matrices."""
    n_due, n_res = len(due_ids), len(SP2_RESOURCE_PREFIXES)
    freq_f32 = freq.astype(np.float32).astype(np.float64)
    ehealth = cast(
        npt.NDArray[np.float64], params_aligned["_ehealth"].to_numpy()
    ).astype(np.float64, copy=False)[:, None]
    gtax = cast(npt.NDArray[np.float64], params_aligned["_gtax"].to_numpy()).astype(
        np.float64, copy=False
    )[:, None]
    env_r = cast(npt.NDArray[np.float64], params_aligned["_env_r"].to_numpy()).astype(
        np.float64, copy=False
    )
    edu_r = cast(npt.NDArray[np.float64], params_aligned["_edu_r"].to_numpy()).astype(
        np.float64, copy=False
    )
    child_mod = np.where(params_aligned["_child_labor"].to_numpy(), 1.1, 1.0)[:, None]

    tax_tot = tax_mat + gtax
    tax_mod = (tax_tot * tax_tot) - (2.0 * tax_tot) + 0.75
    budget_mod = np.ones((n_due, n_res), dtype=np.float64)
    budget_mod[:, :6] = (0.5 + env_r)[:, None]
    budget_mod[:, 21:] = (0.5 + edu_r)[:, None]
    public_mod = np.where(gvt_mat, 0.6, 1.0)
    gains = np.asarray(SP2_RESOURCE_YEARLY_GAIN, dtype=np.float64)[None, :]
    growth = (
        gains
        * (ehealth * 2.0)
        * tax_mod
        * budget_mod
        * partner_mod
        * child_mod
        * public_mod
    )

    for idx in range(n_res):
        if exp_cols[idx] not in shortages:
            growth[:, idx] = np.where(
                exp_mat[:, idx] < imp_mat[:, idx], growth[:, idx], np.nan
            )

    return pl.DataFrame(
        {
            "id": pl.Series("id", [due_ids[i] for i in due_only_list], dtype=id_dtype),
            "_freq": pl.Series("_freq", freq_f32[due_only_list], dtype=pl.Float64),
            **{
                prefix: pl.Series(prefix, growth[due_only_list, idx], dtype=pl.Float64)
                for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES)
            },
        }
    )


def _scatter_due_resources(
    resources: pl.DataFrame,
    due_row_idxs: list[int],
    imp_cols: list[str],
    exp_cols: list[str],
    eo_cols: list[str],
    io_cols: list[str],
    imp_mat: npt.NDArray[np.float64],
    exp_mat: npt.NDArray[np.float64],
    eo_new: npt.NDArray[np.float64],
    io_new: npt.NDArray[np.float64],
) -> pl.DataFrame:
    """Scatter all 108 updated resource columns back into sp2_country_resources in one pass."""
    idx_s = pl.Series(due_row_idxs, dtype=pl.UInt32)
    scatters: list[pl.Series] = []
    for idx in range(len(imp_cols)):
        c_imp, c_exp, c_eo, c_io = (
            imp_cols[idx],
            exp_cols[idx],
            eo_cols[idx],
            io_cols[idx],
        )
        scatters.append(
            resources[c_imp]
            .scatter(idx_s, pl.Series(imp_mat[:, idx], dtype=resources[c_imp].dtype))
            .alias(c_imp)
        )
        scatters.append(
            resources[c_exp]
            .scatter(idx_s, pl.Series(exp_mat[:, idx], dtype=resources[c_exp].dtype))
            .alias(c_exp)
        )
        scatters.append(
            resources[c_eo]
            .scatter(idx_s, pl.Series(eo_new[:, idx], dtype=resources[c_eo].dtype))
            .alias(c_eo)
        )
        scatters.append(
            resources[c_io]
            .scatter(idx_s, pl.Series(io_new[:, idx], dtype=resources[c_io].dtype))
            .alias(c_io)
        )
    return resources.with_columns(scatters)


def _run_full_due_resource_pass_numpy(
    state: GameState,
    resources: pl.DataFrame,
    territories: pl.DataFrame | None,
    countries: pl.DataFrame,
    r_params: pl.DataFrame,
    due_row_idxs: list[int],
    all_ids: list[int],
) -> tuple[pl.DataFrame, pl.DataFrame | None, pl.DataFrame] | None:
    """Single-extraction NumPy fast path for full 27-resource SDK worlds.

    Reads the 7 27-column matrices on the ~12 due rows ONCE, runs demand,
    shortages, growth rates, regional_production, automatic_orders, country
    output synchronization, and scatters the 108 updated columns back in one pass.
    Returns None if any fallback condition (e.g. incomplete regional holdings) triggers.
    """
    n_res = len(SP2_RESOURCE_PREFIXES)
    if not due_row_idxs:
        return resources, territories, countries

    exp_cols = [f"{p}_export_desired" for p in SP2_RESOURCE_PREFIXES]
    imp_cols = [f"{p}_import_desired" for p in SP2_RESOURCE_PREFIXES]
    tax_cols = [f"{p}_taxes" for p in SP2_RESOURCE_PREFIXES]
    gvt_cols = [f"{p}_gvt_ctrl" for p in SP2_RESOURCE_PREFIXES]
    meet_cols = [f"{p}_meet_consumption" for p in SP2_RESOURCE_PREFIXES]
    eo_cols = [f"{p}_export_order" for p in SP2_RESOURCE_PREFIXES]
    io_cols = [f"{p}_import_order" for p in SP2_RESOURCE_PREFIXES]
    part_cols = [f"{p}_partnership_bonus" for p in SP2_RESOURCE_PREFIXES]

    due_ids = [all_ids[i] for i in due_row_idxs]
    p_ids = cast(list[int], r_params["_c_id"].to_list())
    p_pos = {cid: idx for idx, cid in enumerate(p_ids)}
    if not all(cid in p_pos for cid in due_ids):
        return None
    params_aligned = r_params[[p_pos[cid] for cid in due_ids]]

    freq = cast(npt.NDArray[np.float64], params_aligned["_freq"].to_numpy()).astype(
        np.float64, copy=False
    )
    due_mask = np.isfinite(freq) & (freq > 0.0)
    if not due_mask.any():
        return None

    # One batched select for all numeric matrices + one for bool matrices on due rows.
    num_cols = [*exp_cols, *imp_cols, *tax_cols, *eo_cols, *io_cols]
    has_mat_part = all(c in resources.columns for c in part_cols)
    if has_mat_part:
        num_cols.extend(part_cols)
    num_mat = _to_float64_matrix(resources.select(num_cols)[due_row_idxs], num_cols)
    bool_cols = [*gvt_cols, *meet_cols]
    bool_mat = _to_bool_matrix(resources.select(bool_cols)[due_row_idxs], bool_cols)

    exp_mat = num_mat[:, 0:n_res].copy()
    imp_before = num_mat[:, n_res : 2 * n_res]
    tax_mat = num_mat[:, 2 * n_res : 3 * n_res]
    eo_old = num_mat[:, 3 * n_res : 4 * n_res]
    io_old = num_mat[:, 4 * n_res : 5 * n_res]
    gvt_mat = bool_mat[:, 0:n_res]
    meet_mat = bool_mat[:, n_res : 2 * n_res]

    partner_mod = (
        1.0 + num_mat[:, 5 * n_res : 6 * n_res]
        if has_mat_part
        else _compute_due_partner_mod(state, resources, exp_cols, all_ids, due_row_idxs)
    )

    # 1. Demand pass in NumPy (bit-exact with regional_demand)
    dem_map = _regional_demand_numpy(params_aligned)
    dem_factor = cast(
        npt.NDArray[np.float64], params_aligned["_demand_factor"].to_numpy()
    ).astype(np.float64, copy=False)
    imp_mat = imp_before.copy()
    for idx, prefix in enumerate(SP2_RESOURCE_PREFIXES):
        adj = np.maximum(0.0, dem_map[prefix]) * dem_factor
        imp_mat[:, idx] = np.where(due_mask, adj, imp_before[:, idx])

    # 2. Global shortages via O(1) NumPy delta sum (avoids 54 Polars sum expressions)
    shortages = _compute_shortages_numpy(
        resources, exp_cols, imp_cols, imp_before, imp_mat
    )

    # 3. Growth rates on due rows in NumPy + regional production pass
    due_only_list: list[int] = np.flatnonzero(due_mask).tolist()
    growth_df = _build_due_growth_df_numpy(
        params_aligned,
        freq,
        due_only_list,
        due_ids,
        resources["id"].dtype,
        exp_cols,
        exp_mat,
        imp_mat,
        tax_mat,
        gvt_mat,
        partner_mod,
        shortages,
    )
    territories_next, supply = regional_production(
        territories, countries, resources, [], precomputed_growth=growth_df
    )
    if supply is None or supply.height != len(due_only_list):
        return None

    # 4. Apply live regional supply directly to exp_mat
    supply_ids = cast(list[int], supply["id"].to_list())
    supply_pos = {cid: idx for idx, cid in enumerate(supply_ids)}
    live_cols = [f"{p}_live" for p in SP2_RESOURCE_PREFIXES]
    supply_np = cast(npt.NDArray[np.float64], supply.select(live_cols).to_numpy())
    for row_i in due_only_list:
        exp_mat[row_i] = supply_np[supply_pos[due_ids[row_i]]]

    # 5. Automatic orders in NumPy
    if "activated" in countries.columns:
        act_set = set(cast(list[int], countries.filter("activated")["id"].to_list()))
        eligible = due_mask & np.asarray(
            [cid in act_set for cid in due_ids], dtype=bool
        )
    else:
        eligible = due_mask
    auto = eligible[:, None] & (~gvt_mat | meet_mat)
    balance = exp_mat - imp_mat
    eo_new = np.where(auto, np.maximum(0.0, balance), eo_old)
    io_new = np.where(auto, np.maximum(0.0, -balance), io_old)

    # 6. Synchronize country output directly from imp_mat / exp_mat (no Polars re-extract!)
    countries_next = _sync_country_output_numpy(
        countries, due_ids, imp_mat, exp_mat, freq
    )

    # 7. One single scatter of the 108 modified columns back into resources
    r_out = _scatter_due_resources(
        resources,
        due_row_idxs,
        imp_cols,
        exp_cols,
        eo_cols,
        io_cols,
        imp_mat,
        exp_mat,
        eo_new,
        io_new,
    )
    return r_out, territories_next, countries_next


def _gdp_growth_scatter(
    countries: pl.DataFrame,
    c_sub: pl.DataFrame,
    idx_s: pl.Series,
    new_gdp: npt.NDArray[np.float64],
    freq_matched: npt.NDArray[np.float64],
) -> tuple[pl.DataFrame, pl.Series | None]:
    """Compute GDP growth scatter Series matching SDK float32 annualized change."""
    if "gdp_growth" not in countries.columns:
        countries = countries.with_columns(pl.lit(None, pl.Float64).alias("gdp_growth"))
    prev_gdp = cast(npt.NDArray[np.float64], c_sub["gdp_value"].to_numpy()).astype(
        np.float64, copy=False
    )
    years = freq_matched.astype(np.float32)
    finite = np.isfinite(prev_gdp) & np.isfinite(new_gdp) & np.isfinite(years)
    if not finite.any():
        return countries, None
    growth = np.zeros(len(new_gdp), dtype=np.float64)
    pos_m = finite & (prev_gdp > 0.0) & (years > 0.0)
    if pos_m.any():
        change = ((new_gdp[pos_m] - prev_gdp[pos_m]) / prev_gdp[pos_m]).astype(
            np.float32
        )
        growth[pos_m] = (change * (np.float32(1.0) / years[pos_m])).astype(np.float64)
    scatter_idx = idx_s if finite.all() else idx_s.filter(pl.Series(finite))
    scatter_val = growth if finite.all() else growth[finite]
    series = (
        countries["gdp_growth"]
        .scatter(scatter_idx, pl.Series(scatter_val, dtype=pl.Float64))
        .alias("gdp_growth")
    )
    return countries, series


def _sync_country_output_numpy(
    countries: pl.DataFrame,
    due_ids: list[int],
    imp_mat: npt.NDArray[np.float64],
    exp_mat: npt.NDArray[np.float64],
    freq: npt.NDArray[np.float64],
) -> pl.DataFrame:
    """Bit-exact NumPy equivalent of synchronize_output using already-loaded matrices."""
    c_cols = set(countries.columns)
    c_ids = cast(list[int], countries["id"].to_list())
    c_pos = {cid: idx for idx, cid in enumerate(c_ids)}
    act_list = (
        cast(list[bool], countries["activated"].fill_null(True).to_list())
        if "activated" in c_cols
        else [True] * countries.height
    )

    matched_c: list[int] = []
    matched_r: list[int] = []
    for r_i, cid in enumerate(due_ids):
        pos = c_pos.get(cid)
        if pos is not None and act_list[pos]:
            matched_c.append(pos)
            matched_r.append(r_i)
    if not matched_c:
        return countries

    dem_sums = np.add.accumulate(imp_mat[matched_r], axis=1)[:, -1]
    out_sums = np.add.accumulate(exp_mat[matched_r], axis=1)[:, -1]
    idx_s = pl.Series(matched_c, dtype=pl.UInt32)
    updates: list[pl.Series] = []

    if "resource_demand_total" in c_cols:
        updates.append(
            countries["resource_demand_total"]
            .scatter(idx_s, pl.Series(dem_sums, dtype=pl.Float64))
            .alias("resource_demand_total")
        )
    if "resource_production_total" in c_cols:
        updates.append(
            countries["resource_production_total"]
            .scatter(idx_s, pl.Series(out_sums, dtype=pl.Float64))
            .alias("resource_production_total")
        )
    if {"gdp_value_base", "gdp_value", "economic_activity"}.issubset(c_cols):
        c_sub = countries[matched_c]
        econ_act = cast(
            npt.NDArray[np.float64], c_sub["economic_activity"].to_numpy()
        ).astype(np.float64, copy=False)
        new_gdp = np.maximum(0.0, out_sums + 0.5 * econ_act)
        updates.extend(
            (
                countries["gdp_value_base"]
                .scatter(idx_s, pl.Series(out_sums, dtype=pl.Float64))
                .alias("gdp_value_base"),
                countries["gdp_value"]
                .scatter(idx_s, pl.Series(new_gdp, dtype=pl.Float64))
                .alias("gdp_value"),
            )
        )
        countries, growth_s = _gdp_growth_scatter(
            countries, c_sub, idx_s, new_gdp, freq[matched_r]
        )
        if growth_s is not None:
            updates.append(growth_s)
    return countries.with_columns(updates) if updates else countries


class SP2CountryEconomySystem(ISystem, ICheckpointedSystem):
    """Executes the 5 CountryIterate economic passes and commits last_iteration."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_treaties",
                "sp2_wars",
                "sp2_countries",
                "sp2_territories",
                "sp2_country_resources",
            }
        ),
        writes=frozenset({"sp2_countries", "sp2_territories", "sp2_country_resources"}),
        handles=frozenset(),
        phase=SystemPhase.POPULATION,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "total_economy_iterations": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.total_economy_iterations: int = 0

    @property
    def id(self) -> str:
        return "sp2.country_economy"

    @property
    def dependencies(self) -> list[str]:
        return [
            "sp2.clock",
            "sp2.scheduler",
            "sp2.rankings",
            "sp2.market",
            "sp2.imf",
            "sp2.budget",
            "sp2.migration",
            "sp2.demographics",
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.total_economy_iterations = int(
            data.get("total_economy_iterations", 0) or 0
        )

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        scheduled: list[tuple[int, float]] = list(
            state.globals.get("sp2_scheduled_countries", ())
        )
        if not scheduled:
            return

        countries = state.tables.get("sp2_countries")
        if countries is None or countries.is_empty() or "id" not in countries.columns:
            return
        if "last_iteration" not in countries.columns:
            countries = countries.with_columns(pl.lit(0.0).alias("last_iteration"))

        dt_days_by_cid, new_last_iter_by_cid, sched_df, iter_count = (
            _compute_scheduled_elapsed(countries, scheduled)
        )
        self.total_economy_iterations += iter_count

        # Expose exact per-country elapsed days (JSON-safe string keys for SaveWriter) for downstream passes.
        state.globals["sp2_last_country_elapsed_days"] = {
            str(cid): float(days) for cid, days in dt_days_by_cid.items()
        }

        # 1-3. Regional Telecom, Infrastructure, and Tourism passes on sp2_territories
        territories = state.tables.get("sp2_territories")
        if (
            territories is not None
            and not territories.is_empty()
            and "country_id" in territories.columns
        ):
            territories = _update_regional_telecom_infra_tourism(
                state, territories, countries, sched_df, dt_days_by_cid
            )

        # 4-5. Dynamic resource demand (GCountryData::IterateDemand, L241-293) and
        # production (GWorldBehavior::Iterate_Production, L845-893) on sp2_country_resources.
        national = regional_totals(territories, list(dt_days_by_cid))
        resources = state.tables.get("sp2_country_resources")
        if (
            resources is not None
            and not resources.is_empty()
            and "id" in resources.columns
        ):
            r_out, territories, countries = _run_country_resource_passes(
                state,
                resources,
                territories,
                countries,
                sched_df,
                national,
                dt_days_by_cid,
            )
            state.update_table("sp2_country_resources", r_out)

        if territories is not None and territories is not state.tables.get(
            "sp2_territories"
        ):
            state.update_table("sp2_territories", territories)
        # Production compares against the previous turn's controlled population.
        # Persist the new base after that comparison so a decline is charged once.
        updated_countries = _commit_country_iteration_metadata(
            countries, national, new_last_iter_by_cid, dt_days_by_cid
        )
        state.update_table("sp2_countries", updated_countries)


def _compute_scheduled_elapsed(
    countries: pl.DataFrame,
    scheduled: list[tuple[int, float]],
) -> tuple[dict[int, float], dict[int, float], pl.DataFrame, int]:
    """Compute per-country elapsed days and new last_iteration timestamps."""
    c_ids = cast(list[int], countries["id"].cast(pl.Int64).to_list())
    c_last = cast(
        list[float],
        countries["last_iteration"].cast(pl.Float64).fill_null(0.0).to_list(),
    )
    last_iter_map = dict(zip(c_ids, c_last, strict=False))
    dt_days_by_cid: dict[int, float] = {}
    new_last_iter_by_cid: dict[int, float] = {}
    for cid, iter_time in scheduled:
        prev = new_last_iter_by_cid.get(cid, last_iter_map.get(cid, 0.0))
        dt_days_by_cid[cid] = dt_days_by_cid.get(cid, 0.0) + max(
            0.0, float(iter_time) - float(prev)
        )
        new_last_iter_by_cid[cid] = float(iter_time)

    sched_df = pl.DataFrame(
        {
            "_c_id": list(dt_days_by_cid.keys()),
            "_dt_days": list(dt_days_by_cid.values()),
            "_freq": [d / DAYS_PER_YEAR for d in dt_days_by_cid.values()],
            "_new_last_iter": [new_last_iter_by_cid[c] for c in dt_days_by_cid],
        }
    )
    return dt_days_by_cid, new_last_iter_by_cid, sched_df, len(scheduled)


def _build_territory_update_plan(
    territories: pl.DataFrame,
    has_tourism: bool,
) -> tuple[list[str], list[pl.Expr]]:
    """Build patch column names and Polars expressions for telecom/infra/tourism."""
    t_patch_cols: list[str] = []
    t_updates: list[pl.Expr] = []
    for col, exp_alias, period in (
        ("telecom_level", "_tel_exp", TELECOM_ITERATION_PERIOD_DAYS),
        ("infrastructure", "_inf_exp", INFRA_ITERATION_PERIOD_DAYS),
    ):
        if col in territories.columns:
            t_patch_cols.append(col)
            base = pl.col(col).cast(pl.Float64).fill_null(0.0)
            t_updates.append(
                pl.when(pl.col("_dt_days").is_not_null() & (pl.col("_dt_days") > 0.0))
                .then(
                    (
                        base
                        + (pl.col(exp_alias) - base) * (pl.col("_dt_days") / period)
                    ).clip(0.0, 1.0)
                )
                .otherwise(pl.col(col).cast(pl.Float64))
                .alias(col)
            )
    if has_tourism:
        t_patch_cols.append("tourism_income")
        t_updates.append(tourism_income())
    return t_patch_cols, t_updates


def _scatter_due_territories(
    territories: pl.DataFrame,
    c_params: pl.DataFrame,
    dt_days_by_cid: dict[int, float],
    t_patch_cols: list[str],
    t_updates: list[pl.Expr],
    has_tourism: bool,
) -> pl.DataFrame:
    """Evaluate telecom/infra/tourism on due regions only and scatter back by row index."""
    t_cids = cast(list[int], territories["country_id"].to_list())
    due_t_idxs = [i for i, cid in enumerate(t_cids) if cid in dt_days_by_cid]
    if not due_t_idxs:
        return territories

    need_cols = ["country_id", *t_patch_cols]
    if has_tourism:
        need_cols.append("resource_production")
    due_t = territories.select(need_cols)[due_t_idxs]
    param_cols = c_params.columns
    c_map: dict[int, dict[str, float | bool]] = {}
    for raw_row in cast(list[tuple[object, ...]], c_params.iter_rows()):
        row_dict = dict(zip(param_cols, raw_row, strict=True))
        cid_key = int(cast(int, row_dict["_c_id"]))
        c_map[cid_key] = {k: cast(float | bool, v) for k, v in row_dict.items()}
    due_t_cids = [t_cids[i] for i in due_t_idxs]
    dt_arr = np.asarray(
        [float(c_map[cid]["_dt_days"]) for cid in due_t_cids], dtype=np.float64
    )
    t_idx = pl.Series(due_t_idxs, dtype=pl.UInt32)
    t_scatter: list[pl.Series] = []

    scalar_cols = [col for col in t_patch_cols if col != "tourism_income"]
    if scalar_cols:
        scalar_in = due_t.with_columns(
            pl.Series("_dt_days", dt_arr, dtype=pl.Float64),
            pl.Series(
                "_tel_exp",
                [float(c_map[cid]["_tel_exp"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
            pl.Series(
                "_inf_exp",
                [float(c_map[cid]["_inf_exp"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
        )
        scalar_exprs = [
            expr
            for col, expr in zip(t_patch_cols, t_updates, strict=True)
            if col != "tourism_income"
        ]
        scalar_out = scalar_in.select(scalar_exprs)
        t_scatter.extend(
            territories[col]
            .cast(pl.Float64)
            .scatter(t_idx, scalar_out[col].cast(pl.Float64))
            .alias(col)
            for col in scalar_cols
        )
    if has_tourism:
        due_tour = due_t.with_columns(
            pl.Series(
                "_freq",
                [float(c_map[cid]["_freq"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
            pl.Series(
                "_inf_ratio",
                [float(c_map[cid]["_inf_ratio"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
            pl.Series(
                "_tour_ratio",
                [float(c_map[cid]["_tour_ratio"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
            pl.Series(
                "_stab",
                [float(c_map[cid]["_stab"]) for cid in due_t_cids],
                dtype=pl.Float64,
            ),
            pl.Series(
                "_at_war",
                [bool(c_map[cid]["_at_war"]) for cid in due_t_cids],
                dtype=pl.Boolean,
            ),
        )
        t_scatter.append(
            territories["tourism_income"]
            .cast(pl.Float64)
            .scatter(t_idx, tourism_income_numpy(due_tour))
            .alias("tourism_income")
        )
    return territories.with_columns(t_scatter)


def _update_regional_telecom_infra_tourism(
    state: GameState,
    territories: pl.DataFrame,
    countries: pl.DataFrame,
    sched_df: pl.DataFrame,
    dt_days_by_cid: dict[int, float],
) -> pl.DataFrame:
    """Run SDK Iterate_Telecom_Level, Iterate_Infrastructure, and Iterate_Tourism."""
    # Verified against SDK 1.5.7 sp2_world_behavior.cpp L760-767:
    # Iterate_Infrastructure_Expected -> infrastructure_expected = budget_expense_ratio_infra
    # Iterate_Telecom_Expected -> telecom_level_expected = budget_expense_ratio_telecom
    c_select = [pl.col("id").cast(pl.Int64).alias("_c_id")]
    tel_src = (
        "budget_expense_ratio_telecom"
        if "budget_expense_ratio_telecom" in countries.columns
        else "telecom_level_expected"
    )
    inf_src = (
        "budget_expense_ratio_infra"
        if "budget_expense_ratio_infra" in countries.columns
        else "infrastructure_expected"
    )
    for col, alias, default in ((tel_src, "_tel_exp", 0.5), (inf_src, "_inf_exp", 0.5)):
        c_select.append(
            pl.col(col).cast(pl.Float64).fill_null(default).alias(alias)
            if col in countries.columns
            else pl.lit(default).alias(alias)
        )

    tourism_fields = {
        "budget_expense_ratio_infra": "_inf_ratio",
        "budget_expense_ratio_tourism": "_tour_ratio",
        "gvt_stability": "_stab",
    }
    has_tourism = (
        "tourism_income" in territories
        and "resource_production" in territories
        and tourism_fields.keys() <= set(countries.columns)
    )
    if has_tourism:
        c_select.extend(
            pl.col(name).cast(pl.Float64).alias(alias)
            for name, alias in tourism_fields.items()
        )
        c_select.append(
            war_status(countries, state.tables.get("sp2_wars")).alias("_at_war")
        )
    c_params = countries.select(c_select).join(sched_df, on="_c_id", how="inner")
    t_patch_cols, t_updates = _build_territory_update_plan(territories, has_tourism)
    if not t_updates:
        return territories
    if "id" in territories.columns:
        return _scatter_due_territories(
            territories, c_params, dt_days_by_cid, t_patch_cols, t_updates, has_tourism
        )
    t_work = territories.with_columns(
        pl.col("country_id").cast(pl.Int64).alias("_c_id")
    ).join(c_params, on="_c_id", how="left")
    return t_work.with_columns(t_updates).select(territories.columns)


def _build_resource_params(
    countries: pl.DataFrame,
    sched_df: pl.DataFrame,
    national: pl.DataFrame | None,
) -> tuple[pl.DataFrame, bool]:
    """Assemble per-due-country scalar parameters for resource demand and production."""
    pop_pol_df = (
        national.select(
            pl.col("id").cast(pl.Int64).alias("_c_id"),
            pl.col("pop_political_control").cast(pl.Float64).alias("_pop_pol"),
        )
        if national is not None
        else None
    )
    r_c_select = [pl.col("id").cast(pl.Int64).alias("_c_id")]
    for col, alias, default in (
        ("demand_factor", "_demand_factor", 1.0),
        ("economic_health", "_ehealth", 0.5),
        ("global_tax_mod", "_gtax", 0.0),
        ("budget_expense_ratio_environ", "_env_r", 0.5),
        ("budget_expense_ratio_education", "_edu_r", 0.5),
        ("pop_in_poverty", "_pov", 0.0),
        ("human_development", "_hdi", 0.5),
        ("pop_political_control", "_old_pop_pol", 0.0),
    ):
        r_c_select.append(
            pl.col(col).cast(pl.Float64).fill_null(default).alias(alias)
            if col in countries.columns
            else pl.lit(default).alias(alias)
        )
    r_c_select.append(
        pl.col("child_labor").cast(pl.Boolean).fill_null(False).alias("_child_labor")
        if "child_labor" in countries.columns
        else pl.lit(False).alias("_child_labor")
    )
    has_sdk_demand_inputs = (
        pop_pol_df is not None
        and "pop_in_poverty" in countries.columns
        and "human_development" in countries.columns
    )
    r_params = countries.select(r_c_select).join(sched_df, on="_c_id", how="inner")
    if pop_pol_df is not None:
        r_params = r_params.join(pop_pol_df, on="_c_id", how="left").with_columns(
            pl.col("_pop_pol").fill_null(0.0)
        )
    else:
        r_params = r_params.with_columns(pl.lit(0.0).alias("_pop_pol"))
    return r_params, has_sdk_demand_inputs


def _attach_fallback_partnership_bonuses(
    state: GameState,
    resources: pl.DataFrame,
    r_due: pl.DataFrame,
    resource_fields: set[str],
    all_ids: list[int],
    due_row_idxs: list[int],
    all_exports_present: bool,
) -> pl.DataFrame:
    """Attach economic partnership bonuses to r_due on the fallback path if needed."""
    treaties_tbl = state.tables.get("sp2_treaties")
    if (
        treaties_tbl is None
        or treaties_tbl.is_empty()
        or f"{SP2_RESOURCE_PREFIXES[0]}_partnership_bonus" in resource_fields
        or not all_exports_present
    ):
        return r_due
    t_specs = treaties_tbl.select("treaty_type", "is_active", "side_a_active").rows()
    exports = [f"{p}_export_desired" for p in SP2_RESOURCE_PREFIXES]
    production = resources.select(pl.col(exports).cast(pl.Float64).fill_null(0.0))
    bonuses = economic_partnership_matrix(t_specs, all_ids, production.to_numpy())
    due_bonus_rows = [bonuses[pos] for pos in due_row_idxs]
    added_ep_cols = [f"{p}_partnership_bonus" for p in SP2_RESOURCE_PREFIXES]
    bonus_frame = pl.DataFrame(due_bonus_rows, schema=added_ep_cols, orient="row")
    resource_fields.update(added_ep_cols)
    return r_due.with_columns(bonus_frame.get_columns())


def _apply_fallback_demand(
    r_due: pl.DataFrame,
    due: pl.Series,
    resource_base_fields: set[str],
    resource_fields: set[str],
    has_sdk_demand_inputs: bool,
) -> tuple[pl.DataFrame, set[str]]:
    """Apply demand pass on synthetic/partial schemas lacking the full 27-resource fast path."""
    touched_cols: set[str] = set()
    if has_sdk_demand_inputs:
        dem_exprs = demand_columns(r_due, r_due, due)
        if dem_exprs:
            r_due = r_due.with_columns(dem_exprs)
            touched_cols.update(
                f"{p}_import_desired"
                for p in SP2_RESOURCE_PREFIXES
                if f"{p}_import_desired" in resource_base_fields
            )
        return r_due, touched_cols

    # Minimal fallback for synthetic unit tests lacking pop_in_poverty/human_development.
    if "cereals_import_desired" not in resource_fields:
        return r_due, touched_cols
    target_c = pl.col("cereals_import_desired").cast(pl.Float64).fill_null(0.0)
    if "meat_import_desired" in resource_fields:
        target_c = target_c + 0.05 * pl.col("meat_import_desired").cast(
            pl.Float64
        ).fill_null(0.0)
    if "dairy_import_desired" in resource_fields:
        target_c = target_c + 0.01 * pl.col("dairy_import_desired").cast(
            pl.Float64
        ).fill_null(0.0)
    base_c = pl.col("cereals_import_desired").cast(pl.Float64).fill_null(0.0)
    r_due = r_due.with_columns(
        pl.when(pl.col("_freq").is_not_null() & (pl.col("_freq") > 0.0))
        .then(base_c + (target_c - base_c) * pl.col("_freq"))
        .otherwise(pl.col("cereals_import_desired").cast(pl.Float64))
        .alias("cereals_import_desired")
    )
    touched_cols.add("cereals_import_desired")
    return r_due, touched_cols


def _apply_fallback_supply(
    r_due: pl.DataFrame,
    supply: pl.DataFrame | None,
    due: pl.Series,
    resource_base_fields: set[str],
    resource_fields: set[str],
    shortages: set[str],
    prod_updates: list[pl.Expr],
    touched_cols: set[str],
) -> pl.DataFrame:
    """Merge regional live supply or aggregate production fallback into r_due."""
    if supply is None:
        if not prod_updates:
            _, prod_updates = _production_plan(
                r_due, resource_fields, shortages=shortages
            )
        if prod_updates:
            r_due = r_due.with_columns(prod_updates)
            touched_cols.update(
                f"{p}_export_desired"
                for p in SP2_RESOURCE_PREFIXES
                if f"{p}_export_desired" in resource_base_fields
            )
        return r_due

    # Only evaluate the aggregate approximation for missing holdings.
    complete = supply.height == int(due.sum())
    if complete and supply.height == r_due.height:
        # Direct aligned replacement avoids joining 27 live columns into a 350-col frame.
        supply_ids = cast(list[int], supply["id"].to_list())
        due_r_ids = cast(list[int], r_due["id"].to_list())
        supply_pos = {cid: idx for idx, cid in enumerate(supply_ids)}
        aligned = supply[[supply_pos[cid] for cid in due_r_ids]]
        r_due = r_due.with_columns(
            [
                aligned[p + "_live"].alias(p + "_export_desired")
                for p in SP2_RESOURCE_PREFIXES
            ]
        )
    else:
        if not complete and not prod_updates:
            _, prod_updates = _production_plan(
                r_due, resource_fields, shortages=shortages
            )
        r_due = (
            r_due.join(supply, on="id", how="left", maintain_order="left")
            .with_columns(
                pl.coalesce(
                    p + "_live",
                    pl.col(p + "_export_desired") if complete else prod_updates[idx],
                ).alias(p + "_export_desired")
                for idx, p in enumerate(SP2_RESOURCE_PREFIXES)
            )
            .drop([p + "_live" for p in SP2_RESOURCE_PREFIXES])
        )
    touched_cols.update(f"{p}_export_desired" for p in SP2_RESOURCE_PREFIXES)
    return r_due


def _collect_fallback_resource_cols(resource_base_fields: set[str]) -> list[str]:
    needed_res_cols = ["id"]
    for p in SP2_RESOURCE_PREFIXES:
        for suffix in (
            "_export_desired",
            "_import_desired",
            "_taxes",
            "_gvt_ctrl",
            "_meet_consumption",
            "_export_order",
            "_import_order",
            "_partnership_bonus",
        ):
            col_name = p + suffix
            if col_name in resource_base_fields:
                needed_res_cols.append(col_name)
    return needed_res_cols


def _run_fallback_resource_pass(
    state: GameState,
    resources: pl.DataFrame,
    territories: pl.DataFrame | None,
    countries: pl.DataFrame,
    r_params: pl.DataFrame,
    due_row_idxs: list[int],
    all_ids: list[int],
    due_cids: list[int],
    has_sdk_demand_inputs: bool,
) -> tuple[pl.DataFrame, pl.DataFrame | None, pl.DataFrame]:
    """Polars fallback resource pass for partial/synthetic tables or incomplete holdings."""
    resource_base_fields = set(resources.columns)
    all_exports_present = all(
        f"{p}_export_desired" in resource_base_fields for p in SP2_RESOURCE_PREFIXES
    )
    needed_res_cols = _collect_fallback_resource_cols(resource_base_fields)
    r_due_base = resources.select(needed_res_cols)[due_row_idxs]
    r_due = r_due_base.with_columns(pl.col("id").cast(pl.Int64).alias("_c_id")).join(
        r_params, on="_c_id", how="inner", maintain_order="left"
    )
    resource_fields = set(r_due.columns)
    r_due = _attach_fallback_partnership_bonuses(
        state,
        resources,
        r_due,
        resource_fields,
        all_ids,
        due_row_idxs,
        all_exports_present,
    )

    due = (r_due["_freq"] > 0).fill_null(False)
    r_due, touched_cols = _apply_fallback_demand(
        r_due, due, resource_base_fields, resource_fields, has_sdk_demand_inputs
    )
    shortages = _fast_shortages_after_demand(
        resources, r_due_base, r_due, resource_base_fields, touched_cols
    )

    growth_override = (
        _due_growth_frame(r_due.filter(due), resource_fields, shortages)
        if all_exports_present and due.any()
        else None
    )
    regional_rates: list[pl.Expr] = []
    prod_updates: list[pl.Expr] = []
    if growth_override is None:
        regional_rates, prod_updates = _production_plan(
            r_due, resource_fields, shortages=shortages
        )
    territories, supply = regional_production(
        territories,
        countries,
        r_due,
        regional_rates,
        precomputed_growth=growth_override,
    )
    r_due = _apply_fallback_supply(
        r_due,
        supply,
        due,
        resource_base_fields,
        resource_fields,
        shortages,
        prod_updates,
        touched_cols,
    )

    # SynchronizeWithRegions updates requests even between global markets.
    eligible = due
    if "activated" in countries:
        eligible = due & r_due["id"].is_in(
            countries.filter("activated")["id"].to_list()
        )
    r_due = automatic_orders(r_due, SP2_RESOURCE_PREFIXES, eligible)
    for p in SP2_RESOURCE_PREFIXES:
        for suffix in ("_export_order", "_import_order"):
            if (p + suffix) in resource_base_fields:
                touched_cols.add(p + suffix)
    countries = synchronize_output(countries, r_due, due_cids)
    write_cols = [c for c in resources.columns if c in touched_cols]
    if write_cols and r_due.height == len(due_row_idxs) and due_row_idxs:
        idx_s = pl.Series(due_row_idxs, dtype=pl.UInt32)
        r_out = resources.with_columns(
            [resources[c].scatter(idx_s, r_due[c]) for c in write_cols]
        )
    elif write_cols and not r_due.is_empty():
        r_out = resources.update(r_due.select("id", *write_cols), on="id")
    else:
        r_out = resources
    return r_out, territories, countries


def _run_country_resource_passes(
    state: GameState,
    resources: pl.DataFrame,
    territories: pl.DataFrame | None,
    countries: pl.DataFrame,
    sched_df: pl.DataFrame,
    national: pl.DataFrame | None,
    dt_days_by_cid: dict[int, float],
) -> tuple[pl.DataFrame, pl.DataFrame | None, pl.DataFrame]:
    """Dispatch full-SDK NumPy fast path or fallback Polars path for demand & production."""
    r_params, has_sdk_demand_inputs = _build_resource_params(
        countries, sched_df, national
    )
    due_cids = list(dt_days_by_cid)
    due_cid_set = set(due_cids)
    all_ids = cast(list[int], resources["id"].cast(pl.Int64).to_list())
    due_row_idxs = [idx for idx, cid in enumerate(all_ids) if cid in due_cid_set]
    resource_base_fields = set(resources.columns)
    all_full_sdk = has_sdk_demand_inputs and all(
        f"{p}{suf}" in resource_base_fields
        for p in SP2_RESOURCE_PREFIXES
        for suf in (
            "_export_desired",
            "_import_desired",
            "_taxes",
            "_gvt_ctrl",
            "_meet_consumption",
            "_export_order",
            "_import_order",
        )
    )
    if all_full_sdk:
        fast_result = _run_full_due_resource_pass_numpy(
            state, resources, territories, countries, r_params, due_row_idxs, all_ids
        )
        if fast_result is not None:
            return fast_result
    return _run_fallback_resource_pass(
        state,
        resources,
        territories,
        countries,
        r_params,
        due_row_idxs,
        all_ids,
        due_cids,
        has_sdk_demand_inputs,
    )


def _commit_country_iteration_metadata(
    countries: pl.DataFrame,
    national: pl.DataFrame | None,
    new_last_iter_by_cid: dict[int, float],
    dt_days_by_cid: dict[int, float],
) -> pl.DataFrame:
    """Apply regional totals, commit last_iteration, and refresh income tax."""
    countries = apply_regional_totals(countries, national)
    c_id_list = cast(list[int], countries["id"].cast(pl.Int64).to_list())
    c_pos = {cid: idx for idx, cid in enumerate(c_id_list)}
    li_idxs = [c_pos[cid] for cid in new_last_iter_by_cid if cid in c_pos]
    if li_idxs:
        li_vals = [new_last_iter_by_cid[c_id_list[i]] for i in li_idxs]
        countries = countries.with_columns(
            countries["last_iteration"]
            .cast(pl.Float64)
            .scatter(
                pl.Series(li_idxs, dtype=pl.UInt32),
                pl.Series(li_vals, dtype=pl.Float64),
            )
            .alias("last_iteration")
        )
    return refresh_income_tax(countries, pl.col("id").is_in(list(dt_days_by_cid)))
