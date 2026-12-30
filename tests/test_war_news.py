"""Bilateral public events, private replies and historical camera focus."""

from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.capital import REGION_CAPITAL
from sp2.conflict_review import review_conflicts
from sp2.service_records import _feed, _regional_reports
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.war_news import publish_war_news
from test_conflict_review import _review
from test_player_notices import notices
from test_service_panels import _fixture
from test_war_reactions import _declare, _world


def _order(state, action, actor=1, ident=1):
    principal = "player" if actor == 1 else f"ai_fiscal_{actor}"
    return execute_military_action(state, SP2MilitaryAction(principal, action, actor, war_id=ident))


def _pairs(state):
    return [(e["kind"], e["country"], e["other"]) for e in state.globals["sp2_war_events"]]


def test_opening_and_ceasefire_only_cover_public_pairs():
    state = _world()
    state.globals["sp2_pending_minutes"] = 240
    assert _declare(state) == [2, 3]
    assert _pairs(state) == [("declared", 1, 2)]
    assert not _order(state, "offer_peace", 3).accepted
    state.globals["sp2_pending_minutes"] = 360
    assert _order(state, "offer_peace").accepted
    assert not _order(state, "offer_peace").accepted
    assert _pairs(state) == [("declared", 1, 2), ("settled", 1, 2)]
    assert [e["minute"] for e in state.globals["sp2_war_events"]] == [240, 360]


@pytest.mark.parametrize("join,public", [("join_attackers", True), ("join_defenders", False)])
def test_joining_publishes_only_new_offensive_declarations(join, public):
    state = _world(allied=False)
    _declare(state)
    assert _order(state, join, 3).accepted
    assert not _order(state, join, 3).accepted
    assert _pairs(state) == [("declared", 1, 2)] + ([("declared", 3, 2)] if public else [])
    assert _order(state, "offer_peace").accepted
    assert _pairs(state)[-1] == ("settled", 1, 2)


def test_same_principals_in_another_war_do_not_publish_premature_ceasefire():
    state = _world(allied=False)
    _declare(state)
    wars = state.tables["sp2_wars"]
    state.tables["sp2_wars"] = wars.vstack(wars.with_columns((pl.col("war_id") + 1).alias("war_id")))
    assert _order(state, "offer_peace").accepted
    assert _pairs(state) == [("declared", 1, 2)]
    assert _order(state, "offer_peace", ident=2).accepted
    assert _pairs(state)[-1] == ("settled", 1, 2)
    assert state.globals["sp2_war_events"][-1]["war_id"] == 2


def test_coalition_public_news_and_private_mail_do_not_duplicate_each_other():
    state = _review(third=-80.0)
    review_conflicts(state)
    assert _pairs(state) == [("declared", 2, 1), ("declared", 3, 1)]
    assert all(e["minute"] == state.time.total_minutes for e in state.globals["sp2_war_events"])
    assert _order(state, "offer_peace", 2).accepted
    assert _pairs(state)[-1] == ("settled", 2, 1)
    assert state.globals["sp2_war_events"][-1]["minute"] == state.time.total_minutes
    assert [item.subject for item in notices(state)] == ["Peace concluded", "War declared against us"]
    assert not notices(state, "observer")
    for principal in ("player", "observer"):
        frame = SimpleNamespace(net_client=SimpleNamespace(player_id=principal), is_own_country=True)
        assert [item.key for item in _feed(state, frame, set())] == ["war.3", "war.2", "war.1"]
        assert not _feed(state, frame, {"military"})


@pytest.mark.parametrize("regional", [False, True])
def test_goto_uses_country_a_capital_at_publication_and_leaves_selection_alone(regional):
    state, context, windows = _fixture()
    context = replace(context, focus_point=Mock())
    table = "sp2_regions" if regional else "sp2_cities"
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("capital_id", [1, REGION_CAPITAL | 7 if regional else 7])
    )
    state.tables[table] = pl.DataFrame({"id": [7], "longitude": [90.0], "latitude": [-45.0]})
    publish_war_news(state, 4, 2, [1], minute=100)
    state.tables[table] = state.tables[table].clear()
    slots = context.ui.slots.return_value
    slots.hitbox.side_effect = lambda slot, key, **kw: key == "news.item.war.1"
    slots.button.return_value = True
    windows["NEWS_LOG"].render(state, context)
    context.focus_point.assert_called_once_with(0.75, 0.75)
    context.select_target.assert_not_called()
    context.net_client.send_action.assert_not_called()
    assert _regional_reports(state)[0].country == 2
    slots.toggle.side_effect = lambda slot, current, *a, **kw: (slot == "togFilterMilitary", False)
    windows["NEWS_LOG"].render(state, context)
    assert slots.button.call_args.kwargs["enabled"] is False
    assert context.focus_point.call_count == 1


@pytest.mark.parametrize("ids,lon", [([], []), ([7, 7], [0.0, 20.0]), ([7], [181.0]), ([7], [float("nan")])])
def test_unobserved_capital_never_invents_a_camera_position(ids, lon):
    state, context, windows = _fixture()
    context = replace(context, focus_point=Mock())
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(7).alias("capital_id"))
    state.tables["sp2_cities"] = pl.DataFrame({"id": ids, "longitude": lon, "latitude": lon})
    publish_war_news(state, 4, 2, [1], minute=100)
    slots = context.ui.slots.return_value
    slots.hitbox.side_effect = lambda slot, key, **kw: key == "news.item.war.1"
    windows["NEWS_LOG"].render(state, context)
    assert slots.button.call_args.kwargs["enabled"] is False
    context.focus_point.assert_not_called()


def test_public_history_stays_bounded_and_interleaves_by_time():
    state, context, _ = _fixture()
    for minute in range(1, 53):
        publish_war_news(state, minute, 1, [2], minute=minute)
    records = state.globals["sp2_war_events"]
    assert [event["sequence"] for event in records] == list(range(3, 53))
    state.globals["sp2_control_events"] = [
        {"minute": 51, "sequence": 1, "region": 17, "country": 1, "owner": 2},
    ]
    rows = _feed(state, context, set())
    assert [item.key for item in rows[:4]] == ["war.52", "war.51", "control.1", "war.50"]
    assert sum(item.category == "military" for item in rows) == 50
    assert any(item.category == "economic" for item in rows)
