"""Generated topology fixtures use no proprietary source material."""

import struct

import numpy as np
import pytest

from sp2_importer.map_assets import _pixels, _records, _ring
from sp2_importer.region_graph_parser import graph_tables, parse_region_graph


@pytest.mark.parametrize("extension", [b"", struct.pack("<ff", 3.5, 4.5)])
def test_complete_movement_graph(tmp_path, extension):
    path = tmp_path / "region.graph"
    source = (
        struct.pack("<II", 2, 3)
        + struct.pack("<IffIIf", 1, 20, 40, 1, 2, 1.5)
        + extension
        + struct.pack("<IffI", 0, 22, 40, 0)
        + struct.pack("<IffI", 1, 24, 40, 0)
    )
    path.write_bytes(source)
    graph = parse_region_graph(path)
    assert [n.node_id for n in graph.nodes] == [1, 0, 1]
    assert graph.node_count == 3
    assert graph.region_count == 2
    assert [(e.source_id, e.target_id, e.distance) for e in graph.edges] == [
        (0, 2, 1.5)
    ]
    assert parse_region_graph(path, include_edges=False).nodes == graph.nodes
    for malformed in (source[:-1], source + b"extra"):
        path.write_bytes(malformed)
        with pytest.raises(ValueError):
            parse_region_graph(path)


@pytest.mark.parametrize("offset,value", [(12, 181.0), (16, -91.0), (28, float("nan")), (28, 0.0)])
def test_land_projection_preserves_indices_and_validates_graph(tmp_path, offset, value):
    path = tmp_path / "region.graph"
    raw = bytearray(
        struct.pack("<II", 3, 3)
        + struct.pack("<IffIIfIf", 1, 0, 0, 2, 1, 1.0, 2, 2.0)
        + struct.pack("<IffIIf", 0, 1, 1, 1, 2, 1.0)
        + struct.pack("<IffI", 2, 2, 2, 0)
    )
    path.write_bytes(raw)
    graph = parse_region_graph(path)
    nodes, edges = graph_tables(graph)
    filtered, land = graph_tables(graph, overland_only=True)
    assert nodes.equals(filtered) and nodes["node_index"].to_list() == [0, 1, 2]
    assert edges.height == 3
    assert land.select("source_id", "target_id", "distance").rows() == [(0, 2, 2.0)]
    empty_nodes, empty_edges = graph_tables(None)
    assert empty_nodes.schema == nodes.schema and empty_edges.schema == land.schema
    struct.pack_into("<f", raw, offset, value)
    path.write_bytes(raw)
    with pytest.raises(ValueError):
        parse_region_graph(path, include_edges=False)


def test_projection_corners_and_invalid_positions():
    points = np.array([[-180, 90], [0, 0], [180, -90]])
    assert _pixels(points, 360, 180).tolist() == [[0, 0], [180, 90], [359, 179]]
    with pytest.raises(ValueError):
        _pixels(np.array([[185, 90]]), 360, 180)


def test_shared_edges_reverse_direction_and_validate_closure():
    polygon = (1, 1, 0, 0, 0, 0, 0, 2, 1, 2)

    def edge(start, end, left, right, *xy):
        coords = np.array(xy, dtype="<f4").view("<i4")
        return (0, 0, 0, 0, 0, start, end, left, right, len(coords) // 2, *coords)

    edges = {1: edge(1, 2, 0, 1, 0, 0, 1, 0), 2: edge(1, 2, 1, 0, 0, 0, 1, 1, 1, 0)}
    assert _ring(polygon, edges).tolist() == [[0, 0], [1, 0], [1, 0], [1, 1], [0, 0]]
    edges[2] = edge(3, 2, 1, 0, 0, 0, 1, 1, 1, 0)
    with pytest.raises(ValueError, match="Unclosed"):
        _ring(polygon, edges)


def test_bad_admin_index():
    with pytest.raises(ValueError, match="record ID"):
        _records(struct.pack("<I", 2), struct.pack("<I", 0))
