import struct
from pathlib import Path
from types import SimpleNamespace

from sp2.byod_assets import load_sp2_locale

from sp2_importer import presentation_locales as locales


def test_locale_provider_uses_ids_and_does_not_share_mutable_results(tmp_path, monkeypatch):
    data = tmp_path / "MODS" / "SP2" / "data"
    data.mkdir(parents=True)
    entries = {10: "Pays", 11: "Région", 100359: "Ressource", 101136: "Carte"}
    payload = b""
    index = b""
    offset = 4 + 12 * len(entries)
    for ident, label in entries.items():
        encoded = label.encode("utf-16-le")
        index += struct.pack("<III", ident, offset + len(payload), len(encoded))
        payload += encoded
    (data / "stringtable.french.gst").write_bytes(struct.pack("<I", len(entries)) + index + payload)
    monkeypatch.setattr(locales, "discover_sp2_installation", lambda: SimpleNamespace(root=tmp_path, mod_dir=data.parent))

    def extract(_root: Path, _gdb: Path, directory: Path) -> list[str]:
        (directory / "COUNTRY.tsv").write_text("ID\tNAME_STID\tCODE\n7\t10\tABC\n8\t999\tDEF\n")
        (directory / "REGION.tsv").write_text("ID\tREGION_ID\tREGION_NAME\n5\t8\t11\n")
        return []

    monkeypatch.setattr(locales, "extract_gdb_tables", extract)
    locales._load.cache_clear()
    result = load_sp2_locale("fr")
    assert result["sp2_country_labels"] == {"7": "Pays (ABC)"}
    assert result["sp2_region_labels"] == {"8": "Région"}
    assert result["sp2_resource_map_labels"]["menu"] == "Carte"
    assert "Ressource" in result["sp2_resource_labels"].values()
    result["strings"].clear()
    assert load_sp2_locale("fr")["strings"]["10"] == "Pays"
    locales._load.cache_clear()


def test_locale_provider_fails_gracefully(tmp_path, monkeypatch):
    monkeypatch.setattr(locales, "discover_sp2_installation", lambda: SimpleNamespace(root=tmp_path, mod_dir=tmp_path))
    locales._load.cache_clear()
    assert load_sp2_locale("en") == {}
    assert load_sp2_locale("uk") == {}
    assert load_sp2_locale("fr") == {}
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "StringTable.french.gst").write_bytes(b"bad")
    locales._load.cache_clear()
    assert load_sp2_locale("fr") == {}
    locales._load.cache_clear()


def test_excluded_locale_never_reads_installed_data(monkeypatch):
    def forbidden():
        raise AssertionError("Excluded language triggered BYOD discovery")

    monkeypatch.setattr(locales, "discover_sp2_installation", forbidden)
    locales._load.cache_clear()
    assert load_sp2_locale("ru") == {}
    assert load_sp2_locale("RU") == {}
