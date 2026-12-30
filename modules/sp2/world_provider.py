"""Production SP2 BYOD world provider (P1).

Builds a validated, deterministic OpenPower GameState from a local SP2 v7 .gss
save and its companion BYOD DATABASE.GDB without depending on test helpers or
writing restricted BYOD data into the repository.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast

import polars as pl
from sp2 import relation_series
from sp2.calendar_dates import decode_date, election_day
from sp2.economic_events import ALL_EVENT_COLUMNS, EVENT_COLUMNS
from sp2.migrations import SP2_SAVE_SCHEMA_VERSION_KEY
from sp2.research_orders import research_record
from sp2.schema import SP2_SAVE_SCHEMA_VERSION
from sp2.systems import annexation
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, market_availability
from sp2.systems.sp2_military_status import STATUS_DEPLOYING, STATUS_READY_TO_DEPLOY
from src.shared.state import GAME_EPOCH, GameState

from sp2_importer import country_save_decoder as country
from sp2_importer import military_save_decoder as military
from sp2_importer import save_importer as saves
from sp2_importer import treaty_save_decoder as treaties
from sp2_importer.bombardment_points import load_bombardment_points
from sp2_importer.combat_data_parser import (
    battle_layout,
    battle_strategies,
    extract_file_from_glm,
    load_combat_efficiency_table,
    parse_unit_type_characteristics,
    parse_unit_type_definitions,
)
from sp2_importer.comparison import require_diplomatic_comparison_inputs
from sp2_importer.gdb_adapter import (
    extract_gdb_tables,
    region_metadata,
    relation_history,
)
from sp2_importer.gst_parser import parse_gst_file
from sp2_importer.market_save_decoder import ProductionMarket, production_market
from sp2_importer.mid_campaign_decoder import (
    SP2CombatArenaRecord,
    SP2ObjectivesAndNukes,
    arenas_to_polars,
    parse_objectives_and_nukes,
    project_mid_campaign_group_orders,
    resolve_launched_nukes_table,
)
from sp2_importer.parsers import (
    ai_aggressiveness,
    parse_common_config,
    parse_server_config,
)
from sp2_importer.region_graph_parser import graph_tables, parse_region_graph
from sp2_importer.unit_activity import unit_activity_full


def _treaty_descriptions(strings: dict[int, str]) -> dict[str, str]:
    # SDK GTreatyDetailsWindow::FillDescription and sp2_constants_str_id.h.
    # The string table order differs from the saved treaty type numbers.
    ids = {
        0: 100643,
        1: 100639,
        2: 100644,
        6: 100652,
        7: 100653,
        8: 100654,
        9: 100655,
        10: 100656,
        11: 100657,
        12: 100659,
        13: 100651,
        14: 100648,
        15: 100650,
        16: 100645,
        17: 100649,
        18: 100646,
        19: 100647,
    }
    return {
        str(kind): text.replace(r"\n", "\n").strip()
        for kind, ident in ids.items()
        if (text := strings.get(ident, "")).strip()
    }


def _country_labels(table: Path, localization: Path) -> dict[str, str]:
    """Resolve native save identities against the same BYOD database as the world."""
    if not table.is_file():
        return {}
    strings = parse_gst_file(localization) if localization.is_file() else {}
    labels = {}
    with table.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream, delimiter="\t"):
            # GSS stores neither localized names nor display codes. IDs can
            # differ from string IDs, and country rows need not be sorted.
            code = (row.get("CODE") or "").strip()
            name = strings.get(int(row.get("NAME_STID") or 0), "").strip()
            if name or code:
                labels[str(int(row["ID"]))] = (
                    f"{name} ({code})" if name and code else name or code
                )
    return labels


def region_areas(path: Path) -> pl.DataFrame | None:
    """Join SDK land classes and economic event inputs by political region ID."""
    if not path.is_file():
        return None
    land = ("ARABLE_LAND", "FOREST_LAND", "PARKS_LAND", "NOT_USED_LAND")
    fields = (*land, "AREA_WATER")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        header = next(csv.reader(stream, delimiter="\t"), [])
        if not {"REGION_ID", *fields}.issubset(header):
            return None
    # SDK sp2_data_access_layer.cpp:578–580. Preserve missing probabilities
    # on legacy imports instead of assigning an arbitrary frequency.
    rates = {col: event for col, event in ALL_EVENT_COLUMNS.items() if col in header}
    if not set(EVENT_COLUMNS).issubset(header):
        rates = {}
    fields = (*fields, *rates)
    rows = pl.read_csv(
        path,
        separator="\t",
        columns=["REGION_ID", *fields],
        schema_overrides={
            "REGION_ID": pl.Int64,
            **dict.fromkeys(fields, pl.Float32),
        },
    )
    area = sum((pl.col(key) for key in land), pl.lit(0.0, pl.Float32))
    return rows.select(
        pl.col("REGION_ID").alias("id"),
        area.alias("area_land"),
        pl.col("AREA_WATER").alias("area_water"),
        (area + pl.col("AREA_WATER")).alias("area_total"),
        *(pl.col(column).alias(event) for column, event in rates.items()),
    )


@lru_cache(maxsize=4)
def load_byod_metadata(
    install_root: Path,
) -> tuple[
    dict[tuple[int, int], float],
    dict[int, tuple[int, int]],
    dict[str, str],
    dict[str, dict[str, int]],
    pl.DataFrame,
    pl.DataFrame | None,
]:
    """Reuse one isolated extraction for history, geography and country labels."""
    root = Path(install_root).resolve()
    gdb_path = root / "MODS" / "SP2" / "data" / "DATABASE.GDB"
    if not gdb_path.is_file():
        raise FileNotFoundError(f"SP2 BYOD database not found at '{gdb_path}'.")

    with TemporaryDirectory(prefix="sp2_byod_") as tmp:
        tmp_dir = Path(tmp)
        extract_gdb_tables(root, gdb_path, tmp_dir)
        rels_tsv = tmp_dir / "RELATIONS.tsv"
        if not rels_tsv.is_file():
            raise ValueError(f"BYOD extraction did not produce '{rels_tsv.name}'.")
        rels = relation_history(rels_tsv, 194)

        region_geo, region_names = region_metadata(tmp_dir / "REGION.tsv")
        labels = _country_labels(
            tmp_dir / "COUNTRY.tsv", gdb_path.with_name("StringTable.english.gst")
        )
        group_names = {}
        for kind in ("LANGUAGE", "RELIGION"):
            table = tmp_dir / f"{kind}.tsv"
            if table.is_file():
                with table.open(encoding="utf-8-sig", newline="") as stream:
                    group_names[kind.lower()] = {
                        row["ID"]: int(row[kind + "_NAME"])
                        for row in csv.DictReader(stream, delimiter="\t")
                    }
        city_meta = pl.read_csv(
            tmp_dir / "CITIES.tsv",
            separator="\t",
            schema_overrides={"LONGITUDE": pl.Float64, "LATITUDE": pl.Float64},
        ).select(
            pl.col("ID").alias("id"),
            pl.col("REGION_ID").alias("region_id"),
            pl.col("NAME_STID").alias("name_stid"),
            pl.col("LONGITUDE").alias("longitude"),
            pl.col("LATITUDE").alias("latitude"),
        )
        if region_names:
            group_names["region"] = region_names
        return (
            rels,
            region_geo,
            labels,
            group_names,
            city_meta,
            region_areas(tmp_dir / "REGION.tsv"),
        )


def _infer_install_root(save_path: Path) -> Path:
    """Infer SP2 installation root from <root>/MODS/SP2/save/<file>.gss."""
    resolved = save_path.resolve()
    if len(resolved.parents) >= 4 and (resolved.parents[3] / "MODS" / "SP2").is_dir():
        return resolved.parents[3]
    raise FileNotFoundError(
        f"Could not infer SP2 installation root from save path '{save_path}'; "
        "pass install_root explicitly."
    )


def load_movement_graph(root: Path) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Restore legacy saves without introducing new border permissions."""
    nodes, routes, _ = _movement_tables(root)
    return nodes, routes


def _movement_tables(root: Path) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    mod = root / "MODS" / "SP2"
    loose = mod / "data" / "map" / "region.graph"
    if loose.is_file():
        graph = parse_region_graph(loose)
    else:
        raw = extract_file_from_glm(mod / "sp2.glm", "./data/map/", "region.graph")
        if not raw:
            nodes, edges = graph_tables(None)
            return nodes, edges, edges.select("source_id", "target_id", "distance")
        with TemporaryDirectory(prefix="sp2_region_graph_") as tmp:
            path = Path(tmp) / "region.graph"
            path.write_bytes(raw)
            graph = parse_region_graph(path)
    nodes, edges = graph_tables(graph)
    water = nodes.filter(pl.col("id") == 0)["node_index"].implode()
    # SDK GUnitMover::FindNavalWaypointAdjacentToRegion uses the shortest
    # outgoing edge across all vertices of a region, keeping the first tie.
    coasts = (
        edges.filter(
            pl.col("target_id").is_in(water),
            pl.col("distance").is_finite(),
            pl.col("distance") >= 0,
        )
        .join(
            nodes.filter(pl.col("id") > 0).select("node_index", "id"),
            left_on="source_id",
            right_on="node_index",
            maintain_order="left",
        )
        .sort("distance", maintain_order=True)
        .group_by("id")
        .agg(pl.col("target_id").first().alias("coastal_node"))
    )
    nodes = nodes.join(coasts, on="id", how="left", maintain_order="left")
    # A deployment site is not a bidirectional route. Preserve every authored
    # shore link separately so fleets and land adjacency never cross domains.
    shore = pl.col("source_id").is_in(water) != pl.col("target_id").is_in(water)
    return (
        nodes,
        edges.filter(~shore),
        edges.filter(shore).select("source_id", "target_id", "distance"),
    )


def _unit_orders(
    raw: bytes,
    day: float,
    countries: int,
    groups: pl.DataFrame,
    units: pl.DataFrame,
) -> tuple[
    ProductionMarket,
    pl.DataFrame,
    pl.DataFrame,
    tuple[int, ...],
    tuple[SP2CombatArenaRecord, ...],
]:
    reserves = groups.filter(pl.col("status") == STATUS_READY_TO_DEPLOY).select(
        "group_id", "owner_id"
    )
    stocks = units.join(reserves, on=["group_id", "owner_id"], how="semi")
    market = production_market(raw, day, countries, stocks["unit_id"])
    activity = unit_activity_full(
        raw,
        end=market.producer_offset,
        day=day,
        countries=countries,
        reserves=reserves,
        deploying=groups.filter(pl.col("status") == STATUS_DEPLOYING),
        available=stocks.join(market.listings, on="unit_id", how="anti"),
    )
    if activity.deadlines:
        groups = groups.with_columns(
            deploy_due_day=pl.col("group_id").replace_strict(
                activity.deadlines, default=0.0, return_dtype=pl.Float64
            ),
        )
    return (
        market,
        groups,
        activity.training,
        activity.bombarding_groups,
        activity.arenas,
    )


def _validate_military_metadata(
    definitions: Sequence[Mapping[str, object]],
    production: Sequence[Mapping[str, object]],
) -> None:
    expected = list(range(1, 21))
    def_ids = sorted(int(str(row["id"])) for row in definitions)
    prod_ids = sorted(int(str(row["unit_type_id"])) for row in production)
    invalid_def = any(
        int(str(row["hp"])) <= 0 or int(str(row["category"])) not in range(5)
        for row in definitions
    )
    if def_ids != expected or prod_ids != expected or invalid_def:
        raise ValueError("Incomplete SP2 military production metadata")


def _build_territories_frame(
    regions: Sequence[saves.SP2RegionSaveRecord],
    areas: pl.DataFrame | None,
    region_geo: dict[int, tuple[int, int]],
    *,
    require_geography: bool,
) -> pl.DataFrame:
    territories_df = saves.regions_to_polars(list(regions)).filter(
        pl.col("country_id") > 0
    )
    if areas is not None:
        territories_df = territories_df.join(areas, on="id", how="left", validate="1:1")
    if not region_geo:
        return territories_df
    rids = cast(list[int], territories_df["id"].cast(pl.Int64).to_list())
    missing = set(rids).difference(region_geo)
    if require_geography and missing:
        raise ValueError(f"Missing GDB geography for REGION_ID {min(missing)}")
    return territories_df.with_columns(
        [
            pl.Series(
                "continent_id",
                [region_geo.get(rid, (0, 0))[0] for rid in rids],
                dtype=pl.Int64,
            ),
            pl.Series(
                "geo_group_id",
                [region_geo.get(rid, (0, 0))[1] for rid in rids],
                dtype=pl.Int64,
            ),
        ]
    )


def _build_countries_frame(
    countries: Sequence[country.SP2CountrySaveRecord],
    section: treaties.SP2TreatySection,
    epoch: datetime | None,
) -> pl.DataFrame:
    if len(section.capital_ids) != len(countries) + 1:
        raise ValueError(
            f"Invalid SP2 capital vector length {len(section.capital_ids)}"
        )
    return country.countries_to_polars(list(countries)).with_columns(
        pl.Series(
            "mili_manpower_available",
            [c.mili_manpower_available for c in countries],
            dtype=pl.Int64,
        ),
        pl.Series(
            "next_election_day",
            [
                election_day(c.next_election, GAME_EPOCH)
                if epoch == GAME_EPOCH and c.gvt_type in (8, 9)
                else None
                for c in countries
            ],
            dtype=pl.Float64,
        ),
        pl.Series(
            "capital_id",
            [section.capital_ids[c.country_id] for c in countries],
            dtype=pl.Int64,
        ),
        *(
            pl.Series(
                k,
                [list(cast(Sequence[object], getattr(c, k))) for c in countries],
                dtype=pl.List(pl.Boolean if k == "internal_laws" else pl.Int64),
            )
            for k in (
                "internal_laws",
                "language_populations",
                "religion_populations",
                "official_language_ids",
                "official_religion_ids",
                "religion_ids",
                "language_ids",
                "illegal_language_ids",
                "illegal_religion_ids",
            )
        ),
    )


def _apply_localization_and_battle_assets(
    state: GameState,
    data: Path,
    root: Path,
    definitions: Sequence[Mapping[str, object]],
    countries_df: pl.DataFrame,
    cities_df: pl.DataFrame,
    group_names: Mapping[str, Mapping[str, int]],
) -> None:
    localization = root / "MODS" / "SP2" / "data" / "StringTable.english.gst"
    strings = parse_gst_file(localization) if localization.is_file() else {}
    battle_config = data / "Combat_Overview/BattleOverview.xml"
    strategies = battle_strategies(battle_config, strings)
    layout = battle_layout(battle_config)
    if layout:
        state.tables["sp2_battle_layout"] = pl.DataFrame(layout)
        state.globals["sp2_unit_type_labels"] = {
            str(row["id"]): strings[int(str(row["name_stid"]))]
            for row in definitions
            if strings.get(int(str(row["name_stid"])))
        }
    if strategies:
        state.tables["sp2_battle_strategies"] = pl.DataFrame(
            strategies,
            schema_overrides={"attack": pl.List(pl.Int64), "defend": pl.List(pl.Int64)},
        )
    if not localization.is_file():
        return
    state.globals["sp2_treaty_descriptions"] = _treaty_descriptions(strings)
    # Client/Source/sp2_background_earth.cpp:393–419, 3977–4006.
    state.globals["sp2_resource_labels"] = {
        key: strings[stid]
        for stid, key in enumerate(SP2_RESOURCE_PREFIXES, start=100359)
        if strings.get(stid)
    }
    state.globals["sp2_resource_map_labels"] = {
        key: strings[stid]
        for key, stid in (("menu", 101136), ("legend", 101477))
        if strings.get(stid)
    }
    state.tables["sp2_cities"] = cities_df.with_columns(
        pl.Series(
            "name",
            [
                strings.get(i, "")
                for i in cast(list[int], cities_df["name_stid"].to_list())
            ],
        )
    )
    state.globals["sp2_climate_labels"] = {
        str(key): strings[key]
        for key in sorted(
            set(cast(list[int], countries_df["climate_stid"].drop_nulls().to_list()))
        )
        if strings.get(key)
    }
    for kind, ids in group_names.items():
        state.globals[f"sp2_{kind}_labels"] = {
            key: strings[stid] for key, stid in ids.items() if strings.get(stid)
        }
    state.globals["sp2_party_labels"] = {
        str(key): strings[key]
        for key in sorted(
            set(cast(list[int], state.tables["sp2_parties"]["name_id"].to_list()))
        )
        if strings.get(key)
    }


def _apply_mid_campaign_overlays(
    state: GameState,
    wars: military.SP2WarSection,
    epoch: datetime | None,
    groups: Sequence[military.SP2UnitGroupSemantic],
    bombarding_groups: Sequence[int],
    game_time_days: float,
    obj_nukes: SP2ObjectivesAndNukes,
    arenas: Sequence[SP2CombatArenaRecord],
    pending_treaty_events: Sequence[tuple[int, int]],
    server_cfg: Mapping[str, object],
) -> None:
    """Attach active wartime/mid-campaign tables without altering peaceful Day-0 schemas."""
    if wars.wars:
        state.tables["sp2_wars"] = military.wars_to_polars(wars.wars, epoch)
        participants = sorted(
            {
                cid
                for war in wars.wars
                for cid in (*war.attacking_side, *war.defending_side)
            }
        )
        countries = state.tables["sp2_countries"]
        state.tables["sp2_countries"] = countries.with_columns(
            pl.col("id").is_in(participants).alias("is_at_war")
        )
    state.tables["sp2_unit_groups"] = project_mid_campaign_group_orders(
        state.tables["sp2_unit_groups"],
        state.tables.get("sp2_territories"),
        groups,
        bombarding_groups,
        game_time_days,
    )
    if obj_nukes.first_nuker_country_id > 0:
        state.globals["sp2_first_nuker"] = obj_nukes.first_nuker_country_id
    if obj_nukes.launched_nukes:
        state.tables["sp2_launched_nukes"] = resolve_launched_nukes_table(
            obj_nukes.launched_nukes,
            state.tables.get("sp2_regions"),
            state.tables.get("sp2_territories"),
        )
    if arenas:
        arenas_df, positions_df = arenas_to_polars(arenas)
        state.tables["sp2_combat_arenas"] = arenas_df
        state.tables["sp2_arena_unit_positions"] = positions_df
    if pending_treaty_events:
        state.globals["sp2_pending_treaty_events"] = [
            {"country_id": cid, "treaty_id": tid} for cid, tid in pending_treaty_events
        ]
    if server_cfg:
        state.globals["sp2_server_config"] = dict(server_cfg)


def build_sp2_world(
    save_path: Path | str,
    install_root: Path | str | None = None,
    *,
    require_geography: bool = True,
) -> GameState:
    """Load, assemble, and validate a full SP2 GameState from local BYOD assets."""
    source = Path(save_path)
    if not source.is_file():
        raise FileNotFoundError(
            f"SP2 save file not found: '{source}'. "
            "Save a paused game as usa_day0 in SuperPower 2 or set "
            "OPENPOWER_SP2_SAVE to an existing v7 .gss file."
        )

    raw = source.read_bytes()
    if len(raw) < 256:
        raise ValueError(f"SP2 save file '{source}' is truncated ({len(raw)} bytes).")

    root = (
        Path(install_root) if install_root is not None else _infer_install_root(source)
    )
    modifiers, region_geo, labels, group_names, city_meta, areas = load_byod_metadata(
        root
    )

    data = root / "MODS" / "SP2" / "data"
    definitions = parse_unit_type_definitions(
        data / "military/unit_types.xml", strict=True
    )
    config = parse_common_config(data / "config/common.xml", strict_production=True)
    production = cast(list[dict[str, object]], config["production_table"])
    _validate_military_metadata(definitions, production)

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
    claims, annexations_end = military.parse_annexations_with_offset(
        raw, wars.end_offset, len(countries), len(regions)
    )
    obj_nukes = parse_objectives_and_nukes(raw, annexations_end)
    server_cfg = parse_server_config(data.parent / "sp2_cfg_server.xml")
    starting_year = int(cast(int, server_cfg.get("starting_year", 2001)))

    # GSS supplies live populations and capitals. Static coordinates and
    # string IDs come from the companion DB and must be joined by city ID.
    cities_df = (
        pl.DataFrame([asdict(c) for c in cities])
        .join(
            city_meta,
            left_on="city_id",
            right_on="id",
            how="left",
            validate="1:1",
            maintain_order="left",
        )
        .with_columns(pl.col("city_id").alias("id"))
    )
    if cities_df["region_id"].null_count():
        raise ValueError("Missing region for saved city")
    cells = [asdict(cell) for c in countries for cell in c.covert_cells]
    epoch = decode_date(header.dal_zero_date)
    # Only schedule elections against a known epoch compatible with this world's clock.
    countries_df = _build_countries_frame(countries, section, epoch)
    territories_df = _build_territories_frame(
        regions, areas, region_geo, require_geography=require_geography
    )

    regions_geo_df, route_edges, shore_links = _movement_tables(root)

    pairs = treaties.relations_to_polars(section)
    relations_df = pairs.with_columns(
        pl.Series(
            "history_modifier",
            [modifiers[a, b] for a, b in pairs.select("country_a", "country_b").rows()],
        )
    )

    groups_df = military.unit_groups_to_polars(groups)
    units_df = military.units_to_polars(units, designs, definitions)
    market, groups_df, training, bombarding_groups, arenas = _unit_orders(
        raw, header.game_time_days, len(countries), groups_df, units_df
    )
    scalars = cast(dict[str, float], config["scalars"])
    designs_df = military.unit_designs_to_polars(
        designs, infantry_value=float(scalars["infantry_value"])
    )
    if not market.requests["design_id"].is_in(designs_df["design_id"].implode()).all():
        raise ValueError("Unknown design in saved production queue")
    state = GameState(
        tables={
            "sp2_regions": regions_geo_df,
            "sp2_region_adjacency": route_edges,
            "sp2_shore_links": shore_links,
            "sp2_bombardment_points": load_bombardment_points(
                data.parent, len(regions)
            ),
            "sp2_world_meta": pl.DataFrame(
                {"id": ["sp2_world"], "starting_year": [starting_year]}
            ),
            "sp2_countries": countries_df,
            "sp2_country_research": pl.DataFrame(
                [
                    research_record(c.country_id, c.research)
                    for c in countries
                    if c.research
                ]
            ),
            "sp2_territories": territories_df,
            "sp2_country_resources": country.market_resources_to_polars(
                countries, SP2_RESOURCE_PREFIXES
            ),
            "sp2_parties": country.parties_to_polars(countries),
            "sp2_missiles": country.missiles_to_polars(countries),
            "sp2_cities": cities_df,
            "sp2_covert_cells": pl.DataFrame(cells)
            .rename({"actual_state": "actual_status"})
            .with_columns(pl.col("experience_level").cast(pl.Int64).alias("training")),
            "sp2_common_config": pl.DataFrame([config["scalars"]]),
            "sp2_research_config": pl.DataFrame(config["research_days"]),
            "sp2_unit_groups": groups_df,
            "sp2_units": units_df,
            "sp2_selling_units": market.listings,
            "sp2_unit_designs": designs_df,
            "sp2_unit_type_defs": pl.DataFrame(definitions),
            "sp2_unit_type_characteristics": pl.DataFrame(
                parse_unit_type_characteristics(
                    data / "military/types_characteristics.xml", strict=True
                )
            ),
            "sp2_combat_efficiency": pl.DataFrame(
                load_combat_efficiency_table(data.parent, strict=True)
            ),
            "sp2_production_table": pl.DataFrame(production),
            "sp2_treaties": treaties.treaties_to_polars(section, include_costs=True),
            "sp2_relations": relations_df,
            relation_series.TABLE: relation_series.imported(
                pairs, section.relation_samples, section.next_relation_history_time, n
            ),
        }
    )

    # The save already includes the purchase and enrollment debits.
    if not market.requests.is_empty():
        state.tables["sp2_production_queue"] = market.requests
    if not training.is_empty():
        state.tables["sp2_training_queue"] = training
    state.globals["sp2_production_last_id"] = market.next_id - 1
    state.globals["sp2_production_remaining"] = market.remaining
    _validate_imported_missiles(state)
    validate_sp2_world(state, require_geography=require_geography)

    if claims:
        state.tables[annexation.TABLE] = annexation.imported_claims(
            territories_df, claims
        )
    _apply_mid_campaign_overlays(
        state,
        wars,
        epoch,
        groups,
        bombarding_groups,
        header.game_time_days,
        obj_nukes,
        arenas,
        section.pending_treaty_events,
        server_cfg,
    )
    # Copy cached metadata so worlds never share mutable snapshot data.
    state.globals["sp2_country_labels"] = dict(labels)
    state.globals["sp2_ai_aggressiveness"] = ai_aggressiveness(
        data.parent / "sp2_cfg_client.xml"
    )
    _apply_localization_and_battle_assets(
        state, data, root, definitions, countries_df, cities_df, group_names
    )
    state.globals["sp2_relation_epoch"] = header.game_time_days
    state.globals["sp2_politics_epoch"] = header.game_time_days
    state.globals["sp2_history_due"] = section.next_relation_history_time
    state.time.total_minutes = round(header.game_time_days * 1440)
    # Paused commands can set deadlines before the clock system runs once.
    opening_day = state.time.total_minutes / 1440.0
    state.globals["sp2_game_time_days"] = opening_day
    state.globals["sp2_military_epoch"] = opening_day
    state.globals["sp2_covert_epoch"] = opening_day
    state.globals["sp2_unit_quantity_basis"] = "aggregate_hp_v7"
    # Earlier checkpoints omitted v7 listings. Their idle reserves cannot be
    # distinguished from equipment that the original owner offered for sale.
    state.globals["sp2_reserve_market_imported"] = True
    state.globals[SP2_SAVE_SCHEMA_VERSION_KEY] = SP2_SAVE_SCHEMA_VERSION
    state.globals["sp2_import_cursor"] = country.scheduler_checkpoint(raw, countries_df)
    state.globals["reference_wars"] = wars.active_war_count
    state.globals["sp2_market_availability"] = market_availability(
        state.tables["sp2_country_resources"],
        countries_df.filter(pl.col("activated"))["id"],
    )
    return state


def _validate_imported_missiles(state: GameState) -> None:
    """Cross-check the two v7 lists against independently decoded design and unit IDs."""
    roster = state.tables["sp2_missiles"]
    if roster.is_empty():
        return
    designs = state.tables["sp2_unit_designs"].select("design_id", "unit_type_id")
    expected = pl.when(pl.col("from_sub")).then(18).otherwise(20)
    linked = roster.join(designs, on="design_id", how="left", validate="m:1")
    if not linked.select(
        (pl.col("unit_type_id") == expected).fill_null(False).all()
    ).item():
        raise ValueError("Invalid SP2 world: unknown or inconsistent missile design")
    carriers = state.tables["sp2_units"].select(
        pl.col("unit_id").alias("sub_id"),
        pl.col("owner_id").alias("country_id"),
        "design_id",
    )
    orphaned = roster.filter(pl.col("from_sub")).join(
        carriers, on=["sub_id", "country_id", "design_id"], how="anti"
    )
    if not orphaned.is_empty():
        raise ValueError("Invalid SP2 world: inconsistent missile carrier")


def validate_sp2_world(state: GameState, *, require_geography: bool = True) -> None:
    """Validate required tables, unique IDs, finite fiscal values, and diplomatic inputs."""
    countries = state.tables.get("sp2_countries")
    if countries is None or countries.is_empty() or "id" not in countries.columns:
        raise ValueError("Invalid SP2 world: missing or empty sp2_countries.")
    if (
        countries["id"].null_count() > 0
        or countries["id"].n_unique() != countries.height
    ):
        raise ValueError(
            "Invalid SP2 world: sp2_countries IDs must be unique and non-null."
        )
    if (
        "available_money" in countries.columns
        and not countries["available_money"].is_finite().all()
    ):
        raise ValueError(
            "Invalid SP2 world: non-finite available_money in sp2_countries."
        )

    require_diplomatic_comparison_inputs(
        state.tables.get("sp2_relations"),
        territories=state.tables.get("sp2_territories"),
        require_geography=require_geography,
    )
