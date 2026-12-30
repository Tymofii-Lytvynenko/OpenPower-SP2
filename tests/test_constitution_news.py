"""Public political events follow committed changes and keep their original pins."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.capital import CapitalAction, execute_capital
from sp2.capital_location import REGION_CAPITAL
from sp2.domestic import DomesticAction, execute_domestic
from sp2.service_records import _feed, _notices, _regional_reports
from sp2.systems.region_control import change_control
from sp2.war_news import NEWS_LIMIT
from test_internal_laws import world
from test_politics_panels import _frame


def political_world():
    state = world()
    state.time.total_minutes = 1440
    state.globals.update(sp2_pending_minutes=45, sp2_player_id="p")
    state.tables["sp2_cities"] = state.tables["sp2_cities"].with_columns(
        pl.Series("longitude", [0.0, 10.0, 20.0, 30.0]),
        pl.Series("latitude", [-40.0, 30.0, 40.0, 50.0]),
        pl.lit(1000).alias("population"),
    )
    return state


def test_combined_publication_retains_both_locations_and_distinguishes_receipts():
    state = political_world()
    order = CapitalAction("p", 1, 3, True)
    assert execute_capital(state, order).accepted
    assert not execute_capital(state, order).accepted
    assert execute_domestic(state, DomesticAction("p", 1, "martial_law", True)).accepted
    assert execute_domestic(state, DomesticAction("p", 1, "martial_law", False)).accepted
    events = state.globals["sp2_political_events"]
    assert [(e["sequence"], e["minute"], e["kind"]) for e in events] == [
        (1, 1485, "martial_on"), (2, 1485, "capital"), (3, 1485, "martial_off"),
    ]
    state.tables["sp2_cities"] = state.tables["sp2_cities"].with_columns(pl.lit(4.0).alias("longitude"))
    foreign = replace(_frame(), is_own_country=False)
    foreign.net_client.player_id = "other"
    for frame in (_frame(), foreign):
        reports = _feed(state, frame, set())
        assert [item.subject for item in reports] == ["Martial law lifted", "Capital moved", "Martial law declared"]
        assert [item.position for item in reports] == [(20, 40), (20, 40), (0, -40)]
        assert "A → C" in reports[1].message
        assert not _feed(state, frame, {"political"})
        assert not _notices(state, frame)


def test_no_rejected_or_rolled_back_announcement(monkeypatch):
    state = political_world()
    order = CapitalAction("p", 1, 3, True)
    assert not execute_capital(state, replace(order, capital_id=4)).accepted
    assert not execute_domestic(state, DomesticAction("ai", 1, "martial_law", True)).accepted
    assert "sp2_political_events" not in state.globals
    before = state.create_checkpoint()

    def fail_after_martial_law(current, *_):
        assert current.globals["sp2_political_events"][0]["kind"] == "martial_on"
        assert current.tables["sp2_countries"]["capital_id"][0] == 3
        raise RuntimeError("failed publication")

    monkeypatch.setattr("sp2.capital.publish_capital_change", fail_after_martial_law)
    with pytest.raises(RuntimeError, match="failed publication"):
        execute_capital(state, order)
    assert state.globals == before.globals
    assert all(table.equals(state.tables[key]) for key, table in before.tables.items())


def test_command_receipts_stay_in_private_mail_even_with_a_public_event():
    state = political_world()
    assert execute_capital(state, CapitalAction("p", 1, 3, True)).accepted
    for seq, status in enumerate(("executed", "rejected"), 1):
        state.journal.append_command_result({
            "command_id": str(seq), "sequence": seq, "actor_id": "p",
            "status": status, "action_type": "CapitalAction",
        })
    frame = _frame()
    assert [item.key for item in _notices(state, frame)] == ["command.2", "command.1"]
    assert [item.key for item in _feed(state, frame, set())] == ["constitution.2", "constitution.1", "command.2"]
    assert not _feed(state, frame, {"political"})
    result = execute_domestic(state, DomesticAction("p", 1, "martial_law", False))
    assert result.accepted
    for seq, message in ((3, result.reason), (4, "Applied")):
        state.journal.append_command_result({
            "command_id": str(seq), "sequence": seq, "actor_id": "p", "message": message,
            "status": "executed", "action_type": "DomesticAction",
        })
    assert [item.key for item in _feed(state, frame, {"political"})] == ["command.4"]
    assert [item.category for item in _notices(state, frame)[:2]] == ["economic", "political"]
    frame.net_client.player_id = "other"
    assert not _notices(state, frame)
    assert len(_feed(state, frame, set())) == 3


def test_control_loss_and_recovery_use_the_committed_clock_and_no_false_destination():
    state = political_world()
    change_control(state, [(3, 2), (1, 2)])
    assert state.tables["sp2_countries"]["capital_id"][0] == REGION_CAPITAL
    event, = state.globals["sp2_political_events"]
    assert event["minute"] == 1440 and event["position"] is None
    change_control(state, [(3, 1)])
    reports = [item for item in _regional_reports(state) if item.category == "political"]
    assert [(r.subject, r.position) for r in reports] == [
        ("Capital restored", (20.0, 40.0)), ("Capital lost", None),
    ]


def test_bounded_history_keeps_latest_even_with_identical_minutes():
    state = political_world()
    for i in range(NEWS_LIMIT + 2):
        assert execute_domestic(state, DomesticAction("ai", 2, "martial_law", i % 2 == 0)).accepted
    history = state.globals["sp2_political_events"]
    assert len(history) == NEWS_LIMIT and history[0]["sequence"] == 3
    assert all(e["minute"] == 1440 for e in history)
    reports = _feed(state, _frame(), set())
    assert [r.key for r in reports] == [f"constitution.{i}" for i in range(NEWS_LIMIT + 2, 2, -1)]
