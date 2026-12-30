from types import SimpleNamespace

import pytest
from sp2 import client_locale
from sp2.battle_motion import FormationMotion
from sp2.map_modes import ThematicMaps
from sp2.map_text import LABELS, LANGUAGES
from src.shared.ui_sdk import PresentationPreferences


def test_motion_tracks_confirmed_formations_through_reordering_and_interruption():
    motion = FormationMotion()
    a = dict(side="attacker", country_id=1, unit_type_id=2, position=80)
    b = dict(a, country_id=3, position=50)
    assert motion.sample(1, [a, b], 0, True) == [80, 50]
    a["position"] = 60
    assert motion.sample(1, [b, a], 1, True) == [50, 80]
    assert motion.sample(1, [a], 1.175, True) == pytest.approx([70])
    a["position"] = 90
    assert motion.sample(1, [a], 1.175, True) == pytest.approx([70])
    assert motion.sample(1, [a], 1.525, True) == pytest.approx([90])
    assert a["position"] == 90
    b["position"] = 25
    assert motion.sample(1, [b], 2, True) == [25]
    assert motion.sample(2, [dict(b, position=60)], 3, True) == [60]
    assert motion.sample(2, [b], 4, False) == [25]
    assert motion.sample(2, [b], 4.1, True) == [25]


def test_globe_tracks_partial_days_without_tinting_data_overlays():
    maps = ThematicMaps(lambda _: {})
    state = SimpleNamespace(time=SimpleNamespace(total_minutes=1440), globals={"sp2_pending_minutes": 720})
    assert maps.globe_time(state) == 1.5
    maps.mode = "approval"
    assert maps.globe_time(state) is None
    maps.mode = "geographic"
    for invalid in (True, None, -1, 1440, 4.5):
        state.globals["sp2_pending_minutes"] = invalid
        assert maps.globe_time(state) == 1.0


def test_display_labels_use_independent_preferences_and_preserve_source(monkeypatch):
    catalog = {
        "sp2_country_labels": {"7": "France (FRA)", "8": "Unused"},
        "sp2_region_labels": {"1": "Bretagne"},
        "sp2_resource_labels": {"cereals": "Céréales"},
    }
    monkeypatch.setattr(client_locale, "load_sp2_locale", lambda code: catalog if code == "fr" else {})
    client_locale._catalog.cache_clear()
    try:
        source = SimpleNamespace(time=object(), journal=object(), tables={}, globals={
            "sp2_country_labels": {"7": "France (FRA)"},
            "sp2_region_labels": {"1": "Brittany", "2": "North"},
            "sp2_resource_labels": {"cereals": "Cereals", "other": "Other"},
        })
        labels = client_locale.ClientLabels()
        prefs = PresentationPreferences(language_code="uk", geo_language_code="fr")
        view = labels.project(source, prefs)
        assert labels.project(source, prefs) is view
        assert view.journal is source.journal and view.time is source.time
        assert view.tables is source.tables
        assert view.globals["sp2_country_labels"] == {"7": "France (FRA)"}
        assert view.globals["sp2_region_labels"] == {"1": "Bretagne", "2": "North"}
        assert view.globals["sp2_resource_labels"] == {"cereals": "Зернові", "other": "Other"}
        with pytest.raises(TypeError):
            view.globals["sp2_country_labels"]["7"] = "X"
        other = labels.project(source, PresentationPreferences(language_code="fr", geo_language_code="uk"))
        assert other.globals["sp2_country_labels"]["7"] == "Франція (FRA)"
        assert other.globals["sp2_region_labels"]["1"] == "Brittany"
        assert other.globals["sp2_resource_labels"]["cereals"] == "Céréales"
        assert source.globals["sp2_resource_labels"]["cereals"] == "Cereals"
        assert labels.project(source, PresentationPreferences()) is source
    finally:
        client_locale._catalog.cache_clear()


def test_catalog_has_every_language_and_preserves_format_arguments():
    for key, row in LABELS.items():
        assert len(row) == len(LANGUAGES), key
        for label in row:
            assert label.strip(), key
            assert label.count("{days}") == key.count("{days}"), key
