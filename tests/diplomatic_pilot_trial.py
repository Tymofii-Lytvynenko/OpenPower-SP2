"""Opt-in BYOD paired diplomatic pilot trial (1, 10, 25 countries over 730 days).

Collects aggregate and per-country worst-case behavioral validation metrics across
no-AI, fiscal-only, and fiscal+diplomacy arms with deterministic checkpoint verification.
"""

from __future__ import annotations

import json
import os
from collections import Counter

# Serial workers on small frames: pool synchronisation outweighs parallelism
# (measured on tests/conftest.py); workers inherit this before polars loads.
os.environ.setdefault("POLARS_MAX_THREADS", "1")
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from time import perf_counter
from typing import Any

import polars as pl
from sp2.diplomatic_pilot import DiplomaticProfile, enable_diplomatic
from sp2.pilot import Profile, enable, ledger
from sp2.simulation import advance
from sp2.systems import sp2_scheduler_system as scheduler
from test_controller_host import engine, resume
from world_endurance import world

from sp2_importer.parsers import parse_ehe_defaults


def _per_country_metrics(state, n: int) -> dict[int, dict[str, float]]:
    frame = state.tables["sp2_countries"].filter(pl.col("id") <= n).sort("id")
    rel_df = state.tables["sp2_relations"]
    rel_sums: dict[int, float] = {i: 0.0 for i in range(1, n + 1)}
    rel_cnts: dict[int, int] = {i: 0 for i in range(1, n + 1)}
    for ca, cb, rel in rel_df.select("country_a", "country_b", "relation").iter_rows():
        a, b, r = int(ca), int(cb), float(rel)
        if a <= n:
            rel_sums[a] += r
            rel_cnts[a] += 1
        if b <= n:
            rel_sums[b] += r
            rel_cnts[b] += 1

    out: dict[int, dict[str, float]] = {}
    for row in frame.iter_rows(named=True):
        cid = int(row["id"])
        out[cid] = {
            "cash": float(row["available_money"]),
            "tax": float(row["budget_revenue_tax"]),
            "balance": float(ledger(row)["balance"]),
            "economic_health": float(row["economic_health"]),
            "human_development": float(row["human_development"]),
            "gvt_approval": float(row["gvt_approval"]),
            "gvt_stability": float(row["gvt_stability"]),
            "ai_individualism": float(row.get("ai_individualism", 0.5) or 0.5),
            "mean_relation": rel_sums[cid] / max(1, rel_cnts[cid]),
        }
    return out


def run_arm_worker(args: tuple[str, dict[str, float], int, str]) -> dict[str, Any]:
    tmp_dir_str, defaults, count, mode = args
    tmp_path = Path(tmp_dir_str)
    state = world()
    runtime = engine()
    runtime.snapshot_system_state(state)

    grants: dict[str, int] = {}
    if count > 0 and mode in ("fiscal", "fiscal+diplomacy"):
        for i in range(1, count + 1):
            grants[f"pilot{i}"] = i
    if count > 0 and mode == "fiscal+diplomacy":
        for i in range(1, count + 1):
            grants[f"dip{i}"] = i
    if grants:
        state.globals["sp2_controller_countries"] = grants

    for i in range(1, count + 1):
        if mode in ("fiscal", "fiscal+diplomacy"):
            enable(
                state,
                f"pilot{i}",
                i,
                Profile.from_defaults(
                    defaults,
                    thrift=0.75 + 0.25 * (i % 3),
                    social=1.0 + 0.2 * (i % 2),
                    growth=0.9 + 0.1 * (i % 4),
                ),
            )
        if mode == "fiscal+diplomacy":
            enable_diplomatic(
                state,
                f"dip{i}",
                i,
                DiplomaticProfile.from_defaults(
                    defaults,
                    diplomacy=0.9 + 0.1 * (i % 3),
                    economy=0.9 + 0.1 * (i % 2),
                    research=0.8 + 0.1 * (i % 4),
                    culture=0.9 + 0.1 * (i % 3),
                    welfare=1.0,
                ),
            )

    orig_review_dip = scheduler.review_diplomatic
    dip_cost = 0.0

    def timed_dip(st, pol):
        nonlocal dip_cost
        t0 = perf_counter()
        orig_review_dip(st, pol)
        dip_cost += perf_counter() - t0

    scheduler.review_diplomatic = timed_dip
    try:
        start = perf_counter()
        day = 0
        days_total = int(os.environ.get("SP2_TRIAL_DAYS", "730"))
        step_days = 30
        dip_reviews = 0
        dip_accepted = 0
        dip_rejected = 0
        dip_rejected_reasons: Counter[str] = Counter()
        dip_actions: Counter[str] = Counter()
        dip_reasons: Counter[str] = Counter()
        dip_treaty_types: Counter[int] = Counter()
        per_country_actions: Counter[int] = Counter()
        fiscal_accepted: Counter[int] = Counter()
        proposal_history: Counter[tuple[int, int, int]] = Counter()
        treaty_churn = 0
        expected = None
        resume_verified = False

        while day < days_total:
            dt = min(step_days, days_total - day)
            advance(runtime, state, 1440 * dt)
            day += dt
            if expected is not None:
                assert all(v.equals(state.tables[k]) for k, v in expected.tables.items())
                assert expected.globals.get("sp2_controllers") == state.globals.get("sp2_controllers")
                expected = None
                resume_verified = True
            if day == 30 and count > 0 and mode == "fiscal+diplomacy":
                other, expected = resume(runtime, state, tmp_path / f"{mode}-{count}")
                advance(other, expected, 1440 * step_days)

            for entry in state.globals.get("sp2_controllers", {}).values():
                p_data = entry.get("pilot")
                if (
                    p_data
                    and (ptr := p_data.get("last"))
                    and ptr.get("minute") == state.time.total_minutes
                    and (pres := ptr.get("result"))
                    and pres.get("accepted")
                ):
                    fiscal_accepted[int(ptr["country"])] += 1
                d_data = entry.get("diplomatic_pilot")
                if not d_data:
                    continue
                trace = d_data.get("last")
                if trace and trace["minute"] == state.time.total_minutes:
                    dip_reviews += 1
                    if (choice := trace.get("choice")) and (res := trace.get("result")):
                        if res["accepted"]:
                            dip_accepted += 1
                            act = choice["action_type"]
                            dip_actions[act] += 1
                            dip_reasons[choice.get("reason", "")] += 1
                            dip_treaty_types[int(choice["treaty_type"])] += 1
                            cid = int(trace["country"])
                            per_country_actions[cid] += 1
                            if act == "create_treaty":
                                key = (cid, int(choice["treaty_type"]), int(choice["target_country_id"]))
                                proposal_history[key] += 1
                                if proposal_history[key] > 1:
                                    treaty_churn += 1
                        else:
                            dip_rejected += 1
                            dip_rejected_reasons[str(res.get("reason", ""))] += 1

        elapsed = perf_counter() - start
    finally:
        scheduler.review_diplomatic = orig_review_dip

    c = state.tables["sp2_countries"]
    assert c.height == 194 and c["available_money"].is_finite().all()
    assert state.tables["sp2_territories"].height == 2604
    return {
        "count": count,
        "mode": mode,
        "elapsed_s": round(elapsed, 3),
        "dip_review_s": round(dip_cost, 5),
        "dip_reviews": dip_reviews,
        "dip_accepted": dip_accepted,
        "dip_rejected": dip_rejected,
        "dip_rejected_reasons": dict(dip_rejected_reasons),
        "dip_actions": dict(dip_actions),
        "dip_reasons": dict(dip_reasons),
        "dip_treaty_types": dict(dip_treaty_types),
        "per_country_actions": dict(per_country_actions),
        "fiscal_accepted": dict(fiscal_accepted),
        "treaty_churn": treaty_churn,
        "resume_verified": resume_verified,
        "per_country": _per_country_metrics(state, max(count, 25)),
    }


def test_diplomatic_pilots(tmp_path: Path) -> None:
    ehe_path = Path(
        r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\ehe_entities.xml"
    )
    if not ehe_path.is_file():
        return
    defaults = parse_ehe_defaults(ehe_path)
    jobs = [
        (str(tmp_path), defaults, 0, "none"),
        (str(tmp_path), defaults, 1, "fiscal"),
        (str(tmp_path), defaults, 1, "fiscal+diplomacy"),
        (str(tmp_path), defaults, 10, "fiscal"),
        (str(tmp_path), defaults, 10, "fiscal+diplomacy"),
        (str(tmp_path), defaults, 25, "fiscal"),
        (str(tmp_path), defaults, 25, "fiscal+diplomacy"),
    ]
    # Measured on the real trial workload (60-day arms): workers scale near-linearly
    # over the 7 arm jobs (8 workers 189 s vs 4 workers 311 s vs 2 workers 562 s);
    # arms run single-threaded polars, so extra workers add parallelism, not contention.
    with ProcessPoolExecutor(
        max_workers=int(os.environ.get("SP2_TRIAL_WORKERS", "8"))
    ) as pool:
        results = list(pool.map(run_arm_worker, jobs))

    by_key = {(r["count"], r["mode"]): r for r in results}
    ctrl_none = by_key[(0, "none")]

    report: dict[str, Any] = {"none": {k: v for k, v in ctrl_none.items() if k != "per_country"}}
    for count in (1, 10, 25):
        arm_f = by_key[(count, "fiscal")]
        arm_d = by_key[(count, "fiscal+diplomacy")]

        worst_cash_vs_none = min(
            arm_d["per_country"][i]["cash"] - ctrl_none["per_country"][i]["cash"]
            for i in range(1, count + 1)
        )
        worst_cash_vs_fiscal = min(
            arm_d["per_country"][i]["cash"] - arm_f["per_country"][i]["cash"]
            for i in range(1, count + 1)
        )
        worst_rel_vs_fiscal = min(
            arm_d["per_country"][i]["mean_relation"] - arm_f["per_country"][i]["mean_relation"]
            for i in range(1, count + 1)
        )
        mean_rel_delta_vs_fiscal = sum(
            arm_d["per_country"][i]["mean_relation"] - arm_f["per_country"][i]["mean_relation"]
            for i in range(1, count + 1)
        ) / count
        mean_hdi_delta_vs_fiscal = sum(
            arm_d["per_country"][i]["human_development"] - arm_f["per_country"][i]["human_development"]
            for i in range(1, count + 1)
        ) / count
        worst_stab_vs_fiscal = min(
            arm_d["per_country"][i]["gvt_stability"] - arm_f["per_country"][i]["gvt_stability"]
            for i in range(1, count + 1)
        )
        worst_appr_vs_fiscal = min(
            arm_d["per_country"][i]["gvt_approval"] - arm_f["per_country"][i]["gvt_approval"]
            for i in range(1, count + 1)
        )

        report[f"cohort_{count}"] = {
            "fiscal_elapsed_s": arm_f["elapsed_s"],
            "dip_elapsed_s": arm_d["elapsed_s"],
            "dip_review_s": arm_d["dip_review_s"],
            "dip_reviews": arm_d["dip_reviews"],
            "dip_accepted": arm_d["dip_accepted"],
            "dip_rejected": arm_d["dip_rejected"],
            "dip_actions": arm_d["dip_actions"],
            "dip_reasons": arm_d["dip_reasons"],
            "dip_treaty_types": arm_d["dip_treaty_types"],
            "active_countries": len(arm_d["per_country_actions"]),
            "treaty_churn": arm_d["treaty_churn"],
            "resume_verified": arm_d["resume_verified"],
            "worst_cash_vs_none": round(worst_cash_vs_none, 2),
            "worst_cash_vs_fiscal": round(worst_cash_vs_fiscal, 2),
            "mean_rel_delta_vs_fiscal": round(mean_rel_delta_vs_fiscal, 6),
            "worst_rel_vs_fiscal": round(worst_rel_vs_fiscal, 6),
            "mean_hdi_delta_vs_fiscal": round(mean_hdi_delta_vs_fiscal, 6),
            "worst_stab_vs_fiscal": round(worst_stab_vs_fiscal, 6),
            "worst_appr_vs_fiscal": round(worst_appr_vs_fiscal, 6),
        }

    (tmp_path / "pilot_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("PILOT_REPORT_JSON:", json.dumps(report, indent=2), flush=True)

    valid_conflict_reasons = {
        "Duplicate treaty command",
        "Consent pending",
        "Country not eligible",
        "Country already a member",
        "At war with member",
        "At war with target",
    }
    for count in (1, 10, 25):
        arm_f = by_key[(count, "fiscal")]
        arm_d = by_key[(count, "fiscal+diplomacy")]
        assert arm_d["resume_verified"] is True
        assert arm_d["dip_reviews"] > 0
        assert arm_d["dip_accepted"] > 0
        assert set(arm_d["dip_rejected_reasons"]).issubset(valid_conflict_reasons)
        assert arm_d["treaty_churn"] == 0
        # Discriminated cash floor: untouched countries share the control seed, so any
        # divergence is a defect. Countries where the controller chose policy trade-offs
        # are judged by diplomacy neutrality against fiscal policy alone (chosen tax
        # relief / reallocation legitimately reduces surplus relative to the control).
        for i in range(1, count + 1):
            base = ctrl_none["per_country"][i]
            tol = 0.01 * max(1.0, base["tax"])
            acted = arm_d["fiscal_accepted"].get(i, 0) + arm_d["per_country_actions"].get(i, 0)
            if acted == 0:
                assert arm_d["per_country"][i]["cash"] >= base["cash"] - tol
            assert arm_d["per_country"][i]["cash"] >= arm_f["per_country"][i]["cash"] - tol
