"""Read capital coordinates without loading domestic command handlers."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import first_vertex, position

REGION_CAPITAL = 1 << 31


def capital_position(
    tables: Mapping[str, pl.DataFrame], capital: int | None,
) -> tuple[float, float] | None:
    """Resolve a city or regional capital without substituting another location."""
    if type(capital) is not int or capital <= 0 or capital == REGION_CAPITAL:
        return None
    regional = bool(capital & REGION_CAPITAL)
    places = tables.get("sp2_regions" if regional else "sp2_cities")
    if places is None or not {"id", "longitude", "latitude"} <= set(places.columns):
        return None
    place = capital ^ REGION_CAPITAL if regional else capital
    # A region may span several movement vertices. Only older snapshots
    # without vertex indices require a single unambiguous coordinate.
    if regional and "node_index" in places:
        return first_vertex(places, place)
    point = places.filter(pl.col("id") == place)
    return position(point.row(0, named=True)) if point.height == 1 else None
