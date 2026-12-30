"""Opt-in five-year installed-world managed Free Play observations.

Run explicitly: python -m pytest -qs tests/production_recovery.py
Daily JSONL is written to pytest's temporary directory, printed at startup.
"""

import json
from pathlib import Path

import polars as pl
import pytest
from production_free_play import Campaign
from recovery_observations import verify_trace
from sp2 import resource_ai, sovereign_bankruptcy
from sp2.budget_review import BASIC_SERVICES
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.pilot import _settlement_signals, ledger
from sp2.production_increase import ProductionIncreaseAction
from src.server.session import headless_services
from src.shared.resource_production_policy import estimate_production_increase_cost
from test_session_lifecycle import _config


def service_changes(countries, previous):
    choices = {}
    closures, reopenings = [], []
    for row in countries.iter_rows(named=True):
        cid = row["id"]
        fields = {
            key: row[key] for key in ("personal_income_tax", *RATIO_EXPENSE_COLUMNS)
        }
        old = previous.get(cid)
        if old is None or fields != old:
            choices[cid] = fields
        if old is not None:
            closures.extend(
                [cid, key]
                for key in BASIC_SERVICES
                if old[key] > 0 and fields[key] == 0
            )
            reopenings.extend(
                [cid, key]
                for key in BASIC_SERVICES
                if old[key] == 0 and fields[key] > 0
            )
        previous[cid] = fields
    return choices, closures, reopenings


def observe_orders(run, monkeypatch, resource_orders, investments):
    execute = resource_ai.execute_economy

    def record_order(state, order):
        if state is not run.game.state:
            return execute(state, order)
        actor = order.actor_country_id
        before = state.tables["sp2_countries"]
        result = execute(state, order)
        if result.accepted:
            resource_orders.append([actor, type(order).__name__])
            if isinstance(order, ProductionIncreaseAction):

                def cash_at(table):
                    return table.filter(pl.col("id") == actor)["available_money"].item()

                opening = cash_at(before)
                closing = cash_at(state.tables["sp2_countries"])
                quote = estimate_production_increase_cost(
                    order.expected_output, order.percent
                )
                assert quote and closing == opening - quote and closing >= 0
                investments.append(
                    [actor, order.resource, order.percent, order.expected_output, quote]
                )
        return result

    monkeypatch.setattr(resource_ai, "execute_economy", record_order)


@pytest.mark.parametrize("country", [184, 181], ids=["usa", "ukraine"])
def test_five_year_recovery(tmp_path, monkeypatch, country):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    run = Campaign(tmp_path, services, country)
    path = tmp_path / "recovery.jsonl"
    print("RECOVERY", country, path, flush=True)
    failures = []
    original = sovereign_bankruptcy.bankrupt_country

    def observe(state, country_id):
        result = original(state, country_id)
        if result and state is run.game.state:
            failures.append(country_id)
        return result

    monkeypatch.setattr(sovereign_bankruptcy, "bankrupt_country", observe)
    resource_orders = []
    investments = []
    observe_orders(run, monkeypatch, resource_orders, investments)
    previous = {}
    with path.open("w", encoding="utf-8") as stream:
        for day in range(1, 1826):
            failures.clear()
            resource_orders.clear()
            investments.clear()
            if day == 1 or day % 365 == 0:
                run.checkpoint_day(f"recovery_{day}")
            else:
                run.advance(1)
            state = run.game.state
            assert state.time.total_minutes == run.initial + day * 1440
            countries = run.tables["sp2_countries"].filter(pl.col("activated"))
            history = run.tables.get("sp2_fiscal_history")
            deficits, _, sustained, repayment = _settlement_signals(history)
            postings = (
                []
                if history is None
                else history.filter(
                    pl.col("commit_minute") > state.time.total_minutes - 1440
                ).to_dicts()
            )
            choices, closures, reopenings = service_changes(countries, previous)
            cash = countries.select("id", "available_money").rows()
            entry = {
                "day": day,
                "year": (day - 1) // 365 + 1,
                "minute": state.time.total_minutes,
                "cash": dict(cash),
                "economy": countries.select(
                    "id",
                    "gdp_value",
                    "budget_revenue_tax",
                    "budget_revenue_exports",
                    "budget_expense_imports",
                    "resource_production_total",
                    "resource_demand_total",
                    "resource_import_total",
                    "resource_export_total",
                ).to_dicts(),
                "primary_deficit_last_two": sorted(deficits),
                "primary_deficit_last_eight": sorted(sustained),
                "slow_repayment_last_eight": sorted(repayment),
                "postings": postings,
                "resource_orders": resource_orders,
                "investments": investments,
                "bankruptcies": list(failures),
                "closures": closures,
                "reopenings": reopenings,
                "fiscal_choices": choices,
                "fiscal_diagnostics": state.globals.get(
                    "sp2_fiscal_review_diagnostics", {}
                ),
                "game_over": state.globals.get("sp2_game_over"),
            }
            if day == 1 or day % 365 == 0:
                entry["countries"] = countries.to_dicts()
                entry["territorial_control"] = (
                    run.tables["sp2_territories"]
                    .group_by("country_id", "military_owner_id")
                    .len()
                    .sort("country_id", "military_owner_id")
                    .to_dicts()
                )
                entry["projected_ledgers"] = {
                    r["id"]: ledger(r) for r in countries.iter_rows(named=True)
                }
                entry["last_eight_postings"] = (
                    [] if history is None else history.to_dicts()
                )
                entry["country_resources"] = run.tables.get(
                    "sp2_country_resources", pl.DataFrame()
                ).to_dicts()
            assert all(cid != country for cid, _ in resource_orders)
            stream.write(json.dumps(entry, default=str) + "\n")
            stream.flush()
            if entry["game_over"]:
                print("GAME OVER", country, day, entry["game_over"], flush=True)
            if day % 90 == 0 or day == 1825:
                print(
                    "OBSERVED", country, day, "bankruptcies", len(failures), flush=True
                )
    years, events = verify_trace(path, country)
    print("RESULT", country, json.dumps(years), "BANKRUPTCIES", events, flush=True)
