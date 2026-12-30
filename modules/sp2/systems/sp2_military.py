"""Authentic SP2 military foundations: valuation, upkeep, movement, military access, and wars.

Verified against SDK 1.5.7:
- sp2_data_control_layer.cpp L7723-7805: IterateBudgetUnitUpkeep
  * Status modifiers: Ready/Attacking/Moving = 0.25, Fortified = 0.25, Parked = 0.10
  * Country modifier: status_mod * (human_development + 0.25) * (0.75 if MilitaryDictatorship)
  * Training modifiers: Recruit=0.75, Regular=1.0, Veteran=1.5, Elite=3.0
  * Plus 0.10 * missile_value
- sp2_data_control_layer.cpp L1639-1692 and sp2_ai.cpp L497-594: declaration and defensive decisions
- Military access validation (own territory, Alliance, MilitaryAccess, or active War)
- Territorial military ownership capture on hostile entry (sp2_territories.military_owner_id)
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, cast

import polars as pl
from sp2.authority import authorized, foreign_principal, known_country, valid_parameters
from sp2.battle_review import review_battles
from sp2.field_defense import (
    DefenseMove,
    available_for_defense,
    dispatch_defense,
    scheduled_defenders,
)
from sp2.fleet_planner import stationary_fleet
from sp2.land_objectives import offensive_opponents
from sp2.passage_planner import Station, stations
from sp2.reserve_planner import managed_equipment, mobilize, pending_deployments
from sp2.response_history import append_response
from sp2.systems import land_routes, roster_costs, sp2_military_status
from sp2.systems.battle_orders import disengage_after_peace, set_strategy
from sp2.systems.declaration_relations import apply_declaration
from sp2.systems.group_readiness import change_status
from sp2.systems.land_attack import attack_blocker, controller
from sp2.systems.military_extras import (
    cancel_deployment,
    one_click_invade,
    split_reserve_unit,
)
from sp2.systems.offshore import offshore_target
from sp2.systems.offshore_orders import clear_peacetime_orders, review_offshore_orders
from sp2.systems.roster_costs import (
    refresh_readiness_cost,
    roster_before,
    sync_roster_metrics,
)
from sp2.systems.sp2_combat import (
    resolve_combat_rounds,
    retreat_group_from_arena,
)
from sp2.systems.sp2_deployment import (
    deploy_reserve,
    finish_deployments,
)
from sp2.systems.sp2_diplomacy import (
    TREATY_ALLIANCE,
    SP2DiplomaticAction,
    active_war_pairs,
    execute_diplomatic_action,
)
from sp2.systems.sp2_disband import disband
from sp2.systems.sp2_group_split import split_group
from sp2.systems.sp2_military_status import (
    STATUS_ATTACKING,
    STATUS_MOVING,
    STATUS_READY,
)
from sp2.systems.sp2_movement import (
    advance_group_movements,
    cancel_ended_attacks,
    cancel_group_movement,
    order_group_movement,
)
from sp2.systems.sp2_nuclear import (
    assign_missile_to_submarine,
    iterate_launched_nukes,
    iterate_nuclear_research_level,
    launch_nuclear_missile,
    start_nuclear_research,
)
from sp2.systems.sp2_production_and_market import (
    FOREIGN_ORDER_POLICY,
    buy_used_unit,
    cancel_unit_production,
    change_priority,
    foreign_policy_blocker,
    iterate_unit_production,
    iterate_unit_training,
    order_unit_production,
    order_unit_training,
    toggle_sell_unit,
)
from sp2.systems.sp2_random_events import IRandomSource, SeededRandomSource
from sp2.systems.sp2_research_and_design import (
    create_custom_unit_design,
    iterate_country_research,
    start_amds_research,
)
from sp2.systems.ssbn_missiles import reload_submarines_due
from sp2.transactions import atomic
from sp2.treasury import balance_field
from sp2.war_news import order_minute, publish_war_news
from sp2.war_positions import Position, review_positions
from sp2.war_procurement import Acquisition, wartime_orders
from sp2.war_reactions import (
    defensive_volunteers,
    record_opposition,
    scheduled_interventions,
)
from src.shared.actions import GameAction
from src.shared.state import GameState
from src.shared.system_interfaces import (
    ICheckpointedSystem,
    ISystem,
    SystemAccess,
    SystemPhase,
)
from src.shared.system_state import SYSTEM_STATE_CHECKPOINT

# Retain the military module's public pricing API for existing clients.
compute_country_military_upkeep = roster_costs.compute_country_military_upkeep
compute_country_unit_values = roster_costs.compute_country_unit_values
status_upkeep_modifier = roster_costs.status_upkeep_modifier
STATUS_FORTIFIED = sp2_military_status.STATUS_FORTIFIED
STATUS_PARKED = sp2_military_status.STATUS_PARKED
GVT_MILITARY_DICTATORSHIP = sp2_military_status.GVT_MILITARY_DICTATORSHIP


def observed_unit_values(
    units: pl.DataFrame | None, designs: pl.DataFrame | None
) -> dict[int, float] | None:
    """Incomplete design prices cannot support a diplomatic pressure estimate."""
    if (
        units is None
        or designs is None
        or not {"design_id", "cost"}.issubset(designs.columns)
        or not {"owner_id", "design_id", "qty"}.issubset(units.columns)
    ):
        return None
    prices = dict(
        cast(
            list[tuple[int, float | None]],
            designs.select("design_id", "cost").rows(),
        )
    )
    if any(
        price is None or not 0 < price < float("inf") for price in prices.values()
    ) or not set(units["design_id"]).issubset(prices):
        return None
    clean_prices = {k: float(v) for k, v in prices.items() if v is not None}
    return compute_country_unit_values(
        cast(
            list[tuple[int, int, int]],
            units.select("owner_id", "design_id", "qty").rows(),
        ),
        clean_prices,
    )


can_enter_territory = land_routes.can_enter_territory


@dataclass
class SP2MilitaryAction(GameAction):
    """UI-independent OpenPower GameAction contract for SP2 wars, movement, combat, production, research, and market."""

    player_id: str = "player"
    action_type: str = ""
    actor_country_id: int = 0
    target_country_id: int = 0
    war_id: int = 0
    group_id: int = 0
    target_region_id: int = 0
    unit_id: int = 0
    travel_days: float = 1.0
    design_id: int = 0
    unit_type_id: int = 0
    qty: int = 0
    production_speed: int = 0
    priority: int = 2
    request_id: int = 0
    design_name: str = ""
    design_specs: dict[str, int] | None = None
    missile_id: int = 0
    merge_with_group_id: int = 0
    attack_country_id: int = 0
    attack_group_id: int = 0
    arena_id: int = 0
    strategy_id: int = 0
    posture: str = ""
    split_units: tuple[tuple[int, int], ...] = ()
    split_source_qty: int = 0
    naval_node: int | None = None
    deployment_node: int | None = None
    training_units: tuple[tuple[int, int, int, int], ...] = ()

    def __post_init__(self) -> None:
        # Checkpoint JSON turns both tuple payloads into lists. Restore
        # their canonical shape before comparing an order to its allowed fields.
        if isinstance(self.split_units, list):
            self.split_units = cast(
                tuple[tuple[int, int], ...],
                tuple(
                    tuple(row) if isinstance(row, list) else row
                    for row in self.split_units
                ),
            )
        if isinstance(self.training_units, list):
            self.training_units = cast(
                tuple[tuple[int, int, int, int], ...],
                tuple(
                    tuple(row) if isinstance(row, list) else row
                    for row in self.training_units
                ),
            )

    def valid_destination(self) -> bool:
        if self.action_type == "deploy_at" or self.deployment_node is not None:
            return (
                type(self.deployment_node) is int
                and 0 <= self.deployment_node < 2**63
                and self
                == SP2MilitaryAction(
                    self.player_id,
                    "deploy_at",
                    self.actor_country_id,
                    unit_id=self.unit_id,
                    target_region_id=self.target_region_id,
                    deployment_node=self.deployment_node,
                )
            )
        return self.naval_node is None or (
            type(self.naval_node) is int
            and 0 <= self.naval_node < 2**63
            and self
            == SP2MilitaryAction(
                self.player_id,
                "move_unit_group",
                self.actor_country_id,
                group_id=self.group_id,
                naval_node=self.naval_node,
            )
        )


@dataclass(frozen=True)
class SP2MilitaryActionResult:
    accepted: bool
    reason: str
    war_id: int = 0


def _leave_shared_alliances(
    state: GameState, player: str, actor: int, opponents: set[int]
) -> SP2MilitaryActionResult | None:
    # A direct declaration breaks the attacker's shared alliances (SDK
    # DeclareWar L1811–1833). The outer order owns rollback of every exit.
    treaties = state.tables.get("sp2_treaties")
    if treaties is not None:
        for treaty in treaties.iter_rows(named=True):
            members = treaty.get("side_a_active") or ()
            if (
                treaty.get("treaty_type") == TREATY_ALLIANCE
                and treaty.get("is_active")
                and actor in members
                and not opponents.isdisjoint(members)
            ):
                ident = treaty.get("treaty_id")
                if type(ident) is not int:
                    return SP2MilitaryActionResult(False, "Missing alliance identity")
                result = execute_diplomatic_action(
                    state,
                    SP2DiplomaticAction(player, "leave_treaty", actor, treaty_id=ident),
                )
                if not result.accepted:
                    return SP2MilitaryActionResult(False, result.reason)
    return None


def _collect_defending_side(
    state: GameState, attackers: list[int], target: int
) -> list[int]:
    defending_side = [target]
    if state.globals.get("sp2_foreign_management") is not True:
        return defending_side
    values = observed_unit_values(
        state.tables.get("sp2_units"), state.tables.get("sp2_unit_designs")
    )
    for cid in attackers:
        record_opposition(state, cid, [target], values)
    volunteers = defensive_volunteers(state, attackers, target, values)
    for volunteer in volunteers:
        record_opposition(state, volunteer, attackers, values)
    defending_side.extend(volunteers)
    return defending_side


def _declare_war(
    state: GameState,
    player: str,
    actor: int,
    target: int,
    initiators: tuple[int, ...] = (),
) -> SP2MilitaryActionResult:
    if actor <= 0 or target <= 0 or actor == target:
        return SP2MilitaryActionResult(False, "Invalid attacker/defender country_id")
    wars = state.tables.get("sp2_wars")
    rows = wars.to_dicts() if (wars is not None and not wars.is_empty()) else []
    hostile = active_war_pairs(wars)
    if (actor, target) in hostile:
        return SP2MilitaryActionResult(False, "Countries are already at war")

    next_wid = max((int(r["war_id"]) for r in rows), default=0) + 1
    attackers = list(initiators) if initiators else [actor]
    if initiators and (
        state.time.is_paused
        or initiators[0] != actor
        or target in attackers
        or len(attackers) != len(set(attackers))
        or foreign_principal(state, actor) != player
    ):
        return SP2MilitaryActionResult(False, "Invalid foreign declaration")
    for cid in attackers:
        principal = foreign_principal(state, cid) if initiators else player
        if not principal or (cid, target) in hostile:
            return SP2MilitaryActionResult(False, "Unavailable war participant")
        # SDK DeclareNewWar notifies potential defenders only after the offensive declarations.
        apply_declaration(state, cid, target, attackers)
        if failure := _leave_shared_alliances(state, principal, cid, {target}):
            return failure
    defending_side = _collect_defending_side(state, attackers, target)
    declared_minute = state.time.total_minutes + (
        0 if initiators else state.globals.get("sp2_pending_minutes", 0)
    )
    entry: dict[str, object] = {
        "war_id": next_wid,
        # The review runs at the committed boundary. A host batch can
        # already contain fractional credit belonging to the next day.
        "declared_minute": declared_minute,
        "master_attacking": actor,
        "master_defending": target,
        # SDK DeclareNewWar, sp2_data_control_layer.cpp:1678–1681.
        "attacker_wants_peace": False,
        "defender_wants_peace": True,
        "attacking_side": attackers,
        "defending_side": defending_side,
        "is_active": True,
    }
    if len(attackers) > 1:
        entry["initial_attackers"] = attackers
    rows.append(entry)
    state.update_table("sp2_wars", pl.DataFrame(rows, infer_schema_length=None))
    for cid in attackers:
        _sync_war_diplomatic_and_political_flags(
            state, declaration=(cid, defending_side)
        )
        publish_war_news(state, next_wid, cid, [target], minute=declared_minute)
    if initiators and target == state.globals.get("sp2_player_country_id"):
        append_response(
            state,
            player=target,
            responder=actor,
            kind="war",
            proposal=next_wid,
            outcome="declared",
        )
    return SP2MilitaryActionResult(True, "War declared", war_id=next_wid)


WAR_ORDERS = ("offer_peace", "withdraw_peace", "join_attackers", "join_defenders")


def _join_war(
    state: GameState, action: SP2MilitaryAction, wars: pl.DataFrame, war: dict[str, Any]
) -> SP2MilitaryActionResult:
    """SDK JoinAWar (sp2_data_control_layer.cpp:1594–1636) retains both principals."""
    actor = action.actor_country_id
    attacking = action.action_type == "join_attackers"
    side, opposing = "attacking_side", "defending_side"
    if not attacking:
        side, opposing = opposing, side
    allies, enemies = war.get(side), war.get(opposing)
    if not allies or not enemies or actor in allies or actor in enemies:
        return SP2MilitaryActionResult(False, "Invalid war membership")
    countries = state.tables["sp2_countries"]
    if (
        "activated" in countries
        and countries.filter(pl.col("id") == actor)["activated"].item() is not True
    ):
        return SP2MilitaryActionResult(False, "Country is unavailable")
    previous = active_war_pairs(wars)
    newly_hostile = [enemy for enemy in enemies if (actor, enemy) not in previous]
    if attacking:
        # SDK JoinAWar applies observer reactions only to the primary defender.
        primary = war.get("master_defending")
        if type(primary) is int and primary in newly_hostile:
            apply_declaration(state, actor, primary, [*allies, actor])
        failure = _leave_shared_alliances(state, action.player_id, actor, set(enemies))
        if failure:
            return failure
    state.update_table(
        "sp2_wars",
        wars.with_columns(
            pl.when(pl.col("war_id") == action.war_id)
            .then(pl.lit(sorted([*allies, actor]), dtype=wars.schema[side]))
            .otherwise(pl.col(side))
            .alias(side)
        ),
    )
    # SDK JoinAWar suppresses third-party penalties on defense, but
    # DeclareWar still sets the bilateral relation at lines 1848–1851.
    if newly_hostile and state.globals.get("sp2_foreign_management") is True:
        values = observed_unit_values(
            state.tables.get("sp2_units"), state.tables.get("sp2_unit_designs")
        )
        record_opposition(state, actor, newly_hostile, values)
    _sync_war_diplomatic_and_political_flags(
        state, declaration=(actor, newly_hostile) if newly_hostile else None
    )
    # SDK JoinAWar suppresses public declarations for defensive accessions.
    if attacking:
        publish_war_news(
            state,
            action.war_id,
            actor,
            newly_hostile,
            minute=order_minute(state, actor),
        )
    player = state.globals.get("sp2_player_country_id")
    if (
        not attacking
        and type(player) is int
        and player in allies + enemies
        and foreign_principal(state, actor) == action.player_id
    ):
        append_response(
            state,
            player=player,
            responder=actor,
            kind="war",
            proposal=action.war_id,
            outcome="joined_defense",
        )
    return SP2MilitaryActionResult(True, "Joined war", war_id=action.war_id)


def _settle_ceasefire(
    state: GameState,
    action: SP2MilitaryAction,
    wars: pl.DataFrame,
    updated: pl.DataFrame,
    war: dict[str, object],
) -> None:
    before = state.tables.get("sp2_unit_groups")
    ended = active_war_pairs(wars) - active_war_pairs(updated)
    disengage_after_peace(state, ended)
    cancel_ended_attacks(state, ended)
    if before is not state.tables.get("sp2_unit_groups"):
        refresh_readiness_cost(state, before)
    _sync_war_diplomatic_and_political_flags(state)
    # SDK VerifyPeaceStatus: only the principal pair announces a ceasefire.
    first = cast(int, war["master_attacking"])
    second = cast(int, war["master_defending"])
    if (first, second) in ended:
        publish_war_news(
            state,
            action.war_id,
            first,
            [second],
            minute=order_minute(state, action.actor_country_id),
            peace=True,
        )


def _update_war(state: GameState, action: SP2MilitaryAction) -> SP2MilitaryActionResult:
    """Join one side or change the principal's own opinion (SDK ChangeOpinionOnWar)."""
    if action != SP2MilitaryAction(
        action.player_id,
        action.action_type,
        action.actor_country_id,
        war_id=action.war_id,
    ):
        return SP2MilitaryActionResult(False, "Unexpected war parameters")
    wars = state.tables.get("sp2_wars")
    if wars is None or not {
        "war_id",
        "is_active",
        "master_attacking",
        "master_defending",
    } <= set(wars.columns):
        return SP2MilitaryActionResult(False, "No active wars")
    selected = wars.filter(pl.col("war_id") == action.war_id)
    if selected.height != 1 or selected["is_active"].item() is not True:
        return SP2MilitaryActionResult(False, "Active war not found")
    war = selected.row(0, named=True)
    if action.action_type in ("join_attackers", "join_defenders"):
        return _join_war(state, action, wars, war)
    actor = action.actor_country_id
    attacking = actor == war["master_attacking"]
    defending = actor == war["master_defending"]
    if attacking == defending:
        return SP2MilitaryActionResult(
            False, "Only a principal may change the war position"
        )
    own, other = (
        ("defender_wants_peace", "attacker_wants_peace")
        if defending
        else ("attacker_wants_peace", "defender_wants_peace")
    )
    wants_peace = action.action_type == "offer_peace"
    if war.get(own) is wants_peace:
        return SP2MilitaryActionResult(False, "Position already recorded")
    # An old checkpoint without the other principal's opinion is not consent.
    settled = wants_peace and war.get(other) is True
    match = pl.col("war_id") == action.war_id
    changes = [
        pl.when(match)
        .then(wants_peace)
        .otherwise(pl.col(own) if own in wars else None)
        .alias(own)
    ]
    if settled:
        old_date = (
            pl.col("settled_minute")
            if "settled_minute" in wars
            else pl.lit(None, dtype=pl.Int64)
        )
        changes.extend(
            [
                pl.when(match)
                .then(False)
                .otherwise(pl.col("is_active"))
                .alias("is_active"),
                pl.when(match)
                .then(pl.lit(order_minute(state, actor), dtype=pl.Int64))
                .otherwise(old_date)
                .alias("settled_minute"),
            ]
        )
    updated = wars.with_columns(changes)
    state.update_table("sp2_wars", updated)
    if settled:
        _settle_ceasefire(state, action, wars, updated, war)
    player = state.globals.get("sp2_player_country_id")
    if (
        type(player) is int
        and foreign_principal(state, actor) == action.player_id
        and (player in war["attacking_side"] or player in war["defending_side"])
    ):
        append_response(
            state,
            player=player,
            responder=actor,
            kind="war",
            proposal=action.war_id,
            outcome="settled" if settled else "offer" if wants_peace else "continue",
        )
    message = (
        "Peace concluded"
        if settled
        else "Peace offered"
        if wants_peace
        else "Peace offer withdrawn"
    )
    return SP2MilitaryActionResult(True, message, war_id=action.war_id)


def _exec_extra_commands(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult | None:
    actor = action.actor_country_id
    if action.action_type == "split_units":
        ok, reason = split_reserve_unit(state, actor, action.unit_id, action.qty)
        return SP2MilitaryActionResult(ok, reason)
    if action.action_type == "cancel_deployment":
        ok, reason = cancel_deployment(state, actor, action.group_id)
        return SP2MilitaryActionResult(ok, reason)
    if action.action_type == "one_click_invade":

        def _declare(target_cid: int) -> tuple[bool, str]:
            res = _declare_war(state, action.player_id, actor, target_cid)
            return res.accepted, res.reason

        def _move(gid: int, dest_rid: int) -> tuple[bool, str]:
            res = _exec_move_group(
                state,
                SP2MilitaryAction(
                    action.player_id,
                    "move_unit_group",
                    actor,
                    group_id=gid,
                    target_region_id=dest_rid,
                ),
                None,
            )
            return res.accepted, res.reason

        ok, reason = one_click_invade(
            state,
            actor,
            action.target_country_id,
            declare_war=_declare,
            dispatch_group=_move,
        )
        return SP2MilitaryActionResult(ok, reason)
    return None


def _exec_train_or_split(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult | None:
    extra = _exec_extra_commands(state, action)
    if extra is not None:
        return extra
    actor = action.actor_country_id
    if action.action_type == "train_unit":
        if action != SP2MilitaryAction(
            action.player_id,
            "train_unit",
            actor,
            unit_id=action.unit_id,
            training_units=action.training_units,
        ):
            return SP2MilitaryActionResult(False, "Unexpected training parameters")
        ok, message = order_unit_training(
            state, actor, action.unit_id, action.training_units
        )
        return SP2MilitaryActionResult(ok, message)
    if action.training_units != ():
        return SP2MilitaryActionResult(False, "Unexpected training selection")
    if action.action_type == "split_group":
        expected = SP2MilitaryAction(
            action.player_id,
            "split_group",
            actor,
            group_id=action.group_id,
            split_units=action.split_units,
            split_source_qty=action.split_source_qty,
        )
        if action != expected:
            return SP2MilitaryActionResult(False, "Unexpected split parameters")
        ok, reason = split_group(
            state, actor, action.group_id, action.split_units, action.split_source_qty
        )
        if ok:
            # The new group's members were already priced at the source's
            # status. Only its transition to Ready changes their annual quote.
            after = state.tables["sp2_unit_groups"]
            source = after.filter(pl.col("group_id") == action.group_id)
            if source["status"].item() == STATUS_PARKED:
                before = after.tail(1).with_columns(
                    pl.lit(STATUS_PARKED, dtype=after.schema["status"]).alias("status")
                )
                refresh_readiness_cost(state, before)
        return SP2MilitaryActionResult(ok, reason)
    if action.split_units or action.split_source_qty:
        return SP2MilitaryActionResult(False, "Unexpected split selection")
    return None


def _exec_move_or_bombard(
    state: GameState, action: SP2MilitaryAction, station: Station | None
) -> SP2MilitaryActionResult | None:
    actor = action.actor_country_id
    if action.action_type in (
        "move_unit_group",
        "cancel_move",
        "retreat_group",
        "bombard_region",
    ):
        groups = state.tables.get("sp2_unit_groups")
        if (
            groups is not None
            and "deploy_due_day" in groups
            and groups.filter(
                (pl.col("group_id") == action.group_id) & (pl.col("deploy_due_day") > 0)
            ).height
        ):
            return SP2MilitaryActionResult(False, "Unit group is in deployment")
    if action.action_type == "move_unit_group":
        return _exec_move_group(state, action, station)
    if action.action_type == "cancel_move":
        ok, msg = cancel_group_movement(
            state, actor, int(action.group_id), status_ready=STATUS_READY
        )
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "retreat_group":
        ok, msg = retreat_group_from_arena(
            state,
            actor,
            int(action.group_id),
            int(action.target_region_id),
            status_ready=STATUS_READY,
        )
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "bombard_region":
        return _exec_bombard(state, action)
    return None


def _exec_move_group(
    state: GameState, action: SP2MilitaryAction, station: Station | None
) -> SP2MilitaryActionResult:
    actor = action.actor_country_id
    war_id = 0
    enemy = action.attack_country_id
    if enemy or action.attack_group_id:
        blocker = attack_blocker(
            state.tables,
            actor,
            action.target_region_id,
            enemy,
            action.attack_group_id,
        )
        if blocker:
            return SP2MilitaryActionResult(False, blocker)
        if (actor, enemy) not in active_war_pairs(state.tables.get("sp2_wars")):
            # The enclosing atomic action rolls back defensive obligations,
            # relations and flags if the server cannot assign this route.
            declaration = _declare_war(state, action.player_id, actor, enemy)
            if not declaration.accepted:
                return declaration
            war_id = declaration.war_id
    ok, msg = order_group_movement(
        state,
        actor,
        int(action.group_id),
        int(action.target_region_id),
        naval_node=action.naval_node,
        merge_with_group_id=action.merge_with_group_id,
        attack_country_id=enemy,
        attack_group_id=action.attack_group_id,
        managed=foreign_principal(state, actor) == action.player_id,
        support_against=station.opponent if station else 0,
        travel_days=float(action.travel_days),
        status_moving=STATUS_MOVING,
    )
    if ok and war_id:
        return SP2MilitaryActionResult(True, f"War declared. {msg}", war_id=war_id)
    return SP2MilitaryActionResult(ok, msg)


def _exec_bombard(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult:
    actor = action.actor_country_id
    enemy, group, region = (
        action.target_country_id,
        action.group_id,
        action.target_region_id,
    )
    if action != SP2MilitaryAction(
        action.player_id,
        "bombard_region",
        actor,
        group_id=group,
        target_region_id=region,
        target_country_id=enemy,
    ):
        return SP2MilitaryActionResult(False, "Unexpected bombardment parameters")
    site = offshore_target(state.tables, actor, group, region, enemy)
    if isinstance(site, str):
        return SP2MilitaryActionResult(False, site)
    war_id = 0
    if (actor, enemy) not in active_war_pairs(state.tables.get("sp2_wars")):
        declaration = _declare_war(state, action.player_id, actor, enemy)
        if not declaration.accepted:
            return declaration
        war_id = declaration.war_id
    ok, reason = order_group_movement(
        state, actor, group, 0, offshore=(region, enemy, site)
    )
    if not ok:
        return SP2MilitaryActionResult(False, reason)
    return SP2MilitaryActionResult(
        True, f"Fleet {group} ordered to bombard region {region}", war_id=war_id
    )


def _exec_deploy_or_disband(
    state: GameState,
    action: SP2MilitaryAction,
    defense_entries: tuple[Position, ...],
) -> SP2MilitaryActionResult | None:
    actor = action.actor_country_id
    if action.action_type == "mobilize_reserve":
        if action != SP2MilitaryAction(
            action.player_id, "mobilize_reserve", actor, unit_id=action.unit_id
        ):
            return SP2MilitaryActionResult(
                False, "Foreign deployment takes only a reserve unit"
            )
        blocker = mobilize(
            state,
            action.player_id,
            actor,
            action.unit_id,
            defense_entries=defense_entries,
        )
        return SP2MilitaryActionResult(not blocker, blocker or "Deploying reserve")
    if action.action_type == "deploy_at":
        blocker = deploy_reserve(
            state,
            actor,
            action.unit_id,
            region=action.target_region_id,
            node=action.deployment_node,
        )
        return SP2MilitaryActionResult(not blocker, blocker or "Deploying to map")
    if action.action_type == "deploy_capital":
        if action != SP2MilitaryAction(
            action.player_id, "deploy_capital", actor, unit_id=action.unit_id
        ):
            return SP2MilitaryActionResult(
                False, "Capital orders do not take a destination"
            )
        blocker = deploy_reserve(state, actor, action.unit_id)
        return SP2MilitaryActionResult(not blocker, blocker or "Deploying to capital")
    if action.action_type == "disband_unit":
        before = roster_before(state)
        blocker = disband(state, actor, action.unit_id)
        if blocker:
            return SP2MilitaryActionResult(False, blocker)
        sync_roster_metrics(state, before, {actor})
        return SP2MilitaryActionResult(True, "Unit disbanded")
    return None


def _exec_production_or_market(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult | None:
    actor = action.actor_country_id
    if action.action_type == "create_design":
        d_res = create_custom_unit_design(
            state,
            actor,
            int(action.unit_type_id),
            str(action.design_name),
            action.design_specs or {},
        )
        return SP2MilitaryActionResult(
            d_res.accepted, d_res.reason, war_id=d_res.design_id
        )
    if action.action_type == "production_priority":
        if action != SP2MilitaryAction(
            action.player_id,
            action.action_type,
            actor,
            request_id=action.request_id,
            priority=action.priority,
        ):
            return SP2MilitaryActionResult(False, "Unexpected priority parameters")
        ok, message = change_priority(state, actor, action.request_id, action.priority)
        return SP2MilitaryActionResult(ok, message)
    if action.action_type in FOREIGN_ORDER_POLICY:
        return _exec_foreign_policy(state, action)
    if action.action_type == "build_units":
        builder = (
            int(action.target_country_id)
            if int(action.target_country_id) > 0
            else actor
        )
        p_res = order_unit_production(
            state,
            builder,
            actor,
            int(action.design_id),
            int(action.qty),
            production_speed=int(action.production_speed),
            priority=int(action.priority),
            managed=foreign_principal(state, actor) == action.player_id,
        )
        return SP2MilitaryActionResult(
            p_res.accepted, p_res.reason, war_id=p_res.request_id
        )
    if action.action_type == "cancel_production":
        ok, msg = cancel_unit_production(state, actor, int(action.request_id))
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "sell_unit":
        ok, msg = toggle_sell_unit(state, actor, int(action.unit_id))
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "buy_used_unit":
        ok, msg = buy_used_unit(
            state,
            actor,
            int(action.unit_id),
            int(action.qty),
            status_ready=STATUS_READY,
        )
        return SP2MilitaryActionResult(ok, msg)
    return None


def _exec_foreign_policy(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult:
    actor = action.actor_country_id
    if action != SP2MilitaryAction(action.player_id, action.action_type, actor):
        return SP2MilitaryActionResult(False, "Unexpected production policy parameters")
    accepting = action.action_type == "accept_foreign_orders"
    blocker = foreign_policy_blocker(state.tables, actor, accepting)
    if blocker:
        return SP2MilitaryActionResult(False, blocker)
    countries = state.tables["sp2_countries"]
    state.update_table(
        "sp2_countries",
        countries.with_columns(
            pl.when(pl.col("id") == actor)
            .then(accepting)
            .otherwise(pl.col("accept_foreign_order"))
            .alias("accept_foreign_order")
        ),
    )
    return SP2MilitaryActionResult(
        True, "Accepting foreign orders" if accepting else "Foreign orders closed"
    )


def _exec_strategic(
    state: GameState, action: SP2MilitaryAction, rng: IRandomSource | None
) -> SP2MilitaryActionResult | None:
    actor = action.actor_country_id
    if action.action_type == "start_amds":
        ok, msg = start_amds_research(state, actor)
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "start_nuclear_research":
        ok, msg = start_nuclear_research(state, actor)
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "assign_missile_sub":
        ok, msg = assign_missile_to_submarine(
            state, actor, int(action.missile_id), int(action.unit_id)
        )
        return SP2MilitaryActionResult(ok, msg)
    if action.action_type == "launch_nuke":
        n_res = launch_nuclear_missile(
            state,
            actor,
            int(action.target_country_id),
            int(action.target_region_id),
            int(action.missile_id),
            rng=rng,
            flight_days=max(0.01, float(action.travel_days)),
            player_id=action.player_id,
        )
        return SP2MilitaryActionResult(
            n_res.accepted, n_res.reason, war_id=n_res.intercepted_stage
        )
    return None


def _precheck_military_action(
    state: GameState, action: SP2MilitaryAction, station: Station | None
) -> SP2MilitaryActionResult | None:
    if not valid_parameters(action) or not action.valid_destination():
        return SP2MilitaryActionResult(False, "Malformed action parameters")
    actor = action.actor_country_id
    if not authorized(state, action.player_id, actor):
        return SP2MilitaryActionResult(False, "Unauthorized actor")
    if station is not None and not _valid_station(state, action, station):
        return SP2MilitaryActionResult(False, "Crossing support no longer available")
    return _exec_train_or_split(state, action)


def _validate_military_envelope(
    state: GameState, action: SP2MilitaryAction
) -> SP2MilitaryActionResult | None:
    if action.merge_with_group_id and action.action_type != "move_unit_group":
        return SP2MilitaryActionResult(False, "A merge requires a movement order")
    if (action.attack_country_id or action.attack_group_id) and (
        action.action_type != "move_unit_group"
        or action.merge_with_group_id
        or action.target_country_id
    ):
        return SP2MilitaryActionResult(False, "Invalid attack order")
    if (
        action.action_type in ("build_units", "cancel_production", "buy_used_unit")
        and balance_field(state.tables["sp2_countries"].columns) is None
    ):
        return SP2MilitaryActionResult(False, "Missing treasury")
    if type(action.target_country_id) is not int or (
        action.target_country_id and not known_country(state, action.target_country_id)
    ):
        return SP2MilitaryActionResult(False, "Invalid target")
    if action.action_type == "battle_strategy":
        if action.group_id or action.target_region_id or action.target_country_id:
            return SP2MilitaryActionResult(
                False, "Battle orders cannot specify a destination"
            )
        ok, message = set_strategy(
            state,
            action.actor_country_id,
            action.arena_id,
            action.strategy_id,
            action.unit_type_id,
            action.posture,
        )
        return SP2MilitaryActionResult(ok, message)
    if action.arena_id or action.strategy_id or action.posture:
        return SP2MilitaryActionResult(False, "Unexpected battle parameters")
    return None


@atomic
def execute_military_action(
    state: GameState,
    action: SP2MilitaryAction,
    *,
    rng: IRandomSource | None = None,
    defense_entries: tuple[Position, ...] = (),
    initiators: tuple[int, ...] = (),
    station: Station | None = None,
) -> SP2MilitaryActionResult:
    """Validate and apply an authoritative SP2 military command to GameState."""
    for early in (
        _precheck_military_action(state, action, station),
        _validate_military_envelope(state, action),
    ):
        if early is not None:
            return early
    actor = action.actor_country_id
    if action.action_type in sp2_military_status.READINESS_ORDERS:
        if (
            action.target_region_id
            or action.target_country_id
            or action.travel_days != 1.0
        ):
            return SP2MilitaryActionResult(
                False, "A status order cannot set a route or duration"
            )
        ok, reason = change_status(state, actor, action.group_id, action.action_type)
        return SP2MilitaryActionResult(ok, reason)
    if action.action_type == "declare_war":
        return _declare_war(
            state, action.player_id, actor, action.target_country_id, initiators
        )
    if action.action_type in WAR_ORDERS:
        return _update_war(state, action)
    for result in (
        _exec_move_or_bombard(state, action, station),
        _exec_deploy_or_disband(state, action, defense_entries),
        _exec_production_or_market(state, action),
        _exec_strategic(state, action, rng),
    ):
        if result is not None:
            return result
    return SP2MilitaryActionResult(
        False, f"Unsupported military action: {action.action_type!r}"
    )


def _sync_war_diplomatic_and_political_flags(
    state: GameState, *, declaration: tuple[int, list[int]] | None = None
) -> None:
    """Update war flags and apply the immediate bilateral shock only at declaration."""
    pairs = active_war_pairs(state.tables.get("sp2_wars"))
    at_war_cids = {a for a, _ in pairs}
    if declaration is None:
        clear_peacetime_orders(state, pairs)

    countries = state.tables.get("sp2_countries")
    if countries is not None and not countries.is_empty() and "id" in countries.columns:
        countries = countries.with_columns(
            pl.col("id").cast(pl.Int64).is_in(list(at_war_cids)).alias("is_at_war")
        )
        state.update_table("sp2_countries", countries)

    relations = state.tables.get("sp2_relations")
    if (
        declaration is None
        or relations is None
        or not {"country_a", "country_b"} <= set(relations.columns)
    ):
        return
    attacker, defenders = declaration
    a, b = pl.col("country_a"), pl.col("country_b")
    opponents = ((a == attacker) & b.is_in(defenders)) | (
        (b == attacker) & a.is_in(defenders)
    )
    updates = [
        pl.when(opponents)
        .then(-100.0)
        .otherwise(pl.col(name))
        .cast(relations.schema[name])
        .alias(name)
        for name in ("relation", "expected_relation")
        if name in relations
    ]
    if updates:
        state.update_table("sp2_relations", relations.with_columns(updates))


@atomic
def _commission_design(
    state: GameState,
    order: Acquisition,
    entries: tuple[Position, ...],
) -> SP2MilitaryActionResult:
    # A failed production request must not leave an orphan catalogue entry.
    draft = order.prototype
    if draft is None or order not in wartime_orders(state, entries):
        return SP2MilitaryActionResult(False, "Obsolete design request")
    serial = int(state.tables["sp2_unit_designs"]["design_id"].max() or 0) + 1
    created = execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            "create_design",
            order.actor,
            unit_type_id=draft.kind,
            design_name=f"{order.actor}-{draft.kind}-{serial}",
            design_specs=draft.specs(),
        ),
    )
    if not created.accepted:
        return created
    return execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            "build_units",
            order.actor,
            design_id=created.war_id,
            qty=order.qty,
        ),
    )


def execute_acquisition(
    state: GameState,
    order: Acquisition,
    entries: tuple[Position, ...] = (),
) -> SP2MilitaryActionResult:
    if (
        not managed_equipment(state)
        or foreign_principal(state, order.actor) != order.principal
    ):
        return SP2MilitaryActionResult(
            False, "Foreign equipment management unavailable"
        )
    if order.prototype is not None:
        return _commission_design(state, order, entries)
    return execute_military_action(
        state,
        SP2MilitaryAction(
            order.principal,
            "buy_used_unit" if order.lot else "build_units",
            order.actor,
            target_country_id=order.builder,
            design_id=order.design,
            unit_id=order.lot,
            qty=order.qty,
        ),
    )


def _join_defense(state: GameState) -> list[Position]:
    wars = state.tables.get("sp2_wars")
    if (
        state.globals.get("sp2_foreign_management") is not True
        or not scheduled_defenders(state)
        or not state.globals.get("sp2_war_opposition")
        or wars is None
        or "is_active" not in wars
        or not wars["is_active"].any()
    ):
        return []
    values = observed_unit_values(
        state.tables.get("sp2_units"), state.tables.get("sp2_unit_designs")
    )
    entries = scheduled_interventions(state, values)
    for entry in entries:
        result = execute_military_action(
            state,
            SP2MilitaryAction(
                entry.principal,
                "join_defenders",
                entry.country,
                war_id=entry.war_id,
            ),
        )
        if not result.accepted:
            raise RuntimeError(
                f"Defensive intervention rejected for {entry.war_id}: {result.reason}"
            )
    return entries


def _valid_station(
    state: GameState, action: SP2MilitaryAction, station: Station
) -> bool:
    actor = action.actor_country_id
    if (
        state.time.is_paused
        or actor not in scheduled_defenders(state)
        or foreign_principal(state, actor) != action.player_id
        or action
        != SP2MilitaryAction(
            action.player_id,
            "move_unit_group",
            actor,
            group_id=station.ship,
            naval_node=station.node,
        )
    ):
        return False
    groups = state.tables["sp2_unit_groups"].filter(
        pl.col("group_id").is_in([station.ship, station.army])
    )
    if groups.height != 2 or not all(
        available_for_defense(state, row, actor) for row in groups.iter_rows(named=True)
    ):
        return False
    enemies = {
        b for a, b in active_war_pairs(state.tables.get("sp2_wars")) if a == actor
    }
    return station in stations(
        state, actor, enemies, {station.army}, {station.ship}, region=station.region
    )


def _valid_defense_target(
    state: GameState,
    groups: pl.DataFrame,
    source: dict[str, object],
    order: DefenseMove,
    enemies: set[int],
) -> bool:
    if order.region:
        holder = controller(state.tables, order.region)
        if order.offensive:
            if holder not in offensive_opponents(state, order.country, enemies):
                return False
            region = state.tables["sp2_territories"].filter(
                pl.col("id") == order.region
            )
            if region["country_id"].item() != holder:
                return False
        return bool(
            source["region_id"]
            and holder
            and order.opponent == (holder if holder in enemies else 0)
        )
    if (
        source["region_id"] != 0
        or order.opponent not in enemies
        or not order.marker
        or order.contact is None
    ):
        return False
    targets = groups.filter(pl.col("group_id") == order.marker)
    target = targets.row(0, named=True) if targets.height == 1 else {}
    return (
        target.get("owner_id") == order.opponent
        and stationary_fleet(target)
        and land_routes.position(target) == order.contact
    )


def _defense_order(state: GameState, order: DefenseMove) -> bool:
    if order.station is not None:
        plan = order.station
        if order != DefenseMove(
            order.principal,
            order.country,
            plan.ship,
            plan.region,
            plan.opponent,
            station=plan,
        ):
            return False
        return execute_military_action(
            state,
            SP2MilitaryAction(
                order.principal,
                "move_unit_group",
                order.country,
                group_id=plan.ship,
                naval_node=plan.node,
            ),
            station=plan,
        ).accepted
    if (
        state.time.is_paused
        or order.country not in scheduled_defenders(state)
        or foreign_principal(state, order.country) != order.principal
    ):
        return False
    # Explicit attacks can declare a war for a human. The planner can only
    # address a current opponent, even if a stale plan reaches this boundary.
    pairs = active_war_pairs(state.tables.get("sp2_wars"))
    enemies = {other for actor, other in pairs if actor == order.country}
    groups = state.tables["sp2_unit_groups"]
    matches = groups.filter(pl.col("group_id") == order.group)
    if not enemies or matches.height != 1:
        return False
    source = matches.row(0, named=True)
    if not available_for_defense(state, source, order.country):
        return False
    if order.bombardment:
        if (
            source["region_id"] != 0
            or not order.region
            or order.offensive
            or order.marker
            or order.contact
            or order.opponent not in offensive_opponents(state, order.country, enemies)
        ):
            return False
        return execute_military_action(
            state,
            SP2MilitaryAction(
                order.principal,
                "bombard_region",
                order.country,
                group_id=order.group,
                target_country_id=order.opponent,
                target_region_id=order.region,
            ),
        ).accepted
    if not _valid_defense_target(state, groups, source, order, enemies):
        return False
    action = SP2MilitaryAction(
        order.principal,
        "move_unit_group",
        order.country,
        group_id=order.group,
        target_region_id=order.region,
        attack_country_id=order.opponent,
        attack_group_id=order.marker,
    )
    return execute_military_action(state, action).accepted


class SP2MilitarySystem(ISystem, ICheckpointedSystem):
    """Authoritative SP2 military actions, war state propagation, and unit upkeep synchronization."""

    access = SystemAccess(
        reads=frozenset(
            {
                "sp2_response_history",
                "sp2_countries",
                "sp2_parties",
                "sp2_country_resources",
                "sp2_cities",
                "sp2_regions",
                "sp2_region_adjacency",
                "sp2_shore_links",
                "sp2_bombardment_points",
                "sp2_territories",
                "sp2_annexations",
                "sp2_treaties",
                "sp2_relations",
                "sp2_unit_designs",
                "sp2_unit_type_defs",
                "sp2_unit_type_characteristics",
                "sp2_combat_efficiency",
                "sp2_battle_strategies",
                "sp2_common_config",
                "sp2_research_config",
                "sp2_production_table",
                "sp2_country_research",
                "sp2_production_queue",
                "sp2_training_queue",
                "sp2_selling_units",
                "sp2_embargoes",
                "sp2_missiles",
                "sp2_launched_nukes",
                "sp2_unit_groups",
                "sp2_units",
                "sp2_wars",
                "sp2_combat_arenas",
                "sp2_arena_unit_positions",
            }
        ),
        writes=frozenset(
            {
                "sp2_response_history",
                "sp2_countries",
                "sp2_country_resources",
                "sp2_territories",
                "sp2_annexations",
                "sp2_treaties",
                "sp2_relations",
                "sp2_unit_designs",
                "sp2_country_research",
                "sp2_production_queue",
                "sp2_training_queue",
                "sp2_selling_units",
                "sp2_missiles",
                "sp2_launched_nukes",
                "sp2_unit_groups",
                "sp2_units",
                "sp2_wars",
                "sp2_combat_arenas",
                "sp2_arena_unit_positions",
            }
        ),
        handles=frozenset({SP2MilitaryAction}),
        phase=SystemPhase.MILITARY,
    )
    runtime_state_contract: ClassVar[dict[str, str]] = {
        "total_military_actions": SYSTEM_STATE_CHECKPOINT,
        "last_military_day": SYSTEM_STATE_CHECKPOINT,
        "combat_rng": SYSTEM_STATE_CHECKPOINT,
    }

    def __init__(self, combat_seed: int = 2001) -> None:
        self.total_military_actions: int = 0
        self.last_military_day: float = 0.0
        self.combat_rng = SeededRandomSource(seed=combat_seed)

    @property
    def id(self) -> str:
        return "sp2.military"

    @property
    def dependencies(self) -> list[str]:
        return [
            "sp2.clock",
            "sp2.scheduler",
            "sp2.rankings",
            "sp2.market",
            "sp2.imf",
            "sp2.budget",
            "sp2.migration",
            "sp2.demographics",
            "sp2.country_economy",
            "sp2.politics",
            "sp2.diplomacy",
        ]

    def export_persistent_state(self) -> dict[str, Any]:
        return {
            "total_military_actions": self.total_military_actions,
            "last_military_day": self.last_military_day,
            "combat_rng": self.combat_rng.export_state(),
        }

    def import_persistent_state(self, data: Mapping[str, Any]) -> None:
        self.total_military_actions = int(data.get("total_military_actions", 0) or 0)
        self.last_military_day = float(data.get("last_military_day", 0.0) or 0.0)
        rng_data = data.get("combat_rng")
        if isinstance(rng_data, Mapping):
            self.combat_rng.import_state(rng_data)

    def _run_current_actions(self, state: GameState) -> None:
        state.globals["sp2_military_action_results"] = []
        if not state.current_actions:
            return
        results: list[dict[str, object]] = []
        for act in state.current_actions:
            if isinstance(act, SP2MilitaryAction):
                res = execute_military_action(state, act, rng=self.combat_rng)
                self.total_military_actions += 1
                results.append(
                    {
                        "player_id": act.player_id,
                        "actor_country_id": act.actor_country_id,
                        "action": act.action_type,
                        "accepted": res.accepted,
                        "reason": res.reason,
                        "war_id": res.war_id,
                    }
                )
        if results:
            state.globals["sp2_military_action_results"] = results

    def _run_managed_war_orders(
        self, state: GameState, previous_regions: pl.DataFrame | None
    ) -> None:
        for withdrawal in review_battles(state, scheduled_defenders(state)):
            result = execute_military_action(
                state,
                SP2MilitaryAction(
                    withdrawal.principal,
                    "battle_strategy",
                    withdrawal.country,
                    arena_id=withdrawal.arena_id,
                    strategy_id=withdrawal.strategy_id,
                ),
            )
            if not result.accepted:
                raise RuntimeError(
                    f"Battle withdrawal rejected for {withdrawal.arena_id}: {result.reason}"
                )
            self.total_military_actions += 1
        for order in review_positions(state, previous_regions):
            result = execute_military_action(
                state,
                SP2MilitaryAction(
                    order.principal,
                    "offer_peace" if order.peace else "withdraw_peace",
                    order.country,
                    war_id=order.war_id,
                ),
            )
            if not result.accepted:
                raise RuntimeError(
                    f"War position rejected for {order.war_id}: {result.reason}"
                )
            self.total_military_actions += 1
        entries = tuple(_join_defense(state))
        self.total_military_actions += len(entries)
        for order in wartime_orders(state, entries):
            result = execute_acquisition(state, order, entries)
            if result.accepted:
                self.total_military_actions += 1
        for principal, actor, unit in pending_deployments(
            state, defense_entries=entries
        ):
            result = execute_military_action(
                state,
                SP2MilitaryAction(
                    principal,
                    "mobilize_reserve",
                    actor,
                    unit_id=unit,
                ),
                defense_entries=entries,
            )
            if result.accepted:
                self.total_military_actions += 1
        self.total_military_actions += dispatch_defense(
            state, lambda move: _defense_order(state, move)
        )

    def update(self, state: GameState, delta_time: float) -> None:
        if state.time.is_paused:
            return
        self._run_current_actions(state)
        cur_day = float(state.globals.get("sp2_game_time_days", 0.0))
        if self.last_military_day == 0.0:
            self.last_military_day = state.globals.pop("sp2_military_epoch", 0.0)
        dt_days = max(0.0, cur_day - self.last_military_day)
        if dt_days <= 0.0:
            return
        iterate_country_research(state, dt_days)
        iterate_nuclear_research_level(state, dt_days)
        iterate_unit_production(state, dt_days, status_ready=STATUS_READY)
        iterate_unit_training(state, cur_day)
        finish_deployments(state, cur_day, STATUS_READY)
        iterate_launched_nukes(state, cur_day)
        reload_submarines_due(state, cur_day)
        previous_groups = state.tables.get("sp2_unit_groups")
        previous_regions = state.tables.get("sp2_territories")
        advance_group_movements(
            state,
            dt_days,
            status_ready=STATUS_READY,
            status_moving=STATUS_MOVING,
            status_attacking=STATUS_ATTACKING,
        )
        refresh_readiness_cost(state, previous_groups)
        review_offshore_orders(state, cur_day, self.combat_rng)
        resolve_combat_rounds(
            state,
            self.combat_rng,
            rounds=1,
            status_ready=STATUS_READY,
            dt_days=dt_days,
        )
        self._run_managed_war_orders(state, previous_regions)
        self.last_military_day = cur_day
