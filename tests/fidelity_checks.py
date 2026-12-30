"""Snapshot-conditioned checks isolated from predictive execution."""

import polars as pl
from sp2.systems.sp2_diplomacy import refresh_targets
from sp2.systems.sp2_political_factors import compute_gvt_approval_expected
from sp2.treasury import balance_changes


def direction(frame: pl.DataFrame, tolerance: float = 0.01) -> dict:
    ref = frame["ref"] - frame["base"]
    sim = frame["sim"] - frame["base"]
    changed = ref.abs() > tolerance
    correct = (sim.sign() == ref.sign()) & (sim.abs() > tolerance)
    err = (sim - ref).abs()
    return {
        "threshold": tolerance,
        "pairs": frame.height,
        "changed": changed.sum(),
        "changed_agree": correct.filter(changed).sum(),
        "unchanged_agree": (sim.abs() <= tolerance).filter(~changed).sum(),
        "signed": (sim - ref).mean(),
        "mae": err.mean(),
        "median": err.median(),
        "p95": err.quantile(0.95),
        "p99": err.quantile(0.99),
        "max": err.max(),
    }


def approval(c):
    names = [
        "personal_income_tax",
        "pop_15_65_unemployed",
        "gvt_stability",
        "human_development",
        "population",
        "area_total",
        "country_political_ideology",
        "pop_political_ideology",
        "freedom_of_speech",
        "freedom_of_demonstration",
        "martial_law",
    ]
    names += [
        "budget_expense_ratio_" + k
        for k in (
            "telecom",
            "infra",
            "environ",
            "healthcare",
            "education",
            "propaganda",
        )
    ]
    names += ["ai_individualism", "ai_hierarchical_distance", "ai_male_female"]
    return pl.Series(
        [compute_gvt_approval_expected(*row) for row in c.select(names).rows()]
    )


def assess(folder, tag, initial, previous, observed, live, stamp, prior):
    name = "sp2_countries"
    old = previous.tables[name].sort("id")
    new = observed.tables[name].sort("id")
    pred = live.tables[name].sort("id")
    balance_changes(
        old, new, day=stamp, category="unattributed interval", event=tag
    ).write_csv(folder / f"cash-{tag}.csv")
    new.select("id", "gvt_approval", "gvt_approval_expected").with_columns(
        approval(new).alias("observed_inputs"),
        approval(pred).alias("model_inputs"),
        approval(
            pred.with_columns(
                new.select(
                    [
                        "personal_income_tax",
                        "pop_15_65_unemployed",
                        "human_development",
                        *[k for k in new.columns if "expense_ratio" in k],
                    ]
                )
            )
        ).alias("economic_replay"),
    ).write_csv(folder / f"approval-{tag}.csv")
    name = "sp2_relations"
    actual = observed.tables[name]
    start = previous.tables[name]
    predicted = live.tables[name]
    # Use left and right endpoint policies as separate constant-input scenarios.
    # Neither includes the missing sequence of intermediate political events.
    left = refresh_targets(previous, start)["expected_relation"]
    right = refresh_targets(observed, actual)["expected_relation"]
    for table in (initial.tables[name], start, predicted):
        if not table.select("country_a", "country_b").equals(
            actual.select("country_a", "country_b")
        ):
            raise ValueError("Unaligned relation pairs")
    weight = 1 - (1 - 1 / 3650) ** (stamp - prior)
    frame = actual.select(
        "country_a", "country_b", pl.col("relation").alias("ref")
    ).with_columns(
        initial.tables[name]["relation"].alias("base"),
        predicted["relation"].alias("sim"),
        predicted["expected_relation"].alias("pred_target"),
        left.alias("start_target"),
        right.alias("end_target"),
        start["relation"].alias("prior"),
        (start["relation"] + (right - start["relation"]) * weight).alias("replay"),
    )
    frame.write_parquet(folder / f"pairs-{tag}.parquet")
    return [
        {
            "tag": tag,
            "mode": mode,
            **direction(
                frame.with_columns(pl.col(b).alias("base"), pl.col(s).alias("sim")), tol
            ),
        }
        for mode, b, s in [
            ("independent", "base", "sim"),
            ("frozen", "base", "base"),
            ("endpoint_replay", "prior", "replay"),
        ]
        for tol in (0.0, 0.01)
    ]


def audit_settlements(host, folder):
    """Instrument a disposable host without adding ledger state to saves."""
    from sp2.funding import WEIGHTS, program_cost
    from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS

    system = host.systems_map["sp2.budget"]
    original = system.update

    def observed(state, dt):
        cycles = state.globals.get("sp2_global_cycles_elapsed_days", [])
        if not cycles:
            return original(state, dt)
        if len(cycles) != 1:
            raise ValueError("Expected rotation-aligned frames")
        before = state.tables["sp2_countries"]
        original(state, dt)
        after = state.tables["sp2_countries"]
        day = host.systems_map["sp2.scheduler"].last_budget_iteration_days
        event = f"settlement-{day:.9f}"
        changes = balance_changes(
            before, after, day=day, category="budget", event=event
        )
        opening = dict(before.select("id", "available_money").rows())
        rows = []
        for row in after.iter_rows(named=True):
            if not row["activated"]:
                continue
            cid = row["id"]
            annual = {k: row[k] for k in REVENUE_COLUMNS}
            annual.update({k: -row[k] for k in EXPENSE_COLUMNS})
            annual.update({k: -program_cost(row, k) for k in WEIGHTS})
            annual["interest"] = min(0.0, opening[cid]) * 0.10000000149011612
            for category, flow in annual.items():
                if flow:
                    rows.append(
                        {
                            "id": cid,
                            "day": day,
                            "event": event,
                            "category": category,
                            "amount": abs(flow) * cycles[0] / 365,
                            "source": cid if flow < 0 else None,
                            "recipient": cid if flow > 0 else None,
                            "delta": flow * cycles[0] / 365,
                        }
                    )
        entries = pl.DataFrame(rows, infer_schema_length=None)
        net = entries.group_by("id").agg(pl.col("delta").sum().alias("computed"))
        check = changes.join(net, on="id", how="full", coalesce=True)
        assert (
            check["computed"].fill_null(0) - check["delta"].fill_null(0)
        ).abs().max() < 0.01
        entries.write_parquet(folder / f"{event}.parquet")
        return None

    system.update = observed
