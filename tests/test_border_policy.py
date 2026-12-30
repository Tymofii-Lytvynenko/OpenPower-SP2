"""Border changes must settle once, before other Internal_Laws edits."""

import polars as pl
import pytest
from sp2.domestic import DomesticAction, execute_domestic
from sp2.internal_laws import InternalLawsAction, execute_laws
from sp2.service_records import _feed, _notices
from test_internal_laws import world
from test_politics_panels import _frame


def border_world():
    state = world()
    state.globals.update(sp2_player_id="p", sp2_pending_minutes=240)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("emigration_closed", [False, True]),
        pl.Series("immigration_closed", [False, False]),
        pl.lit(True).alias("freedom_of_demonstration"),
        pl.lit(0.7).alias("gvt_stability_expected"),
    )
    state.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [2], "country_b": [1], "relation": [99.0],
    })
    return state


def test_border_batch_clamps_in_sdk_order_before_laws():
    state = border_world()
    order = InternalLawsAction("p", 1, (
        ("immigration_closed", 0, True), ("emigration_closed", 0, True),
    ))
    assert execute_laws(state, order).accepted
    assert state.tables["sp2_relations"]["relation"].item() == 95
    assert state.tables["sp2_countries"]["gvt_stability"][0] == pytest.approx(0.76)
    assert execute_laws(state, order).accepted
    assert state.tables["sp2_relations"]["relation"].item() == 95
    events = state.globals["sp2_political_events"]
    assert [(e["kind"], e["minute"]) for e in events] == [
        ("emigration_closed", 240), ("immigration_closed", 240),
    ]
    assert execute_domestic(state, DomesticAction("p", 1, "emigration_closed", False)).accepted
    assert state.tables["sp2_countries"]["gvt_stability"][0] == pytest.approx(0.76 * 0.99)
    assert state.tables["sp2_relations"]["relation"].item() == 90
    assert execute_domestic(state, DomesticAction("p", 1, "immigration_closed", False)).accepted
    assert state.tables["sp2_countries"]["gvt_stability"][0] == pytest.approx(0.76 * 0.99)
    assert state.tables["sp2_relations"]["relation"].item() == 95
    observer = _frame()
    observer.net_client.player_id = "observer"
    assert [n.subject for n in _feed(state, observer, set())] == [
        "Immigration opened", "Emigration opened", "Immigration closed", "Emigration closed",
    ]
    assert not _feed(state, observer, {"political"})


@pytest.mark.parametrize("failure", [
    "grant", "inactive", "missing", "duplicate", "unknown", "null", "nan", "peer",
    "language", "party", "regime", "stability",
])
def test_invalid_policy_never_leaves_half_a_transition(failure):
    state = border_world()
    pairs = state.tables["sp2_relations"]
    countries = state.tables["sp2_countries"]
    changes = (("emigration_closed", 0, True), ("immigration_closed", 0, True))
    if failure == "missing":
        pairs = pairs.clear()
    elif failure == "duplicate":
        pairs = pl.concat([pairs, pairs])
    elif failure == "unknown":
        pairs = pairs.with_columns(pl.lit(3).alias("country_a"))
    elif failure in ("null", "nan"):
        pairs = pairs.with_columns(pl.lit(None if failure == "null" else float("nan"), dtype=pl.Float64).alias("relation"))
    elif failure == "peer":
        countries = countries.with_columns(pl.Series("immigration_closed", [False, None]))
    elif failure == "inactive":
        countries = countries.with_columns(pl.Series("activated", [False, True]))
    elif failure == "language":
        changes += (("language", 4, "illegal"),)
    elif failure == "party":
        changes += (("party_banned", 1, True),)
    elif failure == "regime":
        countries = countries.with_columns(
            pl.lit(0.101).alias("gvt_stability"), pl.lit(0.09).alias("gvt_stability_expected"),
        )
    elif failure == "stability":
        countries = countries.drop("gvt_stability")
    state.tables.update(sp2_relations=pairs, sp2_countries=countries)
    before = dict(state.tables)
    result = execute_laws(state, InternalLawsAction("ai" if failure == "grant" else "p", 1, changes))
    assert not result.accepted
    assert all(state.tables[name].equals(table) for name, table in before.items())
    assert not state.globals.get("sp2_political_events")


@pytest.mark.parametrize("expected,speech", [(0.15, True), (0.09, False)])
def test_low_stability_checks_expectation_and_freedoms(expected, speech):
    state = border_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.101).alias("gvt_stability"), pl.lit(expected).alias("gvt_stability_expected"),
        pl.lit(speech).alias("freedom_of_speech"),
    )
    assert execute_domestic(state, DomesticAction("p", 1, "emigration_closed", True)).accepted
    row = state.tables["sp2_countries"].row(0, named=True)
    assert row["gvt_type"] == 9 and row["gvt_stability"] == pytest.approx(0.09595)


@pytest.mark.parametrize("expected,accepted", [(0.19, True), (0.21, False)])
def test_anarchy_recovery_requires_both_measures(expected, accepted):
    state = border_world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1).alias("gvt_type"), pl.lit(expected).alias("gvt_stability_expected"),
    )
    result = execute_domestic(state, DomesticAction("p", 1, "emigration_closed", True))
    assert result.accepted is accepted
    assert state.tables["sp2_countries"]["gvt_type"][0] == 1
    assert bool(state.globals.get("sp2_political_events")) is accepted


def test_border_receipt_is_private_and_does_not_duplicate_the_report():
    state = border_world()
    result = execute_laws(state, InternalLawsAction("p", 1, (("immigration_closed", 0, True),)))
    assert result.accepted
    state.journal.append_command_result({
        "command_id": "1", "sequence": 1, "actor_id": "p", "message": result.reason,
        "status": "executed", "action_type": "InternalLawsAction",
    })
    frame = _frame()
    assert [n.key for n in _notices(state, frame)] == ["command.1"]
    assert [n.subject for n in _feed(state, frame, set())] == ["Immigration closed"]
    frame.net_client.player_id = "observer"
    assert not _notices(state, frame)
