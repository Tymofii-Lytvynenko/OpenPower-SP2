"""Convert a local SP2 installation to lossless engine map assets.

The administration topology is indexed by one-based IDs. The movement graph
provides routes. The client selection masks omit administrative areas.
"""

from __future__ import annotations

import hashlib
import io
import json
import struct
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from PIL import Image

from sp2_importer.combat_data_parser import extract_file_from_glm
from sp2_importer.discovery import SP2Installation, discover_sp2_installation

_WIDTH, _HEIGHT = 8192, 4096
_EARTH = "./data/textures/earth/color/"
# SDK sp2_unit_mover.cpp excludes Antarctica from the ownership domain.
_ANTARCTICA = 111


def _records(data: bytes, offsets: bytes) -> dict[int, tuple[int, ...]]:
    starts = [n for (n,) in struct.iter_unpack("<I", offsets)]
    if not starts or starts[0] != 0:
        raise ValueError("Missing initial admin record")
    records = {}
    for index, (start, stop) in enumerate(
        zip(starts, [*starts[1:], len(data)], strict=True), 1
    ):
        if stop <= start or stop > len(data) or (stop - start) % 4:
            raise ValueError("Invalid admin record bounds")
        record = struct.unpack_from(f"<{(stop - start) // 4}i", data, start)
        if record[0] != index:
            raise ValueError("Admin index and record ID disagree")
        records[index] = record
    return records


def _members(record, count_field):
    members = record[count_field + 1 :]
    if len(members) != record[count_field]:
        raise ValueError("Incorrect number of topology members")
    return members


def _ring(polygon, edges):
    parts = []
    previous = first = None
    for edge_id in _members(polygon, 7):
        edge = edges[edge_id]
        points = np.asarray(_members_xy(edge), dtype="<i4").view("<f4").reshape(-1, 2)
        start, end = edge[5:7]
        # Adjacent polygons share an edge with opposite winding.
        if edge[7] == polygon[0]:
            points = points[::-1]
            start, end = end, start
        elif edge[8] != polygon[0]:
            raise ValueError("Edge does not belong to polygon")
        if previous is not None and start != previous:
            raise ValueError("Disconnected polygon")
        if first is None:
            first = start
        previous = end
        parts.append(points)
    if not parts or previous != first:
        raise ValueError("Unclosed polygon")
    return np.concatenate(parts)


def _members_xy(edge):
    if edge[9] < 2 or len(edge) != 10 + 2 * edge[9]:
        raise ValueError("Invalid geographic point count")
    return edge[10:]


def _pixels(points, width, height):
    extent = np.array([180.0, 90.0])
    if not np.all(np.abs(points) <= extent + 0.001):
        raise ValueError("Invalid geographic coordinates")
    size = np.array([width, height])
    xy = (points / extent * [1, -1] + 1) * size / 2
    return np.clip(np.floor(xy), 0, size - 1).astype(np.int32)


def _raster(files, width, height):
    def read(stem):
        return _records(files[stem + ".dat"], files[stem + ".idx"])

    edges, polygons, faces, regions = map(
        read, ("edges", "polygons", "faces", "multifaces")
    )
    rings = {
        key: _pixels(_ring(p, edges), width, height) for key, p in polygons.items()
    }
    surfaces = []
    for region_id, region in regions.items():
        if region_id == _ANTARCTICA:
            continue
        for face_id in _members(region, 5):
            face = faces[face_id]
            if face[1] != region_id or polygons[face[2]][1] != face_id:
                raise ValueError("Invalid administrative face ownership")
            contours = [rings[face[2]], *(rings[h] for h in _members(face, 3))]
            surfaces.append((cv2.contourArea(contours[0]), region_id, contours))
    raster = np.zeros((height, width), np.uint16)
    # Resolve shared boundary pixels in favor of smaller islands and enclaves.
    for _, region_id, contours in sorted(surfaces, key=lambda item: -item[0]):
        cv2.fillPoly(raster, contours, region_id)
    ids = np.flatnonzero(np.bincount(raster.ravel())).tolist()
    if set(ids) != {0} | (regions.keys() - {_ANTARCTICA}):
        raise ValueError(
            f"Lost administrative IDs: {regions.keys() - set(ids) - {_ANTARCTICA}}"
        )
    return raster, ids[1:]


def _sources(installation):
    admin = installation.mod_dir / "map" / "admin"
    for stem in ("edges", "polygons", "faces", "multifaces"):
        for ext in ("idx", "dat"):
            name = f"{stem}.{ext}"
            yield name, (admin / name).read_bytes()
    for number in range(1, 73):
        name = f"earth_512_{number:02}.dds"
        path = installation.mod_dir / _EARTH / name
        tile = (
            path.read_bytes()
            if path.is_file()
            else extract_file_from_glm(installation.mod_dir / "sp2.glm", _EARTH, name)
        )
        if not tile:
            raise FileNotFoundError(name)
        yield name, tile


def _terrain(files):
    # Client/Source/sp2_background_earth.cpp enumerates longitude first from -180.
    earth = Image.new("RGB", (6144, 3072))
    for i in range(72):
        with Image.open(io.BytesIO(files[f"earth_512_{i + 1:02}.dds"])) as tile:
            if tile.size != (512, 512):
                raise ValueError("Unexpected BYOD terrain tile size")
            earth.paste(tile.convert("RGB"), (512 * (i % 12), 512 * (i // 12)))
    return earth.resize((_WIDTH, _HEIGHT), Image.Resampling.BILINEAR)


def _write(files, folder):
    raster, ids = _raster(files, _WIDTH, _HEIGHT)
    rgb = np.zeros((_HEIGHT, _WIDTH, 3), np.uint8)
    rgb[:, :, 1] = raster >> 8
    rgb[:, :, 2] = raster & 255
    Image.fromarray(rgb).save(folder / "regions.png", compress_level=2)
    _terrain(files).save(folder / "terrain.png", compress_level=2)
    metadata = {
        "version": 1,
        "width": _WIDTH,
        "height": _HEIGHT,
        "encoding": "rgb24be",
        "projection": "equirectangular",
        "origin": "north-west",
        "region_ids": ids,
        "sha256": {
            name: hashlib.sha256((folder / name).read_bytes()).hexdigest()
            for name in ("regions.png", "terrain.png")
        },
    }
    (folder / "metadata.json").write_text(
        json.dumps(metadata, sort_keys=True), encoding="utf-8"
    )


def build_region_assets(
    cache_root: Path, installation: SP2Installation | None = None
) -> tuple[Path, Path]:
    """Publish complete, content-addressed generations inside the local profile."""
    files = dict(_sources(installation or discover_sp2_installation()))
    digest = hashlib.sha256(b"sp2-admin-v1")
    for name, payload in files.items():
        digest.update(name.encode())
        digest.update(hashlib.sha256(payload).digest())
    directory = cache_root / digest.hexdigest()
    if not directory.exists():
        cache_root.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=cache_root) as tmp:
            stage = Path(tmp) / "assets"
            stage.mkdir()
            _write(files, stage)
            try:
                stage.rename(directory)
            except FileExistsError:
                if not (directory / "metadata.json").exists():
                    raise
    return directory / "regions.png", directory / "terrain.png"


def main() -> None:
    """Prebuild a profile's local cache without launching a simulation."""
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile", required=True, type=Path, help="OpenPower user data directory"
    )
    parser.add_argument("--install", type=Path, help="Optional local SP2 installation")
    args = parser.parse_args()
    installation = discover_sp2_installation(args.install)
    regions, _ = build_region_assets(
        args.profile / "cache" / "maps" / "sp2", installation
    )
    print(regions.parent / "metadata.json")


if __name__ == "__main__":
    main()
