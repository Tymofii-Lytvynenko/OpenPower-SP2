"""Sovereign bankruptcy verification and resolution (SDK VerifyEconomicFailure / BankruptCountry).

Verified against SDK 1.5.7:
- Server/Source/sp2_data_control_layer.cpp:8395-8425 (GetRevenuesForEconomicFailure)
- Server/Source/sp2_world_behavior.cpp:1735-1890 (VerifyEconomicFailure & BankruptCountry)
"""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from typing import cast

import polars as pl
from sp2.authority import foreign_principal
from sp2.systems.roster_costs import roster_before, sync_roster_metrics
from sp2.systems.sp2_covert import sync_country_security_metrics
from sp2.systems.sp2_diplomacy import TREATY_ECONOMIC_AID
from sp2.systems.sp2_disband import DISBAND_DEFERRED, disband, disband_blocker
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.ssbn_missiles import remove_missiles_for_submarines
from sp2.transactions import atomic
from sp2.treasury import DEBT_INTEREST_RATE, balance_field, refresh_income_tax
from src.shared.state import GameState

PERSONAL_INCOME_TAX_CONSTANT = 4.0  # SDK sp2_constants.h:729
AI_DEBT_FAILURE_DIVISOR = 10.0  # SDK sp2_world_behavior.cpp:1761
BANKRUPT_PROGRAM_RATIO = 0.25
BANKRUPT_PERSONAL_TAX = 0.40
BANKRUPT_INFLATION = 0.02
BANKRUPT_INTEREST = 0.02

_FOOD_RAW_ENERGY = frozenset(
    {
        "cereals",
        "veg_fruits",
        "meat",
        "dairy",
        "tobacco",
        "fossile_fuels",
        "wood_paper",
        "minerals",
        "iron_steel",
        "prec_stones",
    }
)
_INDUSTRIAL_FINISHED = frozenset(
    {
        "drugs",
        "fabrics",
        "plastics",
        "chemicals",
        "pharma",
        "hh_appl",
        "vehicules",
        "machinery",
        "luxury_comm",
    }
)
_BANKRUPT_RESOURCE_FACTORS: tuple[float, ...] = tuple(
    0.50
    if prefix in _FOOD_RAW_ENERGY
    else (0.20 if prefix in _INDUSTRIAL_FINISHED else 0.10)
    for prefix in SP2_RESOURCE_PREFIXES
)

_RATIO_25_COLUMNS: tuple[str, ...] = (
    "budget_expense_ratio_education",
    "budget_expense_ratio_environment",
    "budget_expense_ratio_environ",
    "budget_expense_ratio_government",
    "budget_expense_ratio_healthcare",
    "budget_expense_ratio_infrastructure",
    "budget_expense_ratio_infra",
    "budget_expense_ratio_propaganda",
    "budget_expense_ratio_telecom",
    "budget_expense_ratio_tourism",
)
_RATIO_ZERO_COLUMNS: tuple[str, ...] = (
    "budget_expense_ratio_imf",
    "budget_expense_ratio_research",
)


def _float_value(row: dict[str, object], key: str, default: float = 0.0) -> float:
    raw = row.get(key)
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and isfinite(raw):
        return float(raw)
    return default


def _optimal_region_gdp(state: GameState, country_id: int) -> float:
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"country_id", "resource_production"} <= set(
        territories.columns
    ):
        return 0.0
    owned = territories.filter(pl.col("country_id") == country_id)
    if owned.is_empty():
        return 0.0
    total = cast(
        int | float | None,
        owned.select(
            pl.col("resource_production").list.sum().fill_null(0.0).sum()
        ).item(),
    )
    return float(total) if isinstance(total, (int, float)) and isfinite(total) else 0.0


def revenues_for_economic_failure(state: GameState, country_id: int) -> float:
    """SDK GDataControlLayer::GetRevenuesForEconomicFailure (L8395-8425)."""
    countries = state.tables.get("sp2_countries")
    if countries is None or "id" not in countries.columns:
        return 0.0
    selected = countries.filter(pl.col("id") == country_id)
    if selected.height != 1:
        return 0.0
    row = cast(dict[str, object], selected.row(0, named=True))
    revenues = (
        _float_value(
            row,
            "budget_revenue_exports"
            if "budget_revenue_exports" in row
            else "budget_revenue_trade",
        )
        + _float_value(row, "budget_revenue_imf")
        + _float_value(row, "budget_revenue_tourism")
    )
    optimal_gdp = max(
        _optimal_region_gdp(state, country_id), _float_value(row, "gdp_value")
    )
    hdi = _float_value(row, "human_development")
    pit = _float_value(row, "personal_income_tax")
    return revenues + optimal_gdp * hdi * pit / PERSONAL_INCOME_TAX_CONSTANT


def verify_economic_failure(
    state: GameState, country_id: int, *, is_human: bool
) -> bool:
    """SDK GWorldBehavior::VerifyEconomicFailure (L1749-1770)."""
    countries = state.tables.get("sp2_countries")
    if countries is None or "id" not in countries.columns:
        return False
    selected = countries.filter(pl.col("id") == country_id)
    if selected.height != 1:
        return False
    row = cast(dict[str, object], selected.row(0, named=True))
    if "activated" in row and row["activated"] is not True:
        return False
    trade = (
        "budget_revenue_exports"
        if "budget_revenue_exports" in row
        else "budget_revenue_trade"
    )
    required = (
        trade,
        "budget_revenue_imf",
        "budget_revenue_tourism",
        "gdp_value",
        "human_development",
        "personal_income_tax",
    )
    if any(
        not isinstance(row.get(key), (int, float))
        or isinstance(row.get(key), bool)
        or not isfinite(cast(float, row[key]))
        for key in required
    ):
        return False
    if (
        cast(float, row["gdp_value"]) < 0
        or not 0 <= cast(float, row["human_development"]) <= 1
        or not 0 <= cast(float, row["personal_income_tax"]) <= 1
    ):
        return False
    balance = balance_field(countries.columns)
    debt_key = "budget_expense_debt" if "budget_expense_debt" in row else balance
    if (
        debt_key is None
        or not isinstance(row.get(debt_key), (int, float))
        or isinstance(row.get(debt_key), bool)
        or not isfinite(cast(float, row[debt_key]))
    ):
        return False
    debt_expenses = (
        max(-_float_value(row, balance), 0.0) * DEBT_INTEREST_RATE
        if "budget_expense_debt" not in row and balance is not None
        else _float_value(row, "budget_expense_debt")
    )
    if debt_expenses <= 0.0:
        return False
    if not is_human:
        debt_expenses /= AI_DEBT_FAILURE_DIVISOR
    return debt_expenses > revenues_for_economic_failure(state, country_id)


def _disband_non_infantry(state: GameState, country_id: int) -> None:
    units = state.tables.get("sp2_units")
    designs = state.tables.get("sp2_unit_designs")
    if (
        units is None
        or designs is None
        or not {"unit_id", "owner_id", "design_id"} <= set(units.columns)
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
    ):
        return
    non_infantry = units.filter(
        (pl.col("owner_id") == country_id) & (pl.col("design_id") != 1)
    )
    # SDK DisbandUnits refuses deployment and combat even during bankruptcy.
    # Keep those stacks intact, including their submarine missiles.
    uids = [
        uid
        for uid in sorted(cast(list[int], non_infantry["unit_id"].to_list()))
        if disband_blocker(state.tables, country_id, uid) != DISBAND_DEFERRED
    ]
    if not uids:
        return
    before = roster_before(state)
    remove_missiles_for_submarines(state, uids)
    for unit_id in uids:
        error = disband(state, country_id, unit_id)
        if error is not None:
            raise RuntimeError(f"Bankruptcy cannot disband unit {unit_id}: {error}")
    sync_roster_metrics(state, before, {country_id})


def _clear_covert_cells(state: GameState, country_id: int) -> None:
    cells = state.tables.get("sp2_covert_cells")
    if cells is None or cells.is_empty() or "owner_id" not in cells.columns:
        return
    remaining = cells.filter(pl.col("owner_id") != country_id)
    if remaining.height != cells.height:
        state.update_table("sp2_covert_cells", remaining)
        sync_country_security_metrics(state, country_id)


def _scale_regional_production(state: GameState, country_id: int) -> None:
    territories = state.tables.get("sp2_territories")
    if territories is None or not {"country_id", "resource_production"} <= set(
        territories.columns
    ):
        return
    owners = cast(list[int], territories["country_id"].to_list())
    prods = cast(list[list[float] | None], territories["resource_production"].to_list())
    updated: list[list[float] | None] = []
    changed = False
    for owner, values in zip(owners, prods, strict=True):
        if (
            owner == country_id
            and values is not None
            and len(values) == len(_BANKRUPT_RESOURCE_FACTORS)
        ):
            updated.append(
                [
                    val * factor
                    for val, factor in zip(
                        values, _BANKRUPT_RESOURCE_FACTORS, strict=True
                    )
                ]
            )
            changed = True
        else:
            updated.append(values)
    if changed:
        state.update_table(
            "sp2_territories",
            territories.with_columns(
                pl.Series(
                    "resource_production",
                    updated,
                    dtype=territories.schema["resource_production"],
                )
            ),
        )


def _leave_donor_aid_treaties(state: GameState, country_id: int) -> None:
    treaties = state.tables.get("sp2_treaties")
    if (
        treaties is None
        or treaties.is_empty()
        or not {"treaty_id", "treaty_type", "side_a_active", "is_active"}
        <= set(treaties.columns)
    ):
        return
    donors = ("side_a_active", "side_a_suspended", "side_a_pending")
    rows = treaties.to_dicts()
    changed = False
    for row in rows:
        if row["treaty_type"] != TREATY_ECONOMIC_AID:
            continue
        affected = [key for key in donors if country_id in (row.get(key) or [])]
        if not affected:
            continue
        # Leaving a suspended share prevents reactivation on the next treaty review.
        for key in affected:
            row[key] = [cid for cid in cast(list[int], row[key]) if cid != country_id]
        row["is_active"] = bool(
            cast(
                object,
                row["is_active"]
                and row["side_a_active"]
                and row.get("side_b_active", True),
            )
        )
        for key in ("cost_country_ids", "country_costs"):
            if key in row:
                row[key] = None
        changed = True
    if changed:
        state.update_table("sp2_treaties", pl.DataFrame(rows, schema=treaties.schema))


def _clear_production_queue(state: GameState, country_id: int) -> None:
    remaining_capacity = state.globals.get("sp2_production_remaining")
    if isinstance(remaining_capacity, dict) and str(country_id) in remaining_capacity:
        state.globals["sp2_production_remaining"] = {
            **remaining_capacity,
            str(country_id): 1.0,
        }
    queue = state.tables.get("sp2_production_queue")
    if (
        queue is None
        or queue.is_empty()
        or "destination_country_id" not in queue.columns
    ):
        return
    remove = pl.col("destination_country_id") == country_id
    if "builder_country_id" in queue.columns:
        remove = remove | (pl.col("builder_country_id") == country_id)
    remaining = queue.filter(~remove)
    if remaining.height != queue.height:
        state.update_table("sp2_production_queue", remaining)


def _apply_bankrupt_country_fields(state: GameState, country_id: int) -> None:
    countries = state.tables["sp2_countries"]
    match = pl.col("id") == country_id
    assignments: list[tuple[str, float]] = [
        *((col, BANKRUPT_PROGRAM_RATIO) for col in _RATIO_25_COLUMNS),
        *((col, 0.0) for col in _RATIO_ZERO_COLUMNS),
        ("personal_income_tax", BANKRUPT_PERSONAL_TAX),
        ("inflation_level", BANKRUPT_INFLATION),
        ("interest_level", BANKRUPT_INTEREST),
        ("budget_expense_debt", 0.0),
    ]
    bal_col = balance_field(countries.columns)
    if bal_col is not None:
        assignments.append((bal_col, 0.0))
    updates = [
        pl.when(match)
        .then(pl.lit(val, dtype=countries.schema[col]))
        .otherwise(pl.col(col))
        .alias(col)
        for col, val in assignments
        if col in countries.columns
    ]
    if updates:
        # The port stores projected receipts separately. Reprice the reset tax
        # without issuing a policy order or an extra treasury posting.
        state.update_table(
            "sp2_countries", refresh_income_tax(countries.with_columns(updates), match)
        )


@dataclass(frozen=True)
class _Settlement:
    accepted: bool


@atomic
def _settle_bankruptcy(state: GameState, country_id: int) -> _Settlement:
    """Commit the complete settlement or roll back every side effect."""
    countries = state.tables.get("sp2_countries")
    if countries is None or "id" not in countries.columns:
        return _Settlement(False)
    if countries.filter(pl.col("id") == country_id).height != 1:
        return _Settlement(False)

    _disband_non_infantry(state, country_id)
    _clear_covert_cells(state, country_id)
    _scale_regional_production(state, country_id)
    _leave_donor_aid_treaties(state, country_id)
    _clear_production_queue(state, country_id)
    _apply_bankrupt_country_fields(state, country_id)

    if state.globals.get(
        "sp2_player_country_id"
    ) == country_id and not state.globals.get("sp2_game_over"):
        raw_day = cast(object, state.globals.get("sp2_game_time_days", 0.0))
        state.globals["sp2_game_over"] = {
            "reason": "economic_failure",
            "country_id": country_id,
            "day": float(raw_day) if isinstance(raw_day, (int, float)) else 0.0,
        }
    return _Settlement(True)


def bankrupt_country(state: GameState, country_id: int) -> bool:
    """Apply all bankruptcy consequences in a single transaction."""
    return _settle_bankruptcy(state, country_id).accepted


def review_economic_failure(state: GameState) -> list[int]:
    """Check scheduled countries on their turn for SDK VerifyEconomicFailure."""
    if state.time.is_paused:
        return []
    scheduled = cast(
        list[tuple[int, float]], state.globals.get("sp2_scheduled_countries", ())
    )
    if not scheduled:
        return []
    raw_player = state.globals.get("sp2_player_country_id")
    player_id = raw_player if type(raw_player) is int else None
    bankrupted: list[int] = []
    seen: set[int] = set()
    for cid, _ in scheduled:
        if cid in seen:
            continue
        seen.add(cid)
        if verify_economic_failure(
            state,
            cid,
            is_human=(cid == player_id or foreign_principal(state, cid) is None),
        ) and bankrupt_country(state, cid):
            bankrupted.append(cid)
    return bankrupted
