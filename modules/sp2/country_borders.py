"""Land adjacency shared by foreign diplomacy and territorial reviews."""

from collections.abc import Iterable, Mapping
from typing import cast

import polars as pl


def land_borders(tables: Mapping[str, pl.DataFrame]) -> set[tuple[int, int]]:
    territories = tables.get("sp2_territories")
    if territories is None or not {"id", "country_id"} <= set(territories.columns):
        return set()
    owners = {
        rid: cid
        for rid, cid in cast(
            Iterable[tuple[int, int]],
            territories.select("id", "country_id").iter_rows(),
        )
        if rid and cid
    }
    neighbors = region_adjacency_map(tables) or {}
    return {
        (owners[a], owners[b])
        for a in neighbors
        if a in owners
        for b in neighbors[a]
        if b in owners and owners[a] != owners[b]
    }


def region_adjacency_map(
    tables: Mapping[str, pl.DataFrame],
) -> dict[int, set[int]] | None:
    """Build region_id -> adjacent region_ids lookup when region graph tables exist."""
    regions = tables.get("sp2_regions")
    adj = tables.get("sp2_region_adjacency")
    if (
        regions is None
        or adj is None
        or regions.is_empty()
        or adj.is_empty()
        or not {"id", "node_index"} <= set(regions.columns)
        or not {"source_id", "target_id"} <= set(adj.columns)
    ):
        return None
    node_to_region = {
        int(node): int(rid)
        for rid, node in cast(
            list[tuple[int, int]], regions.select("id", "node_index").iter_rows()
        )
    }
    neighbors: dict[int, set[int]] = {}
    for src, dst in cast(
        list[tuple[int, int]], adj.select("source_id", "target_id").iter_rows()
    ):
        r_src = node_to_region.get(int(src))
        r_dst = node_to_region.get(int(dst))
        if r_src is not None and r_dst is not None and r_src != r_dst:
            neighbors.setdefault(r_src, set()).add(r_dst)
            neighbors.setdefault(r_dst, set()).add(r_src)
    return neighbors
