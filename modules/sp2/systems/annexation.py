"""Regional annexation, SDK 1.5.7 sp2_data_control_layer.cpp:64–85, 302–343 and 4029–4060."""

from collections import Counter
from collections.abc import Mapping, Sequence

import polars as pl
from sp2.capital_location import REGION_CAPITAL
from sp2.political_news import publish_relocations, publish_transfers
from sp2.regional_population import GROUP_FIELDS, update_groups
from sp2.systems.region_control import (
    capital_after_control,
    contested,
    occupied,
    synchronize_control,
)
from sp2.systems.sp2_manpower import ADULTS, COHORTS, MANPOWER
from sp2.systems.sp2_random_events import real32
from sp2.systems.treaty_access import active_allies
from src.shared.state import GameState

TREATY_ANNEXATION = 18
DAYS = 180
TABLE = "sp2_annexations"
_SCHEMA = {
    "region_id": pl.Int64, "holder_id": pl.Int64, "owner_id": pl.Int64,
    "started_at": pl.Int64, "complete_after": pl.Int64, "status": pl.String,
}
_AREAS = ("area_water", "area_land", "area_total")


def imported_claims(
    regions: pl.DataFrame, records: Mapping[int, tuple[int, float]]
) -> pl.DataFrame:
    """GSS supplies an absolute deadline but no declaration date."""
    entries = []
    for rid, (holder, deadline) in sorted(records.items()):
        region = regions.filter(pl.col("id") == rid)
        if region.height != 1 or region["military_owner_id"].item() != holder:
            raise ValueError("Invalid imported annexation controller")
        owner = region["country_id"].item()
        if not owner or owner == holder:
            raise ValueError("Invalid imported annexation owner")
        entries.append((rid, holder, owner, None, int(deadline * 1440), "pending"))
    return pl.DataFrame(entries, schema=_SCHEMA, orient="row")


def pending_regions(tables: Mapping[str, pl.DataFrame]) -> set[int]:
    claims = tables.get(TABLE)
    if claims is None:
        return set()
    return set(claims.filter(pl.col("status") == "pending")["region_id"])


def candidates(tables: Mapping[str, pl.DataFrame], holder: int, owner: int) -> tuple[list[int], str]:
    """An existing clock survives a second declaration over newly occupied land."""
    ids = occupied(tables, holder, owner)
    if not ids:
        return [], "No occupied regions"
    pending = pending_regions(tables)
    ids = [rid for rid in ids if rid not in pending]
    if not ids:
        return [], "Annexation in progress"
    regions = tables["sp2_territories"]
    controlled = regions.filter(pl.col("country_id") == owner)
    if not set(controlled["id"]).difference(ids, pending):
        return [], "Last territory cannot be ceded"
    if contested(tables, ids):
        return [], "Battle in progress"
    countries = tables["sp2_countries"]
    parties = countries.filter(pl.col("id").is_in([holder, owner]))
    if parties.height != 2 or parties["id"].n_unique() != 2 or (
        "activated" in parties and not parties["activated"].fill_null(False).all()
    ):
        return [], "Inactive party"
    if "gvt_type" in parties and parties.filter(pl.col("id") == holder)["gvt_type"].item() == 1:
        return [], "Anarchy"
    error = transfer_error(tables, holder, owner)
    return ([], error) if error else (ids, "")


def transfer_error(tables: Mapping[str, pl.DataFrame], holder: int, owner: int) -> str:
    """Check shared demographic and economic inputs before political transfers."""
    countries = tables["sp2_countries"]
    regions = tables["sp2_territories"]
    parties = countries.filter(pl.col("id").is_in([holder, owner]))
    if not {"id", *COHORTS} <= set(regions.columns) or "population" not in countries:
        return "Missing population data"
    holdings = regions.filter(pl.col("country_id").is_in([holder, owner]))
    if (
        regions["id"].n_unique() != regions.height or regions["id"].null_count()
        or any(holdings[key].null_count() or (holdings[key] < 0).any() for key in COHORTS)
        or parties["population"].null_count() or (parties["population"] < 0).any()
        or (MANPOWER in parties and (parties[MANPOWER].null_count() or (parties[MANPOWER] < 0).any()))
    ):
        return "Invalid regional data"
    if "sp2_world_meta" in tables and (
        not {"sp2_country_resources", "sp2_cities", "sp2_regions"} <= tables.keys()
        or not {"production_factor", "gvt_stability", "capital_id", MANPOWER, *GROUP_FIELDS} <= set(countries.columns)
        or not {"resource_production", *GROUP_FIELDS, *_AREAS} <= set(regions.columns)
        or any(not holdings[key].is_finite().fill_null(False).all() for key in _AREAS)
    ):
        return "Missing regional data"
    return ""


def _relations(
    tables: Mapping[str, pl.DataFrame], holder: int, owner: int
) -> pl.DataFrame | None:
    # SDK LoseRelationsAnnexation, lines 4835–4858. Each observer needs
    # observations for BOTH sides. Never fill a missing relation with zero.
    pairs = tables.get("sp2_relations")
    if pairs is None or not {"country_a", "country_b", "relation"} <= set(pairs.columns):
        return None
    countries = tables["sp2_countries"]
    if "activated" in countries:
        countries = countries.filter(pl.col("activated"))
    observers = set(countries["id"]) - {holder, owner}
    a, b = pl.col("country_a"), pl.col("country_b")
    records = {}
    for cid in (holder, owner):
        rows = pairs.filter((a == cid) ^ (b == cid)).select(
            pl.when(a == cid).then(b).otherwise(a).alias("id"), "relation"
        )
        if (
            rows["id"].n_unique() != rows.height or not observers.issubset(rows["id"])
            or not rows["relation"].is_finite().fill_null(False).all()
        ):
            return None
        records[cid] = dict(rows.iter_rows())
    if owner not in records[holder]:
        return None
    if not observers:
        return pairs
    allies = active_allies(tables.get("sp2_treaties"), owner)
    changed = {}
    for third in sorted(observers):
        current = real32(records[holder][third])
        other = real32(records[owner][third])
        loss = real32(real32(100 + current) - real32(100 + other))
        loss = real32(loss - 10.0)
        if third in allies:
            loss = real32(loss - 15.0)
        if loss < 0:
            changed[third] = max(-100.0, real32(current + loss))
    if not changed:
        return pairs
    partner = pl.when(a == holder).then(b).when(b == holder).then(a)
    return pairs.with_columns(
        partner.replace_strict(changed, default=pl.col("relation"), return_dtype=pairs.schema["relation"])
        .alias("relation")
    )


def declare(state: GameState, holder: int, owner: int, approved: Sequence[int]) -> str:
    """Return an error without side effects, or record the confirmed regional timers."""
    ids, error = candidates(state.tables, holder, owner)
    if error:
        return error
    if ids != list(approved):
        return "Occupied regions changed"
    pairs = _relations(state.tables, holder, owner)
    if pairs is None:
        return "Incomplete diplomatic observations"
    minute = state.time.total_minutes + state.globals.get("sp2_pending_minutes", 0)
    entries = pl.DataFrame(
        [(rid, holder, owner, minute, minute + DAYS * 1440, "pending") for rid in ids],
        schema=_SCHEMA, orient="row",
    )
    previous = state.tables.get(TABLE)
    if previous is not None:
        entries = pl.concat([previous.filter(~pl.col("region_id").is_in(ids)), entries])
    state.update_table(TABLE, entries.sort("region_id"))
    if pairs is not state.tables["sp2_relations"]:
        state.update_table("sp2_relations", pairs)
    return ""


def _regional_profile(regions: pl.DataFrame) -> dict[str, object]:
    """Rebuild the two countries' geographical totals from political holdings."""
    result: dict[str, object] = {}
    for field in _AREAS:
        if field in regions:
            if not regions[field].is_finite().fill_null(False).all():
                raise ValueError("Incomplete region area")
            result[field] = regions[field].cast(pl.Float32).cum_sum()[-1]
    return result


def transfer_regions(
    state: GameState, transfers: list[tuple[int, int, int]], *, minute: int,
) -> None:
    countries = state.tables["sp2_countries"]
    regions = state.tables["sp2_territories"]
    parties = sorted({cid for _, holder, owner in transfers for cid in (holder, owner)})
    rows = {
        row["id"]: row for row in countries.filter(pl.col("id").is_in(parties)).iter_rows(named=True)
    }
    adjustments: dict[int, list[float]] = {cid: [] for cid in parties}
    for rid, holder, owner in transfers:
        incoming, outgoing = rows[holder], rows[owner]
        affected = regions.filter(pl.col("id") == rid)
        if affected.height != 1:
            raise ValueError("Ambiguous transfer region")
        local = affected.row(0, named=True)
        if MANPOWER in countries:
            # DAL lines 1409–1412 write the previous owner twice. Conserve
            # the available pool and never transfer people already enlisted.
            available = outgoing[MANPOWER]
            if min(available, incoming[MANPOWER]) < 0:
                raise ValueError("Invalid manpower reserve")
            amount = min(available, int(real32(real32(local[ADULTS]) * 0.75)))
            outgoing[MANPOWER] -= amount
            incoming[MANPOWER] += amount
        if incoming["population"] > 0:
            fraction = real32(real32(sum(local[key] for key in COHORTS)) / real32(incoming["population"]))
            adjustments[holder].append(real32(1 + fraction))
        if "capital_id" in outgoing and "sp2_cities" in state.tables:
            held = regions.filter(
                (pl.col("country_id") == owner) & (pl.col("military_owner_id") == owner)
            )["id"].to_list()
            current = outgoing["capital_id"]
            relocated = capital_after_control(state, owner, rid, held, current, False)
            if current != relocated:
                outgoing["capital_id"] = relocated
                outgoing["gvt_stability"] *= 0.95
        regions = regions.with_columns(
            pl.when(pl.col("id") == rid).then(holder).otherwise(pl.col("country_id"))
            .cast(regions.schema["country_id"]).alias("country_id")
        )
    for cid in parties:
        holdings = regions.filter(pl.col("country_id") == cid).sort("id")
        # A simultaneous swap can leave a participant temporarily without
        # a capital between the military and political ownership updates.
        if rows[cid].get("capital_id") == REGION_CAPITAL and "sp2_cities" in state.tables:
            held = holdings.filter(pl.col("military_owner_id") == cid)["id"].to_list()
            if held:
                rows[cid]["capital_id"] = capital_after_control(state, cid, held[0], held, REGION_CAPITAL, True)
        profile = _regional_profile(holdings)
        rows[cid].update({key: value for key, value in profile.items() if key in countries})
    updated = pl.DataFrame(list(rows.values()), schema=countries.schema)
    countries = countries.update(updated, on="id")
    countries, regions = update_groups(countries, regions, parties)
    countries, ledger = synchronize_control(
        countries, regions, state.tables.get("sp2_country_resources"), adjustments
    )
    if ledger is not None and ledger is not state.tables.get("sp2_country_resources"):
        state.update_table("sp2_country_resources", ledger)
    state.update_table("sp2_countries", countries)
    state.update_table("sp2_territories", regions)
    publish_transfers(state, transfers, minute=minute)


def settle(state: GameState) -> None:
    claims = state.tables.get(TABLE)
    if claims is None:
        return
    due = claims.filter((pl.col("status") == "pending") & (pl.col("complete_after") < state.time.total_minutes))
    if due.is_empty():
        return
    regions = state.tables["sp2_territories"]
    remaining = Counter(regions["country_id"])
    finished, cancelled = [], []
    for rid, holder, owner in due.sort("region_id").select("region_id", "holder_id", "owner_id").iter_rows():
        if remaining[owner] <= 1 or rid not in occupied(state.tables, holder, owner):
            cancelled.append(rid)
        elif not contested(state.tables, [rid]):
            finished.append((rid, holder, owner))
            remaining[owner] -= 1
    if not finished and not cancelled:
        return
    resolved = claims.with_columns(
        pl.when(pl.col("region_id").is_in(cancelled)).then(pl.lit("cancelled"))
        .when(pl.col("region_id").is_in([rid for rid, _, _ in finished])).then(pl.lit("complete"))
        .otherwise(pl.col("status")).alias("status")
    )
    if finished:
        before = state.tables["sp2_countries"]
        transfer_regions(state, finished, minute=state.time.total_minutes)
        publish_relocations(state, before, minute=state.time.total_minutes)
    state.update_table(TABLE, resolved)
