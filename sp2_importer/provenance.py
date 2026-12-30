"""Repository hygiene guard preventing proprietary SP2 files from entering tracked repos."""

from __future__ import annotations

from pathlib import Path

FORBIDDEN_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".gdb",
        ".glm",
        ".gst",
        ".gml",
        ".dll",
        ".exe",
        ".bik",
        ".ogg",
        ".mp3",
        ".wav",
        ".dds",
        ".tga",
        ".cpp",
        ".hpp",
        ".h",
        ".lib",
        ".gss",
        ".gsc",
        ".sav",
    }
)
FORBIDDEN_FILENAMES: frozenset[str] = frozenset(
    {
        "database.gdb",
        "sp2.glm",
        "dialogs.gml",
        "gml_layouts.json",
        "gml_rows.json",
        "ui_layouts.json",
        "ui_rows.json",
        "window_registry.csv",
        "component_tree.csv",
        "client.dll",
        "server.dll",
        "joshua.exe",
    }
)
IGNORED_DIRS: frozenset[str] = frozenset(
    {".git", ".venv", "__pycache__", ".pytest_cache"}
)


def find_forbidden_proprietary_files(repo_root: Path) -> list[Path]:
    """Return any proprietary SP2 files found inside a repository tree."""
    violations: list[Path] = []
    root = Path(repo_root).resolve()
    for path in root.rglob("*"):
        if any(part in IGNORED_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        name = path.name.lower()
        if (
            name in FORBIDDEN_FILENAMES
            or name.startswith("database.gdb")
            or ".gdb." in name
            or path.suffix.lower() in FORBIDDEN_EXTENSIONS
        ):
            violations.append(path)
    return sorted(violations)
