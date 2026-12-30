"""Commit-only player packaging, without original game data or sibling engine."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from tools.package_player_release import _CORE_FILES, _SP2_FILES, build_release


def _git(repo: Path, *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to exercise packaging.")
    return subprocess.run(  # noqa: S603 -- local test repositories, shell=False
        [
            git,
            "-C",
            str(repo),
            "-c",
            "user.name=Packaging Test",
            "-c",
            "user.email=packaging@example.invalid",
            *args,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _init(repo: Path, files: dict[str, bytes]) -> str:
    repo.mkdir()
    _git(repo, "init")
    for name, data in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return _commit(repo)


def _commit(repo: Path) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "Synthetic fixture")
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def sources(tmp_path: Path) -> tuple[Path, Path, str, str]:
    core = tmp_path / "Core checkout"
    sp2 = tmp_path / "SP2 checkout"
    core_files: dict[str, bytes] = dict.fromkeys(_CORE_FILES, b"synthetic source\n")
    core_files["mods.json"] = (
        b'{"active_mods":["sp2"],"module_dirs":["../OpenPower-SP2/modules"]}'
    )
    core_files["src/example.py"] = b"original = True\n"
    sp2_files: dict[str, bytes] = dict.fromkeys(_SP2_FILES, b"synthetic source\n")
    sp2_files["modules/sp2/mod.toml"] = b'id="sp2"\nversion="0.1.0"\n'
    sp2_files["modules/sp2/example.py"] = b"original = True\n"
    # Developer-only committed and untracked files sit outside the allowlist.
    sp2_files["tests/development.json"] = b'{"synthetic": true}'
    sp2_files["docs/developer.md"] = b"development only"
    return core, sp2, _init(core, core_files), _init(sp2, sp2_files)


def test_packages_are_repeatable_committed_sources_only(
    sources: tuple[Path, Path, str, str], tmp_path: Path
) -> None:
    core, sp2, core_commit, sp2_commit = sources
    # Never use changed or untracked content from the working checkout.
    (core / "src/example.py").write_text("original = False")
    (sp2 / "modules/sp2/example.py").write_text("original = False")
    (sp2 / "modules/sp2/untracked.gss").write_bytes(b"synthetic")
    args = (core, sp2, core_commit, sp2_commit)
    first = build_release(*args, tmp_path / "out-a")
    second = build_release(*args, tmp_path / "out-b")
    assert [path.name for path in first] == [
        "OpenPower-Free-Play-0.1.0.zip",
        "OpenPower-Free-Play-0.1.0.zip.sha256",
        "OpenPower-SP2-0.1.0.zip",
        "OpenPower-SP2-0.1.0.zip.sha256",
    ]
    assert [path.read_bytes() for path in first] == [
        path.read_bytes() for path in second
    ]
    for archive, checksum in zip(first[::2], first[1::2], strict=True):
        assert (
            checksum.read_text().strip()
            == f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}"
        )
    with zipfile.ZipFile(first[0]) as combined, zipfile.ZipFile(first[2]) as standalone:
        assert combined.testzip() is None and standalone.testzip() is None
        assert set(combined.namelist()) - set(standalone.namelist()) == {
            f"OpenPower-Core/{name}" for name in (*_CORE_FILES, "src/example.py")
        }
        assert set(standalone.namelist()) == {
            f"OpenPower-SP2/{name}" for name in (*_SP2_FILES, "modules/sp2/example.py")
        }
        for name in standalone.namelist():
            assert standalone.read(name) == combined.read(name)
        assert combined.read("OpenPower-Core/src/example.py") == b"original = True\n"
        assert (
            standalone.read("OpenPower-SP2/modules/sp2/example.py")
            == b"original = True\n"
        )

    # Rebuilding never silently replaces an existing release.
    with pytest.raises(FileExistsError):
        build_release(*args, tmp_path / "out-a")
    assert first[0].read_bytes() == second[0].read_bytes()


@pytest.mark.parametrize(
    ("name", "content", "message"),
    [
        ("unexpected.gss", b"synthetic non-player data", "Unexpected player payload"),
        ("binary.py", b"synthetic\x00data", "Binary or Git LFS"),
        (
            "pointer.py",
            b"version https://git-lfs.github.com/spec/v1",
            "Binary or Git LFS",
        ),
    ],
)
def test_rejects_unexpected_committed_player_payload(
    sources: tuple[Path, Path, str, str],
    tmp_path: Path,
    name: str,
    content: bytes,
    message: str,
) -> None:
    core, sp2, core_commit, _ = sources
    (sp2 / "modules/sp2" / name).write_bytes(content)
    wrong_commit = _commit(sp2)
    output = tmp_path / "rejected"
    with pytest.raises(ValueError, match=message):
        build_release(core, sp2, core_commit, wrong_commit, output)
    assert not output.exists()


def test_rejects_missing_file_and_wrong_module_selection(
    sources: tuple[Path, Path, str, str], tmp_path: Path
) -> None:
    core, sp2, core_commit, sp2_commit = sources
    (core / "mods.json").write_text('{"active_mods":["base"],"module_dirs":[]}')
    wrong_core = _commit(core)
    with pytest.raises(ValueError, match="sibling SP2"):
        build_release(core, sp2, wrong_core, sp2_commit, tmp_path / "wrong")
    (sp2 / "modules/sp2/registration.py").unlink()
    missing_sp2 = _commit(sp2)
    with pytest.raises(ValueError, match="Missing required player files"):
        build_release(core, sp2, core_commit, missing_sp2, tmp_path / "missing")


def test_requires_exact_commit_not_moving_branch(
    sources: tuple[Path, Path, str, str], tmp_path: Path
) -> None:
    core, sp2, _, sp2_commit = sources
    with pytest.raises(ValueError, match="full lowercase 40-character Git commit SHA"):
        build_release(core, sp2, "HEAD", sp2_commit, tmp_path / "moving")
