"""Observed resource coverage shared by economic treaty decisions."""

import polars as pl
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_political_factors import find_resource_factor


def resource_factors(resources: pl.DataFrame | None, candidates: set[int]) -> dict[int, float]:
    """Score complete, unambiguous country ledgers using the political system's sector weights."""
    if not candidates or resources is None:
        return {}
    schema = resources.schema
    columns = [
        f"{prefix}_{suffix}"
        for suffix in ("export_desired", "import", "export", "import_desired")
        for prefix in SP2_RESOURCE_PREFIXES
    ]
    if (
        "id" not in schema or not schema["id"].is_integer()
        or not all(key in schema and schema[key].is_numeric() for key in columns)
    ):
        return {}
    # Missing observations cannot establish adequate supply. Restrict the numeric
    # pass to the requested countries and keep the sector order used by politics.
    ledger = resources.select("id", *columns).filter(
        pl.col("id").is_in(candidates), pl.col("id").is_unique(),
        pl.all_horizontal(pl.col(columns).is_finite() & (pl.col(columns) >= 0)),
    )
    size = len(SP2_RESOURCE_PREFIXES)
    scores: dict[int, float] = {}
    for cid, *v in ledger.iter_rows():
        scores[cid] = find_resource_factor(v[:size], v[size:2*size], v[2*size:3*size], v[3*size:])
    return scores
