"""Synthetic-fixture tests for the SP2 BYOD pipeline (runs in public CI without SP2 files)."""

from __future__ import annotations

from pathlib import Path

import polars as pl

from sp2_importer.discovery import validate_sp2_installation
from sp2_importer.pipeline import SP2ImportPipeline


def _create_synthetic_sp2_install(root: Path) -> Path:
    mod_dir = root / "MODS" / "SP2"
    (mod_dir / "data" / "military").mkdir(parents=True)
    (mod_dir / "ModInfo.xml").write_text(
        "<Mod><Name>SuperPower 2</Name><Id>SP2</Id><Version>1.5.7</Version><Signature>synth</Signature></Mod>",
        encoding="utf-8",
    )
    (mod_dir / "sp2_cfg_server.xml").write_text(
        "<SERVER_CONFIG><Gameplay><Starting_Year>2001</Starting_Year><NukeSpeed>3</NukeSpeed></Gameplay></SERVER_CONFIG>",
        encoding="utf-8",
    )
    (mod_dir / "data" / "military" / "unit_types.xml").write_text(
        '<UnitTypes><Unit id="1" name="Infantry"/><Unit id="2" name="Tank"/></UnitTypes>',
        encoding="utf-8",
    )
    return root


def test_byod_pipeline_imports_caches_and_invalidates(tmp_path: Path) -> None:
    install_root = _create_synthetic_sp2_install(tmp_path / "sp2_install")
    output_dir = tmp_path / "imported_external"

    installation = validate_sp2_installation(install_root)
    assert installation.version == "1.5.7"
    assert installation.is_supported_version is True

    pipeline = SP2ImportPipeline(output_dir)
    first = pipeline.run(installation)
    assert first.was_cached is False
    meta = pl.read_parquet(first.world_dir / "sp2_world_meta.parquet")
    assert meta["starting_year"][0] == 2001
    units = pl.read_parquet(first.world_dir / "sp2_unit_types.parquet")
    assert units.height == 2

    # Second run with unchanged files must hit cache deterministically.
    second = pipeline.run(installation)
    assert second.was_cached is True
    assert second.source_fingerprint == first.source_fingerprint

    (first.world_dir / "sp2_unit_types.parquet").write_bytes(b"truncated")
    repaired = pipeline.run(installation)
    assert not repaired.was_cached
    assert pl.read_parquet(repaired.world_dir / "sp2_unit_types.parquet").equals(units)

    # Mutating a source file must invalidate cache.
    (install_root / "MODS" / "SP2" / "sp2_cfg_server.xml").write_text(
        "<SERVER_CONFIG><Gameplay><Starting_Year>2005</Starting_Year></Gameplay></SERVER_CONFIG>",
        encoding="utf-8",
    )
    third = pipeline.run(installation)
    assert third.was_cached is False
    assert third.source_fingerprint != first.source_fingerprint
    assert pl.read_parquet(third.world_dir / "sp2_world_meta.parquet")["starting_year"][0] == 2005
