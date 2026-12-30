"""Compare every live diplomatic target to the ordered scalar calculation."""

from time import perf_counter

import polars as pl
from sp2.systems.sp2_diplomacy import refresh_targets
from sp2.world_provider import build_sp2_world
from test_relation_batches import scalar_targets

from sp2_importer.discovery import discover_sp2_installation


def test_all_installed_relation_targets(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENPOWER_USER_DATA_DIR", str(tmp_path))
    saves = discover_sp2_installation().mod_dir / "save"
    paths = sorted(saves.glob("usa_day*.gss"))
    if (saves / "usa.gss").is_file():
        paths.append(saves / "usa.gss")
    assert paths
    for path in paths:
        state = build_sp2_world(path)
        pairs = state.tables["sp2_relations"]
        assert pairs.height == 18721
        start = perf_counter()
        expected = pl.Series("expected_relation", scalar_targets(state, pairs))
        boundary = perf_counter()
        result = refresh_targets(state, pairs)
        finish = perf_counter()
        assert result["expected_relation"].equals(expected), path.name
        assert result.select(pairs.columns).equals(pairs)
        assert refresh_targets(state, result) is result
        print("TARGETS", path.name, pairs.height, round(boundary - start, 4), round(finish - boundary, 4), flush=True)
