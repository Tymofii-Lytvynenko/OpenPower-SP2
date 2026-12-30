"""Abstract mission effects from SDK 1.5.7 sp2_data_control_layer.cpp:4509-4543, 6513-6670."""

from collections.abc import Mapping
from math import floor, isfinite

import polars as pl
from sp2.country_indicators import country_flag, production_modifiers
from sp2.research_orders import BRANCHES, METRICS, allocation_keys
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, market_shares
from src.shared.state import GameState

Tables = Mapping[str, pl.DataFrame]
MISSION_SABOTAGE = 0
MISSION_ESPIONAGE = 3

CIVILIAN = 0
MILITARY = 1
ESPIONAGE_RESOURCE_PCT = 0.02
SABOTAGE_RESOURCE_PCT = 0.01


def _research(
    tables: Tables, owner: int, target: int, specific: int
) -> tuple[pl.DataFrame, str, list[str], dict[int, dict[str, float]]] | None:
    table = tables.get("sp2_country_research")
    if table is None or not 1 <= specific <= 4 or "id" not in table:
        return None
    branch = BRANCHES[specific - 1]
    keys = ["max_" + branch + "_" + metric.lower() for metric in METRICS]
    if not all(k in table and table.schema[k].is_float() for k in keys):
        return None
    rows = table.filter(pl.col("id").is_in([owner, target]))
    if rows.height != len({owner, target}) or rows["id"].n_unique() != rows.height:
        return None
    data = {row["id"]: row for row in rows.iter_rows(named=True)}
    if any(
        data[c][k] is None or not isfinite(data[c][k]) or data[c][k] < 0
        for c in data
        for k in keys
    ):
        return None
    return table, branch, keys, data


def _gains(branch: str, source: dict[str, float], target: dict[str, float]) -> dict[str, float]:
    keys = (k.replace("expense_", "max_", 1) for k in allocation_keys(branch))
    return {
        key: float(floor(source[key]) + 1) for key in keys
        if floor(target[key]) > floor(source[key])
    }


def research_gap(tables: Tables, owner: int, target: int) -> bool:
    """An unspecified branch may draw any of the four records at resolution."""
    behind = False
    for specific in range(1, len(BRANCHES) + 1):
        research = _research(tables, owner, target, specific)
        if research is None:
            return False
        _, branch, _, values = research
        if _gains(branch, values[owner], values[target]):
            behind = True
    return behind


def _economic(
    tables: Tables, owner: int, target: int, mission: int, specific: int
) -> (
    tuple[pl.DataFrame, pl.DataFrame, str, int, dict[int, float], float, pl.Series]
    | None
):
    countries = tables.get("sp2_countries")
    ledger = tables.get("sp2_country_resources")
    regions = tables.get("sp2_territories")
    if (
        not 0 <= specific < len(SP2_RESOURCE_PREFIXES)
        or countries is None
        or ledger is None
        or regions is None
    ):
        return None
    output = SP2_RESOURCE_PREFIXES[specific] + "_export_desired"
    affected = owner if mission == MISSION_ESPIONAGE else target
    if (
        not {"id", "activated", "production_factor"}.issubset(countries.columns)
        or not {"id", output}.issubset(ledger.columns)
        or not ledger.schema[output].is_float()
        or not {
            "id",
            "country_id",
            "military_owner_id",
            "resource_production",
        }.issubset(regions.columns)
        or regions.schema["resource_production"] != pl.List(pl.Float64)
    ):
        return None
    relevant = ledger.filter(pl.col("id").is_in([owner, target]))
    if (
        relevant.height != len({owner, target})
        or relevant["id"].n_unique() != relevant.height
    ):
        return None
    values = dict(relevant.select("id", output).iter_rows())
    if any(v is None or not isfinite(v) or v < 0 for v in values.values()):
        return None
    selected = regions.filter(pl.col("country_id") == affected)
    if (
        selected.is_empty()
        or selected["id"].null_count()
        or selected["id"].n_unique() != selected.height
        or selected["military_owner_id"].null_count()
    ):
        return None
    raw = pl.col("resource_production")
    valid = (raw.list.len() == len(SP2_RESOURCE_PREFIXES)) & raw.list.eval(
        (pl.element().is_finite() & (pl.element() >= 0)).fill_null(False)
    ).list.all()
    if not selected.select(valid.fill_null(False).all()).item():
        return None
    factors = production_modifiers(countries).filter(pl.col("id") == affected)
    factor = factors["_factor"].item() if factors.height == 1 else None
    if factor is None or not isfinite(factor) or factor < 0:
        return None
    active = countries.filter(country_flag(countries, "activated"))["id"]
    if (
        active.is_empty()
        or affected not in active.to_list()
        or selected.filter(pl.col("military_owner_id") == affected).is_empty()
    ):
        return None
    return ledger, regions, output, affected, values, factor, active


def effect_blocker(
    tables: Tables, owner: int, target: int, mission: int, sector: int, specific: int
) -> str | None:
    if mission not in (MISSION_SABOTAGE, MISSION_ESPIONAGE) or sector not in (
        CIVILIAN,
        MILITARY,
    ):
        return "Invalid mission effect"
    if sector == CIVILIAN:
        economy = _economic(tables, owner, target, mission, specific)
        if economy is None or market_shares(economy[0], economy[-1]) is None:
            return "Incomplete world production"
        return None
    result = _research(tables, owner, target, specific)
    return None if result is not None else "Incomplete mission effect data"


def apply_effect(
    state: GameState,
    owner: int,
    target: int,
    mission: int,
    sector: int,
    specific: int,
    multiplier: float,
) -> str | None:
    if mission not in (MISSION_SABOTAGE, MISSION_ESPIONAGE) or sector not in (
        CIVILIAN,
        MILITARY,
    ):
        return "Invalid mission effect"
    if not isfinite(multiplier) or multiplier < 0:
        return "Invalid mission multiplier"
    if sector == MILITARY:
        research = _research(state.tables, owner, target, specific)
        if research is None:
            return "Incomplete mission effect data"
        table, branch, keys, data = research
        changed = {}
        if mission == MISSION_ESPIONAGE:
            changed = _gains(branch, data[owner], data[target])
            affected = owner
        else:
            key = max(keys, key=lambda k: data[target][k])
            value = data[target][key]
            cap = {0.25: 0.25, 1.0: 0.5, 2.0: 1.0}.get(multiplier)
            if cap is None:
                return "Invalid mission multiplier"
            changed[key] = value - min(value - floor(value), cap)
            affected = target
        updated = table.with_columns(
            [
                pl.when(pl.col("id") == affected)
                .then(pl.lit(value))
                .otherwise(pl.col(key))
                .cast(table.schema[key])
                .alias(key)
                for key, value in changed.items()
            ]
        )
        state.update_table("sp2_country_research", updated)
        return None
    economy = _economic(state.tables, owner, target, mission, specific)
    if economy is None:
        return "Incomplete mission effect data"
    ledger, regions, output, affected, values, factor, active = economy
    national = values[affected]
    if national <= 0:
        return None
    amount = (
        values[target]
        * (
            ESPIONAGE_RESOURCE_PCT
            if mission == MISSION_ESPIONAGE
            else SABOTAGE_RESOURCE_PCT
        )
        * multiplier
    )
    raw = pl.col("resource_production")
    old = raw.list.get(specific, null_on_oob=True)
    delta = old / national * amount
    volume = (
        old + delta
        if mission == MISSION_ESPIONAGE
        else (old - delta).clip(lower_bound=1.0)
    )
    expanded = pl.concat_list(
        raw.list.slice(0, specific), volume, raw.list.slice(specific + 1)
    )
    updated_regions = regions.with_columns(
        pl.when(pl.col("country_id") == affected)
        .then(expanded)
        .otherwise(raw)
        .alias("resource_production")
    )
    held = updated_regions.filter(
        (pl.col("country_id") == affected) & (pl.col("military_owner_id") == affected)
    ).sort("id")
    total = held["resource_production"].list.get(specific).cum_sum()[-1] * factor
    if not isfinite(total):
        return "Invalid production total"
    updated_ledger = ledger.with_columns(
        pl.when(pl.col("id") == affected)
        .then(pl.lit(total))
        .otherwise(pl.col(output))
        .cast(ledger.schema[output])
        .alias(output)
    )
    updated_ledger = market_shares(updated_ledger, active)
    if updated_ledger is None:
        return "Incomplete world production"
    state.update_table("sp2_territories", updated_regions)
    state.update_table("sp2_country_resources", updated_ledger)
    return None
