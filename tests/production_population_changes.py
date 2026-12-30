"""Installed-world checks for regional population changes and recruitment."""

from pathlib import Path
from struct import pack, unpack

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from sp2.systems.sp2_manpower import COHORTS, MANPOWER, adjust_manpower
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_military import SP2MilitaryAction
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from test_session_lifecycle import _config


def single(value):
    return unpack("<f", pack("<f", value))[0]


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))

    def open_game(save=None):
        return start(SessionRequest(tmp_path, save, PLAYER, "1" if save is None else None), services)

    return open_game


def check_population(tables, actor):
    countries = tables["sp2_countries"]
    regions = tables["sp2_territories"].filter(pl.col("country_id") == actor)
    row = countries.filter(pl.col("id") == actor).row(0, named=True)
    for country_key, region_key in zip(("pop_15", "pop_15_65", "pop_65"), COHORTS, strict=True):
        assert row[country_key] == regions[region_key].sum(), (actor, country_key)
    total = regions.select(pl.sum_horizontal(*COHORTS).alias("people"))["people"]
    assert row["population"] == total.sum()
    assert row["pop_political_control"] == total.filter(regions["military_owner_id"] == actor).sum()
    for field in ("religion_populations", "language_populations"):
        assert sum(row[field]) == row["population"], (actor, field)
        assert regions[field].list.sum().equals(total), (actor, field)
    return row, regions


def test_natural_reserve_changes_in_every_active_country(session):
    state = session().state
    nations = state.tables["sp2_countries"]
    original = state.tables["sp2_territories"]
    active = nations.filter("activated")
    expected = dict(active.select("id", MANPOWER).iter_rows())
    # A common interval without migration isolates the pre-migration flows.
    state.update_table("sp2_countries", nations.with_columns(
        last_iteration=pl.lit(0.0), immigration_level=pl.lit(0.0), emigration_level=pl.lit(0.0),
    ))
    state.time.is_paused = False
    state.globals["sp2_scheduled_countries"] = [(cid, 14.0) for cid in expected]
    SP2DemographicsSystem().update(state, 0)
    updated = state.tables["sp2_territories"]
    assert updated["id"].equals(original["id"])
    for cid, old, new in zip(
        original["country_id"], original["population_15_65"], updated["population_15_65"], strict=True,
    ):
        if cid in expected:
            expected[cid] += int(single(single(new - old) * 0.75))
    result = state.tables["sp2_countries"].filter("activated")
    assert result[MANPOWER].to_list() == [max(0, expected[cid]) for cid in result["id"]]
    changes = result[MANPOWER] - active[MANPOWER]
    assert changes.min() < 0 < changes.max()
    print("Reserve changes", len(expected), "countries", (changes > 0).sum(), "gains", (changes < 0).sum(), "losses")


def test_recruitment_and_release_in_every_active_country(session):
    base = session().state.tables
    countries = base["sp2_countries"].filter("activated")
    checked = manual = people = 0
    for initial in countries.iter_rows(named=True):
        actor = initial["id"]
        quantity = min(1000, initial[MANPOWER], initial["pop_15_65"])
        assert quantity > 0
        state = GameState(tables=dict(base))
        previous = base["sp2_territories"].filter(pl.col("country_id") == actor)
        ledger = base["sp2_country_resources"].filter(pl.col("id") == actor).row(0, named=True)
        for delta in (-quantity, quantity):
            assert adjust_manpower(state, actor, delta) is None, actor
            current, regions = check_population(state.tables, actor)
            for key in ("population", MANPOWER, "pop_15_65"):
                assert current[key] == initial[key] - (quantity if delta < 0 else 0), (actor, key)
            assert current["last_iteration"] == initial["last_iteration"]
            supply = [0.0] * len(SP2_RESOURCE_PREFIXES)
            for old, new in zip(previous.sort("id").iter_rows(named=True), regions.sort("id").iter_rows(named=True), strict=True):
                assert old["id"] == new["id"]
                before = sum(old[k] for k in COHORTS)
                difference = new["population_15_65"] - old["population_15_65"]
                ratio = single(1 + single(single(difference) / single(before))) if before else 1.0
                for i, volume in enumerate(old["resource_production"]):
                    actual = new["resource_production"][i]
                    assert actual == volume * ratio, (actor, new["id"], i)
                    if new["military_owner_id"] == actor:
                        supply[i] += actual
            orders = state.tables["sp2_country_resources"].filter(pl.col("id") == actor).row(0, named=True)
            factor = current["gvt_approval"] / 2 if current["gvt_type"] == 1 else current["production_factor"]
            for prefix, volume in zip(SP2_RESOURCE_PREFIXES, supply, strict=True):
                assert orders[prefix + "_export_desired"] == volume * factor, (actor, prefix)
                checked += 1
                if ledger[prefix + "_gvt_ctrl"] and not ledger[prefix + "_meet_consumption"]:
                    for direction in ("_import_order", "_export_order"):
                        assert orders[prefix + direction] == ledger[prefix + direction]
                    manual += 1
            for table in ("sp2_countries", "sp2_territories", "sp2_country_resources"):
                assert state.tables[table].schema == base[table].schema
            previous = regions
        people += quantity
    print("Countries", countries.height, "people each way", people, "outputs", checked, "manual", manual)


def test_orders_and_pending_losses_continue_after_save(session):
    live = session()
    tables = live.state.tables
    original, regions = check_population(tables, 1)
    tick = live.state.time.total_minutes
    assert live.execute(SP2MilitaryAction(PLAYER, "build_units", 1, design_id=1, qty=1000)).accepted
    request = tables["sp2_production_queue"]["request_id"].max()
    assert check_population(tables, 1)[0]["population"] == original["population"] - 1000
    assert live.state.time.total_minutes == tick and live.state.time.is_paused

    # Stage two abstract pending events. Only settlement and continuation are under test.
    day = float(live.state.globals.get("sp2_game_time_days", 0))
    region = regions["id"][0]
    live.state.update_table("sp2_launched_nukes", pl.DataFrame({
        "target_region_id": [region, region], "qty": [1, 2], "hit_day": [day + 0.5, day + 1.5],
    }))
    assert live.execute(ActionSaveGame(PLAYER, "population")).accepted
    restored = session("population")
    for game in live, restored:
        assert game.state.time.is_paused
        assert game.execute(SP2MilitaryAction(PLAYER, "cancel_production", 1, request_id=request)).accepted
        assert check_population(game.state.tables, 1)[0]["population"] == original["population"]
        assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for elapsed in range(1, 6):
        live.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
        for game in live, restored:
            check_population(game.state.tables, 1)
            assert game.state.tables["sp2_launched_nukes"].height == max(2 - elapsed, 0)
        assert live.state.time == restored.state.time
        assert live.state.tables.keys() == restored.state.tables.keys()
        for key, table in live.state.tables.items():
            assert restored.state.tables[key].equals(table), (elapsed, key)
        assert live.state.globals["sp2_nuclear_stats"] == restored.state.globals["sp2_nuclear_stats"]
    print("Five daily comparisons", len(live.state.tables), "tables")


def test_cancel_after_partial_delivery_across_restore(session):
    live = session()
    ordered = 10_000
    assert live.execute(SP2MilitaryAction(PLAYER, "build_units", 1, design_id=1, qty=ordered)).accepted
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    for day in range(1, 31):
        live.advance(0.6)
        queue = live.state.tables["sp2_production_queue"]
        assert queue.height == 1
        shipped = queue["qty_shipped"].item()
        if shipped:
            break
    assert 0 < shipped < ordered
    cancel = SP2MilitaryAction(PLAYER, "cancel_production", 1, request_id=queue["request_id"].item())
    assert live.execute(ActionSetPaused(PLAYER, True)).accepted
    assert live.execute(ActionSaveGame(PLAYER, "partial")).accepted
    restored = session("partial")
    for branch in live, restored:
        assert branch.state.time.is_paused
        before, _ = check_population(branch.state.tables, 1)
        assert branch.execute(cancel).accepted
        after, _ = check_population(branch.state.tables, 1)
        for key in ("population", "pop_15_65", MANPOWER):
            assert after[key] - before[key] == ordered - shipped
        assert not branch.execute(cancel).accepted
        assert check_population(branch.state.tables, 1)[0] == after
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(1.2)
    for _ in range(12):
        restored.advance(0.1)
    assert live.state.tables.keys() == restored.state.tables.keys()
    for key, table in live.state.tables.items():
        assert table.equals(restored.state.tables[key]), key
    print("Partial delivery", day, "shipped", shipped, "returned", ordered - shipped, "tables", len(live.state.tables))
