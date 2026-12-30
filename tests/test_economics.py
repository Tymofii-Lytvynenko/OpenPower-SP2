"""Independent checks for annual flows and callback semantics."""

import json

import polars as pl
import pytest
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_country_economy_system import SP2CountryEconomySystem
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, SP2MarketSystem
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.shared.state import GameState


def test_demand_funding_and_settlement():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, False],
                    "available_money": [-100.0, 10.0],
                    "interest_level": [0.02, 0.02],
                    "budget_revenue_tax": [500.0, 500.0],
                    "budget_revenue_tourism": [100.0, 100.0],
                    "corruption_level": [0.5, 0.5],
                    "budget_expense_corruption": [999.0, 999.0],
                    "resource_demand_total": [10000.0, 10000.0],
                    "budget_expense_ratio_research": [1.0, 1.0],
                    "budget_expense_ratio_education": [0.8, 0.8],
                    "budget_expense_security": [10.0, 10.0],
                }
            )
        }
    )
    state.globals["sp2_global_cycles_elapsed_days"] = [36.5]
    SP2BudgetSystem().update(state, 0.0)
    # Annual research 202.5 (1.5x at 100%), education 358.8 (1.3x at 80%),
    # corruption 30, security 10, debt 10 -> annual net -11.3 -> -1.13 over 36.5d.
    frame = state.tables["sp2_countries"]
    assert frame["available_money"].to_list() == pytest.approx(
        [-101.13, 10.0], abs=1e-7
    )
    assert frame["budget_expense_corruption"].to_list() == [30.0, 999.0]


def test_tax_refresh_is_country_scoped():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [4, 8],
                    "budget_revenue_tax": [1.0, 1.0],
                    "human_development": [0.8, 0.8],
                    "gdp_value": [1000.0, 1000.0],
                    "personal_income_tax": [0.25, 0.25],
                }
            )
        }
    )
    state.globals["sp2_scheduled_countries"] = [(8, 0.25)]
    SP2CountryEconomySystem().update(state, 0.0)
    assert state.tables["sp2_countries"][
        "budget_revenue_tax"
    ].to_list() == pytest.approx([1.0, 50.0])


def test_market_ownership_and_capacity():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "global_tax_mod": [0.0, 0.05],
                    "gdp_value_base": [100.0, 60.0],
                    "economic_activity": [99.0, 99.0],
                    "resource_import_total": [99.0, 99.0],
                    "resource_export_total": [99.0, 99.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {
                    "id": [1, 2],
                    "meat_export_desired": [150.0, 10.0],
                    "meat_import_desired": [100.0, 100.0],
                    "meat_gvt_ctrl": [True, False],
                    "meat_legal": [True, True],
                    "meat_taxes": [0.4, 0.15],
                }
            ),
        }
    )
    state.globals["sp2_global_cycles_elapsed_days"] = [1.0]
    SP2MarketSystem().update(state, 0.0)
    # Only 50 available. The private import pool permits 30 of the 90 shortfall.
    resources = state.tables["sp2_country_resources"]
    assert resources["meat_import_gross"].to_list() == [0.0, 30.0]
    assert resources["meat_import"].to_list() == pytest.approx([0.0, 24.0])
    assert state.tables["sp2_countries"][
        "budget_revenue_exports"
    ].to_list() == pytest.approx([7.5, 6.0])
    assert state.tables["sp2_countries"]["budget_expense_imports"].sum() == 0.0
    countries = state.tables["sp2_countries"]
    assert countries["economic_activity"].to_list() == [0.0, -30.0]
    assert countries["resource_export_total"].to_list() == [30.0, 0.0]
    assert countries["resource_import_total"].equals(resources["meat_import"])


def test_private_trade_activity_resets_and_only_scheduled_gdp_moves():
    countries = pl.DataFrame(
        {
            "id": [1, 2, 3],
            "activated": [True, True, True],
            "economic_activity": [1000.0] * 3,
            "economic_health": [0.0] * 3,
            "global_tax_mod": [0.125, 0.0, 0.0],
            "gdp_value_base": [150.0, 180.0, 40.0],
            "gdp_value": [22.0, 33.0, 44.0],
            "resource_production_total": [7.0, 8.0, 9.0],
            "resource_demand_total": [9.0, 10.0, 11.0],
            "budget_revenue_tax": [5.0, 6.0, 7.0],
            "personal_income_tax": [0.25] * 3,
            "human_development": [0.5] * 3,
        }
    )
    resources = pl.DataFrame(
        {
            "id": [3, 2, 1],
            **{
                prefix + "_" + field: [0.0] * 3
                for prefix in SP2_RESOURCE_PREFIXES
                for field in ("export_desired", "import_desired")
            },
            "meat_export_desired": [0.0, 0.0, 80.0],
            "meat_import_desired": [0.0, 80.0, 0.0],
            "meat_gvt_ctrl": [False, False, False],
            "meat_taxes": [0.0, 0.25, 0.125],
            "meat_legal": [True, True, True],
        }
    )
    state = GameState(
        tables={"sp2_countries": countries, "sp2_country_resources": resources}
    )
    state.globals["sp2_global_cycles_elapsed_days"] = [16.0]
    market = SP2MarketSystem()
    for _ in range(2):
        market.update(state, 0.0)
        current = state.tables["sp2_countries"]
        assert current["economic_activity"].to_list() == [60.0, -80.0, 0.0]
        assert current["gdp_value"].equals(countries["gdp_value"])
    state.globals["sp2_scheduled_countries"] = [(1, 1.0), (2, 1.0)]
    SP2CountryEconomySystem().update(state, 0.0)
    current = state.tables["sp2_countries"]
    # Private exporter retains 60 after tax. Private buyer loses the gross 80.
    assert current["gdp_value_base"].to_list() == [80.0, 0.0, 40.0]
    assert current["resource_production_total"].to_list() == [80.0, 0.0, 9.0]
    assert current["gdp_value"].to_list() == [110.0, 0.0, 44.0]
    assert current["gdp_growth"].to_list() == [1460.0, -365.0, None]
    assert current["budget_revenue_tax"].to_list() == [3.4375, 0.0, 7.0]
    assert current["resource_demand_total"][2] == 11.0


def test_growth_uses_each_country_clock_and_preserves_unscheduled_observations():
    countries = pl.DataFrame(
        {
            "id": [5, 4, 3, 2, 1, 6],
            "activated": [True, False, True, True, True, True],
            "last_iteration": [10.0] * 6,
            "economic_activity": [240.0] * 6,
            "gdp_value_base": [0.0] * 6,
            "gdp_value": [240.0, 20.0, 0.0, 100.0, 100.0, 75.0],
            "gdp_growth": [0.125] * 6,
        }
    )
    resources = pl.DataFrame(
        {
            "id": [1, 2, 3, 4, 5, 6],
            **{key + "_export_desired": [0.0] * 6 for key in SP2_RESOURCE_PREFIXES},
        }
    )
    state = GameState(
        tables={"sp2_countries": countries, "sp2_country_resources": resources}
    )
    state.globals["sp2_scheduled_countries"] = [
        (1, 10.0),
        (2, 46.5),
        (3, 83.0),
        (4, 83.0),
        (5, 192.5),
    ]
    SP2CountryEconomySystem().update(state, 0.0)
    current = state.tables["sp2_countries"]
    assert current["gdp_growth"].to_list() == [-1.0, 0.125, 0.0, 2.0, 0.0, 0.125]
    assert current["gdp_growth"].dtype == pl.Float64
    assert current.columns == countries.columns
    assert "_freq" not in state.tables["sp2_country_resources"]


def test_late_callback_advances_once_and_rebases_deadline():
    state = GameState(tables={"sp2_countries": pl.DataFrame({"id": [1, 2]})})
    clock = SP2SchedulerSystem(
        callback_mode=True, next_iteration_days=1.0, iteration_step_days=0.25
    )
    state.time.total_minutes = 1440
    clock.update(state, 0)
    assert not state.globals["sp2_scheduled_countries"]
    state.time.total_minutes = 2880
    clock.update(state, 0)
    assert state.globals["sp2_scheduled_countries"] == [(1, 2.0)]
    assert state.globals["sp2_global_cycles_elapsed_days"] == [2.0]
    saved = json.loads(json.dumps(clock.export_persistent_state()))
    other = SP2SchedulerSystem()
    other.import_persistent_state(saved)
    assert other.callback_mode and other.next_iteration_days == 2.25
    state.time.total_minutes = 4320
    other.update(state, 0)
    assert state.globals["sp2_scheduled_countries"] == [(2, 3.0)]


def test_partitioned_host_and_pending_checkpoint(tmp_path):
    from sp2.simulation import advance
    from test_controller_host import engine, resume, scenario

    def run(parts, checkpoint=False):
        host, state = engine(), scenario()
        turns = []
        for idx, minutes in enumerate(parts):
            turns.extend(advance(host, state, minutes))
            if checkpoint and idx == 0:
                assert state.time.total_minutes == 0
                host, state = resume(host, state, tmp_path)
                assert state.globals["sp2_pending_minutes"] == minutes
        host.snapshot_system_state(state)
        return turns, state

    turns, expected = run([4320])
    assert turns == [(1 + i % 2, (2 * i + 1) / 24) for i in range(36)]
    for parts in ([60] * 72, [1440] * 3, [59, 4261]):
        trace, actual = run(parts, parts[0] == 59)
        assert trace == turns
        assert actual.time.total_minutes == expected.time.total_minutes == 4320
        assert actual.system_state == expected.system_state
        assert actual.globals == expected.globals
        assert actual.tables.keys() == expected.tables.keys()
        for name, frame in actual.tables.items():
            assert frame.equals(expected.tables[name]), name


def test_global_cycle_follows_last_country_and_strict_deadline():
    from sp2.simulation import advance
    from test_controller_host import engine, scenario

    host, state = engine(), scenario()
    cursor = host.systems_map["sp2.scheduler"]
    cursor.internal_counter = 2
    cursor.next_iteration_days = 21 / 24
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.0).alias("budget_expense_security")
    )
    assert advance(host, state, 1439) == []
    assert state.tables["sp2_countries"]["available_money"].to_list() == [10000.0] * 2
    assert advance(host, state, 1) == [(2, 22 / 24), (1, 1.0)]
    assert state.globals["sp2_global_cycles_elapsed_days"] == [1.0]
    assert state.tables["sp2_countries"]["available_money"].sum() == pytest.approx(
        20002.0
    )


def test_recomputed_demand_uses_government_factor_once():
    from test_controller_host import scenario

    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.0).alias("pop_in_poverty"),
        pl.lit(0.5).alias("human_development"),
        pl.Series("demand_factor", [0.8, 1.0]),
    )
    system = SP2CountryEconomySystem()
    for day in (1.0, 2.0):
        state.globals["sp2_scheduled_countries"] = [(1, day)]
        system.update(state, 0.0)
        demand = state.tables["sp2_country_resources"]["meat_import_desired"]
        assert demand.to_list() == pytest.approx(
            [0.8 * 1_000_000 * (498.2 * 0.5 + 30), 10.0]
        )


def test_pause_speed_and_stale_cursor():
    from sp2.simulation import advance
    from test_controller_host import engine, scenario

    host, state = engine(), scenario()
    state.time.is_paused = True
    assert advance(host, state, 1440) == []
    state.time.is_paused = False
    state.time.speed_level = 5
    assert len(advance(host, state, 1440)) == 12
    assert state.time.total_minutes == 1440
    with pytest.raises(ValueError, match="cursor"):
        advance(engine(), state, 1440)


def test_trajectory_coverage_and_direction():
    from sp2_importer.comparison import trajectory_errors

    base = pl.DataFrame({"id": [1, 2, 3], "cash": [10, 10, 10]})
    ref = pl.DataFrame({"id": [1, 2, 4], "cash": [12, 8, 10]})
    sim = pl.DataFrame({"id": [2, 1, 3], "cash": [12, 13, 10]})
    detail, rows = trajectory_errors(base, ref, sim, ["id"])
    assert detail.height == 4
    row = rows[0]
    assert row["matched"] == 2 and row["ref_missing"] == row["sim_missing"] == 1
    assert (
        row["signed"],
        row["absolute"],
        row["median_abs"],
        row["max_abs"],
        row["direction"],
    ) == (5, 5, 2.5, 4, 0.5)
    with pytest.raises(ValueError):
        trajectory_errors(base, pl.concat([ref, ref]), sim, ["id"])


def test_native_checkpoint_and_ambiguous_marker():
    import struct

    from sp2_importer.country_save_decoder import scheduler_checkpoint

    c = pl.DataFrame({"id": [2, 1], "last_iteration": [1.5, 1.4]})
    step = struct.unpack("<f", struct.pack("<f", 0.0705))[0]
    prefix = struct.pack("<h4d", 1, 1.5 + step, 2, 0, 1.4)
    assert scheduler_checkpoint(prefix, c)["last_budget_iteration_days"] == 1.4
    for bad in (prefix + prefix, prefix[:-1], prefix[:-8] + struct.pack("<d", 0)):
        with pytest.raises(ValueError):
            scheduler_checkpoint(bad, c)


def test_expanded_ehe_requires_shared_inertia(tmp_path):
    from sp2_importer.parsers import parse_ehe_defaults

    path = tmp_path / "expanded.xml"
    for value in ("0.5", "0.7"):
        path.write_text(
            f"<ENTITY_LIST><ENTITY><INERTIA>0.5</INERTIA></ENTITY><ENTITY><INERTIA>{value}</INERTIA></ENTITY></ENTITY_LIST>"
        )
        if value == "0.5":
            assert parse_ehe_defaults(path) == {"inertia": 0.5}
        else:
            with pytest.raises(ValueError):
                parse_ehe_defaults(path)
