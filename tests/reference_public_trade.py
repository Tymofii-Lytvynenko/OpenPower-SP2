"""Compare public order structure in local v7 saves without advancing a world."""

from pathlib import Path

import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation


def observation(path: Path) -> tuple[float, int, int, int, int, int, int]:
    state = world(path)
    countries = state.tables["sp2_countries"]
    active = countries.filter(pl.col("activated") & (pl.col("id") != 184))
    ledger = state.tables["sp2_country_resources"].join(active.select("id"), on="id", how="semi")
    # Compare only ownership and orders as saved. Output and demand may
    # already have changed between clearing and capture.
    sectors = pl.concat([
        ledger.select(
            "id",
            pl.lit(rank).alias("rank"),
            pl.col(key + "_gvt_ctrl").alias("public"),
            pl.col(key + "_meet_consumption").alias("automatic"),
            pl.col(key + "_import_order").alias("buy"),
            pl.col(key + "_export_order").alias("sell"),
            (pl.col(key + "_import_desired") - pl.col(key + "_export_desired")).alias("gap"),
        )
        for rank, key in enumerate(SP2_RESOURCE_PREFIXES)
    ]).filter("public").sort("id", "rank")
    epsilon = 0.01
    unmet = pl.col("gap") - pl.col("buy") > epsilon
    later_purchase = (pl.col("buy") > epsilon) & unmet.shift(1, fill_value=False).cum_max().over("id")
    expected = (-pl.col("gap")).clip(lower_bound=0)
    return (
        state.globals["sp2_relation_epoch"],
        sectors["id"].n_unique(),
        sectors.height,
        sectors["automatic"].sum(),
        sectors.filter((pl.col("sell") > epsilon) & (pl.col("buy") > epsilon)).height,
        sectors.filter((pl.col("sell") - expected).abs() <= epsilon).height,
        sectors.filter(later_purchase)["id"].n_unique(),
    )


if __name__ == "__main__":
    folder = discover_sp2_installation().mod_dir / "save"
    samples = sorted(observation(path) for path in folder.glob("usa_day*.gss"))
    if not samples:
        raise FileNotFoundError("No local usa_day captures")
    print("day countries sectors automatic both_directions matching_exports purchase_after_gap")
    for day, *counts in samples:
        print(round(day, 3), *counts)
