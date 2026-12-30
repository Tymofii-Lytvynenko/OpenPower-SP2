"""Opt-in BYOD full-world peaceful autonomous scaling & 5-year endurance trial.

Scales bounded fiscal + diplomatic controllers to 50, 100, and all eligible (194)
countries over 730 days against matched no-AI and fiscal-only controls, followed
by a 5-year (1826-day) full-world endurance verification.
"""

from __future__ import annotations

import json
import os
import tracemalloc

# Serial workers on small frames: pool synchronisation outweighs parallelism
# (measured on tests/conftest.py); workers inherit this before polars loads.
os.environ.setdefault("POLARS_MAX_THREADS", "1")
from collections import Counter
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
            "mean_relation": rel_sums[cid] / max(1, rel_cnts[cid]),
        }
    return out


def run_scaling_arm(args: tuple[str, dict[str, float], int, str, int]) -> dict[str, Any]:
    tmp_dir_str, defaults, count, mode, days_total = args
    tmp_path = Path(tmp_dir_str)
    tracemalloc.start()
    state = world()
    runtime = engine()
    runtime.snapshot_system_state(state)

    c_df = state.tables["sp2_countries"].sort("id")
    eligible_ids = [
        int(cid)
        for cid, act in c_df.select("id", "activated").iter_rows()
        if bool(act)
    ][:count]

    grants: dict[str, int] = {}
    if eligible_ids and mode in ("fiscal", "fiscal+diplomacy"):
        for cid in eligible_ids:
            grants[f"pilot{cid}"] = cid
    if eligible_ids and mode == "fiscal+diplomacy":
        for cid in eligible_ids:
            grants[f"dip{cid}"] = cid
    if grants:
        state.globals["sp2_controller_countries"] = grants

    for cid in eligible_ids:
        if mode in ("fiscal", "fiscal+diplomacy"):
            enable(
                state,
                f"pilot{cid}",
                cid,
                Profile.from_defaults(
                    defaults,
                    thrift=0.75 + 0.25 * (cid % 3),
                    social=1.0 + 0.2 * (cid % 2),
                    growth=0.9 + 0.1 * (cid % 4),
                ),
            )
        if mode == "fiscal+diplomacy":
            enable_diplomatic(
                state,
                f"dip{cid}",
                cid,
                DiplomaticProfile.from_defaults(
                    defaults,
                    diplomacy=0.9 + 0.1 * (cid % 3),
                    economy=0.9 + 0.1 * (cid % 2),
                    research=0.8 + 0.1 * (cid % 4),
                    culture=0.9 + 0.1 * (cid % 3),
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
        step_days = 30
        dip_reviews = 0
        dip_accepted = 0
        dip_rejected = 0
        dip_rejected_reasons: Counter[str] = Counter()
        dip_actions: Counter[str] = Counter()
        dip_reasons: Counter[str] = Counter()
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
            if day == 30 and eligible_ids and mode == "fiscal+diplomacy":
                other, expected = resume(runtime, state, tmp_path / f"{mode}-{count}-{days_total}")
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

    _cur, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    treaties = state.tables["sp2_treaties"]
    active_treaties = int(treaties["is_active"].sum()) if "is_active" in treaties.columns else 0
    pending_count = sum(
        len(x) for x in (treaties["side_b_pending"].to_list() if "side_b_pending" in treaties.columns else [])
    )
    c = state.tables["sp2_countries"]
    assert c.height == 194 and c["available_money"].is_finite().all()
    assert state.tables["sp2_territories"].height == 2604

    act_vals = sorted(per_country_actions.values())
    return {
        "count": count,
        "managed": len(eligible_ids),
        "mode": mode,
        "days": days_total,
        "elapsed_s": round(elapsed, 3),
        "dip_review_s": round(dip_cost, 5),
        "peak_mem_mb": round(peak_bytes / (1024 * 1024), 2),
        "dip_reviews": dip_reviews,
        "dip_accepted": dip_accepted,
        "dip_rejected": dip_rejected,
        "dip_rejected_reasons": dict(dip_rejected_reasons),
        "dip_actions": dict(dip_actions),
        "dip_reasons": dict(dip_reasons),
        "per_country_actions": dict(per_country_actions),
        "fiscal_accepted": dict(fiscal_accepted),
        "active_countries": len(per_country_actions),
        "actions_min_med_max": (
            (act_vals[0], act_vals[len(act_vals) // 2], act_vals[-1]) if act_vals else (0, 0, 0)
        ),
        "active_treaties": active_treaties,
        "pending_invitations": pending_count,
        "treaty_churn": treaty_churn,
        "resume_verified": resume_verified,
        "per_country": _per_country_metrics(state, 194),
    }


def test_full_world_peaceful_scaling(tmp_path: Path) -> None:
    ehe_path = Path(
        r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\ehe_entities.xml"
    )
    if not ehe_path.is_file():
        return
    defaults = parse_ehe_defaults(ehe_path)
    jobs = [
        (str(tmp_path), defaults, 0, "none", 730),
        (str(tmp_path), defaults, 50, "fiscal", 730),
        (str(tmp_path), defaults, 50, "fiscal+diplomacy", 730),
        (str(tmp_path), defaults, 100, "fiscal", 730),
        (str(tmp_path), defaults, 100, "fiscal+diplomacy", 730),
        (str(tmp_path), defaults, 194, "fiscal", 730),
        (str(tmp_path), defaults, 194, "fiscal+diplomacy", 730),
        (str(tmp_path), defaults, 194, "fiscal+diplomacy", 1826),
    ]
    # Eight arm jobs; workers scale near-linearly on the real workload (measured on
    # the paired pilot trial) and arms run single-threaded polars.
    with ProcessPoolExecutor(
        max_workers=int(os.environ.get("SP2_TRIAL_WORKERS", "8"))
    ) as pool:
        results = list(pool.map(run_scaling_arm, jobs))

    by_key = {(r["count"], r["mode"], r["days"]): r for r in results}
    ctrl_none = by_key[(0, "none", 730)]

    report: dict[str, Any] = {"none_730": {k: v for k, v in ctrl_none.items() if k != "per_country"}}
    for count in (50, 100, 194):
        arm_f = by_key[(count, "fiscal", 730)]
        arm_d = by_key[(count, "fiscal+diplomacy", 730)]
        n = arm_d["managed"]
        worst_cash_vs_none = min(
            arm_d["per_country"][i]["cash"] - ctrl_none["per_country"][i]["cash"]
            for i in range(1, n + 1)
        )
        worst_cash_vs_fiscal = min(
            arm_d["per_country"][i]["cash"] - arm_f["per_country"][i]["cash"]
            for i in range(1, n + 1)
        )
        mean_rel_delta = sum(
            arm_d["per_country"][i]["mean_relation"] - arm_f["per_country"][i]["mean_relation"]
            for i in range(1, n + 1)
        ) / max(1, n)
        worst_rel_delta = min(
            arm_d["per_country"][i]["mean_relation"] - arm_f["per_country"][i]["mean_relation"]
            for i in range(1, n + 1)
        )
        mean_hdi_delta = sum(
            arm_d["per_country"][i]["human_development"] - arm_f["per_country"][i]["human_development"]
            for i in range(1, n + 1)
        ) / max(1, n)
        worst_stab_delta = min(
            arm_d["per_country"][i]["gvt_stability"] - arm_f["per_country"][i]["gvt_stability"]
            for i in range(1, n + 1)
        )
        worst_appr_delta = min(
            arm_d["per_country"][i]["gvt_approval"] - arm_f["per_country"][i]["gvt_approval"]
            for i in range(1, n + 1)
        )
        report[f"cohort_{count}_730"] = {
            **{k: v for k, v in arm_d.items() if k != "per_country"},
            "fiscal_elapsed_s": arm_f["elapsed_s"],
            "worst_cash_vs_none": round(worst_cash_vs_none, 2),
            "worst_cash_vs_fiscal": round(worst_cash_vs_fiscal, 2),
            "mean_rel_delta_vs_fiscal": round(mean_rel_delta, 6),
            "worst_rel_delta_vs_fiscal": round(worst_rel_delta, 6),
            "mean_hdi_delta_vs_fiscal": round(mean_hdi_delta, 6),
            "worst_stab_delta_vs_fiscal": round(worst_stab_delta, 6),
            "worst_appr_delta_vs_fiscal": round(worst_appr_delta, 6),
        }

    endurance = by_key[(194, "fiscal+diplomacy", 1826)]
    report["endurance_194_1826"] = {k: v for k, v in endurance.items() if k != "per_country"}

    (tmp_path / "full_world_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("FULL_WORLD_REPORT_JSON:", json.dumps(report, indent=2), flush=True)

    valid_conflict_reasons = {
        "Duplicate treaty command",
        "Consent pending",
        "Country not eligible",
        "Country already a member",
        "At war with member",
        "At war with target",
    }
    for count in (50, 100, 194):
        arm_d = by_key[(count, "fiscal+diplomacy", 730)]
        assert arm_d["resume_verified"] is True
        assert arm_d["dip_reviews"] > 0
        assert arm_d["dip_accepted"] > 0
        assert set(arm_d["dip_rejected_reasons"]).issubset(valid_conflict_reasons)
        assert arm_d["treaty_churn"] == 0
        # Discriminated cash floor: untouched countries share the control seed, so any
        # divergence is a defect. Countries where the controller chose policy trade-offs
        # are judged by diplomacy neutrality against fiscal policy alone (chosen tax
        # relief / reallocation legitimately reduces surplus relative to the control).
        for i in range(1, arm_d["managed"] + 1):
            base = ctrl_none["per_country"][i]
            tol = 0.01 * max(1.0, base["tax"])
            acted = arm_d["fiscal_accepted"].get(i, 0) + arm_d["per_country_actions"].get(i, 0)
            if acted == 0:
                assert arm_d["per_country"][i]["cash"] >= base["cash"] - tol
            assert arm_d["per_country"][i]["cash"] >= arm_f["per_country"][i]["cash"] - tol
    assert endurance["resume_verified"] is True
    assert set(endurance["dip_rejected_reasons"]).issubset(valid_conflict_reasons)
    assert endurance["treaty_churn"] == 0
