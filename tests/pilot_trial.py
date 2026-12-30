"""Opt-in BYOD paired trial. Run controls and cohorts in dependency order."""

import json
from collections import Counter
from pathlib import Path
from time import perf_counter

import polars as pl
from sp2.pilot import Profile, enable, ledger
from sp2.simulation import advance
from sp2.systems import sp2_scheduler_system as scheduler
from test_controller_host import engine, resume
from world_endurance import world

from sp2_importer.parsers import parse_ehe_defaults


def summary(frame, n):
    frame = frame.filter(pl.col("id") <= n).sort("id")
    cash = frame["available_money"]
    return {
        "cash": cash.sum(),
        "debt": -cash.clip(upper_bound=0.0).sum(),
        **{
            k: sum(ledger(row)[k] for row in frame.iter_rows(named=True))
            for k in ("revenues", "fixed", "allocations", "interest", "balance")
        },
        **{
            k: frame[k].mean()
            for k in (
                "economic_health",
                "human_development",
                "gvt_approval",
                "gvt_stability",
            )
        },
    }


def test_pilot(tmp_path, monkeypatch):
    path = Path(
        r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\ehe_entities.xml"
    )
    defaults = parse_ehe_defaults(path)
    controls = {}
    original = scheduler.review

    def timed(state, policy):
        nonlocal cost
        start = perf_counter()
        original(state, policy)
        cost += perf_counter() - start

    monkeypatch.setattr(scheduler, "review", timed)
    for count in (0, 1, 10):
        state = world()
        if not count:
            print("INITIAL", summary(state.tables["sp2_countries"], 194), flush=True)
        runtime = engine()
        runtime.snapshot_system_state(state)
        state.globals["sp2_controller_countries"] = {
            f"pilot{i}": i for i in range(1, count + 1)
        }
        for player, cid in state.globals["sp2_controller_countries"].items():
            enable(
                state,
                player,
                cid,
                Profile.from_defaults(
                    defaults,
                    thrift=0.75 + 0.25 * (cid % 3),
                    social=1.0 + 0.2 * (cid % 2),
                    growth=0.9 + 0.1 * (cid % 4),
                ),
            )
        start = perf_counter()
        cost = 0.0
        day = reviews = reversals = 0
        directions = {}
        actions = Counter()
        expected = None
        for milestone in (30, 90, 365, 730):
            while day < milestone:
                assert perf_counter() - start < 420
                days = 1
                before = state.tables["sp2_countries"]
                previous = state.tables["sp2_country_resources"]
                advance(runtime, state, 1440 * days)
                day += days
                if expected is not None:
                    assert all(
                        v.equals(state.tables[k]) for k, v in expected.tables.items()
                    )
                    assert expected.globals.get("sp2_controllers") == state.globals.get(
                        "sp2_controllers"
                    )
                    expected = None
                if day == 20:
                    other, expected = resume(runtime, state, tmp_path / str(count))
                    advance(other, expected, 1440)
                for player, entry in state.globals.get("sp2_controllers", {}).items():
                    trace = entry["pilot"].get("last")
                    if not trace or trace["minute"] != state.time.total_minutes:
                        continue
                    reviews += 1
                    with (tmp_path / f"trial-{count}.jsonl").open("a") as stream:
                        print(json.dumps(trace, allow_nan=False), file=stream)
                    if not (choice := trace["choice"]):
                        continue
                    assert trace["result"]["accepted"]
                    key = choice["field"]
                    frame = before if key in before else previous
                    old = frame.filter(pl.col("id") == trace["country"])[key][0]
                    direction = choice["value"] > old
                    pair = (player, key)
                    reversals += int(
                        pair in directions and directions[pair] != direction
                    )
                    directions[pair] = direction
                    actions[key] += 1
                    if sum(actions.values()) == 1:
                        print("FIRST", count, trace["country"], choice, flush=True)
                c = state.tables["sp2_countries"]
                assert c.height == 194 and c["available_money"].is_finite().all()
                assert state.tables["sp2_territories"].height == 2604
                if not count:
                    controls[day] = c
                else:
                    for row in c.filter(pl.col("id") <= count).iter_rows(named=True):
                        base = (
                            controls[day]
                            .filter(pl.col("id") == row["id"])
                            .row(0, named=True)
                        )
                        assert row["available_money"] >= base[
                            "available_money"
                        ] - 0.01 * max(1.0, base["budget_revenue_tax"]), (
                            count,
                            day,
                            row["id"],
                        )
            assert not reversals
            if count:
                assert sum(actions.values()) > 0
            for n in [count] if count else [1, 10, 194]:
                print(
                    "PILOT",
                    count,
                    n,
                    day,
                    round(perf_counter() - start, 3),
                    round(cost, 5),
                    reviews,
                    dict(actions),
                    summary(c, n),
                    flush=True,
                )
