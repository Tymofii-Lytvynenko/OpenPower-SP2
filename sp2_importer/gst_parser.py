"""Parser for SuperPower 2 Golem String Table (.gst) binary localization files.

Verified binary layout (little-endian) from StringTable.english.gst:
- uint32 count: number of string entries
- count * (uint32 string_id, uint32 byte_offset, uint32 byte_length)
- UTF-16LE encoded string payloads at byte_offset of length byte_length
"""

from __future__ import annotations

import struct
from pathlib import Path


def parse_gst_file(path: Path) -> dict[int, str]:
    """Decode a .gst file into a deterministic {string_id: text} mapping."""
    raw = path.read_bytes()
    if len(raw) < 4:
        raise ValueError(f"GST file too small ({len(raw)} bytes): {path}")

    (count,) = struct.unpack_from("<I", raw, 0)
    index_end = 4 + count * 12
    if index_end > len(raw):
        raise ValueError(
            f"GST index table ({index_end} bytes) exceeds file size ({len(raw)} bytes): {path}"
        )

    strings: dict[int, str] = {}
    for idx in range(count):
        string_id, byte_offset, byte_length = struct.unpack_from("<III", raw, 4 + idx * 12)
        if byte_offset + byte_length > len(raw):
            raise ValueError(
                f"GST entry {string_id} out of bounds ({byte_offset}+{byte_length} > {len(raw)})."
            )
        payload = raw[byte_offset : byte_offset + byte_length]
        text = payload.decode("utf-16-le", errors="replace").rstrip("\x00\r\n")
        strings[int(string_id)] = text
    return strings
