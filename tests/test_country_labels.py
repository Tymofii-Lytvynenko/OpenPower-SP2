"""Country labels use the local COUNTRY table and its StringTable references."""

import struct
from types import MappingProxyType, SimpleNamespace

from sp2.country_labels import country_label
from sp2.world_provider import _country_labels


def test_lookup_uses_string_id_and_preserves_country_identity(tmp_path):
    source = tmp_path / "COUNTRY.tsv"
    source.write_text(
        "ID\tNAME_STID\tCODE\n8\t160\tBTA\n3\t501\tALP\n9\t333\t\n",
        encoding="utf-8-sig",
    )
    language = tmp_path / "StringTable.english.gst"
    name = "Альфа".encode("utf-16le")
    language.write_bytes(struct.pack("<IIII", 1, 501, 16, len(name)) + name)
    labels = _country_labels(source, language)
    state = SimpleNamespace(globals={"sp2_country_labels": MappingProxyType(labels)})
    assert country_label(state, 3) == "Альфа (ALP)"
    assert country_label(state, "8") == "BTA"
    assert country_label(state, 9) == "Country 9"


def test_missing_localization_and_old_checkpoints(tmp_path):
    source = tmp_path / "COUNTRY.tsv"
    language = tmp_path / "missing.gst"
    assert _country_labels(source, language) == {}
    source.write_text("ID\tNAME_STID\tCODE\n11\t7\tALP\n", encoding="utf-8")
    assert _country_labels(source, language) == {"11": "ALP"}
    state = SimpleNamespace(globals={})
    assert country_label(state, 11) == "Country 11"
    assert country_label(state, None) == "Country N/A"


def test_party_labels_filter_hypothetical_regimes():
    import polars as pl
    from sp2.country_labels import active_parties

    state = SimpleNamespace(
        globals={"sp2_party_labels": {"8": "Current"}},
        tables={
            "sp2_parties": pl.DataFrame(
                {
                    "country_id": [1, 1, 2],
                    "party_id": [11, 12, 13],
                    "name_id": [8, 9, 10],
                    "gvt_type": [9, 6, 9],
                }
            )
        },
    )
    assert [p["label"] for p in active_parties(state, {"id": 1, "gvt_type": 9})] == [
        "Current"
    ]
    assert [p["label"] for p in active_parties(state, {"id": 1, "gvt_type": 6})] == [
        "12"
    ]
