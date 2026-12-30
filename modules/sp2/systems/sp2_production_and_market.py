"""SDK-verified SP2 military production queue, unit training, and used-unit marketplace.

Verified against SDK 1.5.7:
- sp2_unit_productor.cpp L89-325: GUnitProductor::Iterate, production capacity, CountryMilitaryProduction
- sp2_data_control_layer.cpp L2101-2244: SellUnit, BuyUnit (hostility & WeaponTradeEmbargo, 0.75 rebate, split)
- sp2_data_control_layer.cpp L2255-2470: BuildUnits (SellingUnitCostRatio=1.25, tech bonus cap 5.0, infantry pop)
- sp2_data_control_layer.cpp L2520-2572: CancelUnitProduction (c_fProductionRefundRate=0.90, infantry pop restore)
- sp2_unit_mover.cpp L2665-2756: TrainUnits (Recruit->Regular->Veteran->Elite progression & cost)
- sp2_constants.h L717, L733: c_fUsedUnitsRebates = 0.75, c_fProductionRefundRate = 0.90

Evidence boundary:
- ProductionSpeedCostModificator, TrainingUnitTime, and TrainingUnitCost reside in compiled
  `common_lib.lib` (not shipped as `.cpp` in SDK 1.5.7). OpenPower-SP2 uses documented, monotonic
  constants clearly labeled below.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

import polars as pl
from sp2.production_timing import ProductionStatus, ProductionWork, estimate_delivery
from sp2.systems.battle_orders import fighting
from sp2.systems.roster_costs import (
    roster_before,
    sync_roster_metrics,
    sync_upkeep,
)
from sp2.systems.sp2_combat_tables import (
    UNIT_CATEGORY_AIR,
    UNIT_CATEGORY_GROUND,
    UNIT_CATEGORY_INFANTRY,
    UNIT_CATEGORY_NAVAL,
    UNIT_CATEGORY_NUCLEAR,
    CombatLookupTables,
    UnitDesignSpec,
)
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    TREATY_WEAPON_TRADE,
    TREATY_WEAPON_TRADE_EMBARGO,
    active_war_pairs,
)
from sp2.systems.sp2_manpower import adjust_manpower
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_DEPLOYING,
    STATUS_READY,
    STATUS_READY_TO_DEPLOY,
)
from sp2.systems.sp2_research_and_design import (
    research_levels,
)
from sp2.systems.treaty_access import active_embargoes
from sp2.systems.unit_ids import next_unit_id, remember_unit_ids
from sp2.treasury import adjust_balance as _adjust_country_money
from sp2.treasury import balance_field
from src.shared.state import GameState

# Verified SDK 1.5.7 constants
USED_UNITS_REBATE = 0.75  # c_fUsedUnitsRebates (sp2_constants.h L717)
PRODUCTION_REFUND_RATE = 0.90  # c_fProductionRefundRate (sp2_constants.h L733)
FOREIGN_ORDER_POLICY = ("accept_foreign_orders", "refuse_foreign_orders")
MAX_TECH_PRODUCTION_BONUS = 5.0  # sp2_data_control_layer.cpp L2446

PRIORITY_ON_HOLD = 0
PRIORITY_LOW = 1
PRIORITY_NORMAL = 2
PRIORITY_HIGH = 3

# Documented fallback schedules for compiled common_lib TrainingUnitTime / TrainingUnitCost (Recruit..Elite)
TRAINING_DAYS_BY_TARGET_LEVEL: tuple[float, ...] = (0.0, 30.0, 60.0, 120.0)
TRAINING_COST_PER_UNIT_BY_TARGET_LEVEL: tuple[float, ...] = (0.0, 500.0, 1500.0, 4000.0)


def country_production_capacity(gdp_value: float, infrastructure: float) -> float:
    """Exact SDK GUnitProductor::Iterate capacity (sp2_unit_productor.cpp L110-119)."""
    pts = math.log10(max(1.0, float(gdp_value)) / 1_000_000_000.0)
    infra_bonus = -1.0 + 3.0 * float(infrastructure)
    if pts > 0.5:
        return max(0.5, pts + infra_bonus)
    if infra_bonus > 0.0:
        return max(0.0, pts + infra_bonus)
    return max(0.0, pts)


def country_military_production_value(gdp_value: float, economic_health: float) -> float:
    """Exact SDK GUnitProductor::CountryMilitaryProduction (sp2_unit_productor.cpp L309-314)."""
    return float(gdp_value) * 0.002 * float(economic_health)


def builder_capacity(gdp: object, infrastructure: object) -> float | None:
    """Use the same observed inputs for quotes, foreign planning and settlement."""
    if not isinstance(gdp, (int, float)) or not isinstance(infrastructure, (int, float)):
        return None
    if isinstance(gdp, bool) or isinstance(infrastructure, bool):
        return None
    if not math.isfinite(gdp) or gdp < 0 or not 0 <= infrastructure <= 1:
        return None
    return country_production_capacity(gdp, infrastructure)


def remaining_capacity(country: Mapping[str, Any], observations: Mapping[str, float]) -> float | None:
    """Read the builder's last allocation, including the interval that finished an order."""
    capacity = builder_capacity(country.get("gdp_value"), country.get("infrastructure"))
    if capacity is None or type(country.get("id")) is not int:
        return None
    available = observations.get(str(country["id"]))
    if available is not None:
        return available if type(available) in (int, float) and 0 <= available <= 1 else None
    return 1.0 if capacity > 0 else 0.0


def production_speed_cost_modifier(speed_level: int) -> float:
    """Monotonic cost multiplier for rush production speed levels (0 = normal, 1..3 = faster)."""
    return 1.0 + 0.25 * float(max(0, int(speed_level)))


def selling_ratio(tables: Mapping[str, pl.DataFrame]) -> float | None:
    cfg = tables.get("sp2_common_config")
    if cfg is None or cfg.height != 1 or "selling_unit_cost_ratio" not in cfg:
        return None
    ratio = cfg["selling_unit_cost_ratio"].item()
    if type(ratio) not in (float, int) or not math.isfinite(ratio) or ratio < 1:
        return None
    return float(ratio)


def _production_info(state: GameState, unit_type_id: int) -> tuple[float, float]:
    """Return `(time_before_production_days, units_per_day)` from sp2_production_table."""
    tbl = state.tables.get("sp2_production_table")
    if tbl is not None and not tbl.is_empty():
        m = tbl.filter(pl.col("unit_type_id").cast(pl.Int64) == int(unit_type_id))
        if not m.is_empty():
            return (
                float(m["time_before_production_days"][0] or 15.0),
                float(m["units_per_day"][0] or 1.0),
            )
    return 15.0, 1.0


def blocked_weapon_sellers(tables: Mapping[str, pl.DataFrame], buyer: int) -> dict[int, str]:
    """Use the same seller-to-buyer direction for the SDK list and purchase checks."""
    pairs = active_embargoes(tables.get("sp2_treaties"), TREATY_WEAPON_TRADE_EMBARGO)
    # Older saves may carry explicit restrictions independently of treaties.
    explicit = tables.get("sp2_embargoes")
    if explicit is not None:
        for row in explicit.iter_rows(named=True):
            if row.get("weapon_embargo", row.get("is_active", False)):
                pairs.add((int(row["source_country_id"]), int(row["target_country_id"])))
    blocked = {seller: "Weapon trade embargo" for seller, target in pairs if target == buyer}
    for seller, target in active_war_pairs(tables.get("sp2_wars")):
        if target == buyer:
            blocked[seller] = "Cannot buy units from a hostile country"
    return blocked


def foreign_policy_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, accepting: bool,
) -> str | None:
    countries = tables.get("sp2_countries")
    if countries is None or not {"id", "activated", "accept_foreign_order"} <= set(countries.columns):
        return "Foreign order policy unavailable"
    matches = countries.filter(pl.col("id") == actor)
    if matches.height != 1 or matches["activated"].item() is not True:
        return "Inactive or ambiguous producer"
    current = matches["accept_foreign_order"].item()
    if type(current) is not bool or current == accepting:
        return "Foreign order policy unavailable or unchanged"
    return None


def _supply_partners(treaties: pl.DataFrame | None, buyer: int) -> set[int]:
    if treaties is None or not {"treaty_type", "is_active", "side_a_active"} <= set(treaties.columns):
        return set()
    members: set[int] = set()
    for row in treaties.iter_rows(named=True):
        if row["is_active"] is not True or row["treaty_type"] not in (TREATY_ALLIANCE, TREATY_WEAPON_TRADE):
            continue
        active = set(row["side_a_active"] or ()) - set(row.get("side_a_suspended") or ())
        if buyer in active:
            members.update(active)
    members.discard(buyer)
    return members


def _available_producers(countries: pl.DataFrame | None, buyer: int) -> set[int]:
    if countries is None or not {"id", "activated", "accept_foreign_order"} <= set(countries.columns):
        return set()
    balance = balance_field(countries.columns)
    if not balance or not countries.schema[balance].is_numeric():
        return set()
    if any(countries.schema[field] != pl.Boolean for field in ("accept_foreign_order", "activated")):
        return set()
    eligible = countries.select("id", "activated", "accept_foreign_order", balance).filter(
        pl.col("id").is_unique() & pl.col("activated") & pl.col(balance).is_finite()
    )
    if buyer not in eligible["id"]:
        return set()
    return set(eligible.filter(pl.col("accept_foreign_order"))["id"])


def foreign_builders(tables: Mapping[str, pl.DataFrame], buyer: int) -> set[int]:
    """SDK CountryCanOrderNewUnitsFrom, with the existing seller embargo checks."""
    partners = _supply_partners(tables.get("sp2_treaties"), buyer)
    if not partners or selling_ratio(tables) is None:
        return set()
    partners.intersection_update(_available_producers(tables.get("sp2_countries"), buyer))
    return partners - blocked_weapon_sellers(tables, buyer).keys()


def export_types(tables: Mapping[str, pl.DataFrame]) -> set[int]:
    # SDK GUnitProductionWindow::UpdateDesignList excludes foreign infantry and nuclear units.
    definitions = tables.get("sp2_unit_type_defs")
    if definitions is None or not {"id", "category"} <= set(definitions.columns):
        return set()
    return {
        kind for kind, category in definitions.select("id", "category").iter_rows()
        if category in (UNIT_CATEGORY_GROUND, UNIT_CATEGORY_AIR, UNIT_CATEGORY_NAVAL)
    }


def foreign_order_blocker(
    tables: Mapping[str, pl.DataFrame], buyer: int, builder: int, design_id: int,
    qty: int, speed: int, priority: int, *, managed: bool = False,
) -> str | None:
    if builder not in foreign_builders(tables, buyer):
        return "Foreign builder unavailable"
    # SDK sp2_ai.cpp:2046 uses normal priority. The player window sends high.
    allowed = (PRIORITY_NORMAL, PRIORITY_HIGH) if managed else (PRIORITY_HIGH,)
    if speed != 0 or priority not in allowed or not 1 <= qty <= 1_000_000:
        return "Invalid foreign order speed, priority or quantity"
    designs = tables.get("sp2_unit_designs")
    if designs is None or not {"design_id", "designer_id", "unit_type_id", "cost"} <= set(designs.columns):
        return "Missing foreign design"
    matches = designs.filter(pl.col("design_id") == design_id)
    if matches.height != 1:
        return "Missing or ambiguous foreign design"
    design = matches.row(0, named=True)
    if design["designer_id"] not in (0, builder) or design["unit_type_id"] not in export_types(tables):
        return "Design unavailable from this builder"
    price = design["cost"]
    ratio = selling_ratio(tables)
    if type(price) not in (float, int) or price <= 0 or ratio is None or not math.isfinite(qty * price * ratio):
        return "Invalid foreign production quote"
    return None


def reserve_group_id(tables: Mapping[str, pl.DataFrame], country_id: int) -> int | None:
    """Return the unique permanent reserve, rejecting ambiguous or malformed rosters."""
    groups = tables.get("sp2_unit_groups")
    if groups is None or not {"group_id", "owner_id", "region_id", "status"}.issubset(groups.columns):
        return None
    matches = groups.filter((pl.col("owner_id") == country_id) & (pl.col("status") == STATUS_READY_TO_DEPLOY))
    if matches.height != 1:
        return None
    row = matches.row(0, named=True)
    gid = row["group_id"]
    if type(gid) is not int or gid <= 0 or row["region_id"] != 0 or groups.filter(pl.col("group_id") == gid).height != 1:
        return None
    return gid


def with_group_counts(groups: pl.DataFrame, units: pl.DataFrame, group_ids: set[int]) -> pl.DataFrame:
    if "unit_count" not in groups.columns:
        return groups
    counts = {gid: units.filter(pl.col("group_id") == gid).height for gid in group_ids}
    return groups.with_columns(
        pl.col("group_id").replace_strict(counts, default=pl.col("unit_count"), return_dtype=groups.schema["unit_count"]).alias("unit_count")
    )


@dataclass(frozen=True)
class ProductionOrderResult:
    accepted: bool
    reason: str
    request_id: int = 0
    total_cost: float = 0.0


def _production_bonus(
    tables: Mapping[str, pl.DataFrame], builder: int, category: int, design: UnitDesignSpec,
) -> float:
    # SDK L2356-2446: bonus_from_tech = min(country_tech_sum / design_tech_sum, 5.0)
    if category == UNIT_CATEGORY_INFANTRY:
        tech_bonus = 1.0
    else:
        unlocked = research_levels(tables.get("sp2_country_research"), builder, category)
        spec_vals = {
            "speed_and_maneuverability": design.speed_lvl,
            "sensors": design.sensors_lvl,
            "gun_range": design.gun_range_lvl,
            "gun_precision": design.gun_precision_lvl,
            "gun_damage": design.gun_damage_lvl,
            "missile_payload": design.missile_payload_lvl,
            "missile_range": design.missile_range_lvl,
            "missile_precision": design.missile_precision_lvl,
            "missile_damage": design.missile_damage_lvl,
            "stealth": design.stealth_lvl,
            "countermeasures": design.countermeasures_lvl,
            "armor": design.armor_lvl,
        }
        d_sum = sum(v for v in spec_vals.values() if v > 0)
        c_sum = sum(unlocked.get(k, 1.0) for k, v in spec_vals.items() if v > 0)
        tech_bonus = min(MAX_TECH_PRODUCTION_BONUS, (c_sum / d_sum) if d_sum > 0 else 1.0)
        tech_bonus = max(0.1, tech_bonus)
    return tech_bonus


def _quote_row(
    table: pl.DataFrame | None, key: str, value: int, *columns: str,
) -> tuple[Any, ...] | None:
    if table is None or not {key, *columns} <= set(table.columns):
        return None
    match = table.select(key, *columns).filter(pl.col(key) == value)
    return match.row(0)[1:] if match.height == 1 else None


def _work(
    row: Mapping[str, Any], design_types: Mapping[int, int], rates: Mapping[int, tuple[float, float]],
) -> ProductionWork | None:
    kind = design_types.get(row["design_id"])
    if kind is None or kind not in rates:
        return None
    setup, output = rates[kind]
    age, accumulated, bonus = row["days_in_production"], row["qty_accumulated"], row["bonus_from_tech"]
    if any(type(x) not in (int, float) or not math.isfinite(x) for x in (setup, output, age, accumulated, bonus)):
        return None
    if (
        setup <= 0 or output <= 0 or bonus <= 0 or not math.isfinite(output * bonus) or age < 0
        # The v7 producer ships only above one outstanding unit. A final
        # whole unit can still await the next allocation (SDK lines 185–191).
        or not 0 <= row["qty_shipped"] <= accumulated <= row["qty_wanted"]
        or row["qty_shipped"] >= row["qty_wanted"]
    ):
        return None
    points = 0 if row["priority"] == PRIORITY_ON_HOLD else row["production_speed"] + 1
    return ProductionWork(
        row["request_id"], setup, age, row["qty_wanted"], row["qty_shipped"], accumulated, points, output * bonus,
    )


def production_status(
    tables: Mapping[str, pl.DataFrame], builder: int, draft: dict[str, Any] | None = None,
) -> dict[int, ProductionStatus]:
    """Estimate one producer's complete schedule, including orders from other buyers."""
    producer = _quote_row(tables.get("sp2_countries"), "id", builder, "gdp_value", "infrastructure")
    capacity = builder_capacity(*producer) if producer else None
    if capacity is None:
        return {}
    queue = tables.get("sp2_production_queue")
    rows = []
    if queue is not None and not queue.is_empty():
        fields = (
            "request_id", "builder_country_id", "destination_country_id", "design_id", "qty_wanted",
            "qty_shipped", "priority", "production_speed", "days_in_production", "qty_accumulated", "bonus_from_tech",
        )
        if not set(fields) <= set(queue.columns):
            return {}
        selected_queue = queue.filter(pl.col("builder_country_id") == builder).select(fields)
        if any(selected_queue.null_count().row(0)):
            return {}
        rows = selected_queue.to_dicts()
    if draft is not None:
        _insert_request(rows, draft)
    designs = tables.get("sp2_unit_designs")
    rates = tables.get("sp2_production_table")
    rate_keys = ("unit_type_id", "time_before_production_days", "units_per_day")
    if (
        not rows or designs is None or rates is None
        or not {"design_id", "unit_type_id"} <= set(designs.columns)
        or not set(rate_keys) <= set(rates.columns)
    ):
        return {}
    selected = designs.select("design_id", "unit_type_id").filter(
        pl.col("design_id").is_in([row["design_id"] for row in rows])
    )
    design_types = dict(selected.iter_rows())
    by_type = {key: (setup, output) for key, setup, output in rates.select(rate_keys).iter_rows()}
    if len(design_types) != selected.height or len(by_type) != rates.height:
        return {}
    work = []
    for row in rows:
        job = _work(row, design_types, by_type)
        if job is None:
            # Missing work ahead can delay every later request.
            break
        work.append(job)
    return estimate_delivery(work, capacity)


def production_days(
    tables: Mapping[str, pl.DataFrame], builder: int, item: Mapping[str, Any], qty: int, speed: int,
    *, buyer: int | None = None, priority: int = PRIORITY_NORMAL,
) -> int | None:
    """Quote a draft at its actual insertion point without modifying the snapshot."""
    if not item or qty <= 0 or priority == PRIORITY_ON_HOLD:
        return None
    design = UnitDesignSpec.from_row(item["design_id"], item)
    kind = _quote_row(tables.get("sp2_unit_type_defs"), "id", design.unit_type_id, "category")
    if not kind or type(kind[0]) is not int:
        return None
    draft = {
        "request_id": 0, "builder_country_id": builder,
        "destination_country_id": builder if buyer is None else buyer,
        "design_id": item["design_id"], "qty_wanted": qty, "qty_shipped": 0,
        "qty_accumulated": 0.0, "days_in_production": 0.0,
        "production_speed": speed, "priority": priority,
        "bonus_from_tech": _production_bonus(tables, builder, kind[0], design),
    }
    status = production_status(tables, builder, draft).get(0)
    return status.days if status else None


def queue_full(tables: Mapping[str, pl.DataFrame], buyer: int) -> bool:
    # GUnitProductionWindow::UpdateSelectedDesign limits the ordering player's visible list.
    queue = tables.get("sp2_production_queue")
    if queue is None or queue.height < 50:
        return False
    return ((queue["builder_country_id"] == buyer) | (queue["destination_country_id"] == buyer)).sum() >= 50


def _queue_rank(row: Mapping[str, Any]) -> int:
    # SDK sp2_unit_productor.cpp:407–461 keeps exports first, FIFO within each priority.
    return PRIORITY_HIGH + 1 if row["builder_country_id"] != row["destination_country_id"] else row["priority"]


def _insert_request(rows: list[dict[str, Any]], request: dict[str, Any]) -> None:
    builder_country_id = request["builder_country_id"]
    position = next(
        (i for i, row in enumerate(rows) if row["builder_country_id"] == builder_country_id
         and _queue_rank(row) < _queue_rank(request)),
        len(rows),
    )
    rows.insert(position, request)


def priority_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, request_id: int, priority: int,
) -> str | None:
    queue = tables.get("sp2_production_queue")
    if not 0 <= priority <= PRIORITY_HIGH or request_id <= 0:
        return "Invalid production priority or request"
    if queue is None or not {"request_id", "builder_country_id", "priority"} <= set(queue.columns):
        return "Production queue unavailable"
    found = queue.filter(pl.col("request_id") == request_id)
    if found.height != 1 or found["builder_country_id"].item() != actor:
        return "Only the producer may change production priority"
    if found["priority"].item() == priority:
        return "Priority unchanged"
    return None


def change_priority(state: GameState, actor: int, request_id: int, priority: int) -> tuple[bool, str]:
    error = priority_blocker(state.tables, actor, request_id, priority)
    if error:
        return False, error
    # SDK ChangeUnitProductionPriority re-inserts the existing order without a refund.
    queue = state.tables["sp2_production_queue"]
    rows = queue.to_dicts()
    index = next(i for i, row in enumerate(rows) if row["request_id"] == request_id)
    request = rows.pop(index)
    request["priority"] = priority
    _insert_request(rows, request)
    state.update_table("sp2_production_queue", pl.DataFrame(rows, schema=queue.schema))
    return True, "Production on hold" if priority == PRIORITY_ON_HOLD else "Production priority updated"


def strategic_production_blocker(
    tables: Mapping[str, pl.DataFrame], destination: int, nuclear: bool,
) -> str | None:
    if nuclear is not True:
        return "Strategic production disabled"
    countries = tables.get("sp2_countries")
    if countries is None or not {"id", "nuclear_ready"} <= set(countries.columns):
        return "Nuclear research incomplete"
    records = countries.filter(pl.col("id") == destination)["nuclear_ready"]
    level = records.item() if len(records) == 1 else None
    if type(level) not in (float, int) or level != 1:
        return "Nuclear research incomplete"
    return None


def order_unit_production(
    state: GameState,
    builder_country_id: int,
    destination_country_id: int,
    design_id: int,
    qty: int,
    *,
    production_speed: int = 0,
    priority: int = PRIORITY_NORMAL,
    managed: bool = False,
) -> ProductionOrderResult:
    """SDK GDataControlLayer::BuildUnits (sp2_data_control_layer.cpp L2255-2470)."""
    if int(builder_country_id) <= 0 or int(destination_country_id) <= 0 or int(qty) <= 0:
        return ProductionOrderResult(False, "Invalid builder, destination, or quantity")

    if queue_full(state.tables, destination_country_id):
        return ProductionOrderResult(False, "Production queue full")
    tables = CombatLookupTables.from_state(state)
    if int(design_id) not in tables.designs:
        return ProductionOrderResult(False, f"Design {design_id} not found")
    design = tables.design(int(design_id))
    unit_type = tables.unit_type(design.unit_type_id)

    strategic = unit_type.category == UNIT_CATEGORY_NUCLEAR or design.unit_type_id == 20
    if strategic and (blocker := strategic_production_blocker(
        state.tables, destination_country_id, state.globals.get("sp2_nuclear_allowed", True),
    )):
        return ProductionOrderResult(False, blocker)

    if int(builder_country_id) != int(destination_country_id):
        blocker = foreign_order_blocker(
            state.tables, destination_country_id, builder_country_id, design_id,
            qty, production_speed, priority, managed=managed,
        )
        if blocker:
            return ProductionOrderResult(False, blocker)

    if reserve_group_id(state.tables, destination_country_id) is None:
        return ProductionOrderResult(False, "Missing or ambiguous reserve group")
    if unit_type.category == UNIT_CATEGORY_INFANTRY:
        error = adjust_manpower(state, destination_country_id, -qty)
        if error:
            return ProductionOrderResult(False, error)
    base_cost = float(qty) * design.cost * production_speed_cost_modifier(production_speed)
    if int(builder_country_id) != int(destination_country_id):
        ratio = selling_ratio(state.tables)
        if ratio is None:
            return ProductionOrderResult(False, "Missing foreign production price")
        ratio_cost = base_cost * ratio
        _adjust_country_money(state, int(destination_country_id), -ratio_cost)
        _adjust_country_money(state, int(builder_country_id), ratio_cost - base_cost)
        charged = ratio_cost
    else:
        _adjust_country_money(state, int(builder_country_id), -base_cost)
        charged = base_cost

    tech_bonus = _production_bonus(state.tables, builder_country_id, unit_type.category, design)

    queue = state.tables.get("sp2_production_queue")
    rows = queue.to_dicts() if (queue is not None and not queue.is_empty()) else []
    # A delayed cancel must not address a replacement order after the queue drains.
    next_id = max(
        int(state.globals.get("sp2_production_last_id", 0)),
        max((int(r["request_id"]) for r in rows), default=0),
    ) + 1
    request = {
        "request_id": next_id,
        "builder_country_id": int(builder_country_id),
        "destination_country_id": int(destination_country_id),
        "design_id": int(design_id),
        "qty_wanted": int(qty),
        "qty_shipped": 0,
        "qty_accumulated": 0.0,
        "days_in_production": 0.0,
        "production_speed": max(0, int(production_speed)),
        "priority": int(priority),
        "bonus_from_tech": float(tech_bonus),
    }
    _insert_request(rows, request)
    state.update_table("sp2_production_queue", pl.DataFrame(rows))
    state.globals["sp2_production_last_id"] = next_id
    return ProductionOrderResult(True, "Production order queued", request_id=next_id, total_cost=charged)


def cancel_unit_production(
    state: GameState,
    cancelling_country_id: int,
    request_id: int,
    *,
    sabotage: bool = False,
) -> tuple[bool, str]:
    """SDK GDataControlLayer::CancelUnitProduction (sp2_data_control_layer.cpp L2520-2572)."""
    queue = state.tables.get("sp2_production_queue")
    if queue is None or queue.is_empty():
        return False, "Production queue is empty"
    rows = queue.to_dicts()
    req = next((r for r in rows if int(r["request_id"]) == int(request_id)), None)
    if req is None:
        return False, f"Production request {request_id} not found"

    builder = int(req["builder_country_id"])
    dest = int(req["destination_country_id"])
    if int(cancelling_country_id) not in (builder, dest):
        return False, "Unauthorized to cancel this production request"

    ratio = selling_ratio(state.tables) if builder != dest else 1.0
    if not sabotage and ratio is None:
        return False, "Missing foreign production price"

    remaining = max(0, int(req["qty_wanted"]) - int(req["qty_shipped"]))
    tables = CombatLookupTables.from_state(state)
    design = tables.design(int(req["design_id"]))
    unit_type = tables.unit_type(design.unit_type_id)

    if unit_type.category == UNIT_CATEGORY_INFANTRY and remaining > 0:
        error = adjust_manpower(state, dest, remaining)
        if error:
            return False, error

    if not sabotage and remaining > 0:
        rem_val = float(remaining) * design.cost * production_speed_cost_modifier(int(req["production_speed"]))
        if builder == dest:
            _adjust_country_money(state, builder, rem_val * PRODUCTION_REFUND_RATE)
        else:
            assert ratio is not None
            markup = (rem_val * ratio) - rem_val
            if int(cancelling_country_id) == builder:
                _adjust_country_money(state, builder, -markup)
            _adjust_country_money(state, dest, rem_val * PRODUCTION_REFUND_RATE)

    kept = [r for r in rows if int(r["request_id"]) != int(request_id)]
    state.update_table("sp2_production_queue", pl.DataFrame(kept, schema=queue.schema) if kept else queue.clear())
    return True, "Production request cancelled"


def _ship_completed_units(
    state: GameState, destination_country_id: int, design_id: int, qty: int,
    *, status_ready: int = STATUS_READY,
) -> int:
    """Place newly produced units in the destination's permanent reserve."""
    if qty <= 0:
        return 0
    gid = reserve_group_id(state.tables, destination_country_id)
    if gid is None:
        return 0
    groups = state.tables["sp2_unit_groups"]
    units = state.tables.get("sp2_units")
    if units is None:
        units = pl.DataFrame(schema={"unit_id": pl.Int64, "owner_id": pl.Int64,
                                     "group_id": pl.Int64, "design_id": pl.Int64,
                                     "qty": pl.Int64, "training": pl.Int64})
    required = {"unit_id", "owner_id", "group_id", "design_id", "qty", "training"}
    if not required.issubset(units.columns):
        return 0
    next_uid = next_unit_id(state)
    row = {col: None for col in units.columns}
    row.update(unit_id=next_uid, owner_id=destination_country_id, group_id=gid,
               design_id=design_id, qty=qty, training=0)
    if "hp" in row:
        tables = CombatLookupTables.from_state(state)
        row["hp"] = qty * max(1, tables.unit_type(tables.design(design_id).unit_type_id).hp)
    if "no_more_missiles_day" in row:
        row["no_more_missiles_day"] = -1.0
    result = pl.concat([units, pl.DataFrame([row], schema=units.schema)])
    state.update_table("sp2_unit_groups", with_group_counts(groups, result, {gid}))
    state.update_table("sp2_units", result)
    remember_unit_ids(state)
    return next_uid


def iterate_unit_production(state: GameState, dt_days: float, *, status_ready: int = STATUS_READY) -> int:
    """SDK GUnitProductor::Iterate (sp2_unit_productor.cpp L89-225), returning total units shipped."""
    if dt_days < 1e-4:
        return 0
    queue = state.tables.get("sp2_production_queue")
    if queue is None or queue.is_empty():
        state.globals.pop("sp2_production_remaining", None)
        return 0

    countries = state.tables.get("sp2_countries")
    cap_by_cid: dict[int, float] = {}
    if countries is not None and {"id", "gdp_value", "infrastructure"} <= set(countries.columns):
        builders = countries.select("id", "gdp_value", "infrastructure").filter(
            pl.col("id").is_in(queue["builder_country_id"].implode()), pl.col("id").is_unique(),
        )
        # Zero infrastructure is a real input. A truthiness fallback used
        # to produce equipment even when the same queue had no delivery date.
        cap_by_cid = {
            cid: capacity for cid, gdp, infra in builders.iter_rows()
            if (capacity := builder_capacity(gdp, infra)) is not None
        }

    tables = CombatLookupTables.from_state(state)
    rows = queue.to_dicts()
    rem_cap = cap_by_cid.copy()
    kept: list[dict[str, Any]] = []
    before = roster_before(state)
    total_shipped = 0
    recipients: set[int] = set()

    for req in rows:
        builder = int(req["builder_country_id"])
        req["days_in_production"] = float(req["days_in_production"]) + float(dt_days)
        if int(req["priority"]) == PRIORITY_ON_HOLD or rem_cap.get(builder, 0.0) <= 0.0:
            kept.append(req)
            continue

        design = tables.design(int(req["design_id"]))
        init_days, units_per_day = _production_info(state, design.unit_type_id)
        if float(req["days_in_production"]) <= init_days:
            kept.append(req)
            continue

        speed_pts = float(int(req["production_speed"]) + 1)
        pts_used = min(rem_cap[builder], speed_pts)
        rem_cap[builder] -= pts_used

        produced = float(dt_days) * pts_used * units_per_day * float(req.get("bonus_from_tech", 1.0))
        req["qty_accumulated"] = float(req["qty_accumulated"]) + produced
        unshipped = float(req["qty_accumulated"]) - float(int(req["qty_shipped"]))

        if unshipped >= 1.0:
            rem_needed = int(req["qty_wanted"]) - int(req["qty_shipped"])
            to_ship = min(rem_needed, math.floor(unshipped))
            if to_ship > 0:
                shipped = _ship_completed_units(
                    state, int(req["destination_country_id"]), int(req["design_id"]), to_ship, status_ready=status_ready
                )
                if shipped:
                    recipients.add(int(req["destination_country_id"]))
                    req["qty_shipped"] = int(req["qty_shipped"]) + to_ship
                    total_shipped += to_ship

        if int(req["qty_shipped"]) < int(req["qty_wanted"]):
            kept.append(req)

    # SDK sp2_unit_productor.cpp:283–287 measures unused points after allocation.
    # A finished request may have consumed capacity even though it left the queue.
    state.globals["sp2_production_remaining"] = {
        str(cid): left / cap_by_cid[cid] if cap_by_cid[cid] > 0 else 0.0
        for cid, left in rem_cap.items()
    }
    state.update_table("sp2_production_queue", pl.DataFrame(kept, schema=queue.schema) if kept else queue.clear())
    if total_shipped > 0:
        sync_roster_metrics(state, before, recipients)
    return total_shipped


def _reserve_transfer(
    state: GameState, owner: int, selected: pl.DataFrame,
) -> tuple[pl.DataFrame, pl.DataFrame] | str | None:
    # SDK SellUnit and TrainUnits remove a field group when its last
    # member enters the permanent deployment group. Check all groups first.
    reserve = reserve_group_id(state.tables, owner)
    if reserve is None:
        return "Missing or ambiguous reserve group"
    groups = state.tables["sp2_unit_groups"]
    units = state.tables["sp2_units"]
    sources = set(selected["group_id"])
    affected = groups.filter(pl.col("group_id").is_in(list(sources)))
    if (
        affected.height != len(sources) or affected["group_id"].n_unique() != len(sources)
        or set(affected["owner_id"]) != {owner}
    ):
        return "Missing or ambiguous source group"
    for gid, region, status in affected.select("group_id", "region_id", "status").iter_rows():
        if status in (STATUS_ATTACKING, STATUS_DEPLOYING) or fighting(state.tables, owner, region, status, gid):
            return "Unit is deployed in combat or in transit"
    missiles = state.tables.get("sp2_missiles")
    ids = selected["unit_id"].to_list()
    if missiles is not None and "sub_id" in missiles and missiles["sub_id"].is_in(ids).any():
        return "Remove assigned missiles before transfer"
    if sources == {reserve}:
        return None
    units = units.with_columns(
        pl.when(pl.col("unit_id").is_in(ids))
        .then(pl.lit(reserve, dtype=units.schema["group_id"]))
        .otherwise(pl.col("group_id")).alias("group_id")
    )
    emptied = sources.difference(units["group_id"])
    if emptied:
        groups = groups.filter(~pl.col("group_id").is_in(list(emptied)))
    return with_group_counts(groups, units, sources | {reserve}), units


def _apply_transfer(state: GameState, transfer: tuple[pl.DataFrame, pl.DataFrame] | None) -> None:
    if transfer is not None:
        state.update_table("sp2_unit_groups", transfer[0])
        state.update_table("sp2_units", transfer[1])


# A quote binds each unit to the group, quantity and grade seen by the player.
TrainingSelection = tuple[tuple[int, int, int, int], ...]


def training_terms(selection: TrainingSelection) -> tuple[float, float]:
    """SDK sp2_data_control_layer.cpp:2108–2151 quotes the slowest concurrent course."""
    return (
        sum(TRAINING_COST_PER_UNIT_BY_TARGET_LEVEL[level + 1] * qty for _, _, qty, level in selection),
        max(TRAINING_DAYS_BY_TARGET_LEVEL[level + 1] for _, _, _, level in selection),
    )


def _training_selection(
    units: pl.DataFrame, unit_id: int, expected: TrainingSelection,
) -> pl.DataFrame | str:
    if not isinstance(expected, (tuple, list)) or len(expected) > units.height:
        return "Invalid training selection"
    if not expected:
        selected = units.filter(pl.col("unit_id") == unit_id)
        return selected if selected.height == 1 else f"Unit {unit_id} not found"
    if not all(
        isinstance(entry, (tuple, list)) and len(entry) == 4
        and all(type(value) is int and 0 <= value < 2**63 for value in entry)
        and min(entry[:3]) > 0 and entry[3] < 3
        for entry in expected
    ):
        return "Invalid training terms"
    ids = [entry[0] for entry in expected]
    if ids[0] != unit_id or len(set(ids)) != len(ids):
        return "Invalid training selection"
    selected = units.filter(pl.col("unit_id").is_in(ids))
    actual = selected.select("unit_id", "group_id", "qty", "training").rows()
    if len(actual) != len(ids) or set(actual) != {tuple(entry) for entry in expected}:
        return "Unit selection changed. Review training again"
    return selected


def order_unit_training(
    state: GameState, actor_country_id: int, unit_id: int, expected: TrainingSelection = (),
) -> tuple[bool, str]:
    """SDK GUnitMover::TrainUnits (sp2_unit_mover.cpp L2665-2756)."""
    units = state.tables.get("sp2_units")
    if units is None or units.is_empty():
        return False, "Missing sp2_units"
    selected = _training_selection(units, unit_id, expected)
    if isinstance(selected, str):
        return False, selected
    if set(selected["owner_id"]) != {actor_country_id}:
        return False, "Unauthorized to train unit"
    if not set(selected["training"]) <= {0, 1, 2}:
        return False, "Unit is already Elite or has an invalid grade"
    if selected["qty"].null_count() or selected["qty"].min() <= 0:
        return False, "Invalid training quantity"
    designs = state.tables.get("sp2_unit_designs")
    if designs is not None and "unit_type_id" in designs:
        missiles = designs.filter(pl.col("unit_type_id") == 20)["design_id"]
        if selected["design_id"].is_in(missiles.to_list()).any():
            return False, "Ballistic missiles cannot train"

    ids = selected["unit_id"].to_list()
    selling = state.tables.get("sp2_selling_units")
    if selling is not None and not selling.is_empty() and selling["unit_id"].is_in(ids).any():
        return False, "Remove unit from sale before training"
    queue = state.tables.get("sp2_training_queue")
    if queue is not None and not queue.is_empty() and queue["unit_id"].is_in(ids).any():
        return False, "Unit is already in training"

    transfer = _reserve_transfer(state, actor_country_id, selected)
    if isinstance(transfer, str):
        return False, transfer
    countries = state.tables.get("sp2_countries")
    if countries is None or balance_field(countries.columns) is None:
        return False, "Missing treasury"
    selection = tuple(selected.select("unit_id", "group_id", "qty", "training").iter_rows())
    cost, _ = training_terms(selection)
    day = float(state.globals.get("sp2_game_time_days", 0.0))
    courses = pl.DataFrame(
        [
            (uid, actor_country_id, level, level + 1, day, day + TRAINING_DAYS_BY_TARGET_LEVEL[level + 1])
            for uid, _, _, level in selection
        ],
        schema=["unit_id", "owner_id", "previous_training", "target_training", "start_day", "completion_day"],
        orient="row",
    )
    if queue is not None and not queue.is_empty():
        courses = queue.vstack(courses.select(queue.columns).cast(queue.schema))
    before = roster_before(state)
    _apply_transfer(state, transfer)
    _adjust_country_money(state, actor_country_id, -cost)
    state.update_table("sp2_training_queue", courses)
    sync_upkeep(state, before, {actor_country_id})
    return True, "Unit training started" if len(ids) == 1 else f"Training started for {len(ids)} units"


def iterate_unit_training(state: GameState, cur_day: float) -> int:
    """Complete unit training entries whose `completion_day <= cur_day`."""
    tqueue = state.tables.get("sp2_training_queue")
    units = state.tables.get("sp2_units")
    if tqueue is None or tqueue.is_empty() or units is None or units.is_empty():
        return 0

    due = pl.col("completion_day") <= cur_day
    finished = tqueue.filter(due)
    if finished.is_empty():
        return 0
    targets = finished.filter(pl.col("unit_id").is_in(units["unit_id"].implode()))
    if targets.is_empty():
        return 0
    # Preserve queue order for legacy duplicates. Project just the completed
    # grades so unrelated unit records keep their original schema and values.
    grades = targets.unique("unit_id", keep="last")
    current = pl.col("training") if "training" in units.columns else pl.lit(None, dtype=pl.Int64)
    revised = pl.col("unit_id").replace_strict(
        grades["unit_id"], grades["target_training"].clip(upper_bound=3),
        default=current, return_dtype=units.schema.get("training", pl.Int64),
    )
    before = roster_before(state)
    owners = units.filter(pl.col("unit_id").is_in(grades["unit_id"].implode()))["owner_id"]
    state.update_table("sp2_units", units.with_columns(revised.alias("training")))
    state.update_table("sp2_training_queue", tqueue.filter(~due))
    sync_upkeep(state, before, set(owners))
    return targets.height


def toggle_sell_unit(state: GameState, actor_country_id: int, unit_id: int) -> tuple[bool, str]:
    """SDK GDataControlLayer::SellUnit (sp2_data_control_layer.cpp L2101-2154)."""
    units = state.tables.get("sp2_units")
    if units is None or units.is_empty():
        return False, "Missing sp2_units"

    u_match = units.filter(pl.col("unit_id").cast(pl.Int64) == int(unit_id))
    if u_match.height != 1:
        return False, f"Unit {unit_id} not found"
    u = u_match.to_dicts()[0]
    if int(u["owner_id"]) != int(actor_country_id):
        return False, "Unauthorized to sell unit"

    selling = state.tables.get("sp2_selling_units")
    before = roster_before(state)
    s_rows = selling.to_dicts() if (selling is not None and not selling.is_empty()) else []
    if any(int(r["unit_id"]) == int(unit_id) for r in s_rows):
        kept = [r for r in s_rows if int(r["unit_id"]) != int(unit_id)]
        state.update_table(
            "sp2_selling_units",
            pl.DataFrame(kept) if kept else pl.DataFrame(schema={"id": pl.Int64, "unit_id": pl.Int64}),
        )
        sync_upkeep(state, before, {actor_country_id})
        return True, "Unit removed from marketplace"

    training = state.tables.get("sp2_training_queue")
    if training is not None and not training.is_empty() and unit_id in training["unit_id"]:
        return False, "Unit is still in training"
    transfer = _reserve_transfer(state, actor_country_id, u_match)
    if isinstance(transfer, str):
        return False, transfer
    _apply_transfer(state, transfer)

    next_id = max((int(r.get("id", 0)) for r in s_rows), default=0) + 1
    s_rows.append({"id": next_id, "unit_id": int(unit_id)})
    state.update_table("sp2_selling_units", pl.DataFrame(s_rows))
    sync_upkeep(state, before, {actor_country_id})
    return True, "Unit listed for sale"


def buy_used_unit(
    state: GameState,
    buyer_country_id: int,
    unit_id: int,
    qty: int,
    *,
    status_ready: int = STATUS_READY,
) -> tuple[bool, str]:
    """SDK GDataControlLayer::BuyUnit (sp2_data_control_layer.cpp L2163-2244)."""
    if int(buyer_country_id) <= 0 or int(qty) <= 0:
        return False, "Invalid buyer or quantity"

    selling = state.tables.get("sp2_selling_units")
    units = state.tables.get("sp2_units")
    if selling is None or selling.is_empty() or units is None or units.is_empty():
        return False, "Unit is not for sale"

    listing = selling.filter(pl.col("unit_id") == unit_id)
    if listing.height != 1:
        return False, "Unit listing missing or ambiguous"
    matching = units.filter(pl.col("unit_id") == unit_id)
    if matching.height != 1:
        return False, "Unit missing or ambiguous"
    u_row = matching.row(0, named=True)
    if int(u_row["qty"]) <= 0:
        return False, f"Unit {unit_id} not found"

    seller_id = int(u_row["owner_id"])
    if seller_id == int(buyer_country_id):
        return False, "Cannot buy own unit"
    reserve = reserve_group_id(state.tables, int(buyer_country_id))
    if reserve is None:
        return False, "Missing or ambiguous buyer reserve"
    groups = state.tables["sp2_unit_groups"]
    source = groups.filter(pl.col("group_id") == u_row["group_id"])
    if source.height != 1 or source["owner_id"].item() != seller_id:
        return False, "Missing or ambiguous seller group"
    blocker = blocked_weapon_sellers(state.tables, buyer_country_id).get(seller_id)
    if blocker:
        return False, blocker

    tables = CombatLookupTables.from_state(state)
    design = tables.design(int(u_row["design_id"]))
    old_qty = int(u_row["qty"])
    buy_qty = min(int(qty), old_qty)
    full = buy_qty == old_qty
    missiles = state.tables.get("sp2_missiles")
    if full and missiles is not None and "sub_id" in missiles.columns and missiles.filter(pl.col("sub_id") == unit_id).height:
        return False, "Remove assigned missiles before transfer"
    hp_per_unit = max(1, tables.unit_type(design.unit_type_id).hp)
    if not full and u_row.get("hp") is not None and int(u_row["hp"]) <= buy_qty * hp_per_unit:
        return False, "Invalid unit health for split"
    price = float(buy_qty) * design.cost * USED_UNITS_REBATE
    new = dict(u_row)
    new.update(owner_id=int(buyer_country_id), group_id=reserve, qty=buy_qty)
    if "hp" in new and new["hp"] is not None:
        new["hp"] = buy_qty * hp_per_unit
    rows = units.to_dicts()
    seller_row = next(row for row in rows if row["unit_id"] == unit_id)
    if full:
        seller_row.update(new)
    else:
        new["unit_id"] = next_unit_id(state)
        seller_row["qty"] = old_qty - buy_qty
        if seller_row.get("hp") is not None:
            seller_row["hp"] = int(seller_row["hp"]) - buy_qty * hp_per_unit
        if seller_row.get("missile_count") is not None:
            amount = seller_row["missile_count"] * buy_qty // old_qty
            new["missile_count"] = amount
            seller_row["missile_count"] -= amount
        rows.append(new)
    result = pl.DataFrame(rows, schema=units.schema)
    group_result = with_group_counts(groups, result, {int(cast(int, u_row["group_id"])), reserve})
    selling_result = selling.filter(pl.col("unit_id") != unit_id) if full else selling

    before = roster_before(state)
    _adjust_country_money(state, int(buyer_country_id), -price)
    _adjust_country_money(state, seller_id, price)
    state.update_table("sp2_unit_groups", group_result)
    state.update_table("sp2_units", result)
    if full:
        state.update_table("sp2_selling_units", selling_result)
    else:
        remember_unit_ids(state)
    sync_roster_metrics(state, before, {seller_id, buyer_country_id})
    return True, "Used unit purchased"
