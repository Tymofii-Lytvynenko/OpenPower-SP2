"""Opt-in BYOD continuation through the production Free Play application adapter."""

import json
import os
from pathlib import Path

import polars as pl
import pytest
from managed_naval_audit import FleetLedger
from sp2.advisors import (
    HISTORY_KEY,
    NEXT_PLAN_ID_KEY,
    PLANS_KEY,
    REVIEW_CLOCK_KEY,
    SETTINGS_KEY,
    AdvisorPlanDecisionAction,
    AdvisorSettingsAction,
)
from sp2.budget_review import BASIC_SERVICES
from sp2.country_management import ManageForeignCountries, validate_management
from sp2.domestic import RATIO_EXPENSE_COLUMNS, DomesticAction
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_ECONOMIC_AID,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    TREATY_MILITARY_ACCESS,
)
from sp2.world_provider import validate_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def test_pending_advisor_confirmation_survives_restore_once(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    original = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    assert original.execute(AdvisorSettingsAction(PLAYER, 184, economy="confirmation")).accepted
    assert original.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert original.execute(ActionSetPaused(PLAYER, False)).accepted
    original.advance(0.7)
    plan, = original.state.globals[PLANS_KEY]
    assert plan["domain"] == "economy"
    assert original.execute(ActionSaveGame(PLAYER, "pending")).accepted
    restored = start(SessionRequest(tmp_path, "pending", PLAYER, None), services)
    assert restored.state.time.is_paused
    assert restored.state.globals[PLANS_KEY] == [plan]
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    for session, steps, slot in ((original, 6, "live"), (restored, 1, "resumed")):
        decision = AdvisorPlanDecisionAction(PLAYER, 184, plan["plan_id"], True)
        assert session.execute(decision).accepted
        assert not session.execute(decision).accepted
        assert not session.state.globals[PLANS_KEY]
        for _ in range(steps):
            session.advance(0.6 / steps)
        # The session snapshots scheduler and RNG state when a save is requested.
        assert session.execute(ActionSaveGame(PLAYER, slot)).accepted
    assert restored.state.system_state == original.state.system_state
    assert restored.state.time == original.state.time
    assert restored.state.tables.keys() == original.state.tables.keys()
    for name, table in original.state.tables.items():
        assert table.equals(restored.state.tables[name]), name


def _fiscal_checkpoint(state, day):
    controllers = state.globals["sp2_controllers"]
    countries = {entry["config"]["country_id"] for entry in controllers.values()}
    assert len(countries) == len(controllers) and 184 not in countries
    reviews = {entry["config"]["country_id"]: entry["pilot"]["reviews"] for entry in controllers.values()}
    stats = state.globals["sp2_fiscal_review_diagnostics"]
    assert sum(reviews.values()) == stats["reviews"]
    assert stats["reviews"] == stats["choice_queued"] + stats["no_choice"]
    assert stats["choice_queued"] == stats["accepted"] + stats["rejected"]
    assert min(reviews.values()) > 0
    print("FISCAL", day, "countries", len(reviews), "min/max", min(reviews.values()), max(reviews.values()),
          {key: stats.get(key, 0) for key in (
              "reviews", "accepted", "rejected", "no_choice", "program_cut", "program_fund",
              "program_recover", "program_reopen", "skipped_budget_exhausted",
          )}, flush=True)
    return reviews


@pytest.mark.parametrize(
    "source,checkpoints",
    [
        ("usa_day0.gss", (1, 365, 731)),
        ("usa_10.07_2002_war_canada.gss", (0, 3, 30)),
    ],
)
def test_managed_advisor_continuation(tmp_path, monkeypatch, source, checkpoints):
    """Branch before a day boundary, including an imported live session."""
    save = discover_sp2_installation().mod_dir / "save" / source
    monkeypatch.setenv("OPENPOWER_SP2_SAVE", str(save))
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    monkeypatch.delenv("OPENPOWER_SP2_SAVE")
    initial = game.state.time.total_minutes
    if checkpoints[0] == 0:
        assert game.state.tables["sp2_combat_arenas"].height > 0
    assert game.execute(AdvisorSettingsAction(
        PLAYER, 184, politics="confirmation", military="confirmation", economy="automatic"
    )).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(0.1)
    elapsed = 0
    for day in checkpoints:
        while elapsed < day:
            game.advance(0.6)
            elapsed += 1
            if elapsed % 90 == 0:
                validate_sp2_world(game.state)
                print(source, "day", elapsed, flush=True)
        state = game.state
        assert state.time.total_minutes == initial + day * 1440
        assert state.globals["sp2_pending_minutes"] == 240
        assert game.execute(ActionSaveGame(PLAYER, "branch")).accepted
        restored = start(SessionRequest(tmp_path, "branch", PLAYER, None), services)
        assert restored.state.time.is_paused
        assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
        # A one-day replay can miss a lost monthly slot or a delayed cooldown.
        span = 31 if day == 365 else 1
        reviews = _fiscal_checkpoint(state, day) if day >= 365 else {}
        for _ in range(span):
            for _ in range(6):
                game.advance(0.1)
            restored.advance(0.6)
        elapsed += span
        other = restored.state
        assert other.time.total_minutes == initial + elapsed * 1440
        if span > 1:
            following = _fiscal_checkpoint(other, elapsed)
            assert following.keys() == reviews.keys()
            assert all(following[cid] > count for cid, count in reviews.items())
            for branch, slot in ((game, "uninterrupted"), (restored, "resumed")):
                assert branch.execute(ActionSaveGame(PLAYER, slot)).accepted
            assert other.system_state == state.system_state
        validate_sp2_world(other)
        validate_management(other)
        assert other.time == state.time
        assert other.tables.keys() == state.tables.keys()
        for name, table in state.tables.items():
            assert table.equals(other.tables[name]), (day, name)
        assert other.globals["sp2_foreign_management"] is True
        assert len(other.globals["sp2_controllers"]) > 100
        assert other.globals[REVIEW_CLOCK_KEY] > initial
        for key in (
            SETTINGS_KEY, HISTORY_KEY, PLANS_KEY, NEXT_PLAN_ID_KEY, REVIEW_CLOCK_KEY,
            "sp2_controllers", "sp2_controller_countries", "sp2_pending_minutes",
            "sp2_minute_millionths", "sp2_game_time_days",
            "sp2_fiscal_review_diagnostics", "sp2_diplomatic_review_diagnostics",
            *(name for name in state.globals.keys() | other.globals.keys()
              if name.startswith("sp2_next_") or name.endswith("_rng")),
        ):
            assert other.globals.get(key) == state.globals.get(key), (day, key)
        print(source, day, "tables", len(state.tables), "plans", len(state.globals[PLANS_KEY]),
              "history", len(state.globals.get(HISTORY_KEY, [])), flush=True)
        game = restored


def test_stopped_foreign_administrations_resume_across_the_full_roster(tmp_path):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    if not game.state.globals.get("sp2_foreign_management"):
        assert game.execute(ManageForeignCountries(PLAYER, True)).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(18.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    roster = game.state.globals["sp2_controllers"]
    assert len(roster) > 100
    assert any(entry["pilot"]["until"] for entry in roster.values())
    assert game.execute(ManageForeignCountries(PLAYER, False)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "stopped")).accepted
    loaded = start(SessionRequest(tmp_path, "stopped", PLAYER, None), services)
    for session in game, loaded:
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
        session.advance(18.0)
        assert session.execute(ActionSetPaused(PLAYER, True)).accepted
        data = session.state.globals
        assert data["sp2_controller_countries"] == {PLAYER: 1}
        assert data["sp2_controllers"] == {}
        assert session.execute(ManageForeignCountries(PLAYER, True)).accepted
        validate_management(session.state)
        assert data["sp2_controllers"].keys() == roster.keys()
        for name, entry in roster.items():
            current = data["sp2_controllers"][name]
            assert current["pilot"] == entry["pilot"], name
            assert current["config"]["decisions"] == entry["config"]["decisions"]
            assert current["config"]["next_minute"] == entry["config"]["next_minute"] + 30 * 1440
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(6):
        game.advance(0.1)
    loaded.advance(0.6)
    assert loaded.state.time == game.state.time
    assert loaded.state.globals["sp2_controllers"] == game.state.globals["sp2_controllers"]
    assert loaded.state.tables.keys() == game.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(loaded.state.tables[name]), name
    print("Resumed administrations", len(roster), "matching tables", len(game.state.tables))


def test_managed_free_play(tmp_path, monkeypatch):
    days = int(os.environ.get("OPENPOWER_MANAGED_DAYS", "365"))
    assert days >= 35
    ledger = FleetLedger(monkeypatch) if days == 1826 else None
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    session = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    assert session.state.time.is_paused and session.advance is not None
    initial = session.state.time.total_minutes
    imported = session.state.tables["sp2_treaties"]["treaty_id"].to_list()
    countries = session.state.tables["sp2_countries"]
    active = set(countries.filter(pl.col("activated"))["id"])
    assert len(active) > 100 and 1 in active
    schedules = countries.filter(
        pl.col("activated") & pl.col("next_election_day").is_not_null()
    )
    assert schedules.height > 0
    first_ballot = schedules["next_election_day"].min()
    tax = countries.filter(pl.col("id") == 1)["personal_income_tax"].item()
    manual_budget = countries.filter(pl.col("id") == 1).select(RATIO_EXPENSE_COLUMNS)
    player_cells = session.state.tables["sp2_covert_cells"].filter(pl.col("owner_id") == 1)
    new_tax = 0.3 if tax != 0.3 else 0.25
    assert session.execute(
        DomesticAction(PLAYER, 1, "personal_income_tax", new_tax)
    ).accepted
    assert not session.execute(ManageForeignCountries(PLAYER, True)).accepted
    registry = session.state.globals["sp2_controllers"]
    assert {e["config"]["country_id"] for e in registry.values()} == active - {1}
    assert session.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    session.advance(0.1)
    previous = 0
    service_gaps: dict[tuple[int, str], int] = {}
    for day in sorted({1, 17, 30, days, *range(90, days, 90)}):
        for _ in range(day - previous):
            for _ in range(6):
                session.advance(0.1)
        state = session.state
        validate_sp2_world(state)
        validate_management(state)
        cells = state.tables["sp2_covert_cells"]
        assert cells["cell_id"].n_unique() == cells.height
        assert cells.filter(pl.col("owner_id") == 1).select(player_cells.columns).equals(player_cells)
        assert not state.globals.get("sp2_covert_news")
        assert "sp2_cell_order_rng" not in state.globals
        assert state.time.total_minutes == initial + day * 1440
        assert state.globals["sp2_pending_minutes"] == 240
        owner = state.tables["sp2_countries"].filter(pl.col("id") == 1)
        assert owner["personal_income_tax"].item() == new_tax
        assert owner.select(RATIO_EXPENSE_COLUMNS).equals(manual_budget)
        player_history = state.tables["sp2_player_history"]
        assert player_history.height == min(day + 1, 730)
        assert player_history["day"][-1] == state.time.total_minutes // 1440
        assert set(player_history["country_id"]) == {1}
        assert player_history["population"].is_finite().all()
        assert player_history["budget"].is_finite().all()
        assert player_history.n_chunks() == 1
        partnerships = state.tables["sp2_treaties"].filter(~pl.col("treaty_id").is_in(imported))
        if day == 1:
            assert not partnerships.height
        development = partnerships.filter(pl.col("treaty_type") == TREATY_HUMAN_DEV_COLLAB)
        economic = partnerships.filter(pl.col("treaty_type") == TREATY_ECONOMIC_PARTNERSHIP)
        alliances = partnerships.filter(pl.col("treaty_type") == TREATY_ALLIANCE)
        passage = partnerships.filter(pl.col("treaty_type") == TREATY_MILITARY_ACCESS)
        aid = partnerships.filter(pl.col("treaty_type") == TREATY_ECONOMIC_AID)
        assert sum(t.height for t in (development, economic, alliances, passage, aid)) == partnerships.height
        if day <= 90:
            assert economic.is_empty() and alliances.is_empty() and passage.is_empty() and aid.is_empty()
        aid_pairs = set()
        for offer in aid.iter_rows(named=True):
            donors = set(offer["side_a_originals"])
            recipient, = offer["side_b_originals"]
            assert donors and recipient not in donors and donors | {recipient} <= active
            pairs = {(recipient, donor) for donor in donors}
            assert not pairs & aid_pairs
            aid_pairs.update(pairs)
            assert offer["is_private"] and offer["conditions"] == [0, 0, 0, 0, 0, 1]
            if offer["name"].startswith("Economic aid request"):
                assert recipient != 1 and not offer["side_b_pending"]
            else:
                assert offer["name"].startswith("Economic aid offer")
                assert len(donors) == 1 and 1 not in donors and not offer["side_a_pending"]
            assert set(offer["side_a_pending"]) <= donors & {1}
            assert set(offer["side_b_pending"]) <= {recipient} & {1}
            assert set(offer["side_a_active"]) <= donors - {1}
            assert set(offer["side_b_active"]) <= {recipient} - {1}
            assert offer["is_active"] == bool(offer["side_a_active"] and offer["side_b_active"])
        for offer in passage.iter_rows(named=True):
            host, = offer["side_a_originals"]
            guest, = offer["side_b_originals"]
            assert host != guest and host != 1 and {host, guest} <= active
            assert offer["is_private"] and offer["conditions"] == [0, 0, 0, 0, 0, 1]
            assert offer["side_a_active"] == [host] and not offer["side_a_pending"]
            assert offer["side_b_pending"] == ([1] if guest == 1 else [])
            assert offer["side_b_active"] == ([guest] if offer["is_active"] else [])
            assert 1 not in offer["side_b_active"]
            assert any(
                war["master_defending"] == host and guest in war["defending_side"]
                for war in state.tables["sp2_wars"].iter_rows(named=True)
            ), offer["treaty_id"]
        rosters = set()
        for alliance in alliances.iter_rows(named=True):
            members = frozenset(alliance["side_a_originals"])
            assert 1 < len(members) == len(alliance["side_a_originals"])
            assert members <= active and members not in rosters
            rosters.add(members)
            assert alliance["is_private"] and alliance["conditions"] == [0, 0, 0, 0, 0, 1]
            assert set(alliance["side_a_pending"]) <= {1}
            assert set(alliance["side_a_active"]) <= members
            assert not alliance["side_b_originals"] and not alliance["side_b_pending"]
            assert alliance["is_active"] == (len(alliance["side_a_active"]) >= 2)
        for offers in (development, economic, alliances):
            assert all(1 not in members for members in offers["side_a_active"])
            assert sum(1 in recipients for recipients in offers["side_a_pending"]) <= 1
            assert all(len(members) == 0 for members in offers["side_b_active"])
        pairs = [tuple(sorted(members)) for members in economic["side_a_originals"]]
        assert all(len(pair) == 2 and pair[0] != pair[1] for pair in pairs)
        assert len(pairs) == len(set(pairs))
        wars = state.tables.get("sp2_wars")
        bulletins = state.globals.get("sp2_war_events", [])
        if day <= 90:
            assert wars is None or wars.is_empty()
            assert not bulletins
        if wars is not None:
            assert wars["war_id"].n_unique() == wars.height
            assert len(bulletins) <= 50
            assert bulletins
            first = bulletins[0]["sequence"]
            assert first == 1 or len(bulletins) == 50
            assert [e["sequence"] for e in bulletins] == list(range(first, first + len(bulletins)))
            assert [e["minute"] for e in bulletins] == sorted(e["minute"] for e in bulletins)
            opening = set()
            settled = set()
            for event in bulletins:
                key = (event["war_id"], event["country"], event["other"])
                assert event["minute"] <= state.time.total_minutes
                if event["kind"] == "declared":
                    assert key not in opening
                    opening.add(key)
                else:
                    assert event["kind"] == "settled" and key not in settled
                    assert key in opening or first > 1
                    settled.add(key)
            for war in wars.iter_rows(named=True):
                attackers = set(war["attacking_side"])
                defenders = set(war["defending_side"])
                assert war["master_attacking"] in attackers and war["master_defending"] in defenders
                assert attackers.isdisjoint(defenders) and (attackers | defenders) <= active
                assert 1 not in attackers
                assert initial + 90 * 1440 <= war["declared_minute"] <= state.time.total_minutes
                key = (war["war_id"], war["master_attacking"], war["master_defending"])
                if first == 1 or war["declared_minute"] > bulletins[0]["minute"]:
                    assert key in opening
                if key in opening:
                    assert (key in settled) == (not war["is_active"])
        if day >= 1826:
            assert wars is not None and wars.height > 0
            assert development["is_active"].sum() > 0
        assert state.globals["sp2_next_development_review"] >= state.time.total_minutes
        assert state.globals["sp2_next_membership_review"] >= state.time.total_minutes
        stats = state.globals["sp2_fiscal_review_diagnostics"]
        events = state.globals.get("sp2_economic_events", [])
        assert len(events) <= 100
        assert events == sorted(events, key=lambda entry: (entry["hour"], entry["region"]))
        if day >= 180:
            assert events
        elections = state.tables.get("sp2_election_history")
        if state.time.total_minutes / 1440 >= first_ballot:
            assert elections is not None and 0 < elections.height <= 8 * len(active)
            assert (elections["simulation_day"] >= elections["scheduled_day"]).all()
            assert set(elections["country_id"]) <= active
            assert elections.group_by("country_id").len()["len"].max() <= 8
            assert elections["winner_name_id"].null_count() == 0
            lon, lat = elections["capital_longitude"], elections["capital_latitude"]
            assert lon.is_null().equals(lat.is_null())
            assert lon.drop_nulls().is_between(-180, 180).all()
            assert lat.drop_nulls().is_between(-90, 90).all()
            labels = state.globals["sp2_party_labels"]
            assert all(str(key) in labels for key in elections["winner_name_id"])
            if day == days:
                print("PUBLIC RESULTS", elections.height, "located", elections.height - lon.null_count(),
                      "war events", len(bulletins), flush=True)
        else:
            assert elections is None
        if day >= 17:
            history = state.tables["sp2_fiscal_history"]
            assert 0 < history.height <= 8 * len(active)
            assert set(history["country_id"]) == active
            assert history["after"].is_finite().all()
        if day >= 30:
            assert stats["reviews"] >= len(active) - 1
            assert stats["accepted"] > 0
            assert stats["program_reviews"] > 0 and stats["program_fields"] > 0
            assert stats["rejected"] == 0
        if day >= 360:
            assert stats["program_reviews"] >= len(active) - 1
            assert stats["program_cut"] > 0
            assert stats["program_fund"] > 0
            assert stats["program_fields"] > stats["program_cut"] + stats["program_fund"]
            service_ratios = sorted(BASIC_SERVICES)
            foreign = state.tables["sp2_countries"].filter(
                pl.col("activated") & (pl.col("id") != 1)
            )
            if day % 90 == 0:
                # Count repeated observations separately from the final snapshot.
                for key in service_ratios:
                    for cid in foreign.filter(pl.col(key) == 0)["id"]:
                        service_gaps[cid, key] = service_gaps.get((cid, key), 0) + 1
                print("SERVICE GAPS", day, "observations", sum(service_gaps.values()),
                      "countries", len({cid for cid, _ in service_gaps}), flush=True)
            print(
                "PROGRAMS", day,
                {key: value for key, value in stats.items() if key.startswith("program_")},
                "zero_service", foreign.filter(pl.min_horizontal(service_ratios) == 0).height,
                flush=True,
            )
        if day >= 1826:
            assert stats["program_recover"] > 0
            assert stats["program_reopen"] > 0
        print(
            "MANAGED",
            day,
            "reviews",
            stats["reviews"],
            "accepted",
            stats["accepted"],
            "elections",
            elections.height if elections is not None else 0,
            "table_bytes",
            sum(t.estimated_size() for t in state.tables.values()),
            "controller_bytes",
            len(json.dumps(state.globals["sp2_controllers"])),
            "economic_events",
            len(events),
            "development_offers",
            development.height,
            "development_active",
            development["is_active"].sum(),
            "economic_offers",
            economic.height,
            "economic_active",
            economic["is_active"].sum(),
            "alliance_offers",
            alliances.height,
            "alliance_active",
            alliances["is_active"].sum(),
            "passage_offers",
            passage.height,
            "aid_requests",
            aid["name"].str.starts_with("Economic aid request").sum(),
            "aid_offers",
            aid["name"].str.starts_with("Economic aid offer").sum(),
            "aid_active",
            aid["is_active"].sum(),
            "aid_groups",
            (aid["side_a_originals"].list.len() > 1).sum(),
            "declarations",
            wars.height if wars is not None else 0,
            "active_wars",
            wars["is_active"].sum() if wars is not None else 0,
            "cells",
            cells.height,
            "owners_abroad",
            cells.filter(pl.col("owner_id") != pl.col("assigned_country"))["owner_id"].n_unique(),
            flush=True,
        )
        assert session.execute(ActionSaveGame(PLAYER, "managed")).accepted
        loaded = start(SessionRequest(tmp_path, "managed", PLAYER, None), services)
        assert loaded.state.time.is_paused and loaded.advance is not None
        assert loaded.execute(ActionSetPaused(PLAYER, False)).accepted
        # Branch across the following daily boundary with a different partition.
        if ledger:
            if day == days:
                ledger.write(tmp_path, state.tables)
            ledger.recording = False
        for _ in range(6):
            session.advance(0.1)
        if ledger:
            ledger.recording = True
        loaded.advance(0.6)
        assert loaded.state.time == state.time
        assert loaded.state.tables.keys() == state.tables.keys()
        for key, table in state.tables.items():
            assert table.equals(loaded.state.tables[key]), (day, key)
        assert (
            loaded.state.globals["sp2_controllers"] == state.globals["sp2_controllers"]
        )
        for key in (
            "sp2_controller_countries",
            "sp2_fiscal_review_diagnostics",
            "sp2_minute_millionths",
            "sp2_foreign_management",
            "sp2_next_development_review",
            "sp2_next_membership_review",
            "sp2_next_conflict_reviews",
            "sp2_war_events",
            "sp2_economic_events",
        ):
            assert loaded.state.globals.get(key) == state.globals.get(key), (day, key)
        assert loaded.state.globals["sp2_pending_minutes"] == 240
        session = loaded
        previous = day + 1
