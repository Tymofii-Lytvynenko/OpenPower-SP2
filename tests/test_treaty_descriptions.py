"""The proposal and inspection paths receive immutable localized text."""

from types import MappingProxyType, SimpleNamespace
from unittest.mock import Mock

import pytest
from sp2.politics_ui_diplomacy import _PROPOSALS, _description
from sp2.world_provider import _treaty_descriptions


@pytest.mark.parametrize("kind, string_id", [
    (6, 100652), (7, 100653), (8, 100654), (13, 100651), (14, 100648),
    (15, 100650), (0, 100643), (2, 100644), (10, 100656), (11, 100657),
    (12, 100659), (17, 100649), (1, 100639), (9, 100655), (16, 100645),
    (19, 100647), (18, 100646),
])
def test_description_is_the_installed_string_for_this_saved_kind(kind, string_id):
    strings = {key: rf"{key}\n20% complete" for key in range(100639, 100661)}
    descriptions = _treaty_descriptions(strings)
    assert set(descriptions) == {str(key) for key in _PROPOSALS}
    assert descriptions[str(kind)] == f"{string_id}\n20% complete"
    state = SimpleNamespace(globals={"sp2_treaty_descriptions": MappingProxyType(descriptions)})
    ui, slots = Mock(), Mock()
    for result in ("", "Amount due", "Awaiting the server", "Insufficient funds"):
        _description(state, ui, slots, kind, result, "result")
        expected = "\n".join(filter(None, (result, descriptions[str(kind)])))
        ui.scroll_text.assert_called_with(
            "Treaty_Details_Window/frmInner/frmMain/frmDescription/txtDetail", expected, test_id="result"
        )
    slots.text.assert_not_called()


@pytest.mark.parametrize("catalog", [None, {}, {"6": 123}, {"7": "other"}, {"6": "  "}])
def test_legacy_checkpoint_and_missing_text_keep_the_live_summary(catalog):
    state = SimpleNamespace(globals={"sp2_treaty_descriptions": catalog})
    ui, slots = Mock(), Mock()
    _description(state, ui, slots, 6, "Amount due", "result")
    slots.text.assert_called_once_with("frmMain/frmDescription/txtDetail", "Amount due", test_id="result")
    ui.scroll_text.assert_not_called()
    assert not _treaty_descriptions({100652: "  ", 100658: "unrelated"})
