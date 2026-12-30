"""Compare grant estimates only where a saved IMF line excludes treaty aid.

The captures show end-of-period receipts. They cannot identify the exact
demand, prior aid or relations at an earlier distribution boundary.
"""

from pathlib import Path

import polars as pl
from sp2.systems.sp2_diplomacy import TREATY_ECONOMIC_AID, compute_overall_relations
from sp2.systems.sp2_imf_system import allocate_imf
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation


def _historical(countries: pl.DataFrame, pool: float) -> list[float]:
    """Reconstruct the former cached deficit policy with the same annual pool."""
    need = (countries["budget_expenses"] - countries["budget_revenues"]).clip(lower_bound=0.0)
    scores = (countries["overall_diplomatic_relations"] + 100.0).clip(lower_bound=0.0)
    total = need.sum()
    eligible = scores.filter(need > 0).sum()
    if not total:
        return [0.0] * countries.height
    return [
        min(amount, pool * 0.5 * (amount / total + (weight / eligible if eligible else 0.0)))
        for amount, weight in zip(need, scores, strict=True)
    ]


def observe(path: Path) -> pl.DataFrame:
    state = world(path)
    countries = state.tables["sp2_countries"].filter(pl.col("activated")).sort("id")
    ids = countries["id"].to_list()
    scores = compute_overall_relations(state.tables["sp2_relations"], ids)
    countries = countries.with_columns(pl.Series("overall_diplomatic_relations", [scores[cid] for cid in ids]))
    treaties = state.tables["sp2_treaties"]
    recipients = treaties.filter(
        pl.col("is_active"), pl.col("treaty_type") == TREATY_ECONOMIC_AID
    )["side_b_active"].explode().drop_nulls().unique().to_list()
    # All countries compete for the same pool. Exclude recipients only after allocation.
    pool, grants = allocate_imf(countries)
    return countries.select(
        "id", "budget_revenues", "budget_expenses",
        pl.lit(state.globals["sp2_relation_epoch"]).alias("day"),
        (~pl.col("id").is_in(recipients)).alias("eligible_for_comparison"),
        pl.col("budget_revenue_imf").alias("observed"),
        pl.Series("cached", _historical(countries, pool)),
        pl.Series("live", grants),
    )


def comparison(frame: pl.DataFrame) -> pl.DataFrame:
    expressions = [pl.len().alias("pairs"), (pl.col("observed") > 0).sum().alias("positive")]
    for name in ("cached", "live"):
        matches = (pl.col("observed") > 0) == (pl.col(name) > 0)
        expressions.extend([
            matches.sum().alias(name + "_matches"),
            (pl.col(name) - pl.col("observed")).abs().sum().alias(name + "_absolute_error"),
        ])
    sample = frame.filter(pl.col("eligible_for_comparison"))
    print(sample.group_by("day").agg(*expressions).sort("day"))
    return sample.select(*expressions)


if __name__ == "__main__":
    folder = discover_sp2_installation().mod_dir / "save"
    observations = pl.concat([observe(path) for path in sorted(folder.glob("usa_day*.gss"))])
    by_country = observations.group_by("id").agg(
        pl.col("budget_revenues").n_unique(), pl.col("budget_expenses").n_unique()
    )
    print("Unchanged historical totals", by_country.filter(
        pl.col("budget_revenues") == 1, pl.col("budget_expenses") == 1
    ).height, "of", by_country.height)
    print(comparison(observations).row(0, named=True))
