"""Opposition status changes in the original Internal_Laws workflow."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.domestic import DomesticAction, execute_domestic
from sp2.internal_laws import InternalLawsAction, execute_laws
from sp2.service_records import _feed, _notices
from test_internal_laws import world
from test_politics_panels import _frame

BAN = DomesticAction("p", 1, "party_banned", True, 14)


def test_direct_and_batched_status_share_ratings_news_and_idempotence():
    direct, batch = world(), world()
    for state in (direct, batch):
        state.globals.update(sp2_player_id="p", sp2_party_labels={"70": "Test Party"}, sp2_pending_minutes=240)
        state.tables["sp2_parties"] = state.tables["sp2_parties"].with_columns(pl.Series("name_id", [70, 80, 90]))
    command = InternalLawsAction("p", 1, (("party_banned", 14, True),))
    result = execute_laws(batch, command)
    assert result.accepted and execute_domestic(direct, BAN) == result
    assert execute_domestic(direct, BAN).reason == execute_laws(batch, command).reason == "Unchanged"
    for key, frame in direct.tables.items():
        assert frame.equals(batch.tables[key]), key
    assert batch.globals == direct.globals
    event, = batch.globals["sp2_political_events"]
    assert (event["minute"], event["country"], event["party"], event["name_id"]) == (240, 1, 14, 70)
    batch.journal.append_command_result({
        "command_id": "1", "sequence": 1, "actor_id": "p", "message": result.reason,
        "status": "executed", "action_type": "InternalLawsAction",
    })
    frame = _frame()
    assert [item.key for item in _notices(batch, frame)] == ["command.1"]
    report, = _feed(batch, frame, set())
    assert report.subject == "Party prohibited" and "Test Party" in report.message
    assert not _feed(batch, frame, {"political"})
    assert execute_domestic(batch, replace(BAN, value=False)).accepted
    row = batch.tables["sp2_countries"].row(0, named=True)
    assert row["gvt_approval"] == pytest.approx(0.5 * 0.875 * 1.125)
    assert row["gvt_stability"] == pytest.approx(0.8 * 0.875 * 1.125)
    assert _feed(batch, frame, set())[0].subject == "Party legalized"


def test_mixed_status_and_language_edits_use_post_language_stability():
    state = world()
    result = execute_laws(state, InternalLawsAction("p", 1, (
        ("party_banned", 14, True), ("language", 4, "legal"),
    )))
    assert result.accepted
    row = state.tables["sp2_countries"].row(0, named=True)
    assert row["gvt_stability"] == pytest.approx(0.8 * (1 - 0.25 * 0.2) * 0.875)
    assert row["gvt_approval"] == pytest.approx(0.5 * (1 - 0.25 * 0.15) * 0.875)


def test_prohibiting_last_opposition_rolls_back_the_batch_including_borders():
    state = world()
    before = dict(state.tables)
    result = execute_laws(state, InternalLawsAction("p", 1, (
        ("party_banned", 14, True), ("immigration_closed", 0, False), ("party_banned", 15, True),
    )))
    assert not result.accepted and "two legal parties" in result.reason
    assert not state.globals.get("sp2_political_events")
    assert all(state.tables[k].equals(v) for k, v in before.items())
    assert execute_domestic(state, BAN).accepted
    swap = (("party_banned", 15, True), ("party_banned", 14, False))
    assert execute_laws(state, InternalLawsAction("p", 1, swap)).accepted
    assert state.tables["sp2_parties"]["status"].to_list() == [1, 1, 2]


@pytest.mark.parametrize("issue", [
    "incumbent", "grant", "single", "other", "leader", "duplicate", "missing",
    "nan", "negative", "too_large", "inactive", "anarchy", "stability", "approval",
])
def test_invalid_party_action_cannot_mutate_state(issue):
    state = world()
    action = BAN
    countries = state.tables["sp2_countries"]
    parties = state.tables["sp2_parties"]
    if issue == "incumbent":
        action = replace(action, party_id=1)
    elif issue == "grant":
        action = replace(action, player_id="ai")
    elif issue == "single":
        countries = countries.with_columns(pl.lit(8).alias("gvt_type"))
        action = replace(action, value=False)
        parties = parties.with_columns(pl.Series("status", [2, 1, 1]))
    elif issue == "other":
        parties = parties.with_columns(pl.Series("gvt_type", [5, 9, 9]))
    elif issue == "leader":
        countries = countries.with_columns(pl.lit(15).alias("leader_party_id"))
    elif issue == "duplicate":
        parties = pl.concat([parties, parties.head(1)])
    elif issue == "missing":
        parties = parties.drop("percentage")
    elif issue in ("nan", "negative", "too_large"):
        amount = {"nan": float("nan"), "negative": -0.01, "too_large": 1.1}[issue]
        parties = parties.with_columns(pl.lit(amount).alias("percentage"))
    elif issue == "inactive":
        countries = countries.with_columns(pl.lit(False).alias("activated"))
    elif issue == "anarchy":
        countries = countries.with_columns(
            pl.lit(0.11).alias("gvt_stability"), pl.lit(0.09).alias("gvt_stability_expected"),
            pl.lit(True).alias("freedom_of_demonstration"),
        )
    else:
        countries = countries.drop("gvt_" + issue)
    state.tables.update(sp2_countries=countries, sp2_parties=parties)
    before = dict(state.tables)
    assert not execute_domestic(state, action).accepted
    assert all(state.tables[k].equals(v) for k, v in before.items())
    assert not state.globals.get("sp2_political_events")
