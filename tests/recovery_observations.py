"""Validate and summarize daily JSONL from production_recovery.py."""

import json
import sys
from collections import Counter, defaultdict, deque
from math import fsum, isfinite
from pathlib import Path

from sp2.budget_review import BASIC_SERVICES
from sp2.treasury import DEBT_INTEREST_RATE


def annual_metrics(countries, history):
    flows = {}
    for row in history:
        interest = (
            max(0, -row["before"]) * DEBT_INTEREST_RATE * row["elapsed_days"] / 365
        )
        flows.setdefault(row["country_id"], []).append(
            row["after"] - row["before"] + interest
        )
    service_gaps = [sum(row[key] == 0 for key in BASIC_SERVICES) for row in countries]
    return {
        "debtors": sum(row["available_money"] < 0 for row in countries),
        "debt": -fsum(min(row["available_money"], 0) for row in countries),
        "latest_primary_loss": sum(v[-1] < 0 for v in flows.values()),
        "persistent": sum(len(v) >= 8 and max(v[-8:]) < 0 for v in flows.values()),
        "gdp": fsum(row["gdp_value"] for row in countries),
        "trade": fsum(row["budget_revenue_exports"] for row in countries),
        "tax": fsum(row["budget_revenue_tax"] for row in countries),
        "unfunded_countries": sum(gap > 0 for gap in service_gaps),
        "unfunded_lines": sum(service_gaps),
        "below_one_percent": sum(
            any(row[key] < 0.01 for key in BASIC_SERVICES) for row in countries
        ),
        "hdi_mean": fsum(row["human_development"] for row in countries)
        / len(countries),
    }


def investment_spending(row, roster, manual):
    invested = 0.0
    if "investments" in row:
        buyers = [
            cid
            for cid, kind in row["resource_orders"]
            if kind == "ProductionIncreaseAction"
        ]
        assert [i[0] for i in row["investments"]] == buyers
        for cid, sector, percent, output, cost in row["investments"]:
            assert cid in roster and cid != manual and sector
            assert percent in (2, 5, 10, 25) and isfinite(output)
            assert cost == round(output * percent / 100, 2) > 0
            invested += cost
    return invested


def summarize(records, manual):
    days = 0
    events = []
    years = {}
    counts = Counter()
    initial = None
    roster = set()
    previous_low = set()
    invested = 0.0
    recent = defaultdict(lambda: deque(maxlen=8))
    for days, row in enumerate(records, 1):
        if initial is None:
            initial = row["minute"] - 1440
            roster = {r["id"] for r in row["countries"]}
            assert len(roster) == 194 and manual in roster
        assert {int(cid) for cid in row["cash"]} == roster
        assert row["day"] == days and row["minute"] == initial + 1440 * days
        assert len(row["cash"]) == 194 and all(
            isfinite(v) for v in row["cash"].values()
        )
        assert row["game_over"] is None
        assert all(actor != manual for actor, _ in row["resource_orders"])
        if days > 1:
            assert str(manual) not in row["fiscal_choices"]
        counts.update(kind for _, kind in row["resource_orders"])
        invested += investment_spending(row, roster, manual)
        counts["closures"] += len(row["closures"])
        counts["reopenings"] += len(row["reopenings"])
        events.extend((days, cid) for cid in row["bankruptcies"])
        if row["postings"]:
            batch = row["postings"]
            assert {item["country_id"] for item in batch} == roster
            assert len(batch) == len(roster)
            assert all(
                row["minute"] - 1440 < p["commit_minute"] <= row["minute"]
                and p["elapsed_days"] > 0
                for p in batch
            )
            for item in batch:
                recent[item["country_id"]].append(item)
            counts["postings"] += len(batch)
        if days % 365 == 0:
            assert len(row["last_eight_postings"]) == 8 * len(roster)
            saved = defaultdict(list)
            for item in row["last_eight_postings"]:
                saved[item["country_id"]].append(item)
            assert saved == {cid: list(batch) for cid, batch in recent.items()}
            assert {
                str(r["id"]): r["available_money"] for r in row["countries"]
            } == row["cash"]
            metrics = annual_metrics(row["countries"], row["last_eight_postings"])
            assert metrics["persistent"] == len(row["primary_deficit_last_eight"])
            low = {
                r["id"]
                for r in row["countries"]
                if any(r[key] < 0.01 for key in BASIC_SERVICES)
            }
            metrics["restored_above_threshold"] = len(previous_low - low)
            previous_low = low
            if "investments" in row:
                metrics["investment_spending"] = invested
            years[days] = {**metrics, **counts, "bankruptcies": len(events)}
    assert days == 1825 and len(years) == 5
    assert counts["postings"] > 0
    return years, events


def verify_trace(path, manual):
    with Path(path).open(encoding="utf8") as stream:
        years, events = summarize(map(json.loads, stream), manual)
    assert years[1825]["closures"] == 0
    return years, events


if __name__ == "__main__":
    seat, path = sys.argv[1:]
    print(json.dumps(verify_trace(path, int(seat)), indent=2))
