"""Deterministic, incremental, cached local import pipeline for SuperPower 2 data."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

import polars as pl

from sp2_importer.combat_data_parser import (
    load_combat_efficiency_table,
    parse_unit_type_characteristics,
    parse_unit_type_definitions,
)
from sp2_importer.discovery import SP2Installation
from sp2_importer.gdb_adapter import extract_gdb_tables, inspect_gdb_header
from sp2_importer.gst_parser import parse_gst_file
from sp2_importer.inventory import build_installation_inventory
from sp2_importer.normalizer import normalize_all_gdb_tables
from sp2_importer.parsers import (
    parse_common_config,
    parse_server_config,
    parse_unit_types,
)
from sp2_importer.region_graph_parser import graph_tables, parse_region_graph

IMPORTER_VERSION = "0.7.0"


@dataclass(frozen=True)
class ImportResult:
    output_dir: Path
    world_dir: Path
    manifest_path: Path
    source_fingerprint: str
    was_cached: bool
    inventory_count: int
    diagnostics: tuple[str, ...]


class SP2ImportPipeline:
    """Imports supported SP2 configuration and world metadata into external Parquet/JSON."""

    def __init__(self, output_dir: Path | str) -> None:
        self.output_dir = Path(output_dir).resolve()

    def run(self, installation: SP2Installation) -> ImportResult:
        world_dir = self.output_dir / "world"
        manifest_path = self.output_dir / "import_manifest.json"
        world_dir.mkdir(parents=True, exist_ok=True)

        inventory = build_installation_inventory(installation.mod_dir)
        fingerprint_payload = json.dumps(
            {
                "importer_version": IMPORTER_VERSION,
                "mod_version": installation.version,
                "signature": installation.signature,
                "files": [
                    (entry.relative_path, entry.size_bytes, entry.sha256)
                    for entry in inventory
                ],
            },
            sort_keys=True,
        )
        source_fingerprint = hashlib.sha256(fingerprint_payload.encode("utf-8")).hexdigest()

        def outputs() -> dict[str, str]:
            # A valid source fingerprint alone cannot detect truncated or missing output.
            return {
                path.relative_to(world_dir).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted(world_dir.rglob("*.parquet"))
            }

        if manifest_path.is_file():
            try:
                existing = json.loads(manifest_path.read_text(encoding="utf-8"))
                if (
                    isinstance(existing, dict)
                    and existing.get("source_fingerprint") == source_fingerprint
                    and existing.get("importer_version") == IMPORTER_VERSION
                    and (world_dir / "sp2_world_meta.parquet").is_file()
                    and "ehe_defaults" in existing
                    and existing.get("outputs") == outputs()
                ):
                    return ImportResult(
                        output_dir=self.output_dir,
                        world_dir=world_dir,
                        manifest_path=manifest_path,
                        source_fingerprint=source_fingerprint,
                        was_cached=True,
                        inventory_count=len(inventory),
                        diagnostics=tuple(existing.get("diagnostics", ())),
                    )
            except (OSError, json.JSONDecodeError):
                pass

        diagnostics: list[str] = []
        if not installation.is_supported_version:
            diagnostics.append(
                f"Unverified SP2 version '{installation.version}'; import proceeds in best-effort mode."
            )

        from sp2_importer.parsers import parse_ehe_defaults

        ehe_path=installation.mod_dir / "ehe_entities.xml"
        ehe_defaults=parse_ehe_defaults(ehe_path) if ehe_path.is_file() else {}
        server_cfg = parse_server_config(installation.mod_dir / "sp2_cfg_server.xml")
        unit_types = parse_unit_types(
            installation.mod_dir / "data" / "military" / "unit_types.xml"
        )

        # Import English localization string table (.gst) if present.
        gst_path = installation.mod_dir / "data" / "StringTable.english.gst"
        strings: dict[int, str] = {}
        if gst_path.is_file():
            strings = parse_gst_file(gst_path)
            strings_df = pl.DataFrame(
                {
                    "id": list(strings.keys()),
                    "text": list(strings.values()),
                }
            )
        else:
            strings_df = pl.DataFrame(schema={"id": pl.Int64, "text": pl.Utf8})
        strings_df.write_parquet(world_dir / "sp2_strings.parquet")

        # Inspect and extract Firebird DATABASE.GDB into local lossless staging + Parquet.
        gdb_path = installation.mod_dir / "data" / "DATABASE.GDB"
        staging_dir = self.output_dir / "gdb_staging"
        staging_dir = staging_dir / source_fingerprint
        if gdb_path.is_file():
            gdb_info = inspect_gdb_header(gdb_path)
            diagnostics.append(gdb_info.diagnostic)
            if (installation.root / "fbclient.dll").is_file():
                extract_gdb_tables(
                    installation.root, gdb_path, staging_dir
                )
        glm_path = installation.mod_dir / "sp2.glm"
        if glm_path.is_file():
            diagnostics.append(
                "Detected proprietary archive sp2.glm; binary asset extraction is not yet implemented."
            )

        # Normalize all 28 staged GDB tables into domain-organized Parquet + catalog.json.
        norm_summary = normalize_all_gdb_tables(staging_dir, world_dir, strings)
        if norm_summary.tables_normalized == 0:
            # Synthetic fixture without DATABASE.GDB: write empty typed placeholders.
            pl.DataFrame(
                schema={
                    "id": pl.Int64,
                    "code": pl.Utf8,
                    "name_stid": pl.Int64,
                    "capital_id": pl.Int64,
                    "activated": pl.Utf8,
                    "name": pl.Utf8,
                }
            ).write_parquet(world_dir / "sp2_countries.parquet")
            pl.DataFrame(
                schema={
                    "id": pl.Int64,
                    "name_stid": pl.Int64,
                    "pop": pl.Int64,
                    "longitude": pl.Float64,
                    "latitude": pl.Float64,
                    "region_id": pl.Int64,
                    "name": pl.Utf8,
                }
            ).write_parquet(world_dir / "sp2_cities.parquet")

        # Import geographical region nodes and adjacency edges from data/map/region.graph.
        rg_path = installation.mod_dir / "data" / "map" / "region.graph"
        graph = parse_region_graph(rg_path) if rg_path.is_file() else None
        regions_df, adjacency_df = graph_tables(graph)
        regions_df.write_parquet(world_dir / "sp2_regions.parquet")
        adjacency_df.write_parquet(world_dir / "sp2_region_adjacency.parquet")

        world_meta_df = pl.DataFrame(
            {
                "id": ["sp2_world"],
                "mod_id": [installation.mod_id],
                "mod_version": [installation.version],
                "starting_year": [int(server_cfg.get("starting_year", 2001))],
                "nuke_speed_days": [float(server_cfg.get("nuke_speed_days", 3.0))],
                "ai_iteration_period": [float(server_cfg.get("ai_iteration_period", 2.0))],
                "source_fingerprint": [source_fingerprint],
            }
        )
        world_meta_df.write_parquet(world_dir / "sp2_world_meta.parquet")

        unit_types_df = (
            pl.DataFrame(unit_types)
            if unit_types
            else pl.DataFrame(
                schema={"id": pl.Utf8, "name": pl.Utf8, "category": pl.Utf8}
            )
        )
        unit_types_df.write_parquet(world_dir / "sp2_unit_types.parquet")

        # Import SDK combat model datasets (unit type defs, 10-level characteristics, 20x20 efficiency matrices).
        unit_type_defs = parse_unit_type_definitions(
            installation.mod_dir / "data" / "military" / "unit_types.xml"
        )
        unit_type_defs_df = (
            pl.DataFrame(unit_type_defs)
            if unit_type_defs
            else pl.DataFrame(
                schema={
                    "id": pl.Int64,
                    "name_stid": pl.Int64,
                    "hp": pl.Int64,
                    "category": pl.Int64,
                    "gun_fire_rate": pl.Float64,
                    "missile_fire_rate": pl.Float64,
                    "missile_rearming_delay": pl.Float64,
                }
            )
        )
        unit_type_defs_df.write_parquet(world_dir / "sp2_unit_type_defs.parquet")

        unit_chars = parse_unit_type_characteristics(
            installation.mod_dir / "data" / "military" / "types_characteristics.xml"
        )
        unit_chars_df = (
            pl.DataFrame(unit_chars)
            if unit_chars
            else pl.DataFrame(
                schema={
                    "unit_type_id": pl.Int64,
                    "level": pl.Int64,
                    "density": pl.Float64,
                    "speed": pl.Float64,
                    "sensors": pl.Float64,
                    "gun_range": pl.Float64,
                    "gun_precision": pl.Float64,
                    "gun_damage": pl.Float64,
                    "missile_payload": pl.Float64,
                    "missile_range": pl.Float64,
                    "missile_precision": pl.Float64,
                    "missile_damage": pl.Float64,
                    "stealth": pl.Float64,
                    "countermeasures": pl.Float64,
                    "armor": pl.Float64,
                }
            )
        )
        unit_chars_df.write_parquet(world_dir / "sp2_unit_type_characteristics.parquet")

        combat_eff = load_combat_efficiency_table(installation.mod_dir)
        combat_eff_df = (
            pl.DataFrame(combat_eff)
            if combat_eff
            else pl.DataFrame(
                schema={
                    "attacker_type_id": pl.Int64,
                    "target_type_id": pl.Int64,
                    "gun_efficiency": pl.Float64,
                    "missile_efficiency": pl.Float64,
                }
            )
        )
        combat_eff_df.write_parquet(world_dir / "sp2_combat_efficiency.parquet")

        # Import common.xml production table, research schedule, and scalar military constants.
        common_cfg = parse_common_config(installation.mod_dir / "data" / "config" / "common.xml")
        prod_rows = common_cfg["production_table"]
        prod_df = (
            pl.DataFrame(prod_rows)
            if prod_rows
            else pl.DataFrame(
                schema={
                    "unit_type_id": pl.Int64,
                    "unit_type_name": pl.Utf8,
                    "time_before_production_days": pl.Float64,
                    "units_per_day": pl.Float64,
                }
            )
        )
        prod_df.write_parquet(world_dir / "sp2_production_table.parquet")

        res_days_rows = common_cfg["research_days"]
        res_days_df = (
            pl.DataFrame(res_days_rows)
            if res_days_rows
            else pl.DataFrame(schema={"level": pl.Int64, "days_to_complete": pl.Float64})
        )
        res_days_df.write_parquet(world_dir / "sp2_research_config.parquet")

        scalars = common_cfg["scalars"]
        common_scalars_df = pl.DataFrame(
            {
                "infantry_value": [float(scalars.get("infantry_value", 5000.0))],
                "selling_unit_cost_ratio": [float(scalars.get("selling_unit_cost_ratio", 1.25))],
                "amds_research_cost": [float(scalars.get("amds_research_cost", 30_000_000_000.0))],
                "amds_research_time_days": [float(scalars.get("amds_research_time_days", 730.0))],
                "normal_research_budget": [float(scalars.get("normal_research_budget", 600_000_000.0))],
                "max_production_money_per_day": [float(server_cfg.get("max_production_money_per_day", 2_000_000.0))],
            }
        )
        common_scalars_df.write_parquet(world_dir / "sp2_common_config.parquet")

        manifest = {
            "ehe_defaults": ehe_defaults,
            "outputs": outputs(),
            "importer_version": IMPORTER_VERSION,
            "source_fingerprint": source_fingerprint,
            "installation": {
                "mod_id": installation.mod_id,
                "mod_name": installation.mod_name,
                "version": installation.version,
                "signature": installation.signature,
            },
            "inventory_count": len(inventory),
            "inventory": [asdict(entry) for entry in inventory],
            "diagnostics": diagnostics,
        }
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        return ImportResult(
            output_dir=self.output_dir,
            world_dir=world_dir,
            manifest_path=manifest_path,
            source_fingerprint=source_fingerprint,
            was_cached=False,
            inventory_count=len(inventory),
            diagnostics=tuple(diagnostics),
        )
