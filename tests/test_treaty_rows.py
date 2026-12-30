"""Cover the full eligible-list range and the boundary between sponsorship and membership."""

from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.treaty_rows import (
    ELIGIBLE_ROW,
    PRESSURE_COLOR,
    PRESSURE_ROW,
    eligible_rows,
    pressure_rows,
)
from test_politics_panels import _frame, _panel
from test_treaty_participants import _apply, _world


def test_every_candidate_count_and_partial_row_preserves_ids_and_flags():
    # Reverse candidate input and include repeated display codes to catch
    # sorting by ID, dropping a country or filling the unused last cells.
    labels = {str(cid): f"Country {cid} ({(cid * 7) % 97:03})" for cid in range(1, 195)}
    state = SimpleNamespace(globals={"sp2_country_labels": labels})
    for size in range(195):
        _verify_eligible_count(state, labels, size)


def _verify_eligible_count(state, labels, size):
    countries = tuple(range(size, 0, -1))
    expected = sorted(countries, key=lambda cid: (labels[str(cid)][-4:-1], cid))
    flags, codes = [], []

    def draw_rows(anchor, template, keys, draw):
        assert (anchor, template) == ("available", ELIGIBLE_ROW)
        assert len(keys) == (size + 4) // 5
        assert len(set(keys)) == len(keys)
        slots = SimpleNamespace(text_at=lambda slot, code, **kw: codes.append((slot, code, kw)))
        for index in range(len(keys)):
            draw(index, slots)

    ui = SimpleNamespace(row_list=draw_rows, image_at=lambda path, tag: flags.append((path, tag)))
    eligible_rows(state, ui, "available", countries)
    assert len(codes) == len(flags) == size
    for index, cid in enumerate(expected):
        slot, code, kw = codes[index]
        suffix = str(index % 5 or "")
        assert flags[index] == (f"{ELIGIBLE_ROW}/picFlag{suffix}", str(cid))
        assert (slot, code) == ("txtCode" + suffix, labels[str(cid)][-4:-1])
        assert kw["tooltip"] == labels[str(cid)]
        assert kw["test_id"] == f"treaties.eligible.{cid}"


@pytest.mark.parametrize("shares", [None, {2: 0.125}])
def test_sponsor_rows_distinguish_missing_prices_from_a_zero_share(shares):
    ui = Mock()
    state = SimpleNamespace(globals={"sp2_country_labels": {"1": "First (ZED)", "2": "Second (ABC)"}})
    pressure_rows(state, ui, "pressure", (1, 2), shares)
    anchor, template, keys, draw = ui.row_list.call_args.args
    assert (anchor, template, keys) == ("pressure", PRESSURE_ROW, ("treaties.pressure.2", "treaties.pressure.1"))
    for index, cid in enumerate((2, 1)):
        slots = Mock()
        draw(index, slots)
        code, value = slots.text_at.call_args_list
        assert code.args == ("txtCode", ("ABC", "ZED")[index])
        assert value.args == ("txtValue", ("12.5%", "0.0%")[index] if shares else "N/A")
        assert value.kwargs["test_id"] == f"treaties.pressure.{cid}.value"
        if shares is None:
            slots.meter.assert_not_called()
        else:
            slots.meter.assert_called_once_with("frmGradient/btnUnfilled", shares.get(cid, 0.0), PRESSURE_COLOR)


def test_active_treaty_hides_stale_pressure_and_disables_the_sponsor_action():
    state = _world()
    assert _apply(state, "ai", "create_treaty", 2, side_a_invitees=[3]).accepted
    assert _apply(state, "p", "sponsor_treaty", 1).accepted
    # Model a legacy snapshot with pressure rows retained after activation.
    table = state.tables["sp2_treaties"].with_columns(pl.lit(True).alias("is_active"))
    state.tables["sp2_treaties"] = table
    panel = _panel("TREATIES")
    frame = _frame("treaties.active.0", "treaties.view_selected", "treaties.details.sponsor")
    panel.render(state, frame)
    slots = frame.ui.slots.return_value
    slots.text.assert_any_call("frmPressure/txtValue", "N/A", test_id="treaties.details.pressure.value")
    slots.button.assert_any_call("frmPressure/btnSponsor", "Sponsor", "treaties.details.sponsor", enabled=False)
    assert all(c.args[1] != PRESSURE_ROW for c in frame.ui.row_list.call_args_list)
    frame.net_client.send_action.assert_not_called()
    assert state.tables["sp2_treaties"] is table
    assert table["pressure_members"].item().to_list() == [1]
