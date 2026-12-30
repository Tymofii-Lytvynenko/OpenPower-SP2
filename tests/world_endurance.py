"""Explicit local BYOD endurance gate. No source data is written to the checkout."""

import os
import tracemalloc
from collections import Counter
from dataclasses import asdict
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import polars as pl
from sp2 import relation_series
from sp2.simulation import advance
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.state import GameState
from test_controller_host import engine, resume

from sp2_importer import country_save_decoder as country
from sp2_importer import military_save_decoder as military
from sp2_importer import save_importer as saves
from sp2_importer import treaty_save_decoder as treaties
from sp2_importer.combat_data_parser import parse_unit_type_definitions
from sp2_importer.comparison import require_diplomatic_comparison_inputs
from sp2_importer.gdb_adapter import (
    extract_gdb_tables,
    region_metadata,
    relation_history,
)


@lru_cache
def byod_metadata(root):
    with TemporaryDirectory() as tmp:
        extract_gdb_tables(root, root / "MODS/SP2/data/DATABASE.GDB", Path(tmp))
        rels = relation_history(Path(tmp) / "RELATIONS.tsv", 194)
        region_geo, _ = region_metadata(Path(tmp) / "REGION.tsv")
        return rels, region_geo


def history(root):
    return byod_metadata(root)[0]


def world(path=None):
    source = (path or Path(
        os.getenv(
            "SP2_SAVE",
            r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save\usa_day0.gss",
        )
    ))
    raw=source.read_bytes()
    header = saves.parse_server_save_block(raw)
    designs, end, n = military.parse_unit_designs_semantic(
        raw, 181, header.dal_unit_design_count
    )
    groups, units, end, n = military.parse_unit_groups_and_units_semantic(
        raw, end + 4, n
    )
    cities, end, n = saves.parse_cities(raw, end + 4, n)
    regions, end, n = saves.parse_regions(raw, end + 4, n)
    countries, end = country.parse_countries(raw, end + 4, n)
    section = treaties.parse_treaty_section(raw, end, n)
    wars = military.parse_wars_section(raw, section.end_offset)
    cells = [asdict(cell) for c in countries for cell in c.covert_cells]
    definitions = parse_unit_type_definitions(
        source.parents[1] / "data/military/unit_types.xml", strict=True
    )
    state = GameState(
        tables={
            "sp2_world_meta": pl.DataFrame(
                {"id": ["sp2_world"], "starting_year": [2001]}
            ),
            "sp2_countries": country.countries_to_polars(countries),
            "sp2_territories": saves.regions_to_polars(regions).filter(
                pl.col("country_id") > 0
            ),
            "sp2_country_resources": country.market_resources_to_polars(
                countries, SP2_RESOURCE_PREFIXES
            ),
            "sp2_parties": country.parties_to_polars(countries),
            "sp2_cities": pl.DataFrame([asdict(c) for c in cities]),
            "sp2_covert_cells": pl.DataFrame(cells).rename(
                {"actual_state": "actual_status"}
            ),
            "sp2_unit_groups": military.unit_groups_to_polars(groups),
            "sp2_units": military.units_to_polars(units, designs, definitions),
            "sp2_unit_designs": military.unit_designs_to_polars(designs),
            "sp2_treaties": treaties.treaties_to_polars(section, include_costs=True),
            "sp2_relations": treaties.relations_to_polars(section),
        }
    )
    pairs=state.tables["sp2_relations"]
    state.tables[relation_series.TABLE] = relation_series.imported(
        pairs, section.relation_samples, section.next_relation_history_time, n
    )
    modifiers, region_geo = byod_metadata(source.parents[3])
    state.tables["sp2_relations"]=pairs.with_columns(pl.Series("history_modifier",[modifiers[a,b] for a,b in pairs.select("country_a","country_b").rows()]))
    if region_geo:
        terr = state.tables["sp2_territories"]
        rids = terr["id"].cast(pl.Int64).to_list()
        state.tables["sp2_territories"] = terr.with_columns(
            [
                pl.Series("continent_id", [region_geo[rid][0] for rid in rids], dtype=pl.Int64),
                pl.Series("geo_group_id", [region_geo[rid][1] for rid in rids], dtype=pl.Int64),
            ]
        )
    # Geography is mandatory: a missing REGION.tsv mapping must fail loudly instead of
    # silently dropping geographic treaty conditions from the reference simulation.
    require_diplomatic_comparison_inputs(
        state.tables["sp2_relations"],
        territories=state.tables["sp2_territories"],
        require_geography=True,
    )
    state.globals["sp2_relation_epoch"]=header.game_time_days
    state.globals["sp2_politics_epoch"] = header.game_time_days
    state.globals["sp2_history_due"]=section.next_relation_history_time
    state.tables["sp2_countries"]=state.tables["sp2_countries"].with_columns(
        *(pl.Series(k,[list(getattr(c,k)) for c in countries],dtype=pl.List(pl.Boolean if k=="internal_laws" else pl.Int64)) for k in ("internal_laws","religion_ids","language_ids","illegal_language_ids","illegal_religion_ids")))
    state.time.total_minutes = round(header.game_time_days * 1440)
    state.globals['sp2_import_cursor'] = country.scheduler_checkpoint(raw,state.tables['sp2_countries'])
    state.globals['reference_wars'] = wars.active_war_count
    return state


def test_world(tmp_path):
    from fiscal_report import report

    state = world()
    assert state.globals['reference_wars'] == 0
    runtime = engine()
    print({k: v.shape for k, v in state.tables.items()}, flush=True)
    assert state.tables["sp2_territories"].height == 2604
    assert state.tables["sp2_countries"].height == 194
    import ctypes
    from math import isclose

    costs = Counter()

    def timed(system):
        original = system.update

        def run(state, dt):
            if system.id == "sp2.budget":
                from sp2.systems.sp2_budget_system import (
                    EXPENSE_COLUMNS,
                    REVENUE_COLUMNS,
                )

                balances = {}
                for row in state.tables["sp2_countries"].iter_rows(named=True):
                    cash = row["available_money"]
                    if not row["activated"]:
                        balances[row["id"]] = cash
                        continue
                    receipts = sum(row[k] for k in REVENUE_COLUMNS)
                    net = receipts * (1 - 0.1 * row["corruption_level"]) - sum(
                        row[k]
                        for k in EXPENSE_COLUMNS
                        if k != "budget_expense_corruption"
                    )
                    weights = {
                        "telecom": 0.04,
                        "research": 0.09,
                        "propaganda": 0.03,
                        "infra": 0.07,
                        "imf": 0.04,
                        "healthcare": 0.25,
                        "government": 0.14,
                        "environ": 0.1,
                        "education": 0.23,
                        "tourism": 0.01,
                    }
                    net -= (
                        0.15
                        * row["resource_demand_total"]
                        * sum(
                            w * row["budget_expense_ratio_" + k]
                            for k, w in weights.items()
                        )
                    )
                    for days in state.globals["sp2_global_cycles_elapsed_days"]:
                        cash += (
                            # Independent widened SDK 0.1f, not the policy rate.
                            (net + min(0, cash) * 0.10000000149011612)
                            * days
                            / 365
                        )
                    balances[row["id"]] = cash
            before = perf_counter()
            original(state, dt)
            costs[system.id] += perf_counter() - before
            if system.id == "sp2.budget":
                for cid, cash in (
                    state.tables["sp2_countries"]
                    .select("id", "available_money")
                    .iter_rows()
                ):
                    assert isclose(cash, balances[cid], rel_tol=1e-12, abs_tol=0.01), (
                        cid,
                        cash,
                        balances[cid],
                    )

        return run

    runtime.snapshot_system_state(state)
    cursor = runtime.systems_map["sp2.scheduler"]
    cursor.import_persistent_state(state.globals.pop("sp2_import_cursor"))
    first = cursor.internal_counter
    epoch = cursor.next_iteration_days
    print("cursor", first, epoch, flush=True)
    for system in runtime.execution_order:
        system.update = timed(system)

    def memory():
        counters = (ctypes.c_size_t * 9)()
        counters[0] = ctypes.sizeof(counters)
        assert ctypes.windll.psapi.GetProcessMemoryInfo(
            ctypes.c_void_p(-1), ctypes.byref(counters), ctypes.sizeof(counters)
        )
        return counters[2], counters[1]

    initial = {k: v.height for k, v in state.tables.items()}
    active_ids = set(state.tables["sp2_countries"].filter(pl.col("activated"))["id"])
    settlements = 0
    start = perf_counter()
    day = turns = 0
    expected = None
    print("initial", memory(), flush=True)

    # Imported flows predate our first clearing. Require unchanged totals until then.
    def flows(frame, prefix):
        return (frame[prefix + "_import"].sum(), frame[prefix + "_export"].sum())

    baseline = {
        k: flows(state.tables["sp2_country_resources"], k)
        for k in SP2_RESOURCE_PREFIXES
    }
    print(
        "initial trade gaps",
        sum(abs(a - b) > 0.01 for a, b in baseline.values()),
        flush=True,
    )
    cleared = False
    for target in (30, 365, 1826):
        while day < target:
            assert perf_counter() - start < 900
            days = 1
            if day + days == target:
                tracemalloc.start()
            batch = advance(runtime, state, 1440 * days)
            day += days
            if day == target:
                peak = tracemalloc.get_traced_memory()[1]
                tracemalloc.stop()
            if expected is not None:
                assert expected.tables.keys() == state.tables.keys()
                for k, v in expected.tables.items():
                    assert v.equals(state.tables[k]), (
                        day,
                        k,
                        [
                            col
                            for col in v.columns
                            if not v[col].equals(state.tables[k][col])
                        ],
                    )
                expected = None
            for cid, t in batch:
                assert (
                    cid == 1 + (first - 1 + turns) % 194
                    and t == (int(epoch * 24) + 1 + 2 * turns) / 24
                )
                turns += 1
            assert (int(epoch * 24) + 1 + 2 * turns) * 60 > state.time.total_minutes
            settlements += sum(d > 0 for d in state.globals["sp2_global_cycles_elapsed_days"])
            sizes = {k: v.height for k, v in state.tables.items()}
            if settlements:
                rows_per_country = min(8, settlements)
                assert sizes.pop("sp2_fiscal_history") == len(active_ids) * rows_per_country
                counts = state.tables["sp2_fiscal_history"].group_by("country_id").len()
                assert set(counts["country_id"]) == active_ids
                assert (counts["len"] == rows_per_country).all()
            assert sizes == initial
            history = state.tables[relation_series.TABLE]
            assert history.height == initial["sp2_relations"]
            assert history.width == 2 + min(20, 1 + day // 7)
            country_ids = set(state.tables["sp2_countries"]["id"])
            for table, column in (
                ("sp2_territories", "country_id"),
                ("sp2_country_resources", "id"),
                ("sp2_units", "owner_id"),
                ("sp2_unit_groups", "owner_id"),
                ("sp2_parties", "country_id"),
                ("sp2_covert_cells", "owner_id"),
            ):
                assert set(state.tables[table][column]) <= country_ids, (day, table)
            assert set(state.tables["sp2_units"]["group_id"]) <= set(
                state.tables["sp2_unit_groups"]["group_id"]
            )
            for key, frame in state.tables.items():
                cols = [
                    pl.col(k).is_finite().all()
                    for k, v in frame.schema.items()
                    if v.is_float()
                ]
                if cols:
                    assert all(frame.select(cols).row(0)), (day, key)
            regions = state.tables["sp2_territories"]
            assert all(
                regions[k].min() >= 0
                for k in ("population_15", "population_15_65", "population_65")
            )
            res = state.tables["sp2_country_resources"]
            cleared = cleared or bool(state.globals["sp2_global_cycles_elapsed_days"])
            for prefix in SP2_RESOURCE_PREFIXES:
                if not cleared:
                    assert flows(res, prefix) == baseline[prefix]
                    continue
                credited = res[prefix + "_import"]
                assert credited.is_finite().all() and credited.min() >= 0, (day, prefix)
                assert isclose(
                    res[prefix + "_import_gross"].sum(),
                    res[prefix + "_export"].sum(),
                    abs_tol=0.01,
                ), (day, prefix)
            assert (
                state.tables["sp2_units"]["unit_id"].n_unique() == initial["sp2_units"]
            )
            assert state.tables["sp2_countries"]["id"].n_unique() == 194
        print(
            "METRIC",
            day,
            turns,
            perf_counter() - start,
            memory(),
            peak,
            sum(v.estimated_size() for v in state.tables.values()),
            {
                k: v.height
                for k, v in state.tables.items()
                if initial.get(k) != v.height
            },
            state.tables["sp2_countries"]["available_money"].sum(),
            costs,
            flush=True,
        )
        report(state.tables["sp2_countries"], tmp_path / f"sim-{day}.csv")
        other, expected = resume(runtime, state, tmp_path / str(day))
        advance(other, expected, 1440)
    advance(runtime, state, 1440)
    for k, v in expected.tables.items():
        assert v.equals(state.tables[k]), k
