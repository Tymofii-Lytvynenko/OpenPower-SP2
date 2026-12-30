"""Opt-in observations on installed, non-intervention Free Play histories."""

import json
from pathlib import Path

import polars as pl
import pytest
from production_free_play import PLAYER, Campaign, issue
from sp2 import conflict_review, sovereign_bankruptcy, war_positions
from sp2.authority import foreign_principal
from sp2.country_borders import land_borders
from sp2.domestic import RATIO_EXPENSE_COLUMNS, BudgetAction
from sp2.interactive import start
from sp2.systems import sp2_military
from sp2.systems.sp2_random_events import SeededRandomSource, real32
from sp2.systems.treaty_access import allied_value
from sp2.treasury import DEBT_INTEREST_RATE
from sp2.treaty_finance import current_budgets
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetPaused
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from war_debt_observations import debt_flows, peace_reviews


def failure_inputs(state):
    """Compare observed and alternative column mappings without triggering bankruptcy."""
    countries = state.tables["sp2_countries"]
    actual, with_debt, with_exports = [], [], []
    for cid, cash, exports in countries.select(
        "id", "available_money", "budget_revenue_exports"
    ).iter_rows():
        human = foreign_principal(state, cid) is None
        if sovereign_bankruptcy.verify_economic_failure(state, cid, is_human=human):
            actual.append(cid)
        interest = max(0.0, -cash) * DEBT_INTEREST_RATE
        burden = (
            interest
            if human
            else interest / sovereign_bankruptcy.AI_DEBT_FAILURE_DIVISOR
        )
        income = sovereign_bankruptcy.revenues_for_economic_failure(state, cid)
        if burden > income - exports:
            with_debt.append(cid)
        if burden > income:
            with_exports.append(cid)
    return {"actual": actual, "debt_only": with_debt, "debt_and_exports": with_exports}


def target_evidence(state, review, requests):
    """Capture the selection rule before a declaration changes relations."""
    if not requests:
        return []
    borders = land_borders(state.tables)
    return [
        {
            "attacker": actor,
            "target": target,
            "relation": relation,
            "helping_ally": priority == 0,
            "land_border": (actor, target) in borders,
            "own_value": review.values.get(actor, 0.0),
            "allied_defense": allied_value(
                state.tables["sp2_treaties"], review.values, target
            ),
        }
        for priority, relation, actor, target in requests
    ]


def peace_evidence(state, war, values, active, minute):
    """Check the actual decision against independently gathered country inputs."""
    countries = state.tables["sp2_countries"]
    actor = war["master_attacking"]
    foes = set()
    for a, b, score in (
        state.tables["sp2_relations"]
        .select("country_a", "country_b", "relation")
        .iter_rows()
    ):
        if actor in (a, b) and real32(score) < -60:
            foes.add(b if a == actor else a)

    def total(side):
        value = 0.0
        for cid in sorted(side):
            value = real32(value + values.total.get(cid, 0.0))
        return value

    opposition = total(war["defending_side"])
    own = total(war["attacking_side"])
    budget = current_budgets(countries)[actor]
    expected = countries.filter(pl.col("id") == actor)["gvt_stability_expected"].item()
    strength = real32(real32(war_positions.strength_level(own, opposition) + 1) * 0.5)
    money = real32(real32(war_positions.money_level(*budget) + 1) * 0.5)
    stability = real32(real32(real32(2 * real32(expected) - 1) + 1) * 0.5)
    weight = real32(real32(strength * 0.5) + real32(money * real32(0.3)))
    score = real32(weight + real32(stability * real32(0.2)))
    seed = (minute << 64) | (war["war_id"] << 32) | actor
    draw = real32(SeededRandomSource(seed).uniform_unit())
    return {
        "war": war["war_id"],
        "minute": minute,
        "own_value": own,
        "defending_value": opposition,
        "hostile_value": total(foes & active),
        "revenue": budget[0],
        "expenses": budget[1],
        "strength": strength,
        "money": money,
        "stability": stability,
        "score": score,
        "seed": seed,
        "draw": draw,
        "foes": len(foes & active),
        "defender": war["defender_wants_peace"],
        "occupied": war_positions.objective_achieved(
            war["master_defending"],
            war["attacking_side"],
            state.tables["sp2_territories"],
        ),
    }


def repayment_branch(game, country, checkpoint, posting, *, cut_programs):
    """Keep both orders off the passive timeline and compare the same posting."""
    state = game.state
    assert state.time.total_minutes == checkpoint["minute"]

    def treasury():
        return (
            state.tables["sp2_countries"]
            .filter(pl.col("id") == country)
            .row(0, named=True)
        )

    before = treasury()
    assert before["available_money"] == checkpoint["cash"][str(country)]
    changes = [("personal_income_tax", 0.40)]
    if cut_programs:
        changes.extend((key, before[key] * 0.30) for key in RATIO_EXPENSE_COLUMNS)
    issue(game, BudgetAction(PLAYER, country, tuple(changes)))
    changed = treasury()
    assert changed["available_money"] == before["available_money"]
    issue(game, ActionSetPaused(PLAYER, False))
    for _ in range(posting["day"] - checkpoint["day"]):
        game.advance(0.6)
    assert state.time.total_minutes == posting["minute"]
    control = next(s for s in posting["settled"] if s["country_id"] == country)
    (observed,) = (
        state.tables["sp2_fiscal_history"]
        .filter(
            pl.col("country_id") == country,
            pl.col("commit_minute") == control["commit_minute"],
        )
        .to_dicts()
    )
    assert observed["before"] == control["before"]
    return {
        "tax": changed["personal_income_tax"],
        "reduced_programs": cut_programs,
        "approval": changed["gvt_approval"],
        "passive": control["after"] - control["before"],
        "change": observed["after"] - observed["before"],
    }


def install_observers(monkeypatch, run):
    reviews, bankruptcies, candidates = [], [], []
    original_requests = conflict_review._requests
    original_review = sp2_military.review_positions
    original_offense = war_positions.offensive_peace
    original_failure = sovereign_bankruptcy.bankrupt_country

    def requests(state, review, past, due):
        choices = original_requests(state, review, past, due)
        if state is run.game.state:
            candidates.extend(target_evidence(state, review, choices))
        return choices

    def offense(*args):
        decision = original_offense(*args)
        details = peace_evidence(*args)
        assert decision == (details["draw"] > details["score"])
        if args[0] is run.game.state:
            reviews.append(details)
        return decision

    def review(*args, **kwargs):
        # Other planners also ask for predictions. Count the military orders pass only.
        with monkeypatch.context() as scope:
            scope.setattr(war_positions, "offensive_peace", offense)
            return original_review(*args, **kwargs)

    def bankruptcy(state, country_id):
        result = original_failure(state, country_id)
        if result and state is run.game.state:
            bankruptcies.append(country_id)
        return result

    monkeypatch.setattr(conflict_review, "_requests", requests)
    monkeypatch.setattr(sp2_military, "review_positions", review)
    monkeypatch.setattr(sovereign_bankruptcy, "bankrupt_country", bankruptcy)
    return reviews, bankruptcies, candidates


@pytest.mark.parametrize("country", [184, 181], ids=["usa", "ukraine"])
def test_war_and_cash_flows(tmp_path, monkeypatch, country):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    run = Campaign(tmp_path, services, country)
    path = tmp_path / "flows.jsonl"
    print("FLOWS", path, flush=True)
    reviews, bankruptcies, candidates = install_observers(monkeypatch, run)
    with path.open("w", encoding="utf-8") as stream:
        for day in range(731):
            candidates.clear()
            reviews.clear()
            bankruptcies.clear()
            if day in (1, 365, 730):
                run.checkpoint_day(f"boundary_{day}")
            elif day:
                run.advance(1)
            state = run.game.state
            assert state.time.total_minutes == run.initial + day * 1440
            cash = (
                run.tables["sp2_countries"].sort("id").select("id", "available_money")
            )
            history = run.tables.get("sp2_fiscal_history")
            settled = (
                []
                if history is None
                else history.filter(
                    pl.col("commit_minute") > state.time.total_minutes - 1440
                ).to_dicts()
            )
            entry = {
                "day": day,
                "minute": state.time.total_minutes,
                "cash": dict(cash.rows()),
                "settled": settled,
                "candidates": candidates,
                "reviews": reviews,
                "bankruptcies": bankruptcies,
                "wars": run.tables.get("sp2_wars", pl.DataFrame()).to_dicts(),
            }
            if day in (1, 365, 730):
                entry["failure_inputs"] = failure_inputs(state)
                print("THRESHOLDS", country, day, entry["failure_inputs"], flush=True)
            if day == 365:
                issue(run.game, ActionSaveGame(PLAYER, "repayment"))
            stream.write(json.dumps(entry) + "\n")
            stream.flush()
            if day % 90 == 0 or day == 730:
                print("OBSERVED", country, day, len(entry["wars"]), flush=True)

    with path.open(encoding="utf-8") as stream:
        rows = list(map(json.loads, stream))
    for day in (365, 730):
        print("DEBT", country, day, debt_flows(rows[: day + 1]))
    for decision in peace_reviews(rows):
        print("WAR", country, decision)
    posting = next(row for row in rows[366:] if row["settled"])
    for cut_programs in (False, True):
        game = start(SessionRequest(tmp_path, "repayment", PLAYER, None), services)
        result = repayment_branch(
            game, country, rows[365], posting, cut_programs=cut_programs
        )
        print("REPAYMENT", country, posting["day"], result)
