"""Opt-in installed Free Play audit of primary balances and managed responses."""

import json
from collections import Counter, defaultdict
from math import fsum, isclose
from pathlib import Path
from statistics import median

import pytest
from production_free_play import Campaign
from sp2 import pilot
from sp2.budget_review import BASIC_SERVICES, plan_programs
from sp2.funding import (
    EXPENSE_COLUMNS,
    RATIO_EXPENSE_COLUMNS,
    REVENUE_COLUMNS,
    program_cost,
)
from sp2.regional_economy import exposed_tourism
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.treasury import DEBT_INTEREST_RATE
from src.server.session import headless_services
from test_session_lifecycle import _config


def observe(patch, settlements, reviews):
    """Read posted inputs before later systems reprice them. Never change an order."""
    update = SP2BudgetSystem.update
    decide = pilot.decide
    record = pilot._record_pilot_outcome
    review = pilot._program_review
    pending = {}
    keys = [
        "id",
        "gdp_value",
        "human_development",
        "personal_income_tax",
        "resource_demand_total",
        "inflation_level",
        "corruption_level",
        "gvt_stability",
        "gvt_approval",
        "available_money",
        *REVENUE_COLUMNS,
        *EXPENSE_COLUMNS,
        *RATIO_EXPENSE_COLUMNS,
    ]

    def post(system, state, delta_time):
        cycles = state.globals.get("sp2_global_cycles_elapsed_days", ())
        before = state.tables["sp2_countries"]
        result = update(system, state, delta_time)
        if not state.time.is_paused and any(x > 0 for x in cycles):
            (days,) = [x for x in cycles if x > 0]
            after = state.tables["sp2_countries"]
            assert before["id"].equals(after["id"])
            for row in (
                after.select(keys)
                .with_columns(before["available_money"].alias("opening"))
                .iter_rows(named=True)
            ):
                settlements.append(
                    dict(row, minute=state.time.total_minutes, days=days)
                )
        return result

    # The annual program plan can replace the initial choice before feedback.
    def choose(row, profile, blocked, policy, **kw):
        trace = decide(row, profile, blocked, policy, **kw)
        target = None
        if kw["recurring_primary_deficit"] or kw["repayment"]:
            target = pilot._tax_target(
                row,
                trace["ledger"],
                sustained_deficit=kw["sustained_deficit"],
                repayment=kw["repayment"],
            )
        pending[row["id"]] = dict(
            id=row["id"],
            tax=row["personal_income_tax"],
            cash=row["available_money"],
            target=target,
            blocked=sorted(blocked),
            preliminary=trace["choice"],
            **kw,
        )
        return trace

    def programs(row, trace, blocked, policy, **kw):
        pending[row["id"]].update(annual=kw["annual"], war=kw["at_war"])
        return review(row, trace, blocked, policy, **kw)

    def outcome(state, player, config, data, trace, diag, now):
        record(state, player, config, data, trace, diag, now)
        # Feedback fills in the result on this dictionary later in the same tick.
        reviews.append(dict(pending.pop(config.country_id), last=data["last"]))

    patch.setattr(SP2BudgetSystem, "update", post)
    patch.setattr(pilot, "decide", choose)
    patch.setattr(pilot, "_program_review", programs)
    patch.setattr(pilot, "_record_pilot_outcome", outcome)


def components(row):
    """Reconstruct one posting from individual annual amounts, including actual corruption."""
    receipts = fsum(row[key] for key in REVENUE_COLUMNS)
    fixed = fsum(row[key] for key in EXPENSE_COLUMNS)
    costs = {key: program_cost(row, key) for key in RATIO_EXPENSE_COLUMNS}
    programs = fsum(costs.values())
    net = receipts - fixed - programs
    interest = max(0, -row["opening"]) * DEBT_INTEREST_RATE
    fraction = row["days"] / 365
    assert fraction > 0
    assert isclose(
        row["available_money"] - row["opening"],
        (net - interest) * fraction,
        rel_tol=1e-10,
        abs_tol=0.01,
    )
    rate = row["personal_income_tax"]
    base = row["gdp_value"] * row["human_development"] / 4
    tax_headroom = max(0, base * 0.40 - row["budget_revenue_tax"]) if rate < 0.40 else 0
    tax_headroom *= 1 - row["corruption_level"] * 0.1
    premium = fsum(
        cost - cost / (1 + max(0, min(1, row[k]) - 0.5)) for k, cost in costs.items()
    )
    return {
        "receipts": receipts,
        "fixed": fixed,
        "programs": programs,
        "net": net,
        "primary": net * fraction,
        "tax_headroom": tax_headroom,
        "premium": premium,
        "education_health": costs["budget_expense_ratio_education"]
        + costs["budget_expense_ratio_healthcare"],
    }


def tax_outcome(review):
    """Classify the fate of a possible increase, excluding relief orders."""
    if not (review["recurring_primary_deficit"] or review["repayment"]):
        return "no signal"
    if review["target"] is None:
        return "no target"
    last = review["last"]
    candidate = next(
        (
            c
            for c in last["candidates"]
            if c["field"] == pilot.INCOME_TAX and c["value"] > review["tax"]
        ),
        None,
    )
    if not candidate:
        return "no candidate"
    if candidate["blocked"]:
        return candidate["blocked"]
    if (review["preliminary"] or {}).get("field") != pilot.INCOME_TAX:
        return "other priority"
    if last["choice"]["field"] != pilot.INCOME_TAX:
        return "replaced by program"
    return "accepted" if last["result"]["accepted"] else "rejected"


def frozen_inputs(first, last):
    """Replace one final input at a time, leaving subsequent market responses out."""
    _, opening, initial = first
    _, row, final = last
    keep = 1 - 0.1 * row["corruption_level"]
    delta_exports = row["budget_revenue_exports"] - opening["budget_revenue_exports"]
    delta_rate = row["personal_income_tax"] - opening["personal_income_tax"]
    base = row["gdp_value"] * row["human_development"] / 4
    return {
        "exports": final["net"] - delta_exports * keep,
        "tax_rate": final["net"] - base * delta_rate * keep,
        "programs": final["net"] + final["programs"] - initial["programs"],
    }


def read_history(days, manual):
    history = defaultdict(list)
    reviews = defaultdict(list)
    day = 0
    for day, record in enumerate(days, 1):
        assert record["day"] == day
        if record["post"]:
            batch = record["post"]
            assert len({r["id"] for r in batch}) == len(batch) == 194
            for r in batch:
                history[r["id"]].append((day, r, components(r)))
        for review in record["reviews"]:
            assert review["id"] != manual
            if review["last"]["choice"] is not None:
                assert review["last"]["result"] is not None
            reviews[review["id"]].append(review)
    assert day == 730 and len(history) == 194
    assert set(reviews) == set(history) - {manual}
    assert {len(seq) for seq in history.values()} == {45}

    return history, reviews


def summarize(days, manual):
    history, reviews = read_history(days, manual)

    def cumulative(cid):
        return fsum(c["primary"] for _, _, c in history[cid])

    deficit = {i for i in history if cumulative(i) < 0}
    foreign = deficit - {manual}
    persistent = {
        i for i in foreign if all(c["net"] < 0 for _, _, c in history[i][-8:])
    }
    gaining = {i for i in foreign if all(c["net"] > 0 for _, _, c in history[i][-8:])}
    print(
        "PRIMARY",
        len(deficit),
        "managed",
        len(foreign),
        "last eight always negative",
        len(persistent),
        "always positive",
        len(gaining),
        "mixed",
        len(foreign - persistent - gaining),
    )
    print(
        "Largest managed deficits",
        [(i, cumulative(i)) for i in sorted(foreign, key=cumulative)[:8]],
    )
    for group, ids in (
        ("all", set(history)),
        ("managed deficits", foreign),
        ("persistent", persistent),
        ("recovered flow", gaining),
    ):
        if not ids:
            continue
        print(group, len(ids), "cumulative", fsum(cumulative(i) for i in ids))
        for idx in (0, -1):
            entries = [history[i][idx] for i in sorted(ids)]
            records = [c for _, _, c in entries]
            ratio = [
                r["resource_demand_total"] / r["gdp_value"]
                for _, r, _ in entries
                if r["gdp_value"] > 0
            ]
            print(
                "POST",
                entries[0][0],
                "deficits",
                sum(c["net"] < 0 for c in records),
                "fixed exceed receipts",
                sum(c["fixed"] > c["receipts"] for c in records),
                "programs exceed receipts",
                sum(c["programs"] > c["receipts"] for c in records),
                "negative at tax cap",
                sum(c["net"] + c["tax_headroom"] < 0 for c in records),
                "negative at cap without premium",
                sum(c["net"] + c["tax_headroom"] + c["premium"] < 0 for c in records),
                "negative without premium",
                sum(c["net"] + c["premium"] < 0 for c in records),
                "median demand/GDP",
                median(ratio) if ratio else None,
                "totals",
                {key: fsum(c[key] for c in records) for key in records[0]},
            )
        if group != "all":
            frozen = [frozen_inputs(history[i][0], history[i][-1]) for i in ids]
            print(
                "Deficits with one opening input",
                {key: sum(row[key] < 0 for row in frozen) for key in frozen[0]},
            )
            decisions = [r for i in sorted(ids) for r in reviews[i]]
            actions = Counter(tax_outcome(r) for r in decisions)
            plans = [
                r["last"]
                for r in decisions
                if (r["last"]["choice"] or {}).get("goal") in ("cut", "debt_service")
                and r["last"]["result"]["accepted"]
            ]
            cuts = Counter(plan["country"] for plan in plans)
            # The planner prices the annual impact, including lost tourism.
            still_negative = sum(
                plan["ledger"]["balance"]
                + plan["ledger"]["interest"]
                + plan["choice"]["annual_change"]
                < 0
                for plan in plans
            )
            print(
                "Reviews",
                len(decisions),
                "tax",
                dict(actions),
                "annual",
                sum(r["annual"] for r in decisions),
                "projected primary deficits after cuts",
                still_negative,
                "of",
                len(plans),
                "accepted cuts by frequency",
                dict(Counter(cuts[i] for i in ids)),
            )

    return persistent


def project_review(state, persistent):
    """Price a single unscheduled peacetime review without submitting any orders."""
    tourism = exposed_tourism(state.tables["sp2_territories"])
    at_war = {a for a, _ in pilot.active_war_pairs(state.tables.get("sp2_wars"))}
    _, _, sustained, _ = pilot._settlement_signals(state.tables["sp2_fiscal_history"])
    for protect in (True, False):
        results = Counter()
        for row in state.tables["sp2_countries"].iter_rows(named=True):
            cid = row["id"]
            if cid not in persistent or cid in at_war:
                continue
            book = pilot.ledger(row)
            primary = book["balance"] + book["interest"]
            if primary >= 0 or row["available_money"] >= 0 or cid not in sustained:
                continue
            data = state.globals["sp2_controllers"][f"ai_fiscal_{cid}"]["pilot"]
            blocked = {
                key
                for key, until in data["until"].items()
                if until > state.time.total_minutes
            }
            if protect:
                blocked.update(BASIC_SERVICES)
            row["fiscal_sustained_distress"] = 1.0
            if cid in tourism:
                row["tourism_funding_basis"] = tourism[cid]
            plan = plan_programs(
                row, book, blocked, False, data["profile"]["surplus_buffer"]
            )
            assert plan.reason in ("cut", "debt_service")
            results["reviewed"] += 1
            results["changes"] += bool(plan.changes)
            results["savings"] += plan.annual_change
            results["primary covered"] += primary + plan.annual_change >= 0
            results["interest covered"] += book["balance"] + plan.annual_change >= 0
            results["basic line closed"] += any(
                key in BASIC_SERVICES and value == 0 for key, value in plan.changes
            )
        print("EXTRA REVIEW", "basic services protected", protect, dict(results))


@pytest.mark.parametrize("manual", [184, 181], ids=["usa", "ukraine"])
def test_primary_budget(tmp_path, monkeypatch, manual):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    campaign = Campaign(tmp_path, services, manual)
    post, reviews = [], []
    observe(monkeypatch, post, reviews)
    path = tmp_path / "primary.jsonl"
    print("PRIMARY TRACE", path, flush=True)
    with path.open("w", encoding="utf8") as stream:
        for day in range(1, 731):
            post.clear()
            reviews.clear()
            campaign.advance(1)
            stream.write(
                json.dumps({"day": day, "post": post, "reviews": reviews}) + "\n"
            )
    with path.open(encoding="utf8") as stream:
        persistent = summarize(map(json.loads, stream), manual)
    project_review(campaign.game.state, persistent)
