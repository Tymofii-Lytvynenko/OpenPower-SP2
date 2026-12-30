"""End-to-end vertical slice: SP2 import -> OpenPower engine load (no Base) -> ticks -> save/load."""

from __future__ import annotations

import sys
from pathlib import Path

import polars as pl

SP2_REPO = Path(__file__).resolve().parents[1]
ENGINE_REPO = SP2_REPO.parent / "OpenPower-Core"
for p in (str(SP2_REPO), str(ENGINE_REPO)):
    if p not in sys.path:
        sys.path.insert(0, p)

from src.engine.mod_manager import ModManager
from src.engine.simulator import Engine
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from src.shared.state import GameState

from sp2_importer.discovery import DEFAULT_STEAM_PATHS, discover_sp2_installation
from sp2_importer.pipeline import SP2ImportPipeline
from sp2_importer.validator import validate_imported_world


def test_sp2_vertical_slice_loads_ticks_and_saves_without_base(tmp_path: Path) -> None:
    # Use real local SP2 install if present, otherwise a synthetic fixture.
    real_install = next((p for p in DEFAULT_STEAM_PATHS if p.is_dir()), None)
    if real_install is not None:
        installation = discover_sp2_installation(real_install)
    else:
        synth = tmp_path / "synth_sp2"
        (synth / "MODS" / "SP2").mkdir(parents=True)
        (synth / "MODS" / "SP2" / "ModInfo.xml").write_text(
            "<Mod><Name>SuperPower 2</Name><Id>SP2</Id><Version>1.5.7</Version><Signature>s</Signature></Mod>",
            encoding="utf-8",
        )
        (synth / "MODS" / "SP2" / "sp2_cfg_server.xml").write_text(
            "<SERVER_CONFIG><Gameplay><Starting_Year>2001</Starting_Year></Gameplay></SERVER_CONFIG>",
            encoding="utf-8",
        )
        installation = discover_sp2_installation(synth)

    imported = SP2ImportPipeline(tmp_path / "external_imported_sp2").run(installation)
    assert (imported.world_dir / "sp2_world_meta.parquet").is_file()

    # Load OpenPower-SP2 independently of OpenPower-Base using isolated profile directories.
    config = GameConfig(
        tmp_path,
        module_dirs=[SP2_REPO / "modules"],
        requested_mods=["sp2"],
        profile="sp2_test",
        user_data_dir=tmp_path / "user_data",
        cache_dir=tmp_path / "cache",
    )
    assert config.active_mods == ["sp2"]
    assert "base" not in config.active_mods

    mod_manager = ModManager(config)
    loaded = mod_manager.resolve_load_order()
    assert [m.id for m in loaded] == ["sp2"]
    runtime = mod_manager.load_runtime()
    assert [s.id for s in runtime.systems] == [
        "sp2.clock",
        "sp2.scheduler",
        "sp2.rankings",
        "sp2.market",
        "sp2.imf",
        "sp2.budget",
        "sp2.migration",
        "sp2.demographics",
        "sp2.country_economy",
        "sp2.politics",
        "sp2.diplomacy",
        "sp2.military",
        "sp2.covert",
    ]

    # Construct initial state from imported world data and execute deterministic ticks.
    regions_df = pl.read_parquet(imported.world_dir / "sp2_regions.parquet")
    adjacency_df = pl.read_parquet(imported.world_dir / "sp2_region_adjacency.parquet")
    strings_df = pl.read_parquet(imported.world_dir / "sp2_strings.parquet")
    countries_df = pl.read_parquet(imported.world_dir / "sp2_countries.parquet")
    cities_df = pl.read_parquet(imported.world_dir / "sp2_cities.parquet")
    if real_install is not None:
        import json

        catalog = json.loads((imported.output_dir / "catalog.json").read_text(encoding="utf-8"))
        assert catalog["normalized_tables"] == 28
        report = validate_imported_world(imported.world_dir)
        assert report.is_valid is True, f"Validation errors: {report.errors}"
        assert report.checks_run >= 6
        assert any("Vatican (2605)" in w for w in report.warnings)
        assert regions_df.height == 6160
        assert set(regions_df["id"]) == set(range(2606))
        assert adjacency_df.height == 311358
        assert adjacency_df["target_id"].max() == 6159
        assert strings_df.height == 18657
        assert countries_df.height == 194
        assert cities_df.height == 3347
        usa_rows = countries_df.filter(pl.col("code") == "USA")
        assert usa_rows.height == 1
        assert "United States" in str(usa_rows["name"][0])

    state = GameState(
        tables={
            "sp2_world_meta": pl.read_parquet(imported.world_dir / "sp2_world_meta.parquet"),
            "sp2_unit_types": pl.read_parquet(imported.world_dir / "sp2_unit_types.parquet"),
            "sp2_regions": regions_df,
            "sp2_region_adjacency": adjacency_df,
            "sp2_strings": strings_df,
            "sp2_countries": countries_df,
            "sp2_cities": cities_df,
            **(
                {"sp2_territories": pl.read_parquet(imported.world_dir / "sp2_territories.parquet")}
                if (imported.world_dir / "sp2_territories.parquet").is_file()
                else {}
            ),
        },
    )
    if real_install is not None:
        from sp2.inspection import inspect_sp2_country, inspect_sp2_territory

        usa = inspect_sp2_country(state, "USA")
        assert usa is not None
        assert "United States" in usa.name
        assert usa.territory_count > 50
        assert usa.city_count > 100
        first_territory = inspect_sp2_territory(state, 1)
        assert first_territory is not None
        assert first_territory.owner_country_id > 0
    state.bind_schema_registry(runtime.schemas)
    engine = Engine(dev_mode=True)
    engine.register_systems(runtime.systems)
    for _ in range(5):
        step = engine.step(state, [], 1.0)
        assert step.success is True
    assert state.globals["tick"] == 5
    assert state.time.total_minutes > 0
    engine.snapshot_system_state(state)

    # Verify save/load round-trip in isolated profile directory.
    assert SaveWriter(config).save_game(state, "sp2_smoke") is True
    reloaded = DataLoader(
        config, migrations=runtime.migrations, schema_registry=runtime.schemas
    ).load_save("sp2_smoke")
    assert reloaded.globals["tick"] == 5
    assert reloaded.time.total_minutes == state.time.total_minutes
    assert reloaded.tables["sp2_world_meta"]["mod_version"][0] == installation.version
