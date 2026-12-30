"""Immediate transfer from the permanent reserve to the strategic inventory."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import Point
from sp2.systems.roster_costs import roster_before, sync_upkeep
from sp2.systems.sp2_disband import disband, disband_blocker
from sp2.systems.unit_ids import highest_live_id, next_unit_id, remember_unit_ids
from src.shared.state import GameState

_FIELDS = {
    "missile_id": pl.Int64, "design_id": pl.Int64, "country_id": pl.Int64, "quantity": pl.Int64,
    "from_sub": pl.Boolean, "sub_id": pl.Int64,
}


def inventory_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, unit_id: int, quantity: int,
) -> str | None:
    roster = tables.get("sp2_missiles")
    if roster is None or not _FIELDS.items() <= roster.schema.items():
        return "Strategic inventory unavailable"
    ids = roster["missile_id"]
    if (
        ids.null_count() or ids.n_unique() != roster.height
        or (ids <= 0).any() or highest_live_id(tables) + quantity >= 2**63 - 1
    ):
        return "Invalid strategic inventory IDs"
    # A corrupt or oversized reserve must not expand a single request
    # into billions of rows. The SDK allocates one record per item.
    if quantity > 1_000_000:
        return "Strategic reserve exceeds the deployment capacity"
    return disband_blocker(tables, actor, unit_id)


def transfer_to_inventory(
    state: GameState, actor: int, unit_id: int, region: int, point: Point,
) -> str | None:
    """SDK 1.5.7 DeployMissileFromUnitGroup, within the military transaction."""
    tables = state.tables
    roster = tables["sp2_missiles"]
    design, quantity = tables["sp2_units"].filter(pl.col("unit_id") == unit_id).select("design_id", "qty").row(0)
    first = next_unit_id(state)
    if first + quantity >= 2**63:
        return "Strategic inventory IDs exhausted"
    additions = pl.DataFrame({
        "missile_id": pl.int_range(first, first + quantity, eager=True),
    }).with_columns(
        design_id=pl.lit(design, dtype=pl.Int64),
        country_id=pl.lit(actor, dtype=pl.Int64),
        quantity=pl.lit(1, dtype=pl.Int64),
        from_sub=pl.lit(False),
        sub_id=pl.lit(0, dtype=pl.Int64),
        region_id=pl.lit(region, dtype=pl.Int64),
        longitude=pl.lit(point[0], dtype=pl.Float64),
        latitude=pl.lit(point[1], dtype=pl.Float64),
    )
    # Imported records lack verified positions. Extend them with nulls,
    # keeping all existing IDs, carrier links and quantities untouched.
    inventory = pl.concat([roster, additions], how="diagonal")
    before = roster_before(state)
    if error := disband(state, actor, unit_id):
        return error
    state.update_table("sp2_missiles", inventory)
    remember_unit_ids(state)
    sync_upkeep(state, before, {actor}, to_strategic_inventory=True)
    return None
