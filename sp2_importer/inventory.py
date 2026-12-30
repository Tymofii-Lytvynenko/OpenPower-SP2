"""Read-only resource inventory, SHA-256 fingerprinting, and format classification."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

FORMAT_CLASSIFICATION: dict[str, tuple[str, str]] = {
    ".xml": ("xml_config", "supported"),
    ".cfg": ("text_config", "supported"),
    ".txt": ("text_metadata", "supported"),
    ".gdb": ("firebird_database", "detected_requires_firebird_driver"),
    ".glm": ("golem_archive", "unsupported_proprietary_archive"),
    ".gst": ("golem_string_table", "detected_binary_localization"),
    ".gml": ("golem_markup_ui", "detected_ui_layout"),
    ".graph": ("sp2_region_graph", "detected_binary_graph"),
    ".dll": ("native_binary", "excluded_proprietary_binary"),
    ".exe": ("native_binary", "excluded_proprietary_binary"),
}


@dataclass(frozen=True)
class InventoryEntry:
    relative_path: str
    size_bytes: int
    format_kind: str
    support_status: str
    sha256: str


def fingerprint_file(path: Path, *, max_hash_bytes: int = 16 * 1024 * 1024) -> str:
    """Compute a deterministic SHA-256 fingerprint (full for <=16MB, head+size for huge archives)."""
    size = path.stat().st_size
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        if size <= max_hash_bytes:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        else:
            digest.update(handle.read(1024 * 1024))
            digest.update(str(size).encode("ascii"))
    return digest.hexdigest()


def build_installation_inventory(mod_dir: Path) -> list[InventoryEntry]:
    """Scan MODS/SP2 read-only and classify every discovered file."""
    entries: list[InventoryEntry] = []
    if not mod_dir.is_dir():
        return entries
    for file_path in sorted(p for p in mod_dir.rglob("*") if p.is_file()):
        rel = file_path.relative_to(mod_dir).as_posix()
        ext = file_path.suffix.lower()
        format_kind, support_status = FORMAT_CLASSIFICATION.get(
            ext, ("unknown", "unsupported")
        )
        entries.append(
            InventoryEntry(
                relative_path=rel,
                size_bytes=file_path.stat().st_size,
                format_kind=format_kind,
                support_status=support_status,
                sha256=fingerprint_file(file_path),
            )
        )
    return entries
