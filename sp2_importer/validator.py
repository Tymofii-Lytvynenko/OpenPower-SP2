"""Referential-integrity and structural validator for normalized SP2 world datasets."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl


@dataclass(frozen=True)
class ValidationReport:
    is_valid: bool
    checks_run: int
    errors: tuple[str, ...]
    warnings: tuple[str, ...]


def validate_imported_world(world_dir: Path) -> ValidationReport:
    """Validate key uniqueness and cross-table foreign keys across normalized SP2 Parquet files."""
    errors: list[str] = []
    warnings: list[str] = []
    checks = 0

    def _load(name: str) -> pl.DataFrame | None:
        path = world_dir / f"{name}.parquet"
        return pl.read_parquet(path) if path.is_file() else None

    countries = _load("sp2_countries")
    territories = _load("sp2_territories")
    cities = _load("sp2_cities")
    graph_nodes = _load("sp2_regions")
    treaties = _load("sp2_treaties")
    treaty_members = _load("sp2_treaty_members")
    units = _load("sp2_units")
    designs = _load("sp2_unit_designs")
    unit_type_defs = _load("sp2_unit_type_defs")
    unit_type_chars = _load("sp2_unit_type_characteristics")
    combat_eff = _load("sp2_combat_efficiency")
    production_tbl = _load("sp2_production_table")
    selling_units = _load("sp2_selling_units")

    country_ids: set[int] = set()
    if countries is not None and not countries.is_empty():
        checks += 1
        ids = countries["id"].cast(pl.Int64).drop_nulls().to_list()
        if len(ids) != len(set(ids)):
            errors.append("sp2_countries has duplicate id values.")
        country_ids = set(ids)

    territory_ids: set[int] = set()
    if territories is not None and not territories.is_empty():
        checks += 1
        t_ids = territories["id"].cast(pl.Int64).drop_nulls().to_list()
        if len(t_ids) != len(set(t_ids)):
            errors.append("sp2_territories has duplicate id values.")
        territory_ids = set(t_ids)

        if country_ids and "country_id" in territories.columns:
            checks += 1
            owners = set(territories["country_id"].cast(pl.Int64).drop_nulls().to_list())
            orphan_owners = {cid for cid in owners if cid > 0 and cid not in country_ids}
            if orphan_owners:
                errors.append(
                    f"sp2_territories references unknown country_id(s): {sorted(orphan_owners)[:5]}"
                )

    if cities is not None and not cities.is_empty() and territory_ids:
        checks += 1
        city_regions = set(cities["region_id"].cast(pl.Int64).drop_nulls().to_list())
        orphan_regions = {rid for rid in city_regions if rid > 0 and rid not in territory_ids}
        if orphan_regions:
            # Original SP2 DATABASE.GDB contains a known source-data anomaly (e.g. region_id 2605).
            warnings.append(
                f"sp2_cities references unknown region_id(s) in source data: {sorted(orphan_regions)[:5]}"
            )

    if graph_nodes is not None and not graph_nodes.is_empty() and territory_ids:
        checks += 1
        node_ids = set(graph_nodes["id"].cast(pl.Int64).drop_nulls().to_list())
        unknown_nodes = node_ids - territory_ids - {0, 111}  # ocean and Antarctica
        # Stock DATABASE.GDB ends at ZWE-MWE. VAT exists in admin geometry,
        # movement, cities and live saves. Keep reporting this exact mismatch.
        if territory_ids == set(range(1, 2605)) and 2605 in unknown_nodes:
            warnings.append("Stock REGION table lacks Vatican (2605) referenced by region.graph.")
            unknown_nodes.remove(2605)
        if unknown_nodes:
            errors.append(
                f"sp2_regions (region.graph) has node_id(s) absent from sp2_territories: {sorted(unknown_nodes)[:5]}"
            )
        unmapped_territories = len(territory_ids - node_ids)
        if unmapped_territories > 0:
            warnings.append(
                f"{unmapped_territories} sp2_territories have no node in region.graph (non-navigable/unmapped)."
            )

    if treaties is not None and treaty_members is not None and not treaty_members.is_empty():
        checks += 1
        treaty_ids = set(treaties["treaty_id"].cast(pl.Int64).drop_nulls().to_list())
        member_treaties = set(treaty_members["treaty_id"].cast(pl.Int64).drop_nulls().to_list())
        orphan_treaties = member_treaties - treaty_ids
        if orphan_treaties:
            errors.append(
                f"sp2_treaty_members references unknown treaty_id(s): {sorted(orphan_treaties)[:5]}"
            )

    if units is not None and designs is not None and not units.is_empty():
        checks += 1
        design_ids = set(designs["design_id"].cast(pl.Int64).drop_nulls().to_list())
        unit_designs = set(units["design_id"].cast(pl.Int64).drop_nulls().to_list())
        orphan_designs = {did for did in unit_designs if did > 0 and did not in design_ids}
        if orphan_designs:
            errors.append(
                f"sp2_units references unknown design_id(s): {sorted(orphan_designs)[:5]}"
            )

    if unit_type_defs is not None and not unit_type_defs.is_empty():
        checks += 1
        type_ids = set(unit_type_defs["id"].cast(pl.Int64).drop_nulls().to_list())
        if unit_type_chars is not None and not unit_type_chars.is_empty():
            checks += 1
            char_types = set(unit_type_chars["unit_type_id"].cast(pl.Int64).drop_nulls().to_list())
            unknown_char_types = char_types - type_ids
            if unknown_char_types:
                errors.append(
                    f"sp2_unit_type_characteristics references unknown unit_type_id(s): {sorted(unknown_char_types)[:5]}"
                )
        if combat_eff is not None and not combat_eff.is_empty():
            checks += 1
            eff_atk = set(combat_eff["attacker_type_id"].cast(pl.Int64).drop_nulls().to_list())
            eff_tgt = set(combat_eff["target_type_id"].cast(pl.Int64).drop_nulls().to_list())
            unknown_eff = (eff_atk | eff_tgt) - type_ids
            if unknown_eff:
                errors.append(
                    f"sp2_combat_efficiency references unknown unit_type_id(s): {sorted(unknown_eff)[:5]}"
                )
        if production_tbl is not None and not production_tbl.is_empty():
            checks += 1
            prod_types = set(production_tbl["unit_type_id"].cast(pl.Int64).drop_nulls().to_list())
            unknown_prod = prod_types - type_ids
            if unknown_prod:
                errors.append(
                    f"sp2_production_table references unknown unit_type_id(s): {sorted(unknown_prod)[:5]}"
                )

    if selling_units is not None and not selling_units.is_empty() and units is not None and not units.is_empty():
        checks += 1
        unit_ids = set(units["id"].cast(pl.Int64).drop_nulls().to_list()) if "id" in units.columns else set()
        if unit_ids and "unit_id" in selling_units.columns:
            sell_ids = set(selling_units["unit_id"].cast(pl.Int64).drop_nulls().to_list())
            orphan_sells = {uid for uid in sell_ids if uid > 0 and uid not in unit_ids}
            if orphan_sells:
                warnings.append(
                    f"sp2_selling_units references unknown unit_id(s) in source data: {sorted(orphan_sells)[:5]}"
                )

    return ValidationReport(
        is_valid=len(errors) == 0,
        checks_run=checks,
        errors=tuple(errors),
        warnings=tuple(warnings),
    )
