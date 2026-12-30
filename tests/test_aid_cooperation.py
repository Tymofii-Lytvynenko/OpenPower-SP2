"""Foreign administrations can request and offer aid through treaties."""

import polars as pl
import pytest
from sp2 import aid_cooperation
from sp2.country_management import PARTNERSHIP_INTERVAL
from sp2.open_membership import review_membership
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_AID,
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
    execute_foreign_departures,
)
from sp2.treaty_departures import review_departures
from sp2.treaty_finance import annual_transfers
from test_open_membership import public_world


def _world(*, human=1, relation=61.0):
    state = public_world(relation=relation, human=human)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    state.tables["sp2_relations"] = state.tables["sp2_relations"].head(1)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("budget_revenue_tax", [3e9, 100e6, 100e6]),
        pl.Series("budget_expense_security", [2e9, 300e6, 0.0]),
        pl.Series("economic_strength", [100.0, 1.0, 1.0]),
    )
    return state


def _group_world(human=1):
    state = _world(human=human)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("budget_revenue_tax", [3e9, 100e6, 3e9]),
        pl.Series("budget_expense_security", [2e9, 300e6, 2e9]),
        pl.Series("economic_strength", [100.0, 1.0, 100.0]),
    )
    state.tables["sp2_relations"] = state.tables["sp2_relations"].vstack(pl.DataFrame({
        "country_a": [3], "country_b": [2], "relation": [61.0],
    }))
    return state


def _signed_group(human=2):
    state = _group_world(human)
    request = execute_diplomatic_action(state, SP2DiplomaticAction(
        "owner" if human == 2 else "ai_fiscal_2", "create_treaty", 2,
        treaty_type=TREATY_ECONOMIC_AID, side="B", side_a_invitees=(1, 3),
    ))
    assert request.accepted
    for cid, principal in ((1, "owner" if human == 1 else "ai_fiscal_1"), (3, "ai_fiscal_3")):
        assert execute_diplomatic_action(
            state, SP2DiplomaticAction(principal, "join_treaty", cid, treaty_id=request.treaty_id, side="A"),
        ).accepted
    return state, request.treaty_id


@pytest.mark.parametrize(("case", "expected"), [
    ("relations", {1}), ("threshold", set()), ("rank", {1}), ("missing_pair", set()),
    ("cost", {1}), ("redistribution", {1, 3}), ("player", set()),
])
def test_incumbent_donors_review_the_current_roster(case, expected):
    state, ident = _signed_group(1 if case == "player" else 2)
    countries = state.tables["sp2_countries"]
    ties = state.tables["sp2_relations"]
    if case in ("relations", "threshold", "redistribution", "player"):
        state.tables["sp2_relations"] = ties.with_columns(
            pl.when(pl.col("country_a") == 1).then(-20.0 if case == "threshold" else -20.01)
            .otherwise(pl.col("relation")).alias("relation")
        )
    if case == "missing_pair":
        state.tables["sp2_relations"] = ties.tail(1)
    if case == "rank":
        state.tables["sp2_countries"] = countries.with_columns(pl.Series("economic_rank", [4, 3, 2]))
    if case in ("cost", "redistribution"):
        revenue = [1.9e9, 100e6, 3e9] if case == "cost" else [3e9, 100e6, 2e9]
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.Series("budget_revenue_tax", revenue)
        )
    before = state.tables["sp2_treaties"]
    assert review_departures(state) == expected
    row = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident).row(0, named=True)
    assert row["side_a_active"] == sorted({1, 3} - expected)
    assert row["side_b_active"] == [2] and row["is_active"] == (expected != {1, 3})
    assert not review_departures(state)
    if not expected:
        assert before.equals(state.tables["sp2_treaties"])
        assert "sp2_response_history" not in state.tables
        return
    notices = state.tables["sp2_response_history"]
    assert notices.select("responder_country", "outcome").rows() == [(cid, "withdraw") for cid in sorted(expected)]
    transfers = annual_transfers(state.tables["sp2_countries"], state.tables["sp2_treaties"], [0.0] * 3)
    assert transfers["budget_revenue_foreign_aid"].to_list() == pytest.approx(
        [0, 0 if expected == {1, 3} else 20e6, 0]
    )


def test_aid_departure_batch_cannot_remove_an_unanswered_invitation():
    state = _group_world()
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    ident = row["treaty_id"]
    before = state.create_checkpoint()
    orders = [
        SP2DiplomaticAction("ai_fiscal_3", "leave_treaty", 3, treaty_id=ident),
        SP2DiplomaticAction("owner", "leave_treaty", 1, treaty_id=ident),
    ]
    assert not execute_foreign_departures(state, orders).accepted
    assert before.globals == state.globals and before.table_revisions == dict(state.table_revisions)
    assert all(table.equals(state.tables[key]) for key, table in before.tables.items())
    assert execute_foreign_departures(state, orders[:1]).accepted
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert not row["is_active"] and row["side_a_pending"] == [1]
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["withdraw"]


def test_pending_donor_budget_is_not_used_to_review_an_incumbent():
    state = _group_world()
    review_membership(state)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.when(pl.col("id") == 1).then(None).otherwise(pl.col("budget_revenue_tax")).alias("budget_revenue_tax")
    )
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.when(pl.col("country_a") == 3).then(-50.0).otherwise(pl.col("relation")).alias("relation")
    )
    assert review_departures(state) == {3}
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_pending"] == [1] and not row["is_active"]


@pytest.mark.parametrize("reply", ["join_treaty", "leave_treaty"])
def test_group_request_settles_only_agreed_shares(reply):
    state = _group_world()
    accounts = state.tables["sp2_countries"]
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_originals"] == [1, 3] and row["side_a_active"] == [3]
    assert row["side_a_pending"] == [1] and row["side_b_active"] == [2] and row["is_active"]
    pending = annual_transfers(accounts, state.tables["sp2_treaties"], [0.0] * 3)
    assert pending["budget_expense_foreign_aid"].to_list() == pytest.approx([0, 0, 20e6])
    assert state.tables["sp2_countries"].equals(accounts)
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("owner", reply, 1, treaty_id=row["treaty_id"], side="A"),
    ).accepted
    after = state.tables["sp2_treaties"].row(0, named=True)
    assert not after["side_a_pending"] and after["is_active"]
    settled = annual_transfers(accounts, state.tables["sp2_treaties"], [0.0] * 3)
    paid = settled["budget_expense_foreign_aid"]
    if reply == "join_treaty":
        assert paid.to_list() == pytest.approx([15e6, 0, 15e6])
    else:
        assert paid.equals(pending["budget_expense_foreign_aid"])
    assert settled["budget_revenue_foreign_aid"].to_list() == pytest.approx([0, paid.sum(), 0])


@pytest.mark.parametrize("blocked", ["war", "fees_while_pending"])
def test_group_request_falls_back_to_a_viable_single_donor(blocked):
    state = _group_world()
    if blocked == "war":
        state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[3]], "defending_side": [[1]]})
    else:
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.Series("budget_revenue_tax", [3e9, 100e6, 2.143e9])
        )
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_originals"] == [1] and row["side_a_pending"] == [1]


def test_second_managed_refusal_rolls_back_the_entire_group_request(monkeypatch):
    state = _group_world()
    accounts = state.tables["sp2_countries"]
    state.tables["sp2_countries"] = accounts.vstack(accounts.tail(1).with_columns(pl.lit(4, dtype=pl.Int64).alias("id")))
    state.globals["sp2_player_country_id"] = 4
    state.globals["sp2_controller_countries"].update({"owner": 4, "ai_fiscal_1": 1})
    state.globals["sp2_controllers"]["ai_fiscal_1"] = {
        "config": {"player_id": "ai_fiscal_1", "country_id": 1, "objective": "pilot"},
    }
    before = state.create_checkpoint()
    calls = []

    def reject_second(game, action):
        calls.append((action.player_id, action.action_type))
        if action.player_id == "ai_fiscal_3":
            return SP2DiplomaticActionResult(False, "Consent unavailable")
        return execute_diplomatic_action(game, action)

    with monkeypatch.context() as patch:
        patch.setattr(aid_cooperation, "execute_diplomatic_action", reject_second)
        review_membership(state)
    assert calls == [
        ("ai_fiscal_2", "create_treaty"),
        ("ai_fiscal_1", "join_treaty"),
        ("ai_fiscal_3", "join_treaty"),
    ]
    assert all(state.tables[name].equals(table) for name, table in before.tables.items())
    assert dict(state.table_revisions) == before.table_revisions
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_active"] == [1, 3] and row["side_b_active"] == [2]
    assert row["is_active"] and not row["side_a_pending"]


@pytest.mark.parametrize("reply", ["join_treaty", "leave_treaty"])
def test_player_donor_can_accept_or_decline_a_foreign_request(reply):
    state = _world()
    accounts = state.tables["sp2_countries"]
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["treaty_type"] == TREATY_ECONOMIC_AID and row["is_private"]
    assert row["side_a_active"] == [] and row["side_a_pending"] == [1]
    assert row["side_b_active"] == [2] and not row["is_active"]
    assert row["conditions"] == [0, 0, 0, 0, 0, 1]
    assert state.tables["sp2_countries"].equals(accounts)
    assert not state.globals.get("sp2_player_proposals")
    again = state.tables["sp2_treaties"]
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert again.equals(state.tables["sp2_treaties"])
    assert not execute_diplomatic_action(
        state, SP2DiplomaticAction("ai_fiscal_3", reply, 1, treaty_id=row["treaty_id"]),
    ).accepted
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("owner", reply, 1, treaty_id=row["treaty_id"]),
    ).accepted
    settled = annual_transfers(accounts, state.tables["sp2_treaties"], [0.0] * 3)
    paid = settled["budget_expense_foreign_aid"]
    received = settled["budget_revenue_foreign_aid"]
    if reply == "join_treaty":
        assert paid.to_list() == pytest.approx([20e6, 0, 0])
        assert received.to_list() == pytest.approx([0, 20e6, 0])
    else:
        assert paid.sum() == received.sum() == 0
        after = state.tables["sp2_treaties"]
        state.time.total_minutes += PARTNERSHIP_INTERVAL
        review_membership(state)
        assert state.tables["sp2_treaties"].equals(after)


@pytest.mark.parametrize(("relation", "sponsor", "invitee"), [(61.0, 2, 1), (21.0, 1, 2)])
def test_managed_response_uses_own_grant_and_rolls_back_on_failure(monkeypatch, relation, sponsor, invitee):
    state = _world(human=3, relation=relation)
    before = state.create_checkpoint()
    calls = []

    def reject(game, action):
        calls.append((action.player_id, action.actor_country_id, action.action_type))
        if action.action_type == "join_treaty":
            return SP2DiplomaticActionResult(False, "Cannot consent")
        return execute_diplomatic_action(game, action)

    with monkeypatch.context() as patch:
        patch.setattr(aid_cooperation, "execute_diplomatic_action", reject)
        review_membership(state)
    assert calls == [
        (f"ai_fiscal_{sponsor}", sponsor, "create_treaty"),
        (f"ai_fiscal_{invitee}", invitee, "join_treaty"),
    ]
    assert all(state.tables[name].equals(table) for name, table in before.tables.items())
    assert dict(state.table_revisions) == before.table_revisions
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_active"] == [1] and row["side_b_active"] == [2]
    assert row["is_active"] and not row["side_a_pending"]


@pytest.mark.parametrize("reply", ["join_treaty", "leave_treaty"])
def test_foreign_offer_leaves_player_in_charge_of_receiving_aid(reply):
    state = _world(human=2, relation=21.0)
    accounts = state.tables["sp2_countries"]
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_a_active"] == [1] and row["side_b_pending"] == [2]
    assert not row["side_b_active"] and not row["is_active"]
    assert row["conditions"] == [0, 0, 0, 0, 0, 1]
    assert state.tables["sp2_countries"].equals(accounts)
    assert not state.globals.get("sp2_player_proposals")
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("owner", reply, 2, treaty_id=row["treaty_id"], side="B"),
    ).accepted
    settled = annual_transfers(accounts, state.tables["sp2_treaties"], [0.0] * 3)
    expected = 20e6 if reply == "join_treaty" else 0
    assert settled["budget_revenue_foreign_aid"].to_list() == pytest.approx([0, expected, 0])


@pytest.mark.parametrize("relation, side_b", [(61.0, 2), (50.0, 3)])
def test_request_reserves_donor_and_offers_prioritize_the_lowest_rank(relation, side_b):
    state = _world(human=3, relation=relation)
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("economic_rank", [1, 5, 9]),
        pl.Series("budget_expense_security", [2e9, 300e6, 300e6]),
    )
    state.tables["sp2_relations"] = state.tables["sp2_relations"].vstack(pl.DataFrame({
        "country_a": [1], "country_b": [3], "relation": [21.0],
    }))
    review_membership(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert state.tables["sp2_treaties"].height == 1
    assert row["side_a_active"] == [1] and row["side_b_originals"] == [side_b]
    assert row["is_active"] == (side_b == 2)
    state.time.total_minutes += PARTNERSHIP_INTERVAL
    review_membership(state)
    assert state.tables["sp2_treaties"].height == 1


@pytest.mark.parametrize("case", [
    "not_friendly", "funding", "no_net_benefit", "no_deficit", "war", "duplicate",
    "grant", "donor_grant", "donor_reserved", "rank", "suspended", "not_due", "paused", "offer_below_good",
])
def test_aid_requests_require_current_need_eligible_pair_and_opt_in(case):
    human = 3 if case in ("donor_grant", "offer_below_good") else 1
    relation = {"not_friendly": 60, "offer_below_good": 20}.get(case, 61)
    state = _world(human=human, relation=relation)
    countries = state.tables["sp2_countries"]
    if case == "funding":
        state.tables["sp2_countries"] = countries.with_columns(
            pl.Series("budget_revenue_tax", [2.05e9, 100e6, 100e6])
        )
    elif case == "no_net_benefit":
        state.tables["sp2_countries"] = countries.with_columns(pl.lit(1.0).alias("economic_strength"))
    elif case == "no_deficit":
        state.tables["sp2_countries"] = countries.with_columns(
            pl.Series("budget_revenue_tax", [3e9, 301e6, 100e6])
        )
    elif case == "war":
        state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[2]], "defending_side": [[1]]})
    elif case == "duplicate":
        table = state.tables["sp2_relations"]
        state.tables["sp2_relations"] = pl.concat([table, table])
    elif case in ("grant", "donor_grant"):
        state.globals["sp2_controller_countries"].pop("ai_fiscal_2" if case == "grant" else "ai_fiscal_1")
    elif case == "donor_reserved":
        assert execute_diplomatic_action(state, SP2DiplomaticAction(
            "ai_fiscal_3", "create_treaty", 3, treaty_type=TREATY_ECONOMIC_AID,
            side="B", side_a_invitees=(1,),
        )).accepted
    elif case == "rank":
        state.tables["sp2_countries"] = countries.with_columns(pl.Series("economic_rank", [4, 3, 2]))
    elif case == "suspended":
        state.globals["sp2_foreign_management"] = False
    elif case == "not_due":
        state.time.total_minutes -= 1
    elif case == "paused":
        state.time.is_paused = True
    before = state.tables["sp2_treaties"]
    review_membership(state)
    assert state.tables["sp2_treaties"].equals(before)
