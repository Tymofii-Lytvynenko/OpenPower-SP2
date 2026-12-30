"""Installed-world observation without player interventions on the main timeline."""

import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import polars as pl
import pytest
from gameplay_observations import summarize
from production_free_play import PLAYER, Campaign, issue
from sp2.interactive import start
from sp2.military_panels import WarList
from sp2.pilot import ledger
from sp2.politics_ui_diplomacy import Treaties
from sp2.service_records import MailPanel, _feed, _notices
from sp2.systems.sp2_diplomacy import (
    EMBARGO_TYPES,
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_AID,
    pending_treaty_invitations,
)
from sp2.systems.sp2_production_and_market import blocked_weapon_sellers
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetPaused
from src.shared.headless import SessionRequest
from test_politics_panels import _frame
from test_session_lifecycle import _config


def economic_signals(countries):
    counts = Counter()
    for country in countries.filter(pl.col("activated"), pl.col("available_money") < 0).iter_rows(named=True):
        book = ledger(country)
        if book["balance"] + book["interest"] < 0:
            counts["primary_loss"] += 1
        elif book["balance"] < 0:
            counts["interest_gap"] += 1
        else:
            counts["covered"] += 1
    return dict(counts)


@pytest.mark.parametrize("country", [184, 181], ids=["usa", "ukraine"])
def test_two_year_sandbox(tmp_path, monkeypatch, country):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    run = Campaign(tmp_path, services, country)
    path = tmp_path / "gameplay.jsonl"
    print("AUDIT", path, flush=True)
    seen = set()
    last = {}
    saved_conflict = False
    with path.open("w", encoding="utf-8") as stream:
        for day in range(731):
            if day in (1, 365, 730):
                run.checkpoint_day(f"boundary_{day}")
            elif day:
                run.advance(1)
            state = run.game.state
            assert state.time.total_minutes == run.initial + day * 1440
            treaties = run.tables["sp2_treaties"].to_dicts()
            pending = [
                r["treaty_id"]
                for r in treaties
                if run.country in pending_treaty_invitations(r)
            ]
            if set(pending) - seen:
                if not seen:
                    issue(run.game, ActionSaveGame(PLAYER, "invitation"))
                seen.update(pending)
            if (
                not saved_conflict
                and "sp2_wars" in run.tables
                and run.tables["sp2_wars"]["is_active"].any()
            ):
                issue(run.game, ActionSaveGame(PLAYER, "first_war"))
                saved_conflict = True
            data = state.globals
            countries = run.tables["sp2_countries"]
            row = {
                "day": day,
                "active_war_count": sum(w["is_active"] for w in run.tables.get("sp2_wars", pl.DataFrame()).iter_rows(named=True)),
                "pending": pending,
                "negative_cash": countries.filter(pl.col("available_money") < 0)[
                    "id"
                ].to_list(),
                "cash": run.owner()["available_money"].item(),
                "fiscal": data.get("sp2_fiscal_review_diagnostics", {}),
                "elections": run.tables.get(
                    "sp2_election_history", pl.DataFrame()
                ).height,
            }
            if day in (0, 90, 180, 365, 730):
                row["budget_signals"] = economic_signals(countries)
                row["hostile_pairs"] = int((run.tables["sp2_relations"]["relation"] <= -80).sum())
                print("SIGNALS", country, day, row["budget_signals"], row["hostile_pairs"], flush=True)
            for name, values in (
                ("treaties", treaties),
                ("wars", run.tables.get("sp2_wars", pl.DataFrame()).to_dicts()),
                ("economic", data.get("sp2_economic_events", [])),
                ("control", data.get("sp2_control_events", [])),
                ("political", data.get("sp2_political_events", [])),
                ("war_events", data.get("sp2_war_events", [])),
            ):
                if last.get(name) != values:
                    row[name] = values
                    last[name] = values
            stream.write(json.dumps(row, default=str) + "\n")
            stream.flush()
            if day % 90 == 0 or day == 730:
                print(
                    "OBSERVED",
                    day,
                    len(treaties),
                    len(seen),
                    row["elections"],
                    flush=True,
                )

    result = summarize(path, country)
    assert result["days"] == 730
    assert result["fiscal"]["reviews"] > result["fiscal"]["accepted"] > 0
    assert result["wars"] and result["events"]
    print("AUDIT TOTALS", country, json.dumps(result, sort_keys=True), flush=True)
    if country == 184:
        assert seen
        compare_responses(tmp_path, services)
        check_intervention(tmp_path, services)
    review_years(tmp_path, services, path)
    check_public_entry(tmp_path, services)


def compare_responses(root, services):
    outcomes = {}
    for choice in ("accept", "reject"):
        branch = start(SessionRequest(root, "invitation", PLAYER, None), services)
        state = branch.state
        actor = state.globals["sp2_player_country_id"]
        panel = Treaties()
        frame = replace(_frame(), target_tag=str(actor))
        frame.net_client.player_id = PLAYER
        invitation = next(n for n in _notices(state, frame) if n.key.startswith("treaty."))
        ident = invitation.treaty_id
        offer = state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)
        (partner,) = offer["side_a_active"].item()
        view = replace(_frame(f"mail.{invitation.key}.view"), target_tag=str(actor))
        view.net_client.player_id = PLAYER
        MailPanel(panel.inspect_invitation)._row(
            state, view, invitation, view.ui.slots.return_value
        )
        view.open_panel.assert_called_once_with("TREATIES")
        view.net_client.send_action.assert_not_called()
        respond = replace(_frame(f"treaties.details.{choice}"), target_tag=str(actor))
        respond.net_client.player_id = PLAYER
        panel.render(state, respond)
        respond.net_client.send_action.assert_called_once()
        order = respond.net_client.send_action.call_args.args[0]
        assert order.treaty_id == ident and order.actor_country_id == actor
        issue(branch, order)
        assert all(n.treaty_id != ident for n in _notices(state, frame))
        issue(branch, ActionSaveGame(PLAYER, choice))
        restored = start(SessionRequest(root, choice, PLAYER, None), services)
        issue(restored, ActionSetPaused(PLAYER, False))
        restored.advance(0.6)
        tables = restored.state.tables
        treaty = tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)
        joined = choice == "accept"
        assert (not treaty.is_empty() and treaty["is_active"].item()) == joined
        if not treaty.is_empty():
            assert (actor in treaty["side_a_active"].item()) == joined
        outcomes[choice] = (
            tables["sp2_countries"]
            .filter(pl.col("id").is_in([partner, actor]))
            .select("id", "human_development_bonus")
        )
        print(choice, ident, outcomes[choice].rows(), flush=True)

    def bonus(choice, cid):
        return (
            outcomes[choice]
            .filter(pl.col("id") == cid)["human_development_bonus"]
            .item()
        )

    assert bonus("accept", partner) > bonus("reject", partner)


def check_intervention(root, services):
    branch = start(SessionRequest(root, "first_war", PLAYER, None), services)
    state = branch.state
    actor = state.globals["sp2_player_country_id"]
    wars = state.tables["sp2_wars"].filter(pl.col("is_active"))
    war = next(
        row
        for row in wars.iter_rows(named=True)
        if actor not in row["attacking_side"] + row["defending_side"]
    )
    frame = replace(_frame("war_list.join.defender"), target_tag=str(actor))
    frame.net_client.player_id = PLAYER
    WarList(selected=war["war_id"]).render(state, frame, frame.ui.slots.return_value)
    frame.net_client.send_action.assert_called_once()
    order = frame.net_client.send_action.call_args.args[0]
    assert order.war_id == war["war_id"]
    issue(branch, order)
    updated = state.tables["sp2_wars"].filter(pl.col("war_id") == order.war_id)
    assert actor in updated["defending_side"].item()
    assert (
        state.tables["sp2_countries"].filter(pl.col("id") == actor)["is_at_war"].item()
    )
    print(
        "INTERVENTION",
        order.war_id,
        updated["defending_side"].item().to_list(),
        flush=True,
    )


def review_years(root, services, path):
    with path.open(encoding="utf-8") as stream:
        cash = {entry["day"]: entry["cash"] for entry in map(json.loads, stream)}
    for day in (365, 730):
        game = start(SessionRequest(root, f"boundary_{day}", PLAYER, None), services)
        issue(game, ActionSetPaused(PLAYER, False))
        game.advance(0.5)
        issue(game, ActionSetPaused(PLAYER, True))
        state = game.state
        actor = state.globals["sp2_player_country_id"]
        frame = replace(_frame(), target_tag=str(actor))
        frame.net_client.player_id = PLAYER
        mail = _notices(state, frame)
        print("PUBLIC", actor, day, [n.key for n in mail if n.key.startswith("public.")], flush=True)
        feed = _feed(state, frame, set())
        sanctions = {
            t["treaty_id"]
            for t in state.tables["sp2_treaties"].iter_rows(named=True)
            if t["is_active"] and t["treaty_type"] in EMBARGO_TYPES
            and actor in t["side_b_active"] and t["side_a_active"]
        }
        for items in (mail, feed):
            assert {n.treaty_id for n in items if n.key.startswith("embargo.")} == sanctions
        blocked = blocked_weapon_sellers(state.tables, actor)
        print(
            "YEAR",
            day,
            "blocks",
            Counter(blocked.values()),
            "mail",
            len(mail),
            "withdrawals",
            sum(n.subject.endswith("left the treaty") for n in mail),
            "embargo mentions",
            sum("embargo" in (n.subject + n.message).lower() for n in mail + feed),
            "battles",
            state.tables.get("sp2_combat_arenas", pl.DataFrame()).height,
            flush=True,
        )
        if day == 365 and actor == 184:
            check_aid(game, actor, cash)
        if day == 730:
            for offer in state.tables["sp2_treaties"].iter_rows(named=True):
                if offer["treaty_type"] == TREATY_COMMON_MARKET and actor in offer["side_a_pending"]:
                    check_market(game, actor, offer["treaty_id"], mail)
                    break


def check_market(game, actor, ident, mail):
    invitation = next(n for n in mail if n.key == f"treaty.{ident}")
    check_entry(game, actor, invitation, "accept")


def check_public_entry(root, services):
    game = start(SessionRequest(root, "boundary_1", PLAYER, None), services)
    issue(game, ActionSetPaused(PLAYER, False))
    game.advance(0.5)
    issue(game, ActionSetPaused(PLAYER, True))
    actor = game.state.globals["sp2_player_country_id"]
    frame = replace(_frame(), target_tag=str(actor))
    frame.net_client.player_id = PLAYER
    opportunities = [n for n in _notices(game.state, frame) if n.key.startswith("public.")]
    assert opportunities
    check_entry(game, actor, opportunities[0], "join")
    issue(game, ActionSaveGame(PLAYER, "public_entry"))
    restored = start(SessionRequest(root, "public_entry", PLAYER, None), services)
    assert restored.state.tables["sp2_treaties"].equals(game.state.tables["sp2_treaties"])
    assert opportunities[0].key not in {n.key for n in _notices(restored.state, frame)}


def check_entry(game, actor, invitation, action):
    ident = invitation.treaty_id
    panel = Treaties()
    view = replace(_frame(f"mail.{invitation.key}.view"), target_tag=str(actor))
    view.net_client.player_id = PLAYER
    MailPanel(panel.inspect_invitation)._row(game.state, view, invitation, view.ui.slots.return_value)
    view.open_panel.assert_called_once_with("TREATIES")
    view.net_client.send_action.assert_not_called()
    frame = replace(_frame(f"treaties.details.{action}"), target_tag=str(actor))
    frame.net_client.player_id = PLAYER
    panel.render(game.state, frame)
    frame.net_client.send_action.assert_called_once()
    order = frame.net_client.send_action.call_args.args[0]
    assert order.treaty_id == ident and order.actor_country_id == actor
    issue(game, order)
    market = game.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident)
    assert actor in market["side_a_active"].item()
    assert actor not in market["side_a_pending"].item()
    assert invitation.key not in {item.key for item in _notices(game.state, frame)}
    print("ENTRY", actor, action, ident, invitation.message, flush=True)


def check_aid(game, actor, cash):
    def player():
        return game.state.tables["sp2_countries"].filter(pl.col("id") == actor)

    assert player()["available_money"].item() == cash[365]
    # The year-one checkpoint must retain the unanswered offer from day 181.
    offer = next(
        row
        for row in game.state.tables["sp2_treaties"].iter_rows(named=True)
        if row["treaty_type"] == TREATY_ECONOMIC_AID
        and actor in (row.get("side_b_pending") or [])
    )
    panel = Treaties()
    panel.inspect_invitation(offer["treaty_id"])
    frame = replace(_frame("treaties.details.accept"), target_tag=str(actor))
    frame.net_client.player_id = PLAYER
    panel.render(game.state, frame)
    frame.net_client.send_action.assert_called_once()
    order = frame.net_client.send_action.call_args.args[0]
    assert order.treaty_id == offer["treaty_id"]
    issue(game, order)
    assert player()["available_money"].item() == cash[365]
    issue(game, ActionSetPaused(PLAYER, False))
    for _ in range(30):
        game.advance(0.6)
    difference = player()["available_money"].item() - cash[395]
    assert difference > 0 and player()["budget_revenue_foreign_aid"].item() > 0
    print(
        "AID",
        offer["treaty_id"],
        "cash difference after 30 days",
        difference,
        flush=True,
    )
