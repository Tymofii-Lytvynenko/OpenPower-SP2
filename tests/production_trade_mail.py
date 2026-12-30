"""Installed-world trade offers staged before binding the local player."""

import os
from itertools import permutations
from math import floor
from pathlib import Path

import polars as pl
from sp2.capital_location import REGION_CAPITAL, capital_position
from sp2.design_rules import design_limits, design_types
from sp2.economy_orders import TradeAction, execute_economy
from sp2.interactive import start
from sp2.session_host import SP2HeadlessSession
from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.trade_technology import RESEARCH, levels, maxima
from sp2.trade_values import priced_regions
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def prepare(profile: Path, *, scenario: str = "trade") -> None:
    if (profile / "sp2").exists():
        raise FileExistsError("Trade mail requires an unused test profile")
    installation = discover_sp2_installation()
    state = build_sp2_world(installation.mod_dir / "save" / "usa_day0.gss", installation.root)
    if scenario == "catalogue":
        player = 1
        research = state.tables[RESEARCH]
        donor, receiver = maxima(research, 184), maxima(research, player)
        upgrades = tuple(
            (branch, metric, choices[-1])
            for branch in range(1, 5)
            for metric in range(12)
            if (choices := levels(donor, receiver, branch, metric))
        )
        offers = [TradeAction("player", 184, "propose", player, give_technologies=upgrades)]
    elif scenario == "technology":
        player = 1
        offers = [TradeAction(
            "player", 184, "propose", player, give_technologies=((1, 0, 2), (2, 1, 3), (4, 3, 4)),
        )]
    elif scenario == "regions":
        player = 1
        offers = [TradeAction("player", 2, "propose", player, give_regions=(50,), request_regions=(2,))]
    else:
        player = 184
        payers = state.tables["sp2_countries"].filter(
            pl.col("activated") & (pl.col("id") != player) & (pl.col("available_money") >= 24689)
        )
        source = payers.sort("id")["id"][0]
        offers = [
            TradeAction("player", source, "propose", player, give_cash=give, request_cash=take)
            for give, take in ((10, 0), (123456789, 123432100))
        ]
    for offer in offers:
        result = execute_economy(state, offer)
        assert result.accepted, result
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    session = SP2HeadlessSession.create(state, player_country_id=player, player_id=PLAYER, services=services)
    state.time.is_paused = True
    session.save(profile / "sp2", "invitation")


def test_technology_choices_and_installed_replay(tmp_path):
    prepare(tmp_path, scenario="technology")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, "invitation", PLAYER, None), services)
    research = game.state.tables[RESEARCH]
    # SDK unit category and design enums, independently of the selector's
    # field construction. Infantry has no technology trade page.
    branches = ("ground", "air", "naval", "nuclear")
    characteristics = (
        "gunrange", "gunprecision", "gundamage", "missilerange", "missileprecision", "missiledamage",
        "missilepayload", "speed", "stealth", "sensors", "countermeasures", "armor",
    )
    slots = [(i, j, f"max_{branch}_{key}") for i, branch in enumerate(branches, 1)
             for j, key in enumerate(characteristics)]
    raw = {row["id"]: row for row in research.iter_rows(named=True)}
    current = {country: maxima(research, country) for country in raw}
    assert len(raw) == research.height == 194
    available = checks = 0
    for source, target in permutations(raw, 2):
        for category, metric, field in slots:
            low = floor(raw[target][field]) + 1
            high = floor(raw[source][field])
            choices = levels(current[source], current[target], category, metric)
            assert choices == range(low, high + 1), (source, target, field, low, high, choices)
            available += len(choices)
            checks += 1
    print("Technology ranges", checks, "transferable levels", available)
    assert game.execute(TradeAction(PLAYER, 1, "accept", offer_id=1)).accepted
    assert game.execute(TradeAction(PLAYER, 1, "propose", 2, give_technologies=((1, 0, 2), (2, 1, 1)))).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "technology")).accepted
    restored = start(SessionRequest(tmp_path, "technology", PLAYER, None), services)
    for session in (game, restored):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(1.8)
    for _ in range(18):
        restored.advance(0.1)
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    assert game.state.tables[RESEARCH].filter(pl.col("id") == 1)["max_ground_gunrange"].item() >= 2.0
    terms = game.state.tables["sp2_trade_offers"].row(1, named=True)
    assert terms["give_technologies"] == [[1, 0, 2], [2, 1, 1]] and terms["status"] == "pending"
    print("Technology continuation", len(game.state.tables), "matching tables")


def test_installed_transfer_unlocks_designs_only_at_acceptance(tmp_path):
    prepare(tmp_path, scenario="catalogue")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, "invitation", PLAYER, None), services)
    before = dict(game.state.tables)
    catalogue = before["sp2_unit_designs"]
    types = design_types(before, True)
    assert set(types) == set(range(2, 21))
    blocked = []
    for kind, category in types.items():
        specs = design_limits(before, 184, kind, category)
        current = design_limits(before, 1, kind, category)
        if any(value > current[field] for field, value in specs.items()):
            draft = SP2MilitaryAction(
                PLAYER, "create_design", 1, unit_type_id=kind, design_name=f"Imported {kind}", design_specs=specs,
            )
            assert not game.execute(draft).accepted
            assert game.state.tables["sp2_unit_designs"].equals(catalogue)
            blocked.append(draft)
    assert blocked
    assert game.execute(TradeAction(PLAYER, 1, "accept", offer_id=1)).accepted
    for draft in blocked:
        result = game.execute(draft)
        assert result.accepted, (draft.unit_type_id, result)
    after = game.state.tables
    designs = after["sp2_unit_designs"]
    assert designs.height == catalogue.height + len(blocked)
    assert designs.head(catalogue.height).equals(catalogue)
    assert designs.tail(len(blocked))["designer_id"].to_list() == [1] * len(blocked)
    assert after["sp2_countries"].equals(before["sp2_countries"])
    assert game.execute(ActionSaveGame(PLAYER, "catalogue")).accepted
    restored = start(SessionRequest(tmp_path, "catalogue", PLAYER, None), services)
    for key in (RESEARCH, "sp2_trade_offers", "sp2_unit_designs"):
        assert restored.state.tables[key].equals(after[key]), key
    print("Technology catalogue", len(blocked), "designs rejected before, accepted after and restored")


def test_foreign_response_queue_across_installed_world_restore(tmp_path, monkeypatch):
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    live = start(SessionRequest(tmp_path, None, PLAYER, "184"), services)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    research = live.state.tables[RESEARCH]
    source = maxima(research, 184)
    recipients = sorted(set(research["id"]) - {184})
    assert len(recipients) == 193
    gifts = 0
    for i, recipient in enumerate(recipients):
        target = maxima(research, recipient)
        # Include requests that must be declined even if all countries
        # can receive an upgrade in this particular installation.
        item = next((
            (branch, metric, choices[-1])
            for branch in range(1, 5)
            for metric in range(12)
            if (choices := levels(source, target, branch, metric))
        ), None)
        terms = (item,) if item and i % 7 else ()
        gifts += bool(terms)
        order = TradeAction(
            PLAYER, 184, "propose", recipient, give_technologies=terms, request_cash=0 if terms else 1,
        )
        assert live.execute(order).accepted, recipient
    assert gifts and live.state.tables[RESEARCH].equals(research)
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.6)
    assert live.execute(ActionSaveGame(PLAYER, "after_review")).accepted
    restored = start(SessionRequest(tmp_path, "after_review", PLAYER, None), services)
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    seen = []
    for day in range(1, 9):
        if day > 1:
            live.advance(0.6)
            for _ in range(6):
                restored.advance(0.1)
        assert live.state.time == restored.state.time
        assert live.state.tables.keys() == restored.state.tables.keys()
        for name, table in live.state.tables.items():
            assert table.equals(restored.state.tables[name]), (day, name)
        ledger = live.state.tables["sp2_trade_offers"]
        assert ledger["recipient"].to_list() == recipients
        processed = min(32 * day, len(recipients))
        assert (ledger["status"] == "pending").to_list() == [False] * processed + [True] * (193 - processed)
        history = live.state.tables["sp2_response_history"]
        assert history.height <= 128
        replies = history.filter((pl.col("kind") == "trade") & (pl.col("proposal_id") > len(seen)))
        seen.extend(replies["responder_country"].to_list())
        assert seen == recipients[:processed]
        assert "ai_fiscal_184" not in live.state.globals["sp2_controller_countries"]
    accepted = ledger.filter(pl.col("status") == "accepted")
    rejected = ledger.filter(pl.col("status") == "rejected")
    assert 0 < accepted.height <= gifts and accepted.height + rejected.height == 193
    assert accepted["request_cash"].sum() == 0
    print("Foreign trade queue", gifts, "gifts", accepted.height, "accepted", rejected.height, "rejected",
          len(live.state.tables), "matching tables")


def test_all_regional_quotes_and_trade_continuation(tmp_path):
    prepare(tmp_path, scenario="regions")
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    game = start(SessionRequest(tmp_path, "invitation", PLAYER, None), services)
    regions = game.state.tables["sp2_territories"]
    values = priced_regions(regions)
    assert values.height == regions.height and not values["price"].null_count()
    for raw, price in zip(regions["resource_production"], values["price"], strict=True):
        # Python's compensated sum differs from the SDK's ordered REAL64 additions.
        expected = 0.0
        for amount in raw:
            expected += amount
        assert price == expected * 1000.0
    print("Ordered quotes", values.height, "regions", values["country_id"].n_unique(), "owners")
    before = game.state.tables["sp2_countries"]
    assert game.execute(TradeAction(PLAYER, 1, "accept", offer_id=1)).accepted
    changed = game.state.tables["sp2_countries"]
    assert before["available_money"].equals(changed["available_money"])
    assert before["population"].sum() == changed["population"].sum()
    assert not game.execute(TradeAction(PLAYER, 1, "accept", offer_id=1)).accepted
    assert game.execute(TradeAction(PLAYER, 1, "propose", 2, give_regions=(3,), request_regions=(2,))).accepted
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSaveGame(PLAYER, "exchanged")).accepted
    restored = start(SessionRequest(tmp_path, "exchanged", PLAYER, None), services)
    for session in (game, restored):
        assert session.execute(ActionSetPaused(PLAYER, False)).accepted
    game.advance(1.8)
    for _ in range(18):
        restored.advance(0.1)
    assert game.state.time == restored.state.time
    assert game.state.tables.keys() == restored.state.tables.keys()
    for name, table in game.state.tables.items():
        assert table.equals(restored.state.tables[name]), name
    assert game.state.tables["sp2_trade_offers"]["status"].to_list() == ["accepted", "pending"]
    assert game.state.globals["sp2_political_events"] == restored.state.globals["sp2_political_events"]
    print("Exchange continuation", len(game.state.tables), "matching tables")


def test_single_region_exchanges_restore_both_capitals():
    installation = discover_sp2_installation()
    original = build_sp2_world(installation.mod_dir / "save" / "usa_day0.gss", installation.root)
    regions = original.tables["sp2_territories"]
    single = regions.group_by("country_id").agg(
        pl.len().alias("count"), pl.first("id").alias("region"), pl.first("military_owner_id").alias("military")
    ).filter(
        (pl.col("count") == 1) & (pl.col("military") == pl.col("country_id"))
    ).sort("country_id").select("country_id", "region").rows()
    assert len(single) > 1
    cities = original.tables["sp2_cities"]
    for (left, give), (right, take) in zip(single, single[1:] + single[:1], strict=True):
        state = GameState(tables=dict(original.tables), globals={"sp2_pending_minutes": 240})
        order = TradeAction("player", left, "propose", right, give_regions=(give,), request_regions=(take,))
        result = execute_economy(state, order)
        assert result.accepted, (left, right, result)
        result = execute_economy(state, TradeAction("player", right, "accept", offer_id=1))
        assert result.accepted, (left, right, result)
        countries = state.tables["sp2_countries"]
        history = state.globals["sp2_political_events"]
        assert {e["minute"] for e in history} == {state.time.total_minutes + 240}
        assert [(e["region"], e["previous"], e["country"]) for e in history if e["kind"] == "territory"] == [
            (take, right, left), (give, left, right),
        ]
        events = [event for event in history if event["kind"] == "capital"]
        assert len(history) == 4
        assert [event["country"] for event in events] == sorted((left, right))
        for owner, acquired in ((left, take), (right, give)):
            capital = countries.filter(pl.col("id") == owner)["capital_id"].item()
            event, = (event for event in events if event["country"] == owner)
            original_capital = original.tables["sp2_countries"].filter(pl.col("id") == owner)["capital_id"].item()
            assert event["kind"] == "capital"
            assert (event["previous"], event["capital"]) == (original_capital, capital)
            assert tuple(event["position"]) == capital_position(state.tables, capital)
            assert capital != REGION_CAPITAL
            if capital & REGION_CAPITAL:
                assert capital == REGION_CAPITAL | acquired
            else:
                assert cities.filter(pl.col("id") == capital)["region_id"].item() == acquired
        for field in ("population", "mili_manpower_available"):
            assert countries[field].sum() == original.tables["sp2_countries"][field].sum()
    print("Single-region countries", len(single), "capital checks", 2 * len(single))


if __name__ == "__main__":
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]), scenario=os.environ["OPENPOWER_NATIVE_INVITATION"])
