from types import SimpleNamespace

from sp2.map_text import LANGUAGES, translate, tr


def test_service_translations_and_fallback():
    for language in ("uk", "de", "fr", "es", "it"):
        frame = SimpleNamespace(preferences=SimpleNamespace(language_code=language))
        assert tr(frame, "OBJECTIVES") != "OBJECTIVES"
        assert tr(frame, "Center Camera") != "Center Camera"
        assert tr(frame, "APPLY") != "APPLY"
    assert tr(SimpleNamespace(), "OBJECTIVES") == "OBJECTIVES"
    assert tr(SimpleNamespace(preferences=SimpleNamespace(language_code="xx")), "OBJECTIVES") == "OBJECTIVES"
    assert tr(SimpleNamespace(preferences=SimpleNamespace(language_code="en")), "Unknown") == "Unknown"


def test_client_language_policy():
    assert LANGUAGES == ("uk", "de", "fr", "es", "it")
    assert translate("ru", "Objectives") == "Objectives"
