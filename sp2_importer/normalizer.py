"""Domain-organized Polars normalizer and machine-readable catalog for all 28 SP2 tables."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import polars as pl

TABLE_DOMAIN_MAP: dict[str, tuple[str, str]] = {
    # World geography & territorial ownership
    "COUNTRY": ("geography", "sp2_countries"),
    "REGION": ("geography", "sp2_territories"),
    "CITIES": ("geography", "sp2_cities"),
    # Demographics
    "LANGUAGE": ("demographics", "sp2_language_defs"),
    "LANGUAGES": ("demographics", "sp2_region_languages"),
    "LANGUAGES_STATUS": ("demographics", "sp2_country_language_status"),
    "RELIGION": ("demographics", "sp2_religion_defs"),
    "RELIGIONS": ("demographics", "sp2_region_religions"),
    "RELIGIONS_STATUS": ("demographics", "sp2_country_religion_status"),
    # Economy & resources
    "RESOURCES": ("economy", "sp2_country_resources"),
    "RESOURCE_NAME": ("economy", "sp2_resource_defs"),
    # Politics
    "GVT_TYPE": ("politics", "sp2_government_types"),
    "PARTIES": ("politics", "sp2_political_parties"),
    "STATUS": ("politics", "sp2_status_defs"),
    # Diplomacy
    "RELATIONS": ("diplomacy", "sp2_diplomatic_relations"),
    "TREATY": ("diplomacy", "sp2_treaties"),
    "TREATY_CONDITION": ("diplomacy", "sp2_treaty_conditions"),
    "TREATY_MEMBER": ("diplomacy", "sp2_treaty_members"),
    # Military & research
    "UNITS": ("military", "sp2_units"),
    "UNIT_GROUPS": ("military", "sp2_unit_groups"),
    "GROUP_UNIT": ("military", "sp2_group_units"),
    "DESIGN": ("military", "sp2_unit_designs"),
    "DESIGN_FORMAT": ("military", "sp2_design_formats"),
    "MISSILE": ("military", "sp2_missiles"),
    "SELLING_UNITS": ("military", "sp2_selling_units"),
    "RESEARCH": ("military", "sp2_country_research"),
    # Covert operations
    "COV_OPS_CELL": ("covert", "sp2_covert_cells"),
    # Localization metadata
    "RDB$STRINGTABLE_RELATION_FIELDS": ("localization", "sp2_stringtable_fields"),
}


@dataclass(frozen=True)
class NormalizationSummary:
    tables_normalized: int
    catalog_path: Path
    datasets: dict[str, Path]


def normalize_all_gdb_tables(
    staging_dir: Path,
    world_dir: Path,
    strings: dict[int, str],
) -> NormalizationSummary:
    """Normalize all 28 staged SP2 TSV tables into typed Parquet datasets + catalog.json."""
    world_dir.mkdir(parents=True, exist_ok=True)
    datasets: dict[str, Path] = {}
    catalog_tables: list[dict[str, Any]] = []

    for source_table, (domain, target_name) in sorted(TABLE_DOMAIN_MAP.items()):
        tsv_path = staging_dir / f"{source_table}.tsv"
        if not tsv_path.is_file():
            continue

        frame = pl.read_csv(
            tsv_path,
            separator="\t",
            infer_schema_length=5000,
            null_values=[""],
        )
        # Normalize column names to lowercase ASCII (strip any BOM defensively).
        rename_map = {col: col.lstrip("\ufeff").strip().lower() for col in frame.columns}
        frame = frame.rename(rename_map)

        # Normalize Firebird T/F character flag in COUNTRY.activated to Boolean so
        # pipeline datasets match the authoritative SP2 runtime schema contract.
        if (
            target_name == "sp2_countries"
            and "activated" in frame.columns
            and frame.schema["activated"] != pl.Boolean
        ):
            frame = frame.with_columns(
                pl.col("activated")
                .cast(pl.Utf8)
                .str.strip_chars()
                .str.to_uppercase()
                .is_in(["T", "TRUE", "1"])
                .fill_null(False)
                .alias("activated")
            )

        # Resolve localized English names where NAME_STID is present.
        if "name_stid" in frame.columns:
            frame = frame.with_columns(
                pl.col("name_stid")
                .cast(pl.Int64, strict=False)
                .map_elements(
                    lambda sid: strings.get(int(sid), "") if sid is not None else "",
                    return_dtype=pl.Utf8,
                )
                .alias("name")
            )

        out_path = world_dir / f"{target_name}.parquet"
        frame.write_parquet(out_path)
        datasets[target_name] = out_path

        catalog_tables.append(
            {
                "source_table": source_table,
                "domain": domain,
                "target_dataset": target_name,
                "row_count": frame.height,
                "column_count": frame.width,
                "columns": [
                    {
                        "name": col,
                        "dtype": str(dtype),
                        "null_count": int(frame[col].null_count()),
                        "semantic_status": (
                            "verified_localized"
                            if col == "name" and "name_stid" in frame.columns
                            else "verified_source"
                        ),
                    }
                    for col, dtype in frame.schema.items()
                ],
            }
        )

    catalog_path = world_dir.parent / "catalog.json"
    catalog_path.write_text(
        json.dumps(
            {
                "total_source_tables": len(TABLE_DOMAIN_MAP),
                "normalized_tables": len(catalog_tables),
                "tables": catalog_tables,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return NormalizationSummary(
        tables_normalized=len(catalog_tables),
        catalog_path=catalog_path,
        datasets=datasets,
    )
