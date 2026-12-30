"""Budget-neutral research drafts in SDK 1.5.7 serialization order."""

from dataclasses import dataclass
from functools import lru_cache
from math import isfinite

import polars as pl
from sp2.authority import authorized
from sp2.domestic import DomesticResult
from sp2.funding import program_cost
from sp2.transactions import atomic
from src.shared.actions import GameAction
from src.shared.state import GameState

BRANCHES = ("ground", "air", "naval", "nuclear")
METRICS = (
    "GunRange",
    "GunPrecision",
    "GunDamage",
    "MissileRange",
    "MissilePrecision",
    "MissileDamage",
    "MissilePayload",
    "Speed",
    "Stealth",
    "Sensors",
    "Countermeasures",
    "Armor",
)


def research_record(country: int, values: tuple[float, ...]) -> dict:
    """GResearchInformation::OnSave starts with air, then ground, unlike its matrix."""
    result = {"id": country}
    if len(values) != 125:
        raise ValueError("Incomplete research record")
    for name, budget in zip(
        ("air", "ground", "naval", "nuclear"), values[:4], strict=True
    ):
        result["budget_" + name] = budget
    # The unused infantry entries may be uninitialized in v7 saves.
    for index, branch in enumerate(BRANCHES, 1):
        for j, metric in enumerate(METRICS):
            offset = 4 + 24 * index + 2 * j
            suffix = branch + "_" + metric.lower()
            result["expense_" + suffix], result["max_" + suffix] = values[
                offset : offset + 2
            ]
    if any(not isfinite(v) or v < 0 for v in result.values()):
        raise ValueError("Invalid saved research data")
    return result


@dataclass
class ResearchAction(GameAction):
    actor_country_id: int
    # The authoritative budget and technology levels never cross as writable fields.
    changes: tuple[tuple[str, float], ...]


@lru_cache(maxsize=5)
def allocation_keys(branch: str) -> tuple[str, ...]:
    if not branch:
        return tuple("budget_" + k for k in BRANCHES)
    return tuple(
        "expense_" + branch + "_" + k.lower()
        for k in METRICS
        if not (branch == "ground" and k in ("Countermeasures", "Stealth"))
        and (
            branch != "nuclear"
            or k
            in ("MissileRange", "MissilePrecision", "MissileDamage", "Speed", "Sensors")
        )
    )


def research_spending(country: dict) -> float | None:
    """Use the same annual cost as the treasury, retaining sparse scenario inputs."""
    field = "budget_expense_ratio_research"
    if field in country and (
        "resource_demand_total" in country or "budget_revenue_tax" in country
    ):
        return max(0.0, program_cost(country, field))
    if "budget_expense_research" in country:
        return max(0.0, country["budget_expense_research"] or 0.0)
    return None


def funded_allocations(row: dict, spending: float | None) -> dict:
    """Project the saved weights without compounding rounding or erasing them at zero."""
    branches = allocation_keys("")
    if spending is None or not all(k in row for k in branches):
        return row
    # SDK sp2_unit_research_window.cpp:553–584 scales each branch and
    # its tracks together. The simulation must work with that window closed.
    total = sum(row[k] for k in branches)
    result = row.copy()
    for branch, key in zip(BRANCHES, branches, strict=True):
        amount = spending * (row[key] / total if total else 0.25)
        result[key] = amount
        fields = allocation_keys(branch)
        for name in fields:
            if name in row:
                result[name] = amount * (
                    row[name] / row[key] if row[key] else 1 / len(fields)
                )
    return result


def _allocate(row: dict, keys: tuple[str, ...], total: float):
    prior = sum(row[k] for k in keys)
    for k in keys:
        row[k] = total * (row[k] / prior if prior else 1 / len(keys))


def adjusted(row: dict, field: str, fraction: float, nuclear: bool) -> dict | None:
    """Scale siblings proportionally and preserve the enclosing allocation."""
    if (
        type(field) is not str
        or type(fraction) not in (int, float)
        or not 0 <= fraction <= 1
    ):
        return None
    active = BRANCHES if nuclear else BRANCHES[:-1]
    branch = next((b for b in active if field in allocation_keys(b)), "")
    keys = allocation_keys(branch)
    if not branch and not nuclear:
        keys = keys[:-1]
    if field not in keys or any(k not in row for k in keys):
        return None
    result = row.copy()
    total = row["budget_" + branch] if branch else sum(row[k] for k in keys)
    if total <= 0 or not isfinite(total):
        return None
    result[field] = total * fraction
    _allocate(result, tuple(k for k in keys if k != field), total - result[field])
    if not branch:
        for name in active:
            _allocate(result, allocation_keys(name), result["budget_" + name])
    return result


@atomic
def execute_research(state: GameState, action: ResearchAction) -> DomesticResult:
    actor = action.actor_country_id
    table = state.tables.get("sp2_country_research")
    if (
        not authorized(state, action.player_id, actor)
        or table is None
        or "id" not in table
    ):
        return DomesticResult(False, "Research unavailable")
    selected = table.filter(pl.col("id") == actor)
    required = {k for b in ("", *BRANCHES) for k in allocation_keys(b)}
    if selected.height != 1 or not required.issubset(table.columns):
        return DomesticResult(False, "Missing research budgets")
    row = selected.row(0, named=True)
    if any(
        type(row[k]) not in (int, float) or not isfinite(row[k]) or row[k] < 0
        for k in required
    ):
        return DomesticResult(False, "Invalid source budget")
    country = (
        state.tables["sp2_countries"].filter(pl.col("id") == actor).row(0, named=True)
    )
    nuclear = (country.get("nuclear_ready") or 0) >= 1 and state.globals.get(
        "sp2_nuclear_allowed", True
    )
    if (
        not country.get("activated", True)
        or type(action.changes) is not tuple
        or not 1 <= len(action.changes) <= 128
    ):
        return DomesticResult(False, "Invalid research request")
    spending = research_spending(country)
    if spending == 0:
        return DomesticResult(False, "No research funding")
    if not any(row[k] for k in allocation_keys("")):
        row = funded_allocations(row, spending)
    for entry in action.changes:
        if type(entry) is not tuple or len(entry) != 2:
            return DomesticResult(False, "Invalid research edit")
        updated = adjusted(row, entry[0], entry[1], nuclear)
        if updated is None:
            return DomesticResult(False, "Invalid research allocation")
        row = updated
    state.update_table(
        "sp2_country_research",
        table.with_columns(
            pl.when(pl.col("id") == actor)
            .then(pl.lit(row[k], dtype=table.schema[k]))
            .otherwise(pl.col(k))
            .alias(k)
            for k in sorted(required)
        ),
    )
    return DomesticResult(True, "Research allocations updated")
