"""Read-only treaty and hostility queries shared by movement and diplomacy."""

from collections.abc import Sequence
from typing import Any

import polars as pl

TREATY_ALLIANCE = 0
TREATY_MILITARY_ACCESS = 2
TREATY_COMMON_MARKET = 7
TREATY_ECONOMIC_EMBARGO = 10
TREATY_RESEARCH_PARTNERSHIP = 15


def compute_embargo_pairs_from_treaties(
    treaties: Sequence[tuple[int, bool, Sequence[int], Sequence[int]]],
    *,
    treaty_type_filter: int = TREATY_ECONOMIC_EMBARGO,
) -> set[tuple[int, int]]:
    """Derive active directional embargo pairs (embargoing -> target) from authoritative treaties."""
    pairs: set[tuple[int, int]] = set()
    for ttype, is_active, side_a, side_b in treaties:
        if not is_active or ttype != treaty_type_filter:
            continue
        for a in side_a:
            for b in side_b:
                if a != b:
                    pairs.add((int(a), int(b)))
    return pairs


def active_embargoes(treaties: pl.DataFrame | None, kind: int) -> set[tuple[int, int]]:
    """Return seller-to-buyer restrictions from active members only."""
    fields = ("treaty_type", "is_active", "side_a_active", "side_b_active")
    if treaties is None or not set(fields).issubset(treaties.columns):
        return set()
    rows = treaties.select(fields).filter(pl.col("is_active") & (pl.col("treaty_type") == kind))
    return compute_embargo_pairs_from_treaties(
        [(t, active, a or (), b or ()) for t, active, a, b in rows.iter_rows()],
        treaty_type_filter=kind,
    )


def active_allies(treaties: pl.DataFrame | None, actor: int) -> set[int]:
    if treaties is None or "treaty_type" not in treaties:
        return set()
    allies = set()
    for row in treaties.filter(pl.col("treaty_type") == TREATY_ALLIANCE).iter_rows(named=True):
        members = row.get("side_a_active") or ()
        if row.get("is_active") and actor in members:
            allies.update(members)
    allies.discard(actor)
    return allies


def transit_partner(row: dict[str, Any], actor: int) -> int | None:
    """An active bilateral agreement grants passage to both parties (GST 100644)."""
    if row.get("treaty_type") != TREATY_MILITARY_ACCESS or not row.get("is_active"):
        return None
    a = row.get("side_a_active") or ()
    b = row.get("side_b_active") or ()
    if len(a) != 1 or len(b) != 1 or a[0] == b[0]:
        return None
    if actor == a[0]:
        return b[0]
    return a[0] if actor == b[0] else None


def active_war_pairs(wars_df: pl.DataFrame | None) -> set[tuple[int, int]]:
    """Return symmetric set of hostile (country_a, country_b) pairs from sp2_wars."""
    pairs: set[tuple[int, int]] = set()
    if wars_df is None or wars_df.is_empty():
        return pairs
    for row in wars_df.iter_rows(named=True):
        if not bool(row.get("is_active", True)):
            continue
        attackers = [int(x) for x in (row.get("attacking_side") or ())]
        defenders = [int(x) for x in (row.get("defending_side") or ())]
        for a in attackers:
            for d in defenders:
                if a != d:
                    pairs.add((a, d))
                    pairs.add((d, a))
    return pairs


def allied_value(treaties: pl.DataFrame, values: dict[int, float], country: int) -> float:
    partners = active_allies(treaties, country) | {country}
    return sum(values.get(cid, 0.0) for cid in sorted(partners))


def improved_relations(
    relations: pl.DataFrame | None, actor: int, partner: int, gain: float
) -> pl.DataFrame | None:
    """Apply the punctual treaty bonus once to each observed pair."""
    if relations is None or not {"country_a", "country_b", "relation"} <= set(relations.columns):
        return None
    a, b = pl.col("country_a"), pl.col("country_b")
    selected = (a == actor) ^ (b == actor)
    pairs = relations.filter(selected)
    partners = pairs.select(pl.when(a == actor).then(b).otherwise(a)).to_series()
    if (
        partner not in partners or partners.n_unique() != pairs.height or partners.null_count()
        or not pairs["relation"].is_finite().fill_null(False).all()
    ):
        return None
    return relations.with_columns(
        pl.when(selected).then((pl.col("relation") + gain).clip(-100.0, 100.0))
        .otherwise(pl.col("relation")).alias("relation")
    )
