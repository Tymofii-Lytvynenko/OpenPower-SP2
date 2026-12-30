"""Verify that no proprietary SuperPower 2 files exist in the OpenPower-SP2 repository."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from sp2_importer.provenance import find_forbidden_proprietary_files

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_no_proprietary_sp2_files_in_repository() -> None:
    violations = find_forbidden_proprietary_files(REPO_ROOT)
    assert violations == [], f"Forbidden proprietary files found: {violations}"


@pytest.mark.parametrize(
    "filename",
    [
        "campaign.GsS",
        "client.gSc",
        "DATABASE.GDB.bak",
        "other.GdB.backup",
        "speech.WAV",
        "map.DDS",
        "face.tga",
        "view.HPP",
        "window_registry.csv",
    ],
)
def test_local_game_files_are_excluded_from_git_and_detected_on_disk(
    tmp_path: Path, filename: str
) -> None:
    fixture = tmp_path / filename
    fixture.touch()
    assert find_forbidden_proprietary_files(tmp_path) == [fixture]
    if (REPO_ROOT / ".git").exists():
        git = shutil.which("git")
        assert git
        subprocess.run(  # noqa: S603 -- fixed command and synthetic names, no shell
            [git, "check-ignore", "--no-index", "-q", "--", filename],
            cwd=REPO_ROOT,
            check=True,
        )


def test_player_sources_are_text_and_no_fonts_are_tracked() -> None:
    # The optional local font is ignored. Only a tracked copy would ship.
    if not (REPO_ROOT / ".git").exists():
        return
    git = shutil.which("git")
    assert git
    result = subprocess.run(  # noqa: S603 -- fixed read-only Git query, no shell
        [git, "ls-files", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    )
    paths = set(result.stdout.decode().strip("\0").split("\0"))
    assert not any(name.lower().endswith((".ttf", ".otf")) for name in paths)
    paths = {
        name for name in paths if name.startswith(("modules/sp2/", "sp2_importer/"))
    }
    required = {
        "modules/sp2/mod.toml",
        "modules/sp2/registration.py",
        "sp2_importer/fb15_extract.ps1",
    }
    assert required <= paths
    for name in sorted(paths):
        assert name in required or name.endswith(".py"), name
        path = REPO_ROOT / name
        assert not path.is_symlink() and path.is_file(), name
        assert "\0" not in path.read_text(encoding="utf-8-sig"), name
