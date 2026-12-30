"""Explicit extended integration benchmark."""

import tracemalloc
from time import perf_counter

from test_controller_host import engine, resume, scenario


def test_daily(tmp_path):
    runtime, state = engine(), scenario()
    turns = 0
    tracemalloc.start()
    start = perf_counter()
    for day in range(1, 1827):
        assert runtime.step(state, [], 24.0).success, day
        assert state.time.total_minutes == day * 1440
        schedule = state.globals["sp2_scheduled_countries"]
        for cid, when in schedule:
            assert cid == 1 + turns % 2 and abs(when - turns * 0.0705) < 1e-6, day
            turns += 1
        assert abs(turns - day / 0.0705) < 1, day
        for frame in state.tables.values():
            for name, dtype in frame.schema.items():
                if dtype.is_float():
                    assert frame[name].is_finite().all(), (day, name)
        regions = state.tables["sp2_territories"]
        assert all(
            regions[k].min() >= 0
            for k in ("population_15", "population_15_65", "population_65")
        ), day
        res = state.tables["sp2_country_resources"]
        assert res["meat_import"].sum() == res["meat_export"].sum() == 10, day
        assert (
            abs(state.tables["sp2_countries"]["available_money"].sum() - 20000) < 1e-6
        ), day
        if day in (30, 365, 1826):
            print(
                "METRIC",
                day,
                turns,
                round(perf_counter() - start, 2),
                tracemalloc.get_traced_memory(),
                sum(t.estimated_size() for t in state.tables.values()),
                regions["population_15"].sum(),
                flush=True,
            )
            other, loaded = resume(runtime, state, tmp_path / str(day))
            assert other.step(loaded, [], 24.0).success
            expected = {k: v.clone() for k, v in loaded.tables.items()}
        if day in (31, 366):
            assert state.tables.keys() == expected.keys()
            for key, frame in expected.items():
                assert frame.equals(state.tables[key]), (day, key)
    assert runtime.step(state, [], 24.0).success
    assert all(v.equals(state.tables[k]) for k, v in expected.items())
    tracemalloc.stop()
