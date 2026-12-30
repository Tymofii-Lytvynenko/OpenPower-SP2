"""Interactive orders require actual world data instead of simulator fixture defaults."""

from collections.abc import Mapping
from math import isfinite
from typing import TypeGuard

import polars as pl
from sp2.authority import valid_parameters
from sp2.design_rules import design_blocker, design_limits, design_types
from sp2.systems.battle_orders import active_battle
from sp2.systems.group_readiness import status_plan
from sp2.systems.land_attack import attack_blocker
from sp2.systems.land_routes import controller_column
from sp2.systems.offshore import offshore_target
from sp2.systems.sp2_deployment import capital_destination, map_destination
from sp2.systems.sp2_diplomacy import active_war_pairs
from sp2.systems.sp2_disband import disband_blocker
from sp2.systems.sp2_group_merge import can_receive
from sp2.systems.sp2_manpower import MANPOWER
from sp2.systems.sp2_military import WAR_ORDERS, SP2MilitaryAction, can_enter_territory
from sp2.systems.sp2_military_status import (
    READINESS_ORDERS,
    STATUS_DEPLOYING,
    STATUS_MOVING,
    STATUS_READY_TO_DEPLOY,
    preparing_move,
)
from sp2.systems.sp2_production_and_market import (
    FOREIGN_ORDER_POLICY,
    blocked_weapon_sellers,
    foreign_order_blocker,
    foreign_policy_blocker,
    priority_blocker,
    queue_full,
    reserve_group_id,
    selling_ratio,
    strategic_production_blocker,
)
from sp2.systems.ssbn_missiles import NUCLEAR_SUBMARINE_TYPE_ID
from sp2.treasury import balance_field

# A malformed transport tag may be unhashable. Reject it without aborting the session.
ORDER_TYPES = (
    *READINESS_ORDERS,
    *FOREIGN_ORDER_POLICY,
    "battle_strategy",
    "bombard_region",
    "declare_war",
    *WAR_ORDERS,
    "create_design",
    "build_units",
    "cancel_production",
    "production_priority",
    "buy_used_unit",
    "deploy_capital",
    "deploy_at",
    "disband_unit",
    "move_unit_group",
    "cancel_move",
    "cancel_deployment",
    "split_units",
    "one_click_invade",
    "start_amds",
    "start_nuclear_research",
    "assign_missile_sub",
    "launch_nuke",
)


def _record(tables: Mapping[str, pl.DataFrame], table: str, key: str, value: int):
    data = tables.get(table)
    if data is None or key not in data.columns:
        return {}
    rows = data.filter(pl.col(key) == value)
    return rows.row(0, named=True) if rows.height == 1 else {}


def _number(value: object) -> TypeGuard[int | float]:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and isfinite(value)
    )


def _has_balance(tables: Mapping[str, pl.DataFrame], country: int) -> bool:
    row = _record(tables, "sp2_countries", "id", country)
    return _number(row.get(balance_field(row.keys()) or ""))


def _design_blocker(tables: Mapping[str, pl.DataFrame], design_id: int) -> str | None:
    design = _record(tables, "sp2_unit_designs", "design_id", design_id)
    price = design.get("cost")
    kind = design.get("unit_type_id", design.get("type_id"))
    if not _number(price) or price <= 0 or type(kind) is not int or kind <= 0:
        return "Missing design price or simulation type"
    definition = _record(tables, "sp2_unit_type_defs", "id", kind)
    if definition.get("category") is None or not definition.get("hp"):
        return "Missing unit definition"
    return None


def declaration_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, target: int
) -> str | None:
    if actor == target or min(actor, target) <= 0:
        return "Select a foreign country"
    sponsor = _record(tables, "sp2_countries", "id", actor)
    defender = _record(tables, "sp2_countries", "id", target)
    if sponsor.get("activated") is not True or defender.get("activated") is not True:
        return "Country is unavailable"
    if sponsor.get("gvt_type") in (None, 1):
        return "Government cannot declare war"
    if (actor, target) in active_war_pairs(tables.get("sp2_wars")):
        return "Countries are already at war"
    return None


def _assign_sub_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> str | None:
    if not nuclear:
        return "Nuclear gameplay is disabled"
    actor = action.actor_country_id
    expected = SP2MilitaryAction(
        action.player_id,
        "assign_missile_sub",
        actor,
        missile_id=action.missile_id,
        unit_id=action.unit_id,
    )
    if action != expected or action.missile_id <= 0 or action.unit_id < 0:
        return "Invalid missile assignment parameters"
    missile = _record(tables, "sp2_missiles", "missile_id", action.missile_id)
    if missile.get("country_id") != actor or (missile.get("quantity") or 0) <= 0:
        return "Missile not found or unauthorized"
    if action.unit_id == 0:
        return None
    unit = _record(tables, "sp2_units", "unit_id", action.unit_id)
    if unit.get("owner_id") != actor or (unit.get("qty") or 0) <= 0:
        return "Submarine not found or unauthorized"
    design = _record(tables, "sp2_unit_designs", "design_id", unit.get("design_id", 0))
    if design.get("unit_type_id", design.get("type_id")) != NUCLEAR_SUBMARINE_TYPE_ID:
        return "Carrier must be a ballistic missile submarine"
    group = _record(tables, "sp2_unit_groups", "group_id", unit.get("group_id", 0))
    if group.get("status") in (None, STATUS_READY_TO_DEPLOY, STATUS_DEPLOYING):
        return "Submarine must be deployed"
    return None


def _launch_nuke_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> str | None:
    if not nuclear:
        return "Nuclear gameplay is disabled"
    actor = action.actor_country_id
    expected = SP2MilitaryAction(
        action.player_id,
        "launch_nuke",
        actor,
        target_country_id=action.target_country_id,
        target_region_id=action.target_region_id,
        missile_id=action.missile_id,
        travel_days=action.travel_days,
    )
    if (
        action != expected
        or action.target_country_id <= 0
        or action.target_region_id <= 0
        or action.missile_id <= 0
        or not _number(action.travel_days)
        or not 0.01 <= action.travel_days <= 30.0
    ):
        return "Invalid nuclear launch parameters"
    sponsor = _record(tables, "sp2_countries", "id", actor)
    defender = _record(tables, "sp2_countries", "id", action.target_country_id)
    if sponsor.get("activated") is not True or defender.get("activated") is not True:
        return "Country is unavailable"
    ready = sponsor.get("nuclear_ready")
    if not _number(ready) or ready < 1.0:
        return "Nuclear capability not ready"
    missile = _record(tables, "sp2_missiles", "missile_id", action.missile_id)
    if missile.get("country_id") != actor or (missile.get("quantity") or 0) <= 0:
        return "Missile not found or unauthorized"
    region = _record(tables, "sp2_territories", "id", action.target_region_id)
    if action.target_country_id not in (
        region.get("country_id"),
        region.get("military_owner_id"),
    ):
        return "Select a valid target region"
    return None


def _create_design_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> str | None:
    actor = action.actor_country_id
    kind = action.unit_type_id
    if action != SP2MilitaryAction(
        action.player_id,
        "create_design",
        actor,
        unit_type_id=kind,
        design_name=action.design_name,
        design_specs=action.design_specs,
    ):
        return "Unexpected design parameters"
    category = design_types(tables, nuclear).get(kind)
    if category is None or "sp2_unit_designs" not in tables:
        return "Unit type or catalogue unavailable"
    limits = design_limits(tables, actor, kind, category)
    return design_blocker(kind, action.design_name, action.design_specs or {}, limits)


def _naval_move_blocker(
    tables: Mapping[str, pl.DataFrame],
    group: dict[str, object],
    action: SP2MilitaryAction,
    attacking: int,
) -> tuple[bool, str | None]:
    actor = action.actor_country_id
    if action.naval_node is not None:
        if group.get("region_id") != 0:
            return True, "A naval route requires a fleet at sea"
        node = _record(tables, "sp2_regions", "node_index", action.naval_node)
        return True, (None if node.get("id") == 0 else "Select a water destination")
    if group.get("region_id") == 0 and attacking:
        if action.target_region_id or action.travel_days != 1.0:
            return True, "Invalid fleet attack destination"
        return True, attack_blocker(
            tables, actor, 0, action.attack_country_id, action.attack_group_id
        )
    if group.get("region_id") == 0 and action.merge_with_group_id:
        other = _record(
            tables, "sp2_unit_groups", "group_id", action.merge_with_group_id
        )
        if (
            action.target_region_id
            or action.group_id == action.merge_with_group_id
            or not can_receive(other, actor, naval=True)
            or action.travel_days != 1.0
            or active_battle(tables, actor, 0, action.merge_with_group_id)
        ):
            return True, "Select another stationary fleet of your country"
        return True, None
    return False, None


def _land_move_blocker(
    tables: Mapping[str, pl.DataFrame],
    group: dict[str, object],
    action: SP2MilitaryAction,
    attacking: int,
) -> str | None:
    actor = action.actor_country_id
    gid = group.get("region_id")
    if (
        type(gid) is not int
        or not gid
        or not _record(tables, "sp2_territories", "id", gid)
    ):
        return "Unit group is not deployed in a known territory"
    if action.travel_days != 1.0:
        return "Invalid movement duration"
    region = action.target_region_id
    if attacking:
        if not region:
            return "Select a land target"
        return attack_blocker(
            tables, actor, region, action.attack_country_id, action.attack_group_id
        )
    if action.merge_with_group_id:
        other = _record(
            tables, "sp2_unit_groups", "group_id", action.merge_with_group_id
        )
        if (
            region
            or action.group_id == action.merge_with_group_id
            or not can_receive(other, actor)
        ):
            return "Select another stationary group of your country"
        region = other["region_id"]
    elif not region or region == group.get("region_id"):
        return "Select a different destination on the map"
    target = _record(tables, "sp2_territories", "id", region)
    owner = target.get(controller_column(tables["sp2_territories"]))
    if type(owner) is not int or owner <= 0:
        return "Destination ownership unavailable"
    allowed, _ = can_enter_territory(
        actor, owner, tables.get("sp2_treaties"), tables.get("sp2_wars")
    )
    return None if allowed else "Military access denied"


def _move_or_cancel_blocker(
    tables: Mapping[str, pl.DataFrame],
    action: SP2MilitaryAction,
    attacking: int,
) -> str | None:
    actor = action.actor_country_id
    group = _record(tables, "sp2_unit_groups", "group_id", action.group_id)
    if not group or group.get("owner_id") != actor or not action.group_id:
        return "Unit group not found or unauthorized"
    if group.get("deploy_due_day", 0) not in (None, 0):
        return "Unit group is in deployment"
    if active_battle(tables, actor, group["region_id"], action.group_id):
        return "Use Battle Overview to retreat"
    if action.action_type == "cancel_move":
        active = group.get("status") == STATUS_MOVING or preparing_move(group)
        return (
            None
            if group.get("bombard_region_id")
            or (active and group.get("path_waypoints"))
            else "Unit group is not moving"
        )
    if group.get("status") not in (0, 1, 2, 3):
        return "Unit group is not available to move"
    units = tables.get("sp2_units")
    if units is None or not {"group_id", "owner_id", "qty"}.issubset(units.columns):
        return "Missing unit roster"
    members = units.filter(pl.col("group_id") == action.group_id)
    if (
        members.is_empty()
        or not (members["owner_id"] == actor).fill_null(False).all()
        or not (members["qty"] > 0).any()
    ):
        return "No authorized units in group"
    handled, naval_err = _naval_move_blocker(tables, group, action, attacking)
    if handled:
        return naval_err
    return _land_move_blocker(tables, group, action, attacking)


def _combat_or_readiness_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, attacking: int
) -> tuple[bool, str | None]:
    actor = action.actor_country_id
    op = action.action_type
    if op == "declare_war":
        target = action.target_country_id
        if action != SP2MilitaryAction(action.player_id, "declare_war", actor, target):
            return True, "Unexpected declaration parameters"
        return True, declaration_blocker(tables, actor, target)
    if op in WAR_ORDERS:
        return True, (None if action.war_id > 0 else "Missing war identifier")
    if op in READINESS_ORDERS:
        if (
            action.target_region_id
            or action.target_country_id
            or action.travel_days != 1.0
        ):
            return True, "A status order cannot set a route or duration"
        delay = status_plan(tables, actor, action.group_id, op)
        return True, (delay if isinstance(delay, str) else None)
    if op == "bombard_region":
        expected = SP2MilitaryAction(
            action.player_id,
            "bombard_region",
            actor,
            group_id=action.group_id,
            target_region_id=action.target_region_id,
            target_country_id=action.target_country_id,
        )
        if action != expected:
            return True, "Unexpected bombardment parameters"
        site = offshore_target(
            tables,
            actor,
            action.group_id,
            action.target_region_id,
            action.target_country_id,
        )
        return True, (site if isinstance(site, str) else None)
    if op == "battle_strategy":
        return True, (
            None
            if action.arena_id and action.strategy_id
            else "Missing battle or strategy"
        )
    if op in ("move_unit_group", "cancel_move"):
        return True, _move_or_cancel_blocker(tables, action, attacking)
    return False, None


def _deploy_or_policy_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> tuple[bool, str | None]:
    actor = action.actor_country_id
    op = action.action_type
    if op == "deploy_at":
        site = map_destination(
            tables,
            actor,
            action.unit_id,
            action.target_region_id,
            action.deployment_node,
            nuclear=nuclear,
        )
        return True, (site if isinstance(site, str) else None)
    if op == "deploy_capital":
        if action != SP2MilitaryAction(
            action.player_id, "deploy_capital", actor, unit_id=action.unit_id
        ):
            return True, "Capital orders do not take a destination"
        destination = capital_destination(
            tables, actor, action.unit_id, nuclear=nuclear
        )
        return True, (destination if isinstance(destination, str) else None)
    if op == "disband_unit":
        blocker = disband_blocker(tables, actor, action.unit_id)
        if blocker:
            return True, blocker
        unit = _record(tables, "sp2_units", "unit_id", action.unit_id)
        return True, _design_blocker(tables, unit["design_id"])
    if op == "production_priority":
        if action != SP2MilitaryAction(
            action.player_id,
            op,
            actor,
            request_id=action.request_id,
            priority=action.priority,
        ):
            return True, "Unexpected priority parameters"
        return True, priority_blocker(tables, actor, action.request_id, action.priority)
    if op in FOREIGN_ORDER_POLICY:
        if action != SP2MilitaryAction(action.player_id, op, actor):
            return True, "Unexpected production policy parameters"
        return True, foreign_policy_blocker(
            tables, actor, op == "accept_foreign_orders"
        )
    return False, None


def _treasury_order_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> str | None:
    actor = action.actor_country_id
    if not _has_balance(tables, actor):
        return "Missing treasury"
    if action.action_type in ("start_amds", "start_nuclear_research"):
        country = _record(tables, "sp2_countries", "id", actor)
        level = country.get(
            "amds_level" if action.action_type == "start_amds" else "nuclear_ready"
        )
        if not _number(level) or level != (
            0 if action.action_type == "start_amds" else -1
        ):
            return "Program unavailable or already started"
        relations = tables.get("sp2_relations")
        if relations is None or not {"country_a", "country_b", "relation"}.issubset(
            relations.columns
        ):
            return "Missing diplomatic data"
        return None
    if action.action_type == "cancel_production":
        return _cancel_production_blocker(tables, actor, action.request_id)
    if action.qty <= 0:
        return "Invalid quantity"
    if reserve_group_id(tables, actor) is None:
        return "Missing or ambiguous reserve group"
    if action.action_type == "buy_used_unit":
        return _buy_used_blocker(tables, actor, action.unit_id, action.qty)
    return _build_units_blocker(tables, action, nuclear)


def _cancel_production_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, request_id: int
) -> str | None:
    request = _record(tables, "sp2_production_queue", "request_id", request_id)
    builder = request.get("builder_country_id")
    buyer = request.get("destination_country_id")
    if (
        actor not in (builder, buyer)
        or type(builder) is not int
        or type(buyer) is not int
    ):
        return "Only the builder or buyer may cancel production"
    if builder != buyer and (
        not _has_balance(tables, buyer)
        or not _has_balance(tables, builder)
        or selling_ratio(tables) is None
    ):
        return "Missing foreign settlement data"
    return _design_blocker(tables, request["design_id"])


def _buy_used_blocker(
    tables: Mapping[str, pl.DataFrame], actor: int, unit_id: int, qty: int
) -> str | None:
    unit = _record(tables, "sp2_units", "unit_id", unit_id)
    if not unit or not _has_balance(tables, unit["owner_id"]):
        return "Missing unit or seller treasury"
    if unit["owner_id"] == actor:
        return "Cannot buy own unit"
    if not _record(tables, "sp2_selling_units", "unit_id", unit_id):
        return "Missing or ambiguous listing"
    blocker = blocked_weapon_sellers(tables, actor).get(unit["owner_id"])
    if blocker:
        return blocker
    if qty > unit["qty"]:
        return "Quantity exceeds listing"
    return _design_blocker(tables, unit["design_id"])


def _build_units_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction, nuclear: bool
) -> str | None:
    actor = action.actor_country_id
    if queue_full(tables, actor):
        return "Production queue full"
    if action.target_country_id not in (0, actor):
        return foreign_order_blocker(
            tables,
            actor,
            action.target_country_id,
            action.design_id,
            action.qty,
            action.production_speed,
            action.priority,
        ) or _design_blocker(tables, action.design_id)
    if action.production_speed > 3 or action.priority > 3:
        return "Unsupported production options"
    design = _record(tables, "sp2_unit_designs", "design_id", action.design_id)
    # SDK GUnitProductionWindow includes shared designs (notably infantry).
    # Owning imported equipment does not grant a licence to manufacture it.
    if design.get("designer_id") not in (0, actor):
        return "Only domestic or shared designs can be built"
    if design.get("unit_type_id", design.get("type_id")) == 1:
        available = _record(tables, "sp2_countries", "id", actor).get(MANPOWER)
        if type(available) is not int or available < action.qty:
            return "Insufficient or unavailable military manpower"
    if design.get("unit_type_id", design.get("type_id")) == 20 and (
        blocker := strategic_production_blocker(tables, actor, nuclear)
    ):
        return blocker
    return _design_blocker(tables, action.design_id)


def _extra_blocker(
    tables: Mapping[str, pl.DataFrame], action: SP2MilitaryAction
) -> str | None:
    actor, player, op = action.actor_country_id, action.player_id, action.action_type
    if op == "one_click_invade":
        if action != SP2MilitaryAction(player, op, actor, action.target_country_id):
            return "Unexpected invasion parameters"
        return declaration_blocker(tables, actor, action.target_country_id)
    if op == "cancel_deployment":
        if action != SP2MilitaryAction(player, op, actor, group_id=action.group_id):
            return "Unexpected cancellation parameters"
        group = _record(tables, "sp2_unit_groups", "group_id", action.group_id)
        if group.get("owner_id") != actor or group.get("status") != STATUS_DEPLOYING:
            return "Select your own deploying group"
        if reserve_group_id(tables, actor) is None:
            return "No unique permanent reserve"
        return None
    if action != SP2MilitaryAction(player, op, actor, unit_id=action.unit_id, qty=action.qty):
        return "Unexpected split parameters"
    unit = _record(tables, "sp2_units", "unit_id", action.unit_id)
    reserve = reserve_group_id(tables, actor)
    if reserve is None or unit.get("group_id") != reserve or unit.get("owner_id") != actor:
        return "Select your own reserve stack"
    missiles = tables.get("sp2_missiles")
    if unit.get("missile_count") or (
        missiles is not None and "sub_id" in missiles and action.unit_id in missiles["sub_id"]
    ):
        return "Remove missile assignments before splitting"
    if not 0 < action.qty < (unit.get("qty") or 0):
        return "Select a stack with at least two units"
    for table in ("sp2_training_queue", "sp2_selling_units"):
        if _record(tables, table, "unit_id", action.unit_id):
            return "Unit is training or listed for sale"
    return None


def order_blocker(
    tables: Mapping[str, pl.DataFrame],
    action: SP2MilitaryAction,
    *,
    nuclear: bool = True,
) -> str | None:
    """Check data readiness. The session and military handler still enforce authority."""
    if (
        not valid_parameters(action)
        or not action.valid_destination()
        or action.action_type not in ORDER_TYPES
    ):
        return "Invalid military order"
    if action.action_type in ("cancel_deployment", "one_click_invade", "split_units"):
        return _extra_blocker(tables, action)
    if action.action_type == "assign_missile_sub":
        return _assign_sub_blocker(tables, action, nuclear)
    if action.action_type == "launch_nuke":
        return _launch_nuke_blocker(tables, action, nuclear)
    if action.action_type == "create_design":
        return _create_design_blocker(tables, action, nuclear)
    attacking = action.attack_country_id or action.attack_group_id
    if attacking and (
        action.action_type != "move_unit_group"
        or action.merge_with_group_id
        or action.target_country_id
    ):
        return "Invalid attack order"
    if action.merge_with_group_id and action.action_type != "move_unit_group":
        return "A merge requires a movement order"
    handled, result = _combat_or_readiness_blocker(tables, action, attacking)
    if handled:
        return result
    handled, result = _deploy_or_policy_blocker(tables, action, nuclear)
    if handled:
        return result
    return _treasury_order_blocker(tables, action, nuclear)
