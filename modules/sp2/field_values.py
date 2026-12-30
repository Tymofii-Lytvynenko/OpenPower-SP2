"""Observed values for the field planner and peace reviews."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
    UNIT_CATEGORY_NUCLEAR,
)

FIELD_CATEGORIES = (UNIT_CATEGORY_AIR, UNIT_CATEGORY_GROUND, UNIT_CATEGORY_INFANTRY)
_CATEGORIES = (*FIELD_CATEGORIES, UNIT_CATEGORY_NAVAL, UNIT_CATEGORY_NUCLEAR)


def valued_units(tables: Mapping[str, pl.DataFrame]) -> pl.DataFrame | None:
    """Missing prices, owners or type links must never simulate surrender."""
    units = tables.get("sp2_units")
    designs = tables.get("sp2_unit_designs")
    types = tables.get("sp2_unit_type_defs")
    if (
        units is None or not {"design_id", "owner_id", "qty"} <= set(units.columns)
        or designs is None or not {"design_id", "unit_type_id", "cost"} <= set(designs.columns)
        or types is None or not {"id", "category"} <= set(types.columns)
        or designs["design_id"].n_unique() != designs.height or types["id"].n_unique() != types.height
    ):
        return None
    keys = ["owner_id", "design_id", "qty"]
    if "group_id" in units:
        keys.append("group_id")
    linked = units.select(keys).join(
        designs.select("design_id", "unit_type_id", "cost"), on="design_id", how="left", maintain_order="left"
    ).join(
        types.select("id", "category"), left_on="unit_type_id", right_on="id", how="left", maintain_order="left"
    )
    valid = (
        (pl.col("owner_id") > 0) & (pl.col("qty") >= 0)
        & pl.col("category").is_in(_CATEGORIES)
        & (pl.col("cost") > 0) & pl.col("cost").is_finite()
    )
    if not linked.select(valid.fill_null(False).all()).item():
        return None
    # Use a fixed accumulation order even when the worker count changes.
    return linked.select(
        *keys, "unit_type_id", "category", value=pl.col("cost").cast(pl.Float64) * pl.col("qty")
    )
