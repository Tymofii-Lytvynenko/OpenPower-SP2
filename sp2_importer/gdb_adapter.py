"""Read-only Firebird/InterBase ODS header inspector and SQL extraction adapter for DATABASE.GDB."""

from __future__ import annotations

import csv
import shutil
import struct
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

POWERSHELL_32BIT = Path(r"C:\Windows\SysWOW64\WindowsPowerShell\v1.0\powershell.exe")
EXTRACTOR_SCRIPT = Path(__file__).resolve().parent / "fb15_extract.ps1"


@dataclass(frozen=True)
class GDBHeaderInfo:
    file_size_bytes: int
    page_size: int
    page_count: int
    ods_major: int
    ods_minor: int
    is_firebird_15_ods10: bool
    diagnostic: str


def inspect_gdb_header(path: Path) -> GDBHeaderInfo:
    """Inspect a Firebird/InterBase .GDB file header without modifying the file."""
    size = path.stat().st_size
    if size < 64:
        raise ValueError(f"GDB file too small ({size} bytes): {path}")
    with path.open("rb") as handle:
        hdr = handle.read(64)

    page_size = struct.unpack_from("<H", hdr, 16)[0]
    ods_raw = struct.unpack_from("<H", hdr, 18)[0]
    ods_major = ods_raw & 0x7FFF
    ods_minor = struct.unpack_from("<H", hdr, 58)[0]
    page_count = size // page_size if page_size else 0
    is_fb15 = ods_major == 10

    diagnostic = (
        f"Firebird ODS {ods_major}.{ods_minor} database ({page_size}B pages, {page_count} pages)."
    )
    return GDBHeaderInfo(
        file_size_bytes=size,
        page_size=int(page_size),
        page_count=int(page_count),
        ods_major=int(ods_major),
        ods_minor=int(ods_minor),
        is_firebird_15_ods10=is_fb15,
        diagnostic=diagnostic,
    )


def extract_gdb_tables(
    fbclient_dir: Path,
    gdb_path: Path,
    staging_dir: Path,
) -> list[str]:
    """Extract all application tables from a temporary working copy of DATABASE.GDB.

    Never modifies the original installation or gdb_path.
    """
    if not POWERSHELL_32BIT.is_file():
        raise RuntimeError(
            f"32-bit Windows PowerShell not found at {POWERSHELL_32BIT}; cannot load 32-bit fbclient.dll."
        )
    if not (fbclient_dir / "fbclient.dll").is_file():
        raise FileNotFoundError(f"fbclient.dll not found in {fbclient_dir}")

    staging_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sp2_gdb_copy_") as work_dir:
        db_copy = Path(work_dir) / "DATABASE.GDB"
        shutil.copy2(gdb_path, db_copy)
        completed = subprocess.run(
            [
                str(POWERSHELL_32BIT),
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(EXTRACTOR_SCRIPT),
                "-FbClientDir",
                str(fbclient_dir),
                "-DatabaseCopyPath",
                str(db_copy),
                "-OutputDir",
                str(staging_dir),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if completed.returncode != 0:
            raise RuntimeError(
                f"Firebird 1.5 SQL extraction failed (exit {completed.returncode}): "
                f"{completed.stderr or completed.stdout}"
            )

    tables_file = staging_dir / "_tables.txt"
    if not tables_file.is_file():
        return []
    return [
        line.strip()
        for line in tables_file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def region_metadata(path: Path) -> tuple[dict[int, tuple[int, int]], dict[str, int]]:
    """Index geography and localized name references by the v7 region key."""
    if not path.is_file():
        return {}, {}
    result: dict[int, tuple[int, int]] = {}
    names: dict[str, int] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream, delimiter="\t")
        columns = {name.upper(): name for name in rows.fieldnames or ()}
        # REGION.ID is the database row key. It diverges from REGION_ID at
        # gaps in the map (SDK 1.5.7 sp2_data_access_layer.cpp:494-531).
        region = columns.get("REGION_ID")
        continent = columns.get("CONTINENT_ID") or columns.get("CONTINENT")
        group = columns.get("GEO_GROUP_ID") or columns.get("GEO_GROUP")
        if not region or not continent or not group:
            raise ValueError("REGION requires REGION_ID, CONTINENT and GEO_GROUP")
        for row in rows:
            key = int(row[region])
            if key in result:
                raise ValueError(f"Duplicate REGION_ID {key}")
            result[key] = (int(row[continent]), int(row[group]))
            name = row.get(columns.get("REGION_NAME", ""))
            if name:
                names[str(key)] = int(name)
    return result, names


def relation_history(path: Path, size: int) -> dict[tuple[int,int],float]:
    """Read the lower triangle used by the SDK from staged RELATIONS.tsv."""
    from math import isfinite

    pairs={}
    with path.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream,delimiter="\t"):
            b=int(row["ID"])
            if not 1<=b<=size:
                raise ValueError("Unexpected relation country")
            for a in range(1,b):
                value=float(row[f"COUNTRY_{a}"])
                if not isfinite(value) or (a,b) in pairs:
                    raise ValueError("Invalid historical modifier")
                pairs[a,b]=value
    if len(pairs)!=size*(size-1)//2:
        raise ValueError("Incomplete relation history")
    return pairs
