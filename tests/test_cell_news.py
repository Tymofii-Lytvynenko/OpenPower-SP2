"""Recipient privacy, ready links and Event_Log are separate from command receipts."""

from dataclasses import replace
from itertools import product
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.cell_controls import received_outcome
from sp2.cell_effects import MISSION_ESPIONAGE, MISSION_SABOTAGE
from sp2.cell_news import publish_mission
from sp2.service_records import MailPanel, _feed, _notices, _regional_reports
from sp2.systems.sp2_covert import execute_covert_action, iterate_covert_cells
from sp2.systems.sp2_random_events import SeededRandomSource
from sp2.war_news import NEWS_LIMIT
from test_cell_orders import _mission_state, _order, _prepare
from test_service_panels import _fixture


@pytest.mark.parametrize("player,kind,success,framed", tuple(product(
    (1, 2, 3, 4), (MISSION_ESPIONAGE, MISSION_SABOTAGE), (False, True), (0, 3),
)))
def test_public_and_recipient_matrix(player, kind, success, framed):
    state, frame, _ = _fixture()
    state.globals.update(sp2_player_id="me", sp2_player_country_id=player, sp2_pending_minutes=240)
    state.tables.clear()
    state.tables["sp2_cities"] = pl.DataFrame({"id": [5], "latitude": [25.0], "longitude": [-10.0]})
    report = {
        "owner_id": 1, "target_country_id": 2, "mission_type": kind, "target_sector": 1,
        "attributed_country_id": framed, "specific_target": 1, "succeeded": success,
        "captured": not success, "effect_changed": success, "cell_id": 55, "cell_name": "Private",
    }
    publish_mission(state, report, 5)
    del state.tables["sp2_cities"]
    silent = success and not framed and kind == MISSION_ESPIONAGE
    if silent:
        assert "sp2_cell_events" not in state.globals and "sp2_cell_mail" not in state.globals
        return
    event, = state.globals["sp2_cell_events"]
    assert event["other"] == (framed if success else 1)
    assert event["minute"] == (240 if player == 1 else 0)
    assert not {"owner_id", "cell_id", "cell_name", "captured", "specific_target"}.intersection(event)
    row, = _regional_reports(state)
    assert row.position == (-10.0, 25.0) and row.country == 2
    assert row.key == "operation.1" and row.category == "political"
    assert row not in _feed(state, frame, {"political"})
    assert _feed(state, frame, set()).count(row) == 1
    letters = [item for item in _notices(state, frame) if item.incident]
    assert len(letters) == int(player in (2, framed))
    if letters:
        letter = letters[0].incident
        assert letter["country"] == (2 if player == framed else (0 if success else 1))
        assert not {"owner_id", "cell_id", "cell_name"}.intersection(letter)
        assert received_outcome(state, frame, letter)
        assert frame.ui.window.call_args.kwargs["h"] == (88 if player == framed else 105)
        assert frame.ui.window.call_args.kwargs["layout_template"] == "Covert_Actions_Mission_Outcome_Attacked"
        assert frame.ui.image_at.called == bool(letter["country"])
    frame.net_client.player_id = "observer"
    assert not any(item.incident for item in _notices(state, frame))
    assert row in _feed(state, frame, set())


def test_ready_mail_selects_only_owned_complete_orders_and_expires():
    state = _mission_state()
    state.globals.update(sp2_player_country_id=1, sp2_player_id="me", sp2_pending_minutes=60)
    assert execute_covert_action(state, _prepare()).accepted
    _, frame, _ = _fixture()
    inspect = Mock()
    panel = MailPanel(inspect_ready=inspect)
    assert not any(n.cell_id for n in _notices(state, frame))
    iterate_covert_cells(state, 60)
    ready, = [n for n in _notices(state, frame) if n.cell_id]
    assert ready.key == "ready.55.60"
    assert ready not in _feed(state, frame, set())
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda _slot, _text, key, **kw: key == "mail.ready.55.60.view"
    panel.render(state, frame)
    inspect.assert_called_once_with(55)
    frame.select_target.assert_called_once_with("1", True)
    frame.open_panel.assert_called_once_with("COVERT_OPS")
    frame.net_client.send_action.assert_not_called()
    assert execute_covert_action(state, _order("cancel_mission")).accepted
    assert not any(n.cell_id for n in _notices(state, frame))
    state.time.total_minutes += 1440
    assert execute_covert_action(state, _prepare()).accepted
    iterate_covert_cells(state, 60)
    assert [n.key for n in _notices(state, frame) if n.cell_id] == ["ready.55.1500"]
    state.globals["sp2_player_country_id"] = 2
    assert not any(n.cell_id for n in _notices(state, frame))
    state.globals["sp2_player_country_id"] = 1
    state.tables["sp2_covert_cells"] = state.tables["sp2_covert_cells"].drop("country_frame")
    assert not any(n.cell_id for n in _notices(state, frame))


def test_only_committed_missions_publish_and_queues_are_bounded():
    state = _mission_state()
    state.globals.update(sp2_player_country_id=2, sp2_player_id="me")
    assert execute_covert_action(state, _prepare()).accepted
    iterate_covert_cells(state, 60)
    # The first cell fails without capture, so the same order can fill the history.
    rng = SeededRandomSource(0)
    before = rng.export_state()
    action = _order("execute_mission")
    assert not execute_covert_action(state, replace(action, additional_cell_ids=(72,)), rng=rng).accepted
    assert rng.export_state() == before
    assert "sp2_cell_events" not in state.globals and "sp2_cell_mail" not in state.globals
    assert execute_covert_action(state, action, rng=rng).accepted
    assert rng.export_state() != before
    assert "sp2_covert_news" not in state.globals
    event, = state.globals["sp2_cell_events"]
    assert event["other"] == 1 and event["country"] == 2 and not event["succeeded"]
    assert event["position"] is None
    for _ in range(NEWS_LIMIT + 1):
        rng.import_state(before)
        assert execute_covert_action(state, _prepare()).accepted
        iterate_covert_cells(state, 60)
        assert execute_covert_action(state, action, rng=rng).accepted
    for key in ("sp2_cell_events", "sp2_cell_mail"):
        assert [row["sequence"] for row in state.globals[key]] == list(range(3, NEWS_LIMIT + 3))
