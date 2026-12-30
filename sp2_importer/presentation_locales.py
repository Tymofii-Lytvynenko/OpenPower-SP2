"""Read installed localization data for ephemeral client presentation."""

from __future__ import annotations

import csv
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.gdb_adapter import extract_gdb_tables
from sp2_importer.gst_parser import parse_gst_file

_LANGUAGES = {"de": "german", "fr": "french", "it": "italian", "es": "spanish"}


def _labels(path: Path, key: str, name: str, strings: dict[int, str], *, code: bool = False) -> dict[str, str]:
    if not path.is_file():
        return {}
    result: dict[str, str] = {}
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            try:
                ident = str(int(row[key]))
                label = strings.get(int(row[name]), "").strip()
            except (KeyError, TypeError, ValueError):
                continue
            if label:
                suffix = (row.get("CODE") or "").strip() if code else ""
                result[ident] = f"{label} ({suffix})" if suffix else label
    return result


@lru_cache(maxsize=5)
def _load(locale: str) -> dict[str, dict[str, str]]:
    language = _LANGUAGES.get(locale)
    if language is None:
        return {}
    try:
        install = discover_sp2_installation()
        data = install.mod_dir / "data"
        gst = next((p for p in data.iterdir() if p.name.lower() == f"stringtable.{language}.gst"), None)
        if gst is None:
            return {}
        strings = parse_gst_file(gst)
        result = {"strings": {str(key): value for key, value in strings.items() if value}}
        result["sp2_resource_map_labels"] = {
            key: strings[ident] for key, ident in (("menu", 101136), ("legend", 101477))
            if strings.get(ident)
        }
        try:
            with TemporaryDirectory(prefix="sp2_locale_") as tmp:
                directory = Path(tmp)
                extract_gdb_tables(install.root, data / "DATABASE.GDB", directory)
                result["sp2_country_labels"] = _labels(directory / "COUNTRY.tsv", "ID", "NAME_STID", strings, code=True)
                result["sp2_region_labels"] = _labels(directory / "REGION.tsv", "REGION_ID", "REGION_NAME", strings)
        except (OSError, RuntimeError, ValueError):
            pass
        return result
    except (OSError, ValueError):
        return {}


def load_presentation_locale(locale: str) -> dict[str, dict[str, str]]:
    """Return independent copies so consumers cannot mutate the shared cache."""
    return {key: dict(value) for key, value in _load(locale.lower()).items()}
