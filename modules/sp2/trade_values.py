"""Regional trade values shared by the server and read-only offer display."""

import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES

# SDK sp2_constants.h:854 and GDataAccessLayerServer::RegionValue.
REGION_MULTIPLIER = 1000.0


def priced_regions(regions: pl.DataFrame) -> pl.DataFrame:
    """Keep missing prices distinct from a measured zero-output region."""
    if regions.schema.get("resource_production") != pl.List(pl.Float64):
        return regions.select("id", "country_id", pl.lit(None, dtype=pl.Float64).alias("price"))
    goods = pl.col("resource_production")
    valid = (
        (goods.list.len() == len(SP2_RESOURCE_PREFIXES))
        & goods.list.eval((pl.element().is_finite() & (pl.element() >= 0)).fill_null(False)).list.all()
    )
    price = goods.list.sum() * REGION_MULTIPLIER
    return regions.select("id", "country_id", pl.when(valid & price.is_finite()).then(price).alias("price"))
