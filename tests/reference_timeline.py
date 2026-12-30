"""Local BYOD campaign audit. Pass --final only after freezing the model."""

import itertools
import json
import sys
from pathlib import Path
from tempfile import mkdtemp

import polars as pl
from fidelity_checks import assess, audit_settlements
from fiscal_report import category_report, report
from reference_priorities import report as report_priorities
from sp2 import relation_series
from sp2.simulation import advance
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_demographics_system import SP2DemographicsSystem
from src.shared.state import GameState
from world_endurance import SP2_RESOURCE_PREFIXES, engine, saves, world

from sp2_importer.comparison import trajectory_errors


def audit_trade(state: GameState, folder: Path, tag: str) -> None:
    """Hold realized volumes fixed to isolate receipts from market allocation."""
    frame = state.tables["sp2_country_resources"].join(
        state.tables["sp2_countries"].select(
            "id", "global_tax_mod", "budget_revenue_exports", "budget_expense_imports"
        ),
        on="id",
        validate="1:1",
    )
    receipts = []
    charges = []
    for k in SP2_RESOURCE_PREFIXES:
        legal = pl.col(k + "_legal")
        public = pl.col(k + "_gvt_ctrl")
        imp = pl.col(k + "_import")
        exp = pl.col(k + "_export")
        receipts.append(
            pl.when(~legal)
            .then(0.0)
            .when(public)
            .then(exp / 4)
            .otherwise((imp + exp) * (pl.col(k + "_taxes") + pl.col("global_tax_mod")))
        )
        charges.append(pl.when(legal & public).then(imp / 4).otherwise(0.0))
    frame.select(
        "id",
        (pl.sum_horizontal(receipts) - pl.col("budget_revenue_exports")).alias(
            "trade_error"
        ),
        (pl.sum_horizontal(charges) - pl.col("budget_expense_imports")).alias(
            "imports_error"
        ),
    ).write_csv(folder / f"trade-{tag}.csv")


def numeric_inputs(frame: pl.DataFrame) -> pl.DataFrame:
    # trajectory_errors intentionally skips nested data. Keep regional output
    # distinct from effective national supply and compare each resource by ID.
    if "resource_production" not in frame:
        return frame
    return frame.with_columns(
        pl.col("resource_production").list.get(i).alias("raw_" + key)
        for i, key in enumerate(SP2_RESOURCE_PREFIXES)
    ).drop("resource_production")


def compare(folder, label, base, observed, predicted, stats):
    for name, target in observed.tables.items():
        if name not in predicted.tables or name not in base.tables:
            raise ValueError(name)
        keys = (
            ["country_a", "country_b"]
            if name in ("sp2_relations", relation_series.TABLE)
            else target.columns[:1]
        )
        detail, rows = trajectory_errors(
            numeric_inputs(base.tables[name]),
            numeric_inputs(target),
            numeric_inputs(predicted.tables[name]),
            keys,
        )
        detail.write_parquet(folder / f"{label}-{name}.parquet")
        stats.extend({"comparison": label, "table": name, **row} for row in rows)


def run(root: Path, final: bool = False) -> Path:
    folder = Path(mkdtemp(prefix="SP2-timeline-"))
    print(folder, flush=True)
    files = []
    for path in root.glob("usa_day*.gss"):
        tag = int(path.stem.replace("usa_day", "").strip("_").split("_")[0])
        if tag > 90 and not final:
            continue
        h = saves.parse_server_save_block(path.read_bytes())
        files.append((h.game_time_days, path, h.last_speed))
    stats = []
    checks = []
    clocks = []
    host = engine()
    audit_settlements(host, folder)
    elapsed = 0
    for i, (stamp, path, speed) in enumerate(sorted(files)):
        client = saves.inspect_sp2_save(path.with_suffix(".gsc"))
        server = saves.inspect_sp2_save(path)
        assert (
            client.is_valid
            and server.is_valid
            and client.version == server.version == 7
        )
        assert client.player_country_id == 184
        observed = world(path)
        c = observed.tables["sp2_countries"].sort("id")
        assert c["id"].to_list() == list(range(1, 195))
        cursor = observed.globals["sp2_import_cursor"]
        tag = path.stem
        audit_trade(observed, folder, tag)
        report(c, folder / f"{tag}.csv")
        category_report(c, folder / f"categories-{tag}.csv")
        if not i:
            initial = observed
            live = world(path)
            origin = stamp
            previous = initial
            prior = stamp
        assert not i or stamp > prior
        old = previous.tables["sp2_countries"].sort("id")
        assert (c["last_iteration"] >= old["last_iteration"]).all()
        changed = c.filter(c["last_iteration"] > old["last_iteration"]).sort(
            "last_iteration"
        )
        times = changed["last_iteration"]
        gaps = times.diff().drop_nulls()
        target = int(stamp - origin)
        turns = advance(host, live, (target - elapsed) * 1440)
        elapsed = target
        if len(times) > 1:
            ids = changed["id"].to_list()
            assert all(b == a % 194 + 1 for a, b in itertools.pairwise(ids))
            assert gaps.min() >= cursor["iteration_step_days"] - 1e-10
        advance_count = (
            cursor["internal_counter"]
            - previous.globals["sp2_import_cursor"]["internal_counter"]
        ) % 194
        if changed.height == 194:
            advance_count += 194
        if (
            i
            and advance_count
            and (advance_count + 193) * cursor["iteration_step_days"] <= stamp - prior
        ):
            # The last-turn ring cannot distinguish further complete rotations.
            advance_count = None
        record = {
            "capture": tag,
            "native_turns": advance_count,
            "uncommitted_days": stamp - origin - elapsed,
            "days": stamp,
            "speed": speed,
            **cursor,
            "committed_days": elapsed,
            "independent_turns": len(turns),
            "changed_clocks": changed.height,
            "median_spacing": gaps.median(),
            "min_spacing": gaps.min(),
            "max_spacing": gaps.max(),
            "wars": observed.globals["reference_wars"],
            "cash": c["available_money"].sum(),
            "sim_cash": live.tables["sp2_countries"]["available_money"].sum(),
            "sim_last_budget": host.systems_map[
                "sp2.scheduler"
            ].last_budget_iteration_days
            if i
            else cursor["last_budget_iteration_days"],
        }
        print(record, flush=True)
        clocks.append(record)
        if i:
            checks.extend(
                assess(folder, tag, initial, previous, observed, live, stamp, prior)
            )
            compare(folder, tag + "-initial", initial, observed, initial, stats)
            compare(folder, tag + "-previous", previous, observed, previous, stats)
            compare(folder, tag + "-independent", initial, observed, live, stats)
            # Last-turn fields lose history after a full rotation. Never fill
            # those missing callbacks using a fitted cadence.
            if changed.height < 194:
                replay = GameState(tables=dict(previous.tables))
                replay.globals["sp2_scheduled_countries"] = changed.select(
                    "id", "last_iteration"
                ).rows()
                SP2DemographicsSystem().update(replay, 0)
                SP2CountryEconomySystem().update(replay, 0)
                table = "sp2_territories"
                detail, rows = trajectory_errors(
                    numeric_inputs(previous.tables[table]),
                    numeric_inputs(observed.tables[table]),
                    numeric_inputs(replay.tables[table]),
                    ["id"],
                )
                detail.write_parquet(folder / f"{tag}-replay.parquet")
                stats.extend(
                    {"comparison": tag + "-replay", "table": table, **r} for r in rows
                )
            report(live.tables["sp2_countries"], folder / f"sim-{tag}.csv")
        previous = observed
        prior = stamp
    (folder / "timeline.json").write_text(json.dumps(clocks, indent=2), encoding="utf8")
    pl.DataFrame(stats, infer_schema_length=None).write_csv(folder / "metrics.csv")
    pl.DataFrame(checks).write_csv(folder / "directions.csv")
    report_priorities(folder)
    return folder


if __name__ == "__main__":
    run(Path(sys.argv[1]), "--final" in sys.argv)
