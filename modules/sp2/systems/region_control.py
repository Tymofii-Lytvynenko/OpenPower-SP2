"""Military control changes, SDK 1.5.7 sp2_data_control_layer.cpp:200–291,359–421."""

from collections.abc import Mapping, Sequence
from itertools import zip_longest
from math import asin, sqrt
from typing import cast

import polars as pl
from sp2.capital_location import REGION_CAPITAL, capital_position
from sp2.conquest import evaluate_conquests
from sp2.country_indicators import (
    apply_regional_totals,
    country_flag,
    production_modifiers,
    regional_totals,
    synchronize_output,
)
from sp2.political_news import publish_relocations
from sp2.regional_economy import controlled_supply
from sp2.regional_population import update_groups
from sp2.resource_demand import refresh_demand
from sp2.systems.land_routes import haversine, position
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES, market_shares
from sp2.systems.sp2_military_status import can_participate
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_war_pairs
from sp2.treasury import refresh_income_tax
from src.shared.state import GameState

LIBERATION_UNAVAILABLE = "Regions no longer available for liberation"
_COHORTS = ("population_15", "population_15_65", "population_65")


def occupied(tables: Mapping[str, pl.DataFrame], holder: int, owner: int) -> list[int]:
    regions = tables.get("sp2_territories")
    if (
        not holder
        or not owner
        or holder == owner
        or regions is None
        or not {"id", "country_id", "military_owner_id"} <= set(regions.columns)
    ):
        return []
    ids = regions.filter(
        (pl.col("country_id") == owner) & (pl.col("military_owner_id") == holder)
    )["id"]
    if ids.null_count() or ids.n_unique() != len(ids) or (ids <= 0).any():
        return []
    return sorted(ids)


def contested(tables: Mapping[str, pl.DataFrame], ids: list[int]) -> bool:
    arenas = tables.get("sp2_combat_arenas")
    if arenas is None or arenas.is_empty():
        return False
    return (
        not {"region_id", "is_active"} <= set(arenas.columns)
        or not arenas.filter(
            pl.col("is_active").fill_null(True) & pl.col("region_id").is_in(ids)
        ).is_empty()
    )


def field_presence(
    state: GameState, rows: list[dict], regions: set[int]
) -> dict[int, list[dict]]:
    """Index deployed groups with surviving units, in stable group ID order."""
    present: dict[int, list[dict]] = {}
    candidates = [g for g in rows if g["region_id"] in regions and can_participate(g)]
    if not candidates:
        return present
    units = state.tables.get("sp2_units")
    if units is not None:
        live = units.filter(pl.col("qty") > 0)
        if "owner_id" in units:
            roster = set(live.select("group_id", "owner_id").iter_rows())
            candidates = [
                g for g in candidates if (g["group_id"], g["owner_id"]) in roster
            ]
        else:
            ids = set(live["group_id"])
            candidates = [g for g in candidates if g["group_id"] in ids]
    for group in sorted(candidates, key=lambda g: g["group_id"]):
        present.setdefault(group["region_id"], []).append(group)
    return present


def settle_field_control(
    state: GameState,
    present: dict[int, list[dict]],
    claims: dict[int, int],
    departed: set[int],
) -> None:
    """SDK sp2_data_control_layer.cpp:142–197. Presence and hostility decide possession."""
    regions = state.tables.get("sp2_territories")
    if (
        regions is None
        or "military_owner_id" not in regions
        or not (claims or departed)
    ):
        return
    wars = active_war_pairs(state.tables.get("sp2_wars"))
    changes = []
    touched = regions.filter(pl.col("id").is_in(sorted(claims.keys() | departed)))
    for rid, owner, holder in (
        touched.sort("id").select("id", "country_id", "military_owner_id").iter_rows()
    ):
        if not rid or not holder or not owner or not present.get(rid):
            continue
        candidate = claims.get(rid, owner)
        if candidate == holder or contested(state.tables, [rid]):
            continue
        occupants = {g["owner_id"] for g in present[rid]}
        if any((candidate, other) in wars for other in occupants):
            continue
        if candidate in occupants and (candidate, owner) in wars:
            changes.append((rid, candidate))
        elif (candidate, holder) in wars and holder != owner:
            changes.append((rid, owner))
    if changes:
        change_control(state, changes)


def settle_battle_control(state: GameState, finished: list[dict]) -> None:
    """Resolve control separately from the identity of the winning principal."""
    regions = {
        a["region_id"]
        for a in finished
        if a["winner_country_id"] and a["region_id"] > 0
    }
    if not regions:
        return
    groups = state.tables["sp2_unit_groups"].to_dicts()
    present = field_presence(state, groups, regions)
    claims = {}
    for arena in finished:
        rid, winner = arena["region_id"], arena["winner_country_id"]
        if not winner or rid not in present:
            continue
        side = "attacker" if winner == arena["attacker_country_id"] else "defender"
        winning = set(arena.get(side + "_countries") or [winner])
        # Withdrawn formations retain the regional coordinate until their next
        # route, but no longer contest the battle they have just left.
        former = set(arena.get("attacker_participants") or ()) | set(
            arena.get("defender_participants") or ()
        )
        withdrawn = former - winning
        present[rid] = [g for g in present[rid] if g["owner_id"] not in withdrawn]
        # SDK sp2_military_event_handler.cpp:46–65 iterates an ordered set.
        # The comparison threshold stays zero, so the last positive group wins.
        survivors = [g["owner_id"] for g in present[rid] if g["owner_id"] in winning]
        if survivors:
            claims[rid] = survivors[-1]
    if "sp2_wars" not in state.tables and "sp2_world_meta" not in state.tables:
        # Standalone tactical scenarios can have an arena without diplomacy.
        captures = [
            (a["region_id"], a["winner_country_id"])
            for a in finished
            if a["region_id"] in claims
            and a["winner_country_id"] == a["attacker_country_id"]
        ]
        territories = state.tables.get("sp2_territories")
        if captures and territories is not None and "military_owner_id" in territories:
            change_control(state, captures)
        return
    settle_field_control(state, present, claims, set())


def _capital_origin(
    state: GameState, cities: pl.DataFrame, region: int, capital: int
) -> tuple[bool, tuple[float, float] | None]:
    if capital & REGION_CAPITAL:
        if capital != REGION_CAPITAL | region:
            return False, None
        return True, capital_position(state.tables, capital)
    previous = cities.filter(
        (pl.col("id") == capital) & (pl.col("region_id") == region)
    )
    if previous.is_empty():
        return False, None
    return True, position(previous.row(0, named=True))


def _best_capital_target(
    state: GameState,
    cities: pl.DataFrame,
    held: list[int],
    origin: tuple[float, float],
) -> int:
    def score(row: dict) -> float:
        point = position(row)
        if point is None:
            raise ValueError("Missing candidate location")
        # The common Earth radius and city weight cancel within each ranking.
        distance = asin(sqrt(min(1.0, haversine(origin, point))))
        return row.get("population", 1) / sqrt(distance) if distance else float("inf")

    candidates = cities.filter(pl.col("region_id").is_in(held)).sort(
        "region_id", maintain_order=True
    )
    if candidates.height:
        return max(reversed(candidates.to_dicts()), key=score)["id"]
    graph = state.tables.get("sp2_regions")
    if graph is None:
        raise ValueError("Missing capital region graph")
    nodes = graph.filter(pl.col("id").is_in(held))
    if "node_index" in nodes:
        nodes = nodes.sort("node_index")
    nodes = nodes.unique("id", keep="first").sort("id")
    return REGION_CAPITAL | max(reversed(nodes.to_dicts()), key=score)["id"]


def capital_after_control(
    state: GameState,
    owner: int,
    region: int,
    held: list[int],
    capital: int,
    regained: bool,
) -> int:
    cities = state.tables["sp2_cities"]
    if regained:
        if capital != REGION_CAPITAL:
            return capital
        local = cities.filter(pl.col("region_id") == region)
        if local.is_empty():
            return REGION_CAPITAL | region
        return cast(
            list[int], local.sort("population", maintain_order=True)["id"].to_list()
        )[-1]

    moved, origin = _capital_origin(state, cities, region, capital)
    if not moved:
        return capital
    if not held:
        return REGION_CAPITAL
    if origin is None:
        raise ValueError(f"Missing capital location for {owner}")
    return _best_capital_target(state, cities, held, origin)


def resources_after_control(
    ledger: pl.DataFrame,
    regions: pl.DataFrame,
    countries: pl.DataFrame,
    adjustments: dict[int, list[float]],
) -> pl.DataFrame:
    # Control can change several times in one tick. Preserve each REAL32
    # multiplier in order, without applying growth or posting trade flows.
    selected = pl.col("id").is_in(sorted(adjustments))
    local = regions.filter(pl.col("country_id").is_in(sorted(adjustments))).sort("id")
    raw = pl.col("resource_production")
    valid = (
        (raw.list.len() == len(SP2_RESOURCE_PREFIXES))
        & raw.list.eval(pl.element().is_finite().fill_null(False)).list.all()
        & pl.col("military_owner_id").is_not_null()
    )
    if not local.select(valid.fill_null(False).all()).item():
        raise ValueError("Incomplete regional production")
    supply = controlled_supply(
        local.join(production_modifiers(countries), left_on="country_id", right_on="id")
    )
    if supply.height != len(adjustments):
        raise ValueError("Missing production factors")
    work = ledger.filter(selected).join(supply, on="id", validate="1:1")
    if work.height != supply.height:
        raise ValueError("Missing trade orders")
    work = refresh_demand(work, countries)
    steps = [
        pl.col("id").replace_strict(
            dict(zip(adjustments, factors, strict=True)), return_dtype=pl.Float64
        )
        for factors in zip_longest(*adjustments.values(), fillvalue=1.0)
    ]
    updates = []
    for prefix in SP2_RESOURCE_PREFIXES:
        output = pl.col(prefix + "_live")
        balance = output - pl.col(prefix + "_import_desired")
        manual = pl.col(prefix + "_gvt_ctrl") & ~pl.col(prefix + "_meet_consumption")
        updates.append(output.alias(prefix + "_export_desired"))
        for suffix, amount in (("_import_order", -balance), ("_export_order", balance)):
            key = prefix + suffix
            order = pl.col(key)
            for multiplier in steps:
                order = order * multiplier
            updates.append(
                pl.when(manual)
                .then(order)
                .otherwise(amount.clip(lower_bound=0.0))
                .alias(key)
            )
    work = work.with_columns(updates).select(ledger.columns)
    active = countries.filter(country_flag(countries, "activated", missing=True))["id"]
    result = market_shares(ledger.update(work, on="id"), active)
    if result is None:
        raise ValueError("Incomplete national production")
    return result


def synchronize_control(
    countries: pl.DataFrame,
    regions: pl.DataFrame,
    ledger: pl.DataFrame | None,
    adjustments: dict[int, list[float]],
) -> tuple[pl.DataFrame, pl.DataFrame | None]:
    ids = sorted(adjustments)
    countries = apply_regional_totals(countries, regional_totals(regions, ids))
    if (
        ledger is not None
        and "resource_production" in regions
        and "production_factor" in countries
    ):
        ledger = resources_after_control(ledger, regions, countries, adjustments)
        countries = synchronize_output(countries, ledger, ids)
        countries = refresh_income_tax(countries, pl.col("id").is_in(ids))
    return countries, ledger


def synchronize_population_change(
    countries: pl.DataFrame,
    regions: pl.DataFrame,
    ledger: pl.DataFrame | None,
    owners: list[int],
) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame | None]:
    """Settle unscheduled population changes before exposing a new snapshot."""
    if not owners or not {"id", "country_id", *_COHORTS} <= set(regions.columns):
        return countries, regions, ledger
    countries, regions = update_groups(countries, regions, owners)
    # A population change leaves control intact. Empty adjustment lists keep
    # the player's manual trade volumes while refreshing supply and demand.
    if "resource_production" in regions:
        countries, ledger = synchronize_control(
            countries, regions, ledger, {cid: [] for cid in owners}
        )
    else:
        # Legacy production measures the next decline against the previous
        # controlled population. Do not consume that baseline ahead of time.
        totals = regional_totals(regions, owners)
        if totals is not None:
            countries = apply_regional_totals(
                countries, totals.drop("pop_political_control")
            )
    return countries, regions, ledger


def _update_owner_after_flip(
    state: GameState,
    countries: pl.DataFrame,
    regions: pl.DataFrame,
    row: dict[str, object],
    rid: int,
    owner: int,
    regained: bool,
    adjustments: dict[int, list[float]],
) -> pl.DataFrame:
    here = pl.col("id") == owner
    nation = countries.filter(here)
    if not nation.height:
        return countries
    factors = adjustments.setdefault(owner, [])
    if "population" in nation and set(_COHORTS) <= set(regions.columns):
        population = cast(int, nation["population"].item())
        if population > 0:
            region_pop = sum(cast(int, row[k]) for k in _COHORTS)
            ratio = real32(real32(region_pop) / real32(population))
            if not 0 <= ratio <= 1:
                raise ValueError("Invalid regional population")
            factors.append(real32(1 + ratio if regained else 1 - ratio))
    if {"capital_id", "gvt_stability"} <= set(
        nation.columns
    ) and "sp2_cities" in state.tables:
        current = cast(int, nation["capital_id"].item())
        held = cast(
            list[int],
            regions.filter(
                (pl.col("country_id") == owner) & (pl.col("military_owner_id") == owner)
            )["id"].to_list(),
        )
        capital = capital_after_control(state, owner, rid, held, current, regained)
        if capital != current:
            countries = countries.with_columns(
                pl.when(here)
                .then(capital)
                .otherwise(pl.col("capital_id"))
                .alias("capital_id"),
                pl.when(here)
                .then(pl.col("gvt_stability") * 0.95)
                .otherwise(pl.col("gvt_stability"))
                .cast(nation.schema["gvt_stability"])
                .alias("gvt_stability"),
            )
    return countries


def _cancel_lost_annexations(
    state: GameState, changes: Sequence[tuple[int, int]]
) -> None:
    claims = state.tables.get("sp2_annexations")
    if claims is None or claims.is_empty():
        return
    # Losing control even briefly voids the timer. Recapture needs a fresh declaration.
    lost = pl.lit(False)
    for rid, new in changes:
        lost |= (pl.col("region_id") == rid) & (pl.col("holder_id") != new)
    cancelled = (pl.col("status") == "pending") & lost
    if claims.select(cancelled.any()).item():
        state.update_table(
            "sp2_annexations",
            claims.with_columns(
                pl.when(cancelled)
                .then(pl.lit("cancelled"))
                .otherwise(pl.col("status"))
                .alias("status")
            ),
        )


def _apply_control_flips(
    state: GameState,
    regions: pl.DataFrame,
    countries: pl.DataFrame | None,
    changes: Sequence[tuple[int, int]],
    minute: int,
    sequence: int,
) -> tuple[
    pl.DataFrame,
    pl.DataFrame | None,
    dict[int, list[float]],
    dict[int, tuple[int, int]],
    list[dict[str, int]],
]:
    adjustments: dict[int, list[float]] = {}
    previous_controls: dict[int, tuple[int, int]] = {}
    events: list[dict[str, int]] = []
    for rid, new in changes:
        target = pl.col("id") == rid
        previous = regions.filter(target)
        if previous.height != 1:
            raise ValueError("Ambiguous military control")
        row = cast(dict[str, object], previous.row(0, named=True))
        raw_old = row["military_owner_id"]
        raw_owner = row.get("country_id")
        old = raw_old if type(raw_old) is int else 0
        owner = raw_owner if type(raw_owner) is int else 0
        if old == new:
            continue
        previous_controls[rid] = (owner, old)
        # SDK sp2_data_control_layer.cpp:4363–4385 reports only the loss
        # or recovery of home control. An occupier replacing another is silent.
        if owner and old and new and owner in (old, new):
            sequence += 1
            events.append(
                {
                    "sequence": sequence,
                    "minute": minute,
                    "region": rid,
                    "previous": old,
                    "country": new,
                    "owner": owner,
                }
            )
        regions = regions.with_columns(
            pl.when(target)
            .then(new)
            .otherwise(pl.col("military_owner_id"))
            .cast(regions.schema["military_owner_id"])
            .alias("military_owner_id")
        )
        if owner and owner in (new, old) and countries is not None:
            countries = _update_owner_after_flip(
                state, countries, regions, row, rid, owner, owner == new, adjustments
            )
    return regions, countries, adjustments, previous_controls, events


def change_control(
    state: GameState,
    changes: Sequence[tuple[int, int]],
    *,
    defer_capital_news: bool = False,
    minute: int | None = None,
    test_conquer: bool = True,
) -> None:
    """Compute every affected table before publishing a capture or a return."""
    if minute is None:
        minute = state.time.total_minutes
    regions = state.tables["sp2_territories"]
    countries = state.tables.get("sp2_countries")
    ledger = state.tables.get("sp2_country_resources")
    history = cast(list[dict[str, int]], state.globals.get("sp2_control_events", []))
    sequence = history[-1]["sequence"] if history else 0
    regions, countries, adjustments, previous_controls, events = _apply_control_flips(
        state, regions, countries, changes, minute, sequence
    )
    if countries is not None and adjustments:
        countries, updated = synchronize_control(
            countries, regions, ledger, adjustments
        )
        if updated is not None and updated is not ledger:
            state.update_table("sp2_country_resources", updated)
        before = state.tables["sp2_countries"]
        state.update_table("sp2_countries", countries)
        if not defer_capital_news:
            publish_relocations(state, before, minute=minute)
    state.update_table("sp2_territories", regions)
    if events:
        state.globals["sp2_control_events"] = (history + events)[-100:]
    _cancel_lost_annexations(state, changes)
    if test_conquer and previous_controls:
        cascaded = evaluate_conquests(state, previous_controls, changes)
        if cascaded:
            change_control(
                state,
                cascaded,
                defer_capital_news=defer_capital_news,
                minute=minute,
                test_conquer=False,
            )
