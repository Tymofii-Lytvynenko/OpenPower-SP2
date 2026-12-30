"""Single settlement at final consent, SDK 1.5.7 sp2_data_control_layer.cpp:4109–4157."""

from collections.abc import Sequence
from dataclasses import dataclass
from math import isfinite

import polars as pl
from sp2.treasury import balance_field
from src.shared.state import GameState


@dataclass(frozen=True)
class DebtPayment:
    field: str
    charges: dict[int, float]
    debts: dict[int, float]


def payment(
    countries: pl.DataFrame, payers: Sequence[int], recipients: Sequence[int],
) -> DebtPayment | None:
    field = balance_field(countries.columns)
    members = [*payers, *recipients]
    if (
        not field or not payers or not recipients or len(set(members)) != len(members)
        or not {"economic_strength", "id"} <= set(countries.columns)
        or any(type(cid) is not int or cid <= 0 for cid in members)
    ):
        return None
    rows = countries.filter(pl.col("id").is_in(members))
    if rows.height != len(members) or rows["id"].n_unique() != len(members):
        return None
    if "activated" in rows and not rows["activated"].fill_null(False).all():
        return None
    cash = dict(rows.select("id", field).iter_rows())
    strength = dict(rows.select("id", "economic_strength").iter_rows())
    if any(type(x) not in (int, float) or not isfinite(x) for x in cash.values()):
        return None
    ordered = sorted(payers)
    weights = [strength[cid] for cid in ordered]
    if any(type(x) not in (int, float) or not isfinite(x) or x < 0 for x in weights):
        return None
    debts = {cid: -cash[cid] for cid in sorted(recipients) if cash[cid] < 0}
    total = sum(debts.values(), 0.0)
    weight = sum(weights, 0.0)
    if not isfinite(total) or not isfinite(weight):
        return None
    charges = {}
    if weight > 0:
        charges = {cid: total * (strength[cid] / weight) for cid in ordered}
        # Assign rounding residue to the largest share, with stable ID tie breaking.
        largest = max(ordered, key=charges.__getitem__)
        charges[largest] = total - sum(x for cid, x in charges.items() if cid != largest)
        if any(not isfinite(cash[cid] - amount) for cid, amount in charges.items()):
            return None
    return DebtPayment(field, charges, debts)


def settle_debt(state: GameState, payers: list[int], recipients: list[int]) -> bool:
    countries = state.tables["sp2_countries"]
    plan = payment(countries, payers, recipients)
    if plan is None:
        return False
    if not plan.debts:
        return True
    relations = state.tables.get("sp2_relations")
    if relations is None or not {"country_a", "country_b", "relation"} <= set(relations.columns):
        return False
    a, b = pl.col("country_a"), pl.col("country_b")
    affected = (a.is_in(payers) & b.is_in(list(plan.debts))) | (
        b.is_in(payers) & a.is_in(list(plan.debts))
    )
    pairs = relations.filter(affected)
    count = len(payers) * len(plan.debts)
    if (
        pairs.height != count
        or pairs.select(pl.min_horizontal(a, b).alias("lo"), pl.max_horizontal(a, b).alias("hi")).n_unique() != count
        or not pairs["relation"].is_finite().fill_null(False).all()
    ):
        return False
    state.update_table("sp2_relations", relations.with_columns(
        pl.when(affected).then((pl.col("relation") + 10.0).clip(-100.0, 100.0))
        .otherwise(pl.col("relation")).alias("relation")
    ))
    # Even with zero aggregate strength the SDK applies the diplomatic bonus first.
    if plan.charges:
        deltas = {**plan.debts, **{cid: -x for cid, x in plan.charges.items()}}
        delta = pl.col("id").replace_strict(deltas, default=0.0, return_dtype=pl.Float64)
        state.update_table("sp2_countries", countries.with_columns(
            (pl.col(plan.field) + delta).alias(plan.field)
        ))
    return True
