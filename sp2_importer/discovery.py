"""Automatic discovery and validation of a local SuperPower 2 installation (read-only)."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DEFAULT_STEAM_PATHS: tuple[Path, ...] = (
    Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2"),
    Path(r"C:\Program Files\Steam\steamapps\common\SuperPower 2"),
)
SUPPORTED_MOD_VERSIONS: frozenset[str] = frozenset({"1.5.7", "1.4", "1.5"})


@dataclass(frozen=True)
class SP2Installation:
    root: Path
    mod_dir: Path
    mod_id: str
    mod_name: str
    version: str
    signature: str
    is_supported_version: bool


def discover_sp2_installation(
    explicit_path: Path | str | None = None,
    *,
    extra_candidates: Sequence[Path] = (),
) -> SP2Installation:
    """Locate and validate a local SuperPower 2 installation without modifying it."""
    candidates: list[Path] = []
    if explicit_path is not None:
        candidates.append(Path(explicit_path))
    env_path = os.environ.get("OPENPOWER_SP2_INSTALL_DIR", "").strip()
    if env_path:
        candidates.append(Path(env_path))
    candidates.extend(extra_candidates)
    candidates.extend(DEFAULT_STEAM_PATHS)

    errors: list[str] = []
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            return validate_sp2_installation(candidate)
        except ValueError as exc:
            errors.append(f"{candidate}: {exc}")

    detail = "; ".join(errors) if errors else "no candidate directory existed"
    raise FileNotFoundError(
        f"Could not locate a valid SuperPower 2 installation ({detail}). "
        "Pass an explicit path or set OPENPOWER_SP2_INSTALL_DIR."
    )


def validate_sp2_installation(root: Path | str) -> SP2Installation:
    """Validate required read-only SP2 files and extract version metadata from ModInfo.xml."""
    install_root = Path(root).resolve()
    if not install_root.is_dir():
        raise ValueError(f"Installation directory does not exist: {install_root}")

    mod_dir = install_root / "MODS" / "SP2"
    mod_info_path = mod_dir / "ModInfo.xml"
    if not mod_info_path.is_file():
        raise ValueError(f"Missing required SP2 metadata file: {mod_info_path}")

    try:
        tree = ET.parse(mod_info_path)
        elem = tree.getroot()
    except ET.ParseError as exc:
        raise ValueError(f"Malformed ModInfo.xml at {mod_info_path}: {exc}") from exc

    mod_id = (elem.findtext("Id") or "").strip() or "SP2"
    mod_name = (elem.findtext("Name") or "").strip() or "SuperPower 2"
    version = (elem.findtext("Version") or "").strip() or "unknown"
    signature = (elem.findtext("Signature") or "").strip()

    return SP2Installation(
        root=install_root,
        mod_dir=mod_dir,
        mod_id=mod_id,
        mod_name=mod_name,
        version=version,
        signature=signature,
        is_supported_version=version in SUPPORTED_MOD_VERSIONS,
    )
