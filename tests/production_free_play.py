"""Opt-in installed-world Free Play scenarios using the interactive session boundary."""

from pathlib import Path

import polars as pl
import pytest
from sp2.country_management import validate_management
from sp2.domestic import RATIO_EXPENSE_COLUMNS, BudgetAction
from sp2.free_play_setup import encode_selection
from sp2.interactive import start
from sp2.systems.region_control import occupied
from sp2.systems.sp2_diplomacy import (
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_FREE_REGION,
    SP2DiplomaticAction,
)
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.world_provider import validate_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def issue(game, command):
    result = game.execute(command)
    assert result.accepted, (command, result.message)


@pytest.fixture
def campaign(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))

    def launch(country):
        return Campaign(tmp_path, services, country)

    return launch


class Campaign:
    def __init__(self, root, services, country):
        self.root = root
        self.services = services
        self.country = country
        choice = encode_selection(str(country), True)
        self.game = start(SessionRequest(root, None, PLAYER, choice), services)
        assert self.game.state.time.is_paused
        self.initial = self.game.state.time.total_minutes
        active = self.tables["sp2_countries"].filter(pl.col("activated"))["id"]
        self.foreign = {f"ai_fiscal_{cid}": cid for cid in active if cid != country}
        assert len(self.foreign) == 193
        self.check_roster()
        issue(self.game, ActionSetGameSpeed(PLAYER, 5))

    @property
    def tables(self):
        return self.game.state.tables

    def owner(self):
        return self.tables["sp2_countries"].filter(pl.col("id") == self.country)

    def check_roster(self):
        state = self.game.state
        validate_management(state)
        data = state.globals
        assert data["sp2_player_country_id"] == self.country
        assert data["sp2_controller_countries"] == {
            PLAYER: self.country,
            **self.foreign,
        }
        assert data["sp2_controllers"].keys() == self.foreign.keys()

    def advance(self, days):
        assert self.game.state.time.is_paused
        before = self.game.state.time.total_minutes
        issue(self.game, ActionSetPaused(PLAYER, False))
        for _ in range(days):
            self.game.advance(0.6)
        issue(self.game, ActionSetPaused(PLAYER, True))
        assert self.game.state.time.total_minutes == before + days * 1440
        self.check_roster()

    def checkpoint_day(self, slot):
        # Save four hours into the tick so a lost minute accumulator also fails.
        original = self.game
        issue(original, ActionSetPaused(PLAYER, False))
        original.advance(0.1)
        issue(original, ActionSetPaused(PLAYER, True))
        assert original.state.globals["sp2_pending_minutes"] == 240
        issue(original, ActionSaveGame(PLAYER, slot))
        restored = start(SessionRequest(self.root, slot, PLAYER, None), self.services)
        assert restored.state.time.is_paused
        for game, steps in ((original, [0.5]), (restored, [0.1] * 5)):
            issue(game, ActionSetPaused(PLAYER, False))
            for step in steps:
                game.advance(step)
            issue(game, ActionSetPaused(PLAYER, True))
        left, right = original.state, restored.state
        assert left.time == right.time
        assert left.tables.keys() == right.tables.keys()
        for name, table in left.tables.items():
            assert table.equals(right.tables[name]), (slot, name)
        for key in (
            "sp2_controllers",
            "sp2_controller_countries",
            "sp2_foreign_management",
            "sp2_pending_minutes",
            "sp2_minute_millionths",
            "sp2_response_sequence",
            "sp2_next_conflict_reviews",
            "sp2_conflict_recovery",
            "sp2_next_membership_review",
            "sp2_next_development_review",
            "sp2_war_events",
            "sp2_economic_events",
        ):
            assert left.globals.get(key) == right.globals.get(key), (slot, key)
        self.game = restored
        self.check_roster()
        validate_sp2_world(right)
        day = (right.time.total_minutes - self.initial) // 1440
        reviews = sum(
            c["pilot"]["reviews"] for c in right.globals["sp2_controllers"].values()
        )
        assert reviews > 0
        print(
            self.country,
            slot,
            day,
            "days",
            reviews,
            "reviews",
            len(right.tables),
            "matching tables",
            flush=True,
        )


def test_ukraine_budget_year(campaign):
    run = campaign(181)
    before = run.owner()
    tax = before["personal_income_tax"].item()
    rate = 0.30 if tax != 0.30 else 0.25
    issue(run.game, BudgetAction(PLAYER, 181, (("personal_income_tax", rate),)))
    changed = run.owner()
    assert changed["available_money"].item() == before["available_money"].item()
    assert changed["budget_revenue_tax"].item() != before["budget_revenue_tax"].item()
    previous = 0
    for day in (1, 30, 90, 180, 365):
        run.advance(day - previous - 1)
        run.checkpoint_day(f"budget_{day}")
        previous = day
        assert run.game.state.time.total_minutes == run.initial + day * 1440
        owner = run.owner()
        assert owner["personal_income_tax"].item() == rate
        assert owner.select(RATIO_EXPENSE_COLUMNS).equals(
            before.select(RATIO_EXPENSE_COLUMNS)
        )
        history = run.tables["sp2_player_history"]
        assert history.height == day + 1 and set(history["country_id"]) == {181}
        assert (
            history["population"].is_finite().all()
            and history["budget"].is_finite().all()
        )
        print(
            "Ukraine",
            day,
            "population",
            history["population"][-1],
            "budget",
            history["budget"][-1],
            flush=True,
        )
    assert history["population"].n_unique() > 1 and history["budget"].n_unique() > 1
    assert owner["available_money"].item() != changed["available_money"].item()


def test_united_states_renegotiates_after_refusal(campaign):
    run = campaign(184)

    def propose(country, kind):
        issue(
            run.game,
            SP2DiplomaticAction(
                PLAYER,
                "create_treaty",
                184,
                treaty_type=kind,
                side_a_invitees=(country,),
                is_private=True,
            ),
        )
        return run.game.state.globals["sp2_player_proposals"][-1]

    def treaty(ident):
        return run.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)

    offers = {country: propose(country, TREATY_COMMON_MARKET) for country in (32, 1)}
    assert len(set(offers.values())) == 2
    run.checkpoint_day("offers")
    history = run.tables["sp2_response_history"].filter(pl.col("kind") == "treaty")
    assert history.height == 2
    for country, ident in offers.items():
        answer = history.filter(pl.col("proposal_id") == ident)
        assert answer.select("responder_country", "outcome", "refusal").rows() == [
            (country, "reject", "upkeep")
        ]
        assert not treaty(ident)["is_active"].item()
    assert not run.game.state.globals["sp2_player_proposals"]

    partnership = propose(32, TREATY_ECONOMIC_PARTNERSHIP)
    run.checkpoint_day("partnership")
    replies = run.tables["sp2_response_history"].filter(pl.col("kind") == "treaty")
    assert replies.height == 3
    accepted = replies.filter(pl.col("proposal_id") == partnership)
    assert accepted.select("responder_country", "outcome", "refusal").rows() == [
        (32, "accept", None)
    ]
    assert not run.game.state.globals["sp2_player_proposals"]
    assert treaty(partnership)["is_active"].item()
    assert set(treaty(partnership)["side_a_active"].item()) == {184, 32}
    print(
        "US treaty responses",
        replies.select("responder_country", "outcome", "refusal").rows(),
        flush=True,
    )
    run.advance(27)
    run.checkpoint_day("after_responses")
    later = run.tables["sp2_response_history"].filter(pl.col("kind") == "treaty")
    assert later.equals(replies)
    assert treaty(partnership)["is_active"].item()
    assert run.game.state.time.total_minutes == run.initial + 30 * 1440


def test_turkey_negotiated_peace(campaign):
    run = campaign(177)
    assert occupied(run.tables, 177, 45) == [534, 535]
    issue(run.game, SP2MilitaryAction(PLAYER, "declare_war", 177, 45))
    war = run.tables["sp2_wars"]
    ident = war["war_id"].item()
    assert war["defender_wants_peace"].item()
    run.checkpoint_day("declared")
    run.advance(5)
    assert not run.tables["sp2_wars"]["defender_wants_peace"].item()
    issue(run.game, SP2MilitaryAction(PLAYER, "offer_peace", 177, war_id=ident))
    assert run.tables["sp2_wars"]["is_active"].item()
    issue(
        run.game,
        SP2DiplomaticAction(
            PLAYER,
            "create_treaty",
            177,
            treaty_type=TREATY_FREE_REGION,
            region_ids=(534, 535),
            target_country_id=45,
        ),
    )
    run.checkpoint_day("negotiating")
    run.advance(17)
    assert not occupied(run.tables, 177, 45)
    assert not run.tables["sp2_wars"]["is_active"].item()
    run.checkpoint_day("settled")
    responses = (
        run.tables["sp2_response_history"]
        .select("responder_country", "kind", "outcome")
        .rows()
    )
    assert responses == [
        (45, "war", "continue"),
        (45, "treaty", "accept"),
        (45, "war", "settled"),
    ]
    assert (
        not run.tables["sp2_countries"]
        .filter(pl.col("id").is_in([177, 45]))["is_at_war"]
        .any()
    )
    assert run.game.state.time.total_minutes == run.initial + 25 * 1440
    print("Cyprus", responses, flush=True)
