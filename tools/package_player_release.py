"""Build the player ZIPs exclusively from two explicitly selected Git commits."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import shutil
import subprocess
import tomllib
import zipfile
from pathlib import Path, PurePosixPath
from typing import cast

_CORE_FILES = (
    "CONSTITUTION.md",
    "LICENSE.md",
    "README.md",
    "docs/client-ui-sdk.md",
    "docs/sp2-first-client.md",
    "docs/strategic-map-assets.md",
    "docs/ui-sdk-stabilization.md",
    "main.py",
    "mods.json",
    "modules/namespace.py",
    "profile.json",
    "pyproject.toml",
    "uv.lock",
    "src/core/paths.py",
    "src/shared/mods.py",
    "src/modding/client_extensions.py",
)
_CORE_TREES = {"src": frozenset({".py", ".frag", ".vert"})}
_SP2_FILES = (
    "README.md",
    "modules/sp2/mod.toml",
    "modules/sp2/registration.py",
    "modules/sp2/client_presentation.py",
    "modules/sp2/interactive.py",
    "sp2_importer/discovery.py",
    "sp2_importer/fb15_extract.ps1",
)
_SP2_TREES = {"modules/sp2": frozenset({".py"}), "sp2_importer": frozenset({".py"})}


def _git(repo: Path, *args: str, input_data: bytes | None = None) -> bytes:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("Git is required to package a committed release.")
    return subprocess.run(  # noqa: S603 -- fixed trusted Git argv, shell=False
        [git, "-C", str(repo), *args],
        input=input_data,
        check=True,
        capture_output=True,
    ).stdout


def _commit_files(
    repo: Path,
    commit: str,
    required: tuple[str, ...],
    trees: dict[str, frozenset[str]],
) -> dict[str, bytes]:
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Supply a full lowercase 40-character Git commit SHA.")
    if (
        _git(repo, "rev-parse", "--verify", f"{commit}^{{commit}}").decode().strip()
        != commit
    ):
        raise ValueError(f"Not an exact Git commit: {commit}")
    entries = _git(repo, "ls-tree", "-rz", commit, "--", *required, *trees)
    blobs: dict[str, str] = {}
    portable_paths: set[str] = set()
    for raw in entries.split(b"\0"):
        if not raw:
            continue
        info, name = raw.split(b"\t", 1)
        mode, kind, sha = info.decode("ascii").split()
        path = name.decode("utf-8")
        if mode not in ("100644", "100755") or kind != "blob":
            raise ValueError(f"Non-regular player file: {path}")
        if (
            not re.fullmatch(r"[A-Za-z0-9._/-]+", path)
            or any(part in ("", ".", "..") for part in path.split("/"))
            or path.casefold() in portable_paths
        ):
            raise ValueError(f"Non-portable player path: {path}")
        portable_paths.add(path.casefold())
        if path not in required and not any(
            path.startswith(f"{prefix}/") and PurePosixPath(path).suffix in suffixes
            for prefix, suffixes in trees.items()
        ):
            raise ValueError(f"Unexpected player payload: {path}")
        blobs[path] = sha
    missing = set(required) - blobs.keys()
    if missing:
        raise ValueError(f"Missing required player files: {', '.join(sorted(missing))}")
    return _read_blobs(repo, blobs)


def _read_blobs(repo: Path, blobs: dict[str, str]) -> dict[str, bytes]:
    # Batch requests read exact committed blob bytes, independent of checkout
    # line endings, untracked BYOD data, and the caller's working directory.
    payload = _git(
        repo,
        "cat-file",
        "--batch",
        input_data=("\n".join(blobs.values()) + "\n").encode("ascii"),
    )
    stream = io.BytesIO(payload)
    files: dict[str, bytes] = {}
    for path, sha in blobs.items():
        header = stream.readline().decode("ascii").split()
        if len(header) != 3 or header[:2] != [sha, "blob"]:
            raise ValueError(f"Unexpected Git object response: {path}")
        length = int(header[2])
        data = stream.read(length)
        if len(data) != length or stream.read(1) != b"\n":
            raise ValueError(f"Truncated Git blob: {path}")
        _validate_text(path, data)
        files[path] = data
    if stream.read(1):
        raise ValueError("Unexpected additional Git blob data.")
    return files


def _validate_text(path: str, data: bytes) -> None:
    if b"\0" in data or data.startswith(b"version https://git-lfs.github.com/spec/v1"):
        raise ValueError(f"Binary or Git LFS pointer payload: {path}")
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError(f"Non-UTF-8 player payload: {path}") from error


def _zip(files: dict[str, bytes]) -> bytes:
    # Stable paths, timestamps, permissions and compression on repeat builds.
    output = io.BytesIO()
    with zipfile.ZipFile(
        output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9
    ) as archive:
        for path in sorted(files):
            entry = zipfile.ZipInfo(path, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            entry.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(entry, files[path], compresslevel=9)
    return output.getvalue()


def build_release(
    core: Path,
    sp2: Path,
    core_commit: str,
    sp2_commit: str,
    output_dir: Path,
) -> tuple[Path, ...]:
    core_files = _commit_files(core, core_commit, _CORE_FILES, _CORE_TREES)
    sp2_files = _commit_files(sp2, sp2_commit, _SP2_FILES, _SP2_TREES)
    config = cast(object, json.loads(core_files["mods.json"]))
    if (
        not isinstance(config, dict)
        or config.get("active_mods") != ["sp2"]
        or config.get("module_dirs") != ["../OpenPower-SP2/modules"]
    ):
        raise ValueError("Core mods.json must select only the sibling SP2 module.")
    manifest = tomllib.loads(sp2_files["modules/sp2/mod.toml"].decode("utf-8"))
    version = manifest.get("version")
    if (
        manifest.get("id") != "sp2"
        or not isinstance(version, str)
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
    ):
        raise ValueError("Invalid SP2 release manifest ID or version.")

    packaged_sp2 = {f"OpenPower-SP2/{name}": data for name, data in sp2_files.items()}
    combined = {f"OpenPower-Core/{name}": data for name, data in core_files.items()}
    combined.update(packaged_sp2)
    archives = {
        f"OpenPower-Free-Play-{version}.zip": _zip(combined),
        f"OpenPower-SP2-{version}.zip": _zip(packaged_sp2),
    }
    outputs: dict[str, bytes] = {}
    for name, data in archives.items():
        outputs[name] = data
        outputs[f"{name}.sha256"] = (
            f"{hashlib.sha256(data).hexdigest()}  {name}\n".encode("ascii")
        )
    paths = tuple(output_dir / name for name in outputs)
    if any(path.exists() for path in paths):
        raise FileExistsError("Choose an output folder without existing release files.")
    output_dir.mkdir(parents=True, exist_ok=True)
    for path, data in zip(paths, outputs.values(), strict=True):
        with path.open("xb") as file:
            file.write(data)
    return paths


class _Args(argparse.Namespace):
    core: Path
    core_commit: str
    sp2_commit: str
    output_dir: Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core", type=Path, required=True)
    parser.add_argument("--core-commit", required=True)
    parser.add_argument("--sp2-commit", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv, namespace=_Args())
    try:
        paths = build_release(
            args.core,
            Path(__file__).resolve().parents[1],
            args.core_commit,
            args.sp2_commit,
            args.output_dir,
        )
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Packaging failed: {error}\n")
    print(f"Core: {args.core_commit}\nSP2:  {args.sp2_commit}")
    for path in paths:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
