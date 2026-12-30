"""Camera requests for selected territories and inspected countries."""

from collections.abc import Iterator
from typing import cast

import polars as pl
from sp2.capital_location import capital_position
from sp2.map_text import tr
from src.shared.ui_sdk import Frame, Snapshot


def focus_location(
    state: Snapshot,
    frame: Frame,
    *,
    region: int | None = None,
    country: int | None = None,
) -> None:
    point = map_point(state, region=region, country=country)
    if point is not None:
        frame.focus_point(*point)


def country_focus_point(
    state: Snapshot, country_tag: str
) -> tuple[float, float] | None:
    """Resolve a country tag to normalized (x, y) map coordinates, preferring its capital."""
    if not country_tag.isdecimal():
        return None
    cid = int(country_tag)
    if cid <= 0:
        return None
    countries = state.tables.get("sp2_countries")
    if countries is not None and {"id", "capital_id"}.issubset(countries.columns):
        rows = countries.filter(pl.col("id") == cid).select("capital_id")
        if rows.height != 1:
            return None
        geo = capital_position(state.tables, cast(int | None, rows.item()))
        if geo is not None:
            lon, lat = geo
            return (lon + 180.0) / 360.0, (90.0 - lat) / 180.0
    return map_point(state, country=cid)


def map_point(
    state: Snapshot,
    *,
    region: int | None = None,
    country: int | None = None,
) -> tuple[float, float] | None:
    points = state.tables.get("sp2_regions")
    if points is None or not {"id", "longitude", "latitude"} <= set(points.columns):
        return None
    if region is not None:
        points = points.filter(pl.col("id") == region)
    elif country is not None:
        territories = state.tables.get("sp2_territories")
        if territories is None or not {"country_id", "id"} <= set(territories.columns):
            return None
        owned = territories.filter(pl.col("country_id") == country)
        points = points.join(owned.select("id"), on="id", how="semi")
    else:
        return None
    coordinates = cast(
        Iterator[tuple[float | None, float | None]],
        points.select("longitude", "latitude").iter_rows(),
    )
    for lon, lat in coordinates:
        if (
            isinstance(lon, (float, int))
            and isinstance(lat, (float, int))
            and -180 <= lon <= 180
            and -90 <= lat <= 90
        ):
            return (lon + 180.0) / 360.0, (90.0 - lat) / 180.0
    return None


def navigation_menu(state: Snapshot, frame: Frame, region: int | None) -> None:
    """Move only the camera, preserving inspection and command ownership."""
    if region:
        point = map_point(state, region=region)
        if point is not None and frame.ui.menu_item(
            tr(frame, "Center on territory"), test_id="map.center.region"
        ):
            frame.focus_point(*point)
    player = state.globals.get("sp2_player_country_id")
    if type(player) is int and player > 0:
        home = country_focus_point(state, str(player))
        if home is not None and frame.ui.menu_item(
            tr(frame, "Center on home country"), test_id="map.center.home"
        ):
            frame.focus_point(*home)
