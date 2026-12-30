"""Build profile-local UI textures from the player’s installed SP2 world."""

import csv
import hashlib
import io
import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image

from sp2_importer.combat_data_parser import extract_file_from_glm
from sp2_importer.discovery import SP2Installation, discover_sp2_installation
from sp2_importer.gdb_adapter import extract_gdb_tables
from sp2_importer.inventory import fingerprint_file

# SDK includes/common_lib/sp2_constants.h FLAG_DEFAULT_FOLDER. The compact
# 22x13 variant loses detail on the main bar, so both widgets use full flags.
_FLAG_FOLDER = "./data/textures/flags/"


def _country_flags(cache: Path, installation: SP2Installation) -> dict[int, str]:
    database = installation.mod_dir / "data" / "DATABASE.GDB"
    key = fingerprint_file(database, max_hash_bytes=database.stat().st_size)
    index = cache / f"{key}.json"
    if not index.exists():
        # The archive contains no numeric country-to-flag association. Preserve
        # only that mapping here to avoid repeating Firebird extraction on load.
        with TemporaryDirectory(dir=cache) as tmp:
            staging = Path(tmp)
            extract_gdb_tables(installation.root, database, staging)
            with (staging / "COUNTRY.tsv").open(encoding="utf-8-sig", newline="") as f:
                rows = [
                    (int(row["ID"]), row["FLAG"].strip())
                    for row in csv.DictReader(f, delimiter="\t")
                ]
            file = staging / "flags.json"
            file.write_text(json.dumps(rows), encoding="utf-8")
            file.replace(index)
    entries = json.loads(index.read_text(encoding="utf-8"))
    result = {}
    for cid, name in entries:
        if type(cid) is not int or cid <= 0 or cid in result:
            raise ValueError("Invalid country flag ID")
        if not re.fullmatch(r"[A-Za-z0-9_-]+\.tga", name, re.IGNORECASE):
            raise ValueError(f"Invalid SP2 flag filename {name!r}")
        result[cid] = name
    if not result:
        raise ValueError("No country flags in SP2 database")
    return result


def _source(mod_dir: Path, name: str) -> bytes:
    # Some stock flags are only supplied as loose overrides.
    path = mod_dir / _FLAG_FOLDER / name
    if path.is_file():
        return path.read_bytes()
    data = extract_file_from_glm(mod_dir / "sp2.glm", _FLAG_FOLDER, name)
    if data is None:
        raise FileNotFoundError(f"Missing SP2 country flag {name}")
    return data


def _market_images(mod_dir: Path) -> dict[str, bytes]:
    # dialogs.gml, Resources_Window/frmInner/frmResources/frmStockMarket.
    # Both picture boxes form a single background. Never display half a pair.
    folder = "./images/window/misc/"
    images = {}
    for side, number in (("left", 724), ("right", 726)):
        name = f"resourcesstockmarket{side}.rc#{number:06d}.tga"
        loose = mod_dir / folder / name
        raw = loose.read_bytes() if loose.is_file() else extract_file_from_glm(mod_dir / "sp2.glm", folder, name)
        if not raw:
            return {}
        images[f"market_{side}"] = raw
    return images


def build_flag_assets(
    cache_root: Path, installation: SP2Installation | None = None, *, include_market: bool = False
) -> Path:
    """Return an immutable profile generation for the HUD and optional resource artwork."""
    source = installation or discover_sp2_installation()
    cache = cache_root / "flags"
    cache.mkdir(parents=True, exist_ok=True)
    flags = _country_flags(cache, source)
    digest = hashlib.sha256(b"sp2-flags-v1")
    images = {}
    for cid, name in sorted(flags.items()):
        raw = _source(source.mod_dir, name)
        images[str(cid)] = raw
        digest.update(cid.to_bytes(4, "little"))
        digest.update(hashlib.sha256(raw).digest())
    if include_market:
        for tag, raw in _market_images(source.mod_dir).items():
            images[tag] = raw
            digest.update(tag.encode("ascii"))
            digest.update(hashlib.sha256(raw).digest())
    target = cache / digest.hexdigest()
    if not target.exists():
        with TemporaryDirectory(dir=cache) as tmp:
            stage = Path(tmp) / "assets"
            stage.mkdir()
            for tag, raw in images.items():
                with Image.open(io.BytesIO(raw), formats=("TGA",)) as image:
                    image.convert("RGBA").save(stage / f"{tag}.png")
            try:
                stage.rename(target)
            except FileExistsError:
                if not target.is_dir():
                    raise
    return target
