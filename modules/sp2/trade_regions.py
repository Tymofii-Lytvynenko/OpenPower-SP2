"""Valuation and ownership checks for regional assets in bilateral trade."""

from collections.abc import Mapping, Sequence

import polars as pl
from sp2.political_news import publish_relocations
from sp2.systems import annexation
from sp2.systems.region_control import change_control, contested
from sp2.trade_values import priced_regions
from sp2.war_news import order_minute
from src.shared.state import GameState


def valid_ids(ids: object) -> bool:
    return (
        isinstance(ids, (list, tuple))
        and all(type(i) is int and 0 < i < 2**63 for i in ids)
        and len(ids) == len(set(ids))
    )


def validate_regions(
    tables: Mapping[str, pl.DataFrame], proposer: int, recipient: int, give: Sequence[int], request: Sequence[int],
) -> str:
    """Recheck both packages against the current world, including on acceptance."""
    if not give and not request:
        return ""
    regions = tables.get("sp2_territories")
    if regions is None or not {"id", "country_id", "military_owner_id"} <= set(regions.columns):
        return "Missing territorial control"
    selected = [*give, *request]
    if len(set(selected)) != len(selected):
        return "Duplicate territory"
    pending = annexation.pending_regions(tables)
    if pending.intersection(selected):
        return "Annexation in progress"
    if contested(tables, selected):
        return "Battle in progress"
    chosen = regions.filter(pl.col("id").is_in(selected))
    if chosen.height != len(selected) or chosen["id"].n_unique() != len(selected):
        return "Unknown territory"
    if chosen["military_owner_id"].null_count() or priced_regions(chosen)["price"].null_count():
        return "Missing territory data"
    for owner, ids, incoming in ((proposer, give, request), (recipient, request, give)):
        if not ids:
            continue
        holdings = regions.filter(pl.col("country_id") == owner)["id"]
        if not set(ids).issubset(holdings):
            return "Territory owner changed"
        if not incoming and not set(holdings).difference(ids, pending):
            return "Last territory cannot be ceded"
    return annexation.transfer_error(tables, proposer, recipient)


def settle_regions(
    state: GameState, proposer: int, recipient: int, give: Sequence[int], request: Sequence[int],
) -> None:
    # SDK sp2_economic_event_handler.cpp:247–270 leaves occupation by a
    # different military intact while political ownership changes.
    transfers = [
        (rid, receiver, owner)
        for owner, receiver, ids in ((recipient, proposer, request), (proposer, recipient, give))
        for rid in sorted(ids)
    ]
    regions = state.tables["sp2_territories"]
    local = regions.filter(
        pl.col("id").is_in([rid for rid, _, _ in transfers])
        & (pl.col("military_owner_id") == pl.col("country_id"))
    )["id"]
    changes = [(rid, receiver) for rid, receiver, _ in transfers if rid in local]
    # A one-region swap can briefly leave both parties without a capital.
    # Only the final positions are observable outside this transaction.
    before = state.tables["sp2_countries"]
    minute = order_minute(state, recipient)
    if changes:
        change_control(state, changes, defer_capital_news=True, minute=minute)
    annexation.transfer_regions(state, transfers, minute=minute)
    publish_relocations(state, before, minute=minute)
