"""SDK thresholds, consent and authority on the shared membership review."""

from itertools import product

import polars as pl
import pytest
from sp2 import alliance_policy
from sp2.country_management import PARTNERSHIP_INTERVAL
from sp2.open_membership import review_membership
from sp2.systems import sp2_diplomacy
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
)
from sp2.systems.treaty_access import active_allies
from test_open_membership import public_world
from test_player_notices import notices

TERMS = [0, 0, 0, 0, 0, 1]


def _state(*, public=False, ranks=(1, 6, 18), scores=(70.0, 0.0, 0.0), **fields):
    state = public_world(TREATY_ALLIANCE, **{"conditions": TERMS, **fields})
    t = state.tables
    t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("military_rank", ranks))
    if not public:
        t["sp2_treaties"] = t["sp2_treaties"].clear()
    t["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 2, 3], "country_b": [2, 3, 1], "relation": list(scores),
    })
    return state


@pytest.mark.parametrize("score,distance", list(product([59.99, 60.0, 60.01, 100.0], [-6, -5, -1, 1, 5, 6])))
def test_private_offer_thresholds_and_no_player_consent(score, distance):
    state = _state(ranks=(10, 10 + distance, 30), scores=(score, 0.0, 0.0))
    review_membership(state)
    treaties = state.tables["sp2_treaties"]
    if score <= 60 or abs(distance) > 5:
        assert treaties.is_empty()
        return
    row, = treaties.iter_rows(named=True)
    assert row["treaty_type"] == TREATY_ALLIANCE and row["is_private"] and not row["is_active"]
    assert row["side_a_active"] == [2] and row["side_a_pending"] == [1] and row["conditions"] == TERMS
    assert not active_allies(treaties, 1)
    assert not state.globals.get("sp2_player_proposals")
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert treaties.equals(state.tables["sp2_treaties"])
    assert execute_diplomatic_action(state, SP2DiplomaticAction(
        "owner", "leave_treaty", 1, treaty_id=row["treaty_id"],
    )).accepted
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_treaties"].height == 1
    assert state.tables["sp2_treaties"]["side_a_pending"].to_list() == [[]]


@pytest.mark.parametrize("fields", [
    {}, {"is_private": True}, {"is_active": False}, {"side_a_suspended": [2]},
    {"side_a_originals": [1, 2, 3]}, {"side_a_pending": [2]}, {"pressure_members": [2]},
    {"eligible_countries": [1, 3]}, {"conditions": [0] * 6}, {"conditions": []},
])
def test_existing_public_alliance_checks_every_member_and_server_terms(fields):
    state = _state(public=True, scores=(60.0, 60.0, 0.0), **fields)
    before = state.tables["sp2_treaties"]
    review_membership(state)
    after = state.tables["sp2_treaties"]
    if fields:
        assert after.equals(before)
    else:
        assert active_allies(after, 2) == {1, 3} and after.height == 1


@pytest.mark.parametrize("case", [
    "paused", "off", "legacy", "early", "grant", "player", "anarchy", "inactive",
    "duplicate", "unknown", "nonfinite", "rank", "hostile", "unranked",
])
def test_missing_authority_or_evidence_blocks_creation(case):
    state = _state()
    t = state.tables
    g = state.globals
    if case == "paused":
        state.time.is_paused = True
    elif case == "off":
        g["sp2_foreign_management"] = False
    elif case == "legacy":
        del g["sp2_next_membership_review"]
    elif case == "early":
        state.time.total_minutes -= 1
    elif case == "grant":
        g["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif case == "player":
        g["sp2_controller_countries"]["owner"] = 3
    elif case == "anarchy":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("gvt_type", [9, 1, 9]))
    elif case == "inactive":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("activated", [False, True, True]))
    elif case == "duplicate":
        t["sp2_relations"] = t["sp2_relations"].vstack(pl.DataFrame({
            "country_a": [2], "country_b": [1], "relation": [80.0],
        }))
    elif case == "unknown":
        t["sp2_relations"] = t["sp2_relations"].slice(1)
    elif case == "nonfinite":
        t["sp2_relations"] = t["sp2_relations"].with_columns(pl.lit(float("nan")).alias("relation"))
    elif case == "hostile":
        t["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    elif case == "unranked":
        t["sp2_countries"] = t["sp2_countries"].drop("military_rank")
    else:
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.lit(0).alias("military_rank"))
    before = state.create_checkpoint()
    review_membership(state)
    for key, table in before.tables.items():
        assert table.equals(state.tables[key]), key
    assert before.table_revisions == state._table_revisions


@pytest.mark.parametrize("third_tie", [59.0, 60.0])
def test_multilateral_response_considers_pending_player_without_answering_for_them(third_tie):
    state = _state(ranks=(1, 2, 3), scores=(70.0, 70.0, third_tie))
    review_membership(state)
    row, = state.tables["sp2_treaties"].iter_rows(named=True)
    assert row["side_a_originals"] == [2, 1, 3]
    assert row["side_a_pending"] == [1]
    assert row["side_a_active"] == ([2, 3] if third_tie == 60 else [2])
    assert row["is_active"] == (third_tie == 60)
    assert not active_allies(state.tables["sp2_treaties"], 1)


def test_failed_foreign_reply_rolls_back_offer_costs_and_identifier(monkeypatch):
    state = _state(ranks=(20, 2, 3), scores=(0.0, 70.0, 0.0))
    seen = []

    def reject_join(world, action):
        seen.append(action.action_type)
        if action.action_type == "join_treaty":
            return SP2DiplomaticActionResult(False, "grant expired")
        return execute_diplomatic_action(world, action)

    monkeypatch.setattr(alliance_policy, "execute_diplomatic_action", reject_join)
    before = state.create_checkpoint()
    review_membership(state)
    assert seen and "join_treaty" in seen
    assert state._table_revisions == before.table_revisions
    assert state.globals == {**before.globals, "sp2_next_membership_review": 2 * PARTNERSHIP_INTERVAL}
    for key, table in before.tables.items():
        assert table.equals(state.tables[key]), key


@pytest.mark.parametrize("existing", [3, 4])
def test_sponsor_counts_personal_memberships_before_asking(existing):
    state = _state(public=True, is_private=True, side_a_active=[2, 3], side_a_originals=[2, 3])
    table = state.tables["sp2_treaties"]
    state.tables["sp2_treaties"] = pl.concat([
        table.with_columns((pl.col("treaty_id") + i).alias("treaty_id")) for i in range(existing)
    ])
    review_membership(state)
    assert state.tables["sp2_treaties"].height == existing + (existing == 3)


def test_public_entry_precedes_private_sponsorship():
    state = _state(public=True, ranks=(1, 2, 3), scores=(70.0, 80.0, 20.0))
    review_membership(state)
    treaties = state.tables["sp2_treaties"]
    assert treaties.height == 1 and active_allies(treaties, 2) == {1, 3}
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(treaties)


def test_existing_allies_alone_are_not_a_new_private_agreement():
    state = _state(public=True, ranks=(1, 2, 3), scores=(70.0, 0.0, 0.0),
                   side_a_active=[1, 2, 3], side_a_originals=[1, 2, 3], is_private=True)
    before = state.tables["sp2_treaties"]
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(before)


def test_two_foreign_grants_can_form_a_pair_without_changing_the_player():
    state = _state(ranks=(20, 2, 3), scores=(0.0, 70.0, 0.0))
    review_membership(state)
    treaties = state.tables["sp2_treaties"]
    assert treaties.height == 1 and active_allies(treaties, 2) == {3}
    assert active_allies(treaties, 3) == {2} and not active_allies(treaties, 1)
    assert "ai_fiscal_1" not in state.globals["sp2_controllers"]
    assert state.globals["sp2_controller_countries"]["owner"] == 1


@pytest.mark.parametrize("other", [-101.0, 59.99, 100.01, float("nan")])
def test_public_entry_needs_valid_affinity_with_each_member(other):
    state = _state(public=True, scores=(60.0, other, 0.0), ranks=(1, 30, 50))
    before = state.tables["sp2_treaties"]
    review_membership(state)
    assert before.equals(state.tables["sp2_treaties"])


@pytest.mark.parametrize("private,score", list(product([True, False], [-101.0, -100.0, -20.01, -20.0, -19.99, float("nan")])))
def test_existing_alliance_has_a_separate_departure_threshold(private, score):
    state = _state(public=True, is_private=private, name="Accord", scores=(0.0, 0.0, score))
    before = state.tables["sp2_treaties"]
    review_membership(state)
    if not -100 <= score < -20:
        assert before.equals(state.tables["sp2_treaties"])
        assert "sp2_response_history" not in state.tables
        return
    row, = state.tables["sp2_treaties"].iter_rows(named=True)
    assert not row["is_active"] and row["side_a_active"] == [1]
    assert row["country_costs"] is None and row["side_a_originals"] == [1, 3]
    assert state.tables["sp2_response_history"].select(
        "proposal_id", "player_country", "responder_country", "outcome",
    ).rows() == [(6, 1, 3, "withdraw")]
    message, = notices(state, "owner")
    assert "left" in message.subject and "Accord" in message.message and message.treaty_id is None
    assert not notices(state, "observer")
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_response_history"].height == 1


@pytest.mark.parametrize("case", [
    "paused", "early", "manual", "grant", "inactive", "pending", "duplicate", "missing", "suspended_partner",
])
def test_alliance_exit_needs_a_live_grant_and_observed_partner(case):
    state = _state(public=True, scores=(0.0, 0.0, -80.0))
    tables = state.tables
    if case == "paused":
        state.time.is_paused = True
    elif case == "early":
        state.time.total_minutes -= 1
    elif case == "manual":
        state.globals["sp2_foreign_management"] = False
    elif case == "grant":
        state.globals["sp2_controller_countries"]["ai_fiscal_3"] = 1
    elif case == "inactive":
        tables["sp2_countries"] = tables["sp2_countries"].with_columns((pl.col("id") != 1).alias("activated"))
    elif case == "pending":
        tables["sp2_treaties"] = tables["sp2_treaties"].with_columns(side_a_pending=pl.lit([2]))
    elif case == "duplicate":
        tables["sp2_relations"] = tables["sp2_relations"].vstack(pl.DataFrame({
            "country_a": [1], "country_b": [3], "relation": [1.0],
        }))
    elif case == "missing":
        tables["sp2_relations"] = tables["sp2_relations"].head(2)
    else:
        tables["sp2_treaties"] = tables["sp2_treaties"].with_columns(
            side_a_active=pl.lit([2, 3]), side_a_suspended=pl.lit([1]),
        )
    before = tables["sp2_treaties"]
    review_membership(state)
    assert before.equals(state.tables["sp2_treaties"])
    assert "sp2_response_history" not in state.tables


def test_departures_recheck_live_members_and_limit_each_actor_to_one_exit(monkeypatch):
    writes = []
    write = sp2_diplomacy._write_treaty_rows

    def record(state, rows):
        writes.append(len(rows))
        write(state, rows)

    monkeypatch.setattr(sp2_diplomacy, "_write_treaty_rows", record)
    state = _state(public=True, scores=(0.0, -30.0, 0.0), side_a_active=[3, 2, 1], side_a_originals=[3, 2, 1])
    first = state.tables["sp2_treaties"]
    state.tables["sp2_treaties"] = pl.concat([first.with_columns(treaty_id=pl.lit(8, pl.Int64)), first])
    review_membership(state)
    rows = state.tables["sp2_treaties"].sort("treaty_id")
    assert rows["side_a_active"].to_list() == [[3, 1], [2, 1]]
    assert rows["is_active"].all()
    assert state.tables["sp2_response_history"].select("proposal_id", "responder_country").rows() == [(6, 2), (8, 3)]
    assert writes == [2]


def test_second_failed_notice_reverts_the_whole_review(monkeypatch):
    state = _state(public=True, scores=(0.0, -30.0, 0.0), side_a_active=[3, 2, 1], side_a_originals=[3, 2, 1])
    first = state.tables["sp2_treaties"]
    state.tables["sp2_treaties"] = pl.concat([first, first.with_columns(treaty_id=pl.lit(8, pl.Int64))])
    before = state.create_checkpoint()
    update = type(state).update_table

    def fail_second(game, name, frame):
        if name == "sp2_response_history" and frame.height == 2:
            raise RuntimeError("notice unavailable")
        update(game, name, frame)

    monkeypatch.setattr(type(state), "update_table", fail_second)
    with pytest.raises(RuntimeError, match="notice unavailable"):
        review_membership(state)
    assert before.globals == state.globals
    assert before.tables.keys() == state.tables.keys()
    assert all(frame.equals(state.tables[name]) for name, frame in before.tables.items())


def test_unrelated_alliance_exit_is_private():
    state = _state(public=True, side_a_active=[2, 3], side_a_originals=[2, 3], scores=(0.0, -60.0, 0.0))
    review_membership(state)
    assert not active_allies(state.tables["sp2_treaties"], 3)
    assert "sp2_response_history" not in state.tables


def test_imported_alliance_can_be_reviewed_before_the_first_local_invitation():
    state = _state(public=True, scores=(0.0, 0.0, -21.0))
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].drop("side_a_pending", "side_b_pending")
    review_membership(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[1]]
    assert state.tables["sp2_response_history"]["responder_country"].item() == 3


def test_suspended_member_can_withdraw_without_admission_rank_or_pressure():
    state = _state(
        public=True, side_a_suspended=[2], side_a_originals=[1, 3, 2], scores=(-21.0, 0.0, 0.0),
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].drop("military_rank")
    review_membership(state)
    row, = state.tables["sp2_treaties"].iter_rows(named=True)
    assert row["side_a_active"] == [1, 3] and row["is_active"] and row["side_a_suspended"] == []
    assert state.tables["sp2_response_history"]["responder_country"].item() == 2


def test_departure_rolls_back_if_its_notice_cannot_commit():
    state = _state(public=True, scores=(0.0, 0.0, -80.0))
    state.globals["sp2_response_sequence"] = -1
    before = state.tables["sp2_treaties"]
    with pytest.raises(ValueError, match="response sequence"):
        review_membership(state)
    assert before.equals(state.tables["sp2_treaties"])
    assert state.globals["sp2_next_membership_review"] == state.time.total_minutes
