"""Movement graph decoding for compact archive and extended loose records."""

from __future__ import annotations

import struct
from dataclasses import dataclass
from math import isfinite
from pathlib import Path

import polars as pl


@dataclass(frozen=True, slots=True)
class RegionGraphNode:
    node_id: int
    longitude: float
    latitude: float
    neighbor_count: int


@dataclass(frozen=True, slots=True)
class RegionGraphEdge:
    source_id: int
    target_id: int
    distance: float
    flags: int
    weight: float


@dataclass(frozen=True, slots=True)
class RegionGraph:
    region_count: int
    node_count: int
    nodes: tuple[RegionGraphNode, ...]
    edges: tuple[RegionGraphEdge, ...]


def graph_tables(
    graph: RegionGraph | None, *, overland_only: bool = False
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Preserve vertex IDs even when only land connections are needed in play."""
    nodes = graph.nodes if graph else ()
    edges = graph.edges if graph else ()
    if overland_only:
        edges = tuple(
            e for e in edges if nodes[e.source_id].node_id and nodes[e.target_id].node_id
        )
    vertices = pl.DataFrame(
        {
            "node_index": pl.Series(range(len(nodes)), dtype=pl.Int64),
            "id": pl.Series([n.node_id for n in nodes], dtype=pl.Int64),
            "longitude": pl.Series([n.longitude for n in nodes], dtype=pl.Float64),
            "latitude": pl.Series([n.latitude for n in nodes], dtype=pl.Float64),
            "neighbor_count": pl.Series([n.neighbor_count for n in nodes], dtype=pl.Int64),
        }
    )
    connections = pl.DataFrame(
        {
            "source_id": pl.Series([e.source_id for e in edges], dtype=pl.Int64),
            "target_id": pl.Series([e.target_id for e in edges], dtype=pl.Int64),
            "distance": pl.Series([e.distance for e in edges], dtype=pl.Float64),
            "flags": pl.Series([e.flags for e in edges], dtype=pl.Int64),
            "weight": pl.Series([e.weight for e in edges], dtype=pl.Float64),
        }
    )
    return vertices, connections


def _decode(raw: bytes, stride: int, include_edges: bool) -> RegionGraph:
    # SDK Server/Source/sp2_unit_mover.cpp reads a region count followed by
    # a *vertex* count. Iterating only region_count dropped the final 362 IDs.
    regions, count = struct.unpack_from("<II", raw)
    pos = 8
    nodes = []
    edges = []
    for index in range(count):
        region, lon, lat, size = struct.unpack_from("<IffI", raw, pos)
        pos += 16
        end = pos + size * stride
        if end > len(raw) or region >= regions or not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise ValueError("Invalid movement vertex")
        nodes.append(RegionGraphNode(region, lon, lat, size))
        for offset in range(pos, end, stride):
            target, distance = struct.unpack_from("<If", raw, offset)
            if target >= count or not isfinite(distance) or distance <= 0:
                raise ValueError("Invalid movement vertex reference")
            if include_edges:
                # Preserve the existing parquet schema. flags stores the raw
                # bits of the extended ascent float, weight the descent float.
                flags, weight = (
                    struct.unpack_from("<If", raw, offset + 8)
                    if stride == 16
                    else (0, 0.0)
                )
                edges.append(RegionGraphEdge(index, target, distance, flags, weight))
        pos = end
    if pos != len(raw):
        raise ValueError("Trailing graph records")
    return RegionGraph(regions, count, tuple(nodes), tuple(edges))


def parse_region_graph(path: Path, *, include_edges: bool = True) -> RegionGraph:
    raw = path.read_bytes()
    # Unversioned loose data uses GRegionEdgeExtended. Archives still use
    # SRegionEdge. Accept either only when the complete graph validates.
    try:
        return _decode(raw, 16, include_edges)
    except (ValueError, struct.error):
        try:
            return _decode(raw, 8, include_edges)
        except (ValueError, struct.error) as exc:
            raise ValueError(f"Invalid region graph: {path}") from exc
