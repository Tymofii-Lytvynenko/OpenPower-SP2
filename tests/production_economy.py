"""Local v7 synchronized indicators and a player tax change across budget settlement."""

from collections import defaultdict
from ctypes import c_float
from pathlib import Path

import polars as pl
import pytest
from sp2.budget_panel import Budget
from sp2.domestic import BudgetAction
from sp2.interactive import start
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_politics_system import economic_health
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config
from test_sp2_differential_comparison import decode_snapshot_records
from world_endurance import world

from sp2_importer.discovery import discover_sp2_installation


def test_latest_country_callback_in_each_local_capture():
    """Earlier callbacks may predate the last market update in the same file."""
    folder = discover_sp2_installation().mod_dir / "save"
    captures = sorted(folder.glob("usa_day*.gss"))
    assert captures
    for path in captures:
        state = world(path)
        countries = state.tables["sp2_countries"].filter(pl.col("activated"))
        # A capture can contain a country callback newer than its last ranking pass.
        score = countries["gdp_value"].cast(pl.Float32) * countries["economic_health"].cast(pl.Float32)
        saved = countries["economic_strength"]
        rank = saved.rank(method="ordinal", descending=True)
        assert rank.equals(countries["economic_rank"])
        print("Economic score matches", path.stem, (score == saved).sum(), countries.height)
        row = countries.row(countries["last_iteration"].arg_max(), named=True)
        cid = row["id"]
        resources = (
            state.tables["sp2_country_resources"]
            .filter(pl.col("id") == cid)
            .row(0, named=True)
        )
        production = sum(
            resources[k + "_export_desired"] for k in SP2_RESOURCE_PREFIXES
        )
        demand = sum(resources[k + "_import_desired"] for k in SP2_RESOURCE_PREFIXES)
        assert production == pytest.approx(row["gdp_value_base"], abs=0.01), path.name
        assert demand == pytest.approx(row["resource_demand_total"], abs=0.01), (
            path.name
        )
        gdp = max(0.0, row["gdp_value_base"] + row["economic_activity"] * 0.5)
        assert gdp == pytest.approx(row["gdp_value"], abs=0.01), path.name
        tax = gdp * row["human_development"] * row["personal_income_tax"] / 4
        assert tax == pytest.approx(row["budget_revenue_tax"], abs=0.01), path.name
        regions = state.tables["sp2_territories"].filter(pl.col("country_id") == cid)
        weights = [
            sum(cohorts)
            for cohorts in regions.select(
                "population_15", "population_15_65", "population_65"
            ).iter_rows()
        ]
        assert sum(weights) == row["population"] > 0, path.name
        for field in ("infrastructure", "telecom_level"):
            value = sum(
                p * v for p, v in zip(weights, regions[field], strict=True)
            ) / sum(weights)
            assert value == pytest.approx(row[field], abs=1e-6), path.name
        health = economic_health(
            row["infrastructure"], row["human_development"], row["interest_level"]
        )
        assert health == pytest.approx(row["economic_health"], abs=1e-6), path.name
    print("Synchronized country callbacks checked", len(captures))


def test_v7_regional_output_and_tourism():
    folder = discover_sp2_installation().mod_dir / "save"
    captures = sorted(folder.glob("usa_day*.gss"))
    assert folder / "usa_day0.gss" in captures
    for path in captures:
        _, regions, countries, _ = decode_snapshot_records(path)
        controlled = defaultdict(list)
        for region in regions:
            assert len(region.resource_production) == 27
            assert min(region.resource_production) >= 0
            assert region.tourism_income is not None and region.tourism_income >= 0
            if region.owner_country_id == region.military_owner_id:
                controlled[region.owner_country_id].append(region)
        differences = 0
        for country in countries:
            if not country.activated:
                continue
            holdings = controlled[country.country_id]
            tourism = sum(r.tourism_income for r in holdings)
            assert tourism == pytest.approx(country.budget_revenue_tourism, abs=0.01)
            for index, volume, *_ in country.resources:
                total = sum(r.resource_production[index] for r in holdings)
                if abs(total * country.production_factor - volume) > 0.01:
                    differences += 1
        # The opening snapshot is synchronized. Later country caches can
        # differ from regional production, so report those differences.
        if path.name == "usa_day0.gss":
            assert differences == 0
        print("Regional output differences", path.stem, differences)


def test_live_gdp_growth_across_a_full_country_rotation(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)

    def observations():
        countries = live.state.tables["sp2_countries"]
        return {
            cid: (day, gdp, growth)
            for cid, day, gdp, growth in countries.filter(pl.col("activated")).select(
                "id", "last_iteration", "gdp_value", "gdp_growth"
            ).iter_rows()
        }

    previous = observations()
    assert all(growth is not None for _, _, growth in previous.values())
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    refreshed = set()
    samples = 0
    # A day can straddle a market wrap. Check every scheduled batch
    # against its own opening values before the next country callback.
    update = SP2RankingsSystem.update
    passes = []

    def observe(system, state, delta_time):
        opening = state.tables["sp2_countries"]
        update(system, state, delta_time)
        if state.globals["sp2_scheduled_countries"]:
            expected = opening["gdp_value"].cast(pl.Float32) * opening["economic_health"].cast(pl.Float32)
            ranked = state.tables["sp2_countries"]
            assert ranked["id"].equals(opening["id"])
            assert ranked["economic_strength"].equals(expected.cast(pl.Float64))
            assert ranked["economic_rank"].equals(expected.rank(method="ordinal", descending=True))
            passes.append(state.time.total_minutes)

    monkeypatch.setattr(SP2RankingsSystem, "update", observe)
    for _ in range(20):
        live.advance(0.6)
        current = observations()
        for cid, (day, gdp, growth) in current.items():
            old_day, old_gdp, old_growth = previous[cid]
            if day == old_day:
                assert growth == old_growth
                continue
            assert day > old_day
            years = c_float((day - old_day) / 365).value
            expected = 0.0
            if old_gdp > 0 and years > 0:
                change = c_float((gdp - old_gdp) / old_gdp).value
                expected = c_float(change * c_float(1 / years).value).value
            assert growth == expected, (cid, day, growth, expected)
            refreshed.add(cid)
            samples += 1
        previous = current
    assert refreshed == set(previous)
    assert len(passes) > 20 and passes == sorted(set(passes))
    print("Economic ranking batches", len(passes))
    print("Growth observations", samples, "countries", len(refreshed))


def test_tax_edit_before_first_settlement_survives_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    live = start(SessionRequest(tmp_path, None, PLAYER, "1"), services)

    def row(branch):
        return (
            branch.state.tables["sp2_countries"]
            .filter(pl.col("id") == 1)
            .row(0, named=True)
        )

    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(15):
        live.advance(0.6)
    live.advance(0.1)
    assert live.execute(ActionSetPaused(PLAYER, True)).accepted
    assert live.state.globals["sp2_pending_minutes"] == 240
    assert live.execute(ActionSaveGame(PLAYER, "before_tax")).accepted
    control = start(SessionRequest(tmp_path, "before_tax", PLAYER, None), services)
    before = row(control)
    policy = BudgetAction(PLAYER, 1, (("personal_income_tax", 0.45),))
    assert live.execute(policy).accepted
    changed = row(live)
    assert changed["budget_revenue_tax"] > before["budget_revenue_tax"]
    assert changed["gvt_approval"] < before["gvt_approval"]
    assert changed["available_money"] == before["available_money"]
    estimate = Budget.read(live.state)
    assert estimate.charges["corruption"] == pytest.approx(
        estimate.amounts[0] * changed["corruption_level"] * 0.1
    )
    assert estimate.charges["corruption"] > Budget.read(control.state).charges["corruption"]
    assert live.execute(ActionSaveGame(PLAYER, "after_tax")).accepted
    loaded = start(SessionRequest(tmp_path, "after_tax", PLAYER, None), services)
    assert row(loaded) == changed
    assert Budget.read(loaded.state) == estimate
    for branch in (control, live, loaded):
        assert branch.state.time.is_paused
        assert branch.execute(ActionSetPaused(PLAYER, False)).accepted
        if branch is loaded:
            for _ in range(5):
                branch.advance(0.1)
        else:
            branch.advance(0.5)
    assert live.state.time == loaded.state.time
    assert live.state.tables.keys() == loaded.state.tables.keys()
    for key, frame in live.state.tables.items():
        assert frame.equals(loaded.state.tables[key]), key
    fiscal = live.state.tables["sp2_fiscal_history"].filter(pl.col("country_id") == 1)
    assert fiscal.height == 1
    assert fiscal["before"].item() == before["available_money"]
    assert fiscal["after"].item() == row(live)["available_money"]
    difference = row(live)["available_money"] - row(control)["available_money"]
    assert difference > 0
    grants = [row(game)["budget_revenue_imf_pool"] for game in (control, live)]
    print("First settlement cash difference", difference, "IMF before and after", grants)
    assert 0 <= grants[1] < grants[0]


def test_player_tourism_policy_reaches_regions_and_survives_restore(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    # This one-region economy starts above the production threshold and
    # refreshes its receipts during the first day, before the first wrap.
    actor = 6
    live = start(SessionRequest(tmp_path, None, PLAYER, str(actor)), services)
    field = "budget_expense_ratio_tourism"

    def country(session):
        return session.state.tables["sp2_countries"].filter(
            pl.col("id") == actor
        ).row(0, named=True)

    def revenue(session):
        regions = session.state.tables["sp2_territories"].filter(
            (pl.col("country_id") == actor) & (pl.col("military_owner_id") == actor)
        ).sort("id")
        total = sum(regions["tourism_income"])
        assert country(session)["budget_revenue_tourism"] == pytest.approx(
            total, abs=0.01, rel=0
        )
        return total

    opening = revenue(live)
    assert live.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert live.execute(ActionSaveGame(PLAYER, "baseline")).accepted
    control = start(SessionRequest(tmp_path, "baseline", PLAYER, None), services)
    assert control.execute(BudgetAction(PLAYER, actor, ((field, 0.0),))).accepted
    assert live.execute(BudgetAction(PLAYER, actor, ((field, 1.0),))).accepted
    assert revenue(control) == revenue(live) == opening
    assert country(control)[field] == 0 and country(live)[field] == 1
    assert live.execute(ActionSetPaused(PLAYER, False)).accepted
    live.advance(0.2)
    assert live.execute(ActionSaveGame(PLAYER, "tourism")).accepted
    restored = start(SessionRequest(tmp_path, "tourism", PLAYER, None), services)
    assert restored.state.time.is_paused and country(restored)[field] == 1
    assert restored.execute(ActionSetPaused(PLAYER, False)).accepted
    assert control.execute(ActionSetPaused(PLAYER, False)).accepted
    control.advance(0.2)
    for _ in range(15):
        live.advance(0.6)
        control.advance(0.6)
        for _ in range(6):
            restored.advance(0.1)
    assert country(live)["last_iteration"] > 0
    assert country(live)["available_money"] == country(control)["available_money"]
    assert revenue(live) > revenue(control) == 0.0
    print("Annual tourism at 0% and 100% funding", revenue(control), revenue(live))
    live.advance(0.6)
    control.advance(0.6)
    for _ in range(6):
        restored.advance(0.1)
    difference = country(live)["available_money"] - country(control)["available_money"]
    assert difference > 0
    assert live.state.time == restored.state.time
    assert live.state.tables.keys() == restored.state.tables.keys()
    for key, table in live.state.tables.items():
        assert table.equals(restored.state.tables[key]), key
    print("First settlement cash difference from tourism funding", difference)
