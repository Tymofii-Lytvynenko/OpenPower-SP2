"""Replay foreign requests and offers with installed budgets and one controlled relationship."""

import os
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import TREATY_ECONOMIC_AID, SP2DiplomaticAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

DONOR, APPLICANT, PARTNER = 40, 39, 23


def _initiative(state, donors):
    table = state.tables["sp2_treaties"]
    return table.filter(
        pl.col("treaty_type") == TREATY_ECONOMIC_AID,
        pl.col("side_a_originals") == donors, pl.col("side_b_originals") == [APPLICANT],
    )


def prepare(profile: Path, *, scenario: str = "request"):
    if (profile / "sp2").exists():
        raise FileExistsError("Use an unused profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    offer = scenario == "offer"
    donors = [PARTNER, DONOR] if scenario == "group" else [DONOR]
    player = APPLICANT if offer else DONOR
    game = start(SessionRequest(profile, None, PLAYER, str(player)), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.6)
    state = game.state
    # The day-zero fiscal ledgers are unchanged. The friendships and the
    # review deadline are controlled to isolate initiation from a long campaign.
    relations = state.tables["sp2_relations"]
    pair = (pl.col("country_a") == APPLICANT) & (pl.col("country_b") == DONOR)
    assert relations.filter(pair).height == 1
    if scenario == "group":
        partner = (pl.col("country_a") == PARTNER) & (pl.col("country_b") == APPLICANT)
        assert relations.filter(partner).height == 1
        pair |= partner
    assert not _initiative(state, donors).height
    state.update_table("sp2_relations", relations.with_columns(
        pl.when(pair).then(21.0 if offer else 61.0).otherwise(pl.col("relation")).alias("relation")
    ))
    deadline = state.time.total_minutes
    state.globals["sp2_next_membership_review"] = deadline
    assert game.execute(ActionSaveGame(PLAYER, "before-aid")).accepted
    game.advance(0.5)
    assert not _initiative(state, donors).height
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    assert state.time.total_minutes == deadline + 1440
    row = _initiative(state, donors).row(0, named=True)
    assert row["is_active"] == (scenario == "group")
    if offer:
        assert row["side_a_active"] == [DONOR] and not row["side_a_pending"]
        assert row["side_b_pending"] == [APPLICANT] and not row["side_b_active"]
        assert row["name"].startswith("Economic aid offer")
    else:
        assert row["side_a_pending"] == [DONOR]
        assert row["side_a_active"] == ([PARTNER] if scenario == "group" else [])
        assert row["side_b_active"] == [APPLICANT] and not row["side_b_pending"]
        assert row["name"].startswith("Economic aid request")
    assert not state.globals.get("sp2_player_proposals")
    assert f"ai_fiscal_{player}" not in state.globals["sp2_controllers"]
    assert game.execute(ActionSaveGame(PLAYER, "invitation")).accepted
    return services, game, row["treaty_id"]


@pytest.mark.parametrize("scenario", ["request", "offer", "group"])
def test_initiative_and_actual_contribution_survive_checkpoint(tmp_path, monkeypatch, scenario):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game, ident = prepare(tmp_path, scenario=scenario)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")

    def load(slot):
        return start(SessionRequest(tmp_path, slot, PLAYER, None), services)

    restored = load("before-aid")
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    restored.advance(0.6)
    assert restored.execute(ActionSetPaused(PLAYER, True)).accepted
    assert game.state.time == restored.state.time
    assert game.state.globals == restored.state.globals
    assert all(table.equals(restored.state.tables[name]) for name, table in game.state.tables.items())

    declined = load("invitation")
    player, side = (APPLICANT, "B") if scenario == "offer" else (DONOR, "A")
    for branch in (game, restored, declined):
        reply = "leave_treaty" if branch is declined else "join_treaty"
        assert branch.execute(SP2DiplomaticAction(PLAYER, reply, player, treaty_id=ident, side=side)).accepted
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted

    def contributions(session):
        countries = session.state.tables["sp2_countries"]
        if "budget_expense_foreign_aid" not in countries:
            return (0.0, 0.0, 0.0)
        paid, partner = (
            countries.filter(pl.col("id").is_in([DONOR, PARTNER]))
            .sort("id", descending=True)["budget_expense_foreign_aid"].to_list()
        )
        received = countries.filter(pl.col("id") == APPLICANT)["budget_revenue_foreign_aid"].item()
        return paid, partner, received

    for _ in range(22):
        game.advance(0.6)
        declined.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        if contributions(game)[0] > 0:
            break
    paid, partner, received = contributions(game)
    baseline_paid, baseline_partner, baseline_received = contributions(declined)
    assert paid > 0 and baseline_paid == 0
    if scenario == "group":
        assert 0 < partner < baseline_partner
    else:
        assert partner == baseline_partner
    assert received - baseline_received == pytest.approx(paid + partner - baseline_partner, abs=0.01, rel=0)
    assert game.state.tables.keys() == restored.state.tables.keys()
    assert all(table.equals(restored.state.tables[name]) for name, table in game.state.tables.items())
    assert game.state.time == restored.state.time
    print("FOREIGN AID", scenario, ident, APPLICANT, DONOR, paid, partner, baseline_partner,
          received, len(game.state.tables), "matching tables")


def _contribution(game):
    countries = game.state.tables["sp2_countries"]
    if "budget_expense_foreign_aid" not in countries.columns:
        return 0.0
    return countries.filter(pl.col("id") == DONOR)["budget_expense_foreign_aid"].item()


def prepare_departure(profile):
    services, game, ident = prepare(profile, scenario="offer")
    assert game.execute(SP2DiplomaticAction(PLAYER, "join_treaty", APPLICANT, treaty_id=ident, side="B")).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(22):
        game.advance(0.6)
        if _contribution(game) > 0:
            break
    assert _contribution(game) > 0
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    state = game.state
    pair = (pl.col("country_a") == APPLICANT) & (pl.col("country_b") == DONOR)
    state.update_table("sp2_relations", state.tables["sp2_relations"].with_columns(
        pl.when(pair).then(-50.0).otherwise(pl.col("relation")).alias("relation")
    ))
    state.globals["sp2_next_membership_review"] = state.time.total_minutes
    assert game.execute(ActionSaveGame(PLAYER, "aid-signed")).accepted
    return services, game, ident


def test_foreign_donor_withdrawal_and_zero_payment_survive_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, game, ident = prepare_departure(tmp_path)
    before = _contribution(game)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    restored = start(SessionRequest(tmp_path, "aid-signed", PLAYER, None), services)
    for branch in (game, restored):
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(22):
        game.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        if _contribution(game) == 0:
            break
    assert _contribution(game) == _contribution(restored) == 0
    row = _initiative(game.state, [DONOR]).row(0, named=True)
    assert row["side_a_active"] == [] and row["side_b_active"] == [APPLICANT] and not row["is_active"]
    notices = game.state.tables["sp2_response_history"].filter(
        pl.col("proposal_id") == ident, pl.col("outcome") == "withdraw",
    )
    assert notices["responder_country"].to_list() == [DONOR]
    assert game.state.time == restored.state.time
    assert game.state.globals == restored.state.globals
    assert game.state.tables.keys() == restored.state.tables.keys()
    assert all(table.equals(restored.state.tables[name]) for name, table in game.state.tables.items())
    print("AID WITHDRAWAL", ident, DONOR, APPLICANT, before, _contribution(game), len(game.state.tables))


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    profile = Path(os.environ["OPENPOWER_USER_DATA_DIR"])
    native = os.getenv("OPENPOWER_NATIVE_INVITATION")
    if native == "aid_departure":
        prepare_departure(profile)
    else:
        prepare(profile, scenario={"aid_offer": "offer", "aid_group": "group"}.get(native, "request"))
