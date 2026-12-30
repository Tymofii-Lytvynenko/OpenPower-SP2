"""Vectorized Polars regional demographics system driven by SP2SchedulerSystem.

Verified against SDK 1.5.7 Server/Source/sp2_world_behavior.cpp (Iterate_Population L183-255):
- Cohort-weighted mortality: 65+ at 5.0x death_rate, 15-65 at 1.5x death_rate, residual on <15.
- Cohort aging: 1/15 of <15 transitions to 15-65; 1/50 of 15-65 transitions to 65+.
- The saved recruitment allowance follows each region's working-age change before migration.
- Consumes immigration_level and emigration_level produced by SP2MigrationSystem.
- Updates ONLY scheduler-selected countries using each country's own last_iteration timestamp.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

import polars as pl
from sp2.country_indicators import country_flag
from sp2.regional_population import update_groups
from sp2.systems.sp2_manpower import apply_reserve_changes, eligible_change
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


def _build_demographic_rates(
    countries: pl.DataFrame, scheduled: list[tuple[int, float]]
) -> tuple[pl.DataFrame, dict[int, float], int]:
    last_iter_map: dict[int, float] = {}
    if "last_iteration" in countries:
        last_iter_map = dict(
            zip(
                countries["id"].cast(pl.Int64).to_list(),
                countries["last_iteration"].cast(pl.Float64).fill_null(0.0).to_list(),
                strict=True,
            )
        )
    elapsed_years_by_cid: dict[int, float] = {}
    new_last_iter_by_cid: dict[int, float] = {}
    for cid, iter_time in scheduled:
        prev = new_last_iter_by_cid.get(cid, last_iter_map.get(cid, 0.0))
        dt_days = max(0.0, float(iter_time) - float(prev))
        elapsed_years_by_cid[cid] = elapsed_years_by_cid.get(cid, 0.0) + (
            dt_days / DAYS_PER_YEAR
        )
        new_last_iter_by_cid[cid] = float(iter_time)

    sched_df = pl.DataFrame(
        {
            "_c_id": list(elapsed_years_by_cid.keys()),
            "_freq": list(elapsed_years_by_cid.values()),
            "_new_last_iter": [new_last_iter_by_cid[c] for c in elapsed_years_by_cid],
        }
    )
    immig_col = (
        pl.col("immigration_level").cast(pl.Float64).fill_null(0.0)
        if "immigration_level" in countries.columns
        else pl.lit(0.0)
    )
    emig_col = (
        pl.col("emigration_level").cast(pl.Float64).fill_null(0.0)
        if "emigration_level" in countries.columns
        else pl.lit(0.0)
    )
    rates = countries.select(
        [
            pl.col("id").cast(pl.Int64).alias("_c_id"),
            pl.col("birth_rate").cast(pl.Float64).fill_null(0.0).alias("_birth"),
            pl.col("death_rate").cast(pl.Float64).fill_null(0.0).alias("_death"),
            pl.when(country_flag(countries, "immigration_closed"))
            .then(0.0)
            .otherwise(immig_col)
            .alias("_immig"),
            pl.when(country_flag(countries, "emigration_closed"))
            .then(0.0)
            .otherwise(emig_col)
            .alias("_emig"),
        ]
    ).join(sched_df, on="_c_id", how="inner")
    return rates, elapsed_years_by_cid, len(scheduled)


def _compute_due_cohorts(
    territories: pl.DataFrame, rates: pl.DataFrame, *, use_subset: bool
) -> pl.DataFrame:
    if use_subset:
        demo_cols = [
            "_row_idx",
            "id",
            "country_id",
            "population_15",
            "population_15_65",
            "population_65",
            *(
                c
                for c in (
                    "resource_production",
                    "religion_ids",
                    "religion_populations",
                    "language_ids",
                    "language_populations",
                )
                if c in territories.columns
            ),
        ]
        base_lf = (
            territories.with_row_index("_row_idx")
            .select(demo_cols)
            .lazy()
            .with_columns(pl.col("country_id").cast(pl.Int64).alias("_c_id"))
            .join(rates.lazy(), on="_c_id", how="inner")
        )
    else:
        base_lf = (
            territories.lazy()
            .with_columns(pl.col("country_id").cast(pl.Int64).alias("_c_id"))
            .join(rates.lazy(), on="_c_id", how="left")
        )

    joined_lf = (
        base_lf.with_columns(
            [
                pl.col("_freq").fill_null(0.0),
                pl.col("_birth").fill_null(0.0),
                pl.col("_death").fill_null(0.0),
                pl.col("_immig").fill_null(0.0),
                pl.col("_emig").fill_null(0.0),
                pl.col("population_15").cast(pl.Float64).fill_null(0.0).alias("_p15"),
                pl.col("population_15_65")
                .cast(pl.Float64)
                .fill_null(0.0)
                .alias("_p1565"),
                pl.col("population_65").cast(pl.Float64).fill_null(0.0).alias("_p65"),
            ]
        )
        .with_columns(
            (pl.col("_p15") + pl.col("_p1565") + pl.col("_p65")).alias("_tot")
        )
        .with_columns(
            [
                (pl.col("_freq") * pl.col("_tot") * pl.col("_birth"))
                .floor()
                .alias("_babies"),
                (pl.col("_freq") * pl.col("_tot") * pl.col("_death"))
                .floor()
                .alias("_tot_deaths"),
                (pl.col("_freq") * pl.col("_p15") / 15.0).floor().alias("_age_to_1565"),
                (pl.col("_freq") * pl.col("_p1565") / 50.0).floor().alias("_age_to_65"),
            ]
        )
        .with_columns(
            pl.min_horizontal(
                pl.col("_p65"),
                pl.col("_tot_deaths"),
                (pl.col("_freq") * pl.col("_p65") * pl.col("_death") * 5.0).floor(),
            ).alias("_d65")
        )
        .with_columns(
            pl.min_horizontal(
                pl.col("_p1565"),
                (pl.col("_tot_deaths") - pl.col("_d65")).clip(lower_bound=0.0),
                (pl.col("_freq") * pl.col("_p1565") * pl.col("_death") * 1.5).floor(),
            ).alias("_d1565")
        )
        .with_columns(
            (pl.col("_tot_deaths") - pl.col("_d65") - pl.col("_d1565"))
            .clip(lower_bound=0.0)
            .alias("_d15")
        )
        .with_columns(
            [
                (
                    pl.col("_p15")
                    - pl.col("_age_to_1565")
                    + pl.col("_babies")
                    - pl.col("_d15")
                )
                .clip(lower_bound=0.0)
                .alias("_post15"),
                (
                    pl.col("_p1565")
                    + pl.col("_age_to_1565")
                    - pl.col("_age_to_65")
                    - pl.col("_d1565")
                )
                .clip(lower_bound=0.0)
                .alias("_post1565"),
                (pl.col("_p65") + pl.col("_age_to_65") - pl.col("_d65"))
                .clip(lower_bound=0.0)
                .alias("_post65"),
            ]
        )
        .with_columns(
            [
                pl.when(pl.col("_freq") > 0.0)
                .then(
                    (
                        pl.col("_post15")
                        + (
                            pl.col("_post15") * pl.col("_immig") * pl.col("_freq")
                        ).floor()
                        - (
                            pl.col("_post15") * pl.col("_emig") * pl.col("_freq")
                        ).floor()
                    )
                    .clip(lower_bound=0.0)
                    .cast(pl.Int64)
                )
                .otherwise(pl.col("population_15").cast(pl.Int64))
                .alias("population_15"),
                pl.when(pl.col("_freq") > 0.0)
                .then(
                    (
                        pl.col("_post1565")
                        + (
                            pl.col("_post1565") * pl.col("_immig") * pl.col("_freq")
                        ).floor()
                        - (
                            pl.col("_post1565") * pl.col("_emig") * pl.col("_freq")
                        ).floor()
                    )
                    .clip(lower_bound=0.0)
                    .cast(pl.Int64)
                )
                .otherwise(pl.col("population_15_65").cast(pl.Int64))
                .alias("population_15_65"),
                pl.when(pl.col("_freq") > 0.0)
                .then(
                    (
                        pl.col("_post65")
                        + (
                            pl.col("_post65") * pl.col("_immig") * pl.col("_freq")
                        ).floor()
                        - (
                            pl.col("_post65") * pl.col("_emig") * pl.col("_freq")
                        ).floor()
                    )
                    .clip(lower_bound=0.0)
                    .cast(pl.Int64)
                )
                .otherwise(pl.col("population_65").cast(pl.Int64))
                .alias("population_65"),
            ]
        )
    )
    if "resource_production" in territories:
        # SDK sp2_world_behavior.cpp:1651–1664 applies local losses before
        # tourism. Growth in a different region cannot compensate for them.
        old = pl.col("_tot")
        new = (
            pl.col("population_15")
            + pl.col("population_15_65")
            + pl.col("population_65")
        )
        ratio = (
            pl.when(old > 0)
            .then(
                pl.lit(1.0, pl.Float32)
                + (new - old).cast(pl.Float32) / old.cast(pl.Float32)
            )
            .otherwise(pl.lit(0.0, pl.Float32))
        )
        joined_lf = joined_lf.with_columns(
            ((pl.col("_freq") > 0) & (ratio < 1)).alias("_prod_scaled"),
            pl.when((pl.col("_freq") > 0) & (ratio < 1))
            .then(pl.col("resource_production") * ratio.cast(pl.Float64))
            .otherwise(pl.col("resource_production"))
            .alias("resource_production"),
        )
    return joined_lf.collect()


def _merge_due_territories(
    territories: pl.DataFrame,
    joined: pl.DataFrame,
    before_rel_ids: pl.Series | None,
    before_lang_ids: pl.Series | None,
    *,
    use_subset: bool,
) -> pl.DataFrame:
    if not use_subset:
        drop_tmp = [
            "_c_id",
            "_freq",
            "_birth",
            "_death",
            "_immig",
            "_emig",
            "_new_last_iter",
            "_p15",
            "_p1565",
            "_p65",
            "_tot",
            "_babies",
            "_tot_deaths",
            "_age_to_1565",
            "_age_to_65",
            "_d65",
            "_d1565",
            "_d15",
            "_post15",
            "_post1565",
            "_post65",
        ]
        if "_prod_scaled" in joined.columns:
            drop_tmp.append("_prod_scaled")
        return joined.drop(drop_tmp)
    if joined.is_empty():
        return territories
    r_idx = joined["_row_idx"].cast(pl.UInt32)
    updated = territories.with_columns(
        [
            territories[c].cast(pl.Int64).scatter(r_idx, joined[c]).alias(c)
            for c in ("population_15", "population_15_65", "population_65")
        ]
    )
    list_patch_cols: list[str] = []
    if "_prod_scaled" in joined.columns and bool(joined["_prod_scaled"].any()):
        list_patch_cols.append("resource_production")
    for pop_col, id_col, before in (
        ("religion_populations", "religion_ids", before_rel_ids),
        ("language_populations", "language_ids", before_lang_ids),
    ):
        if pop_col in territories.columns:
            list_patch_cols.append(pop_col)
            if before is not None and not joined[id_col].equals(before):
                list_patch_cols.append(id_col)
    if list_patch_cols:
        return updated.update(joined.select("id", *list_patch_cols), on="id")
    return updated


class SP2DemographicsSystem(ISystem, ICheckpointedSystem):
    """Advances SP2 regional population cohorts with SDK mortality, aging, and migration."""

    access = SystemAccess(
        reads=frozenset({"sp2_countries", "sp2_territories"}),
        writes=frozenset({"sp2_territories", "sp2_countries"}),
        handles=frozenset(),
        phase=SystemPhase.POPULATION,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "total_country_iterations": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self) -> None:
        self.total_country_iterations: int = 0

    @property
    def id(self) -> str:
        return "sp2.demographics"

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
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        return export_declared_checkpoint_state(self)

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.total_country_iterations = int(
            data.get("total_country_iterations", 0) or 0
        )

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        scheduled: list[tuple[int, float]] = list(
            state.globals.get("sp2_scheduled_countries", ())
        )
        if not scheduled:
            return
        territories = state.tables.get("sp2_territories")
        countries = state.tables.get("sp2_countries")
        if (
            territories is None
            or territories.is_empty()
            or countries is None
            or countries.is_empty()
        ):
            return
        required_t = {
            "country_id",
            "population_15",
            "population_15_65",
            "population_65",
        }
        required_c = {"id", "birth_rate", "death_rate"}
        if not required_t.issubset(territories.columns) or not required_c.issubset(
            countries.columns
        ):
            return

        rates, elapsed_years_by_cid, count = _build_demographic_rates(
            countries, scheduled
        )
        self.total_country_iterations += count
        use_subset = "id" in territories.columns
        joined = _compute_due_cohorts(territories, rates, use_subset=use_subset)
        before_rel_ids = (
            joined["religion_ids"]
            if (use_subset and "religion_ids" in joined.columns)
            else None
        )
        before_lang_ids = (
            joined["language_ids"]
            if (use_subset and "language_ids" in joined.columns)
            else None
        )
        synchronized, joined = update_groups(
            countries, joined, elapsed_years_by_cid, migration=True
        )
        # SDK sp2_world_behavior.cpp:253–255 uses the pre-migration flows.
        aging = pl.col("_age_to_1565") - pl.col("_d1565") - pl.col("_age_to_65")
        synchronized = apply_reserve_changes(
            synchronized, joined, eligible_change(aging)
        )
        if synchronized is not countries:
            state.update_table("sp2_countries", synchronized)
        updated_territories = _merge_due_territories(
            territories, joined, before_rel_ids, before_lang_ids, use_subset=use_subset
        )
        # Do NOT update country.last_iteration here: SP2CountryEconomySystem commits
        # last_iteration after all CountryIterate passes consume the same elapsed interval.
        state.update_table("sp2_territories", updated_territories)
