"""SP2 application adapter. Only the authoritative process opens BYOD files."""

import os
from dataclasses import replace
from pathlib import Path
from typing import cast

import polars as pl
from sp2 import ai_options
from sp2.advisors import (
    AdvisorPlanDecisionAction,
    AdvisorSettingsAction,
    execute_advisor_plan_decision,
    execute_advisor_settings,
)
from sp2.authority import authorized
from sp2.capital import CapitalAction, execute_capital
from sp2.cell_orders import cell_blocker
from sp2.checkpoints import AutoCheckpoint, checkpoint_name, validate_autosave_target
from sp2.country_management import (
    ManageForeignCountries,
    configure,
    validate_management,
)
from sp2.domestic import (
    RESOURCE_FIELDS,
    BudgetAction,
    DomesticAction,
    execute_budget,
    execute_domestic,
)
from sp2.economy_orders import ResourcePolicyAction, TradeAction, execute_economy
from sp2.free_play_setup import decode_selection
from sp2.government_change import ConstitutionalAction, execute_constitutional
from sp2.internal_laws import LAW_FIELDS, InternalLawsAction, execute_laws
from sp2.military_orders import ORDER_TYPES, order_blocker
from sp2.player_history import record_player_day
from sp2.production_increase import ProductionIncreaseAction
from sp2.research_orders import ResearchAction, execute_research
from sp2.session_host import SP2HeadlessSession
from sp2.systems.sp2_covert import SP2CovertAction, execute_covert_action
from sp2.systems.sp2_diplomacy import (
    TREATY_WAR,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.world_provider import build_sp2_world, load_movement_graph
from src.shared.actions import (
    ActionSaveGame,
    ActionSetGameSpeed,
    ActionSetPaused,
    GameAction,
)
from src.shared.headless import (
    ActionOutcome,
    HeadlessServices,
    InteractiveSession,
    SessionRequest,
)

from sp2_importer.discovery import discover_sp2_installation

# ActionSetGameSpeed specifies 48, 24, 12, 2.4 and 0.6 real seconds per day.
_MINUTES_PER_SECOND = (30, 60, 120, 600, 2400)


def _clock_order(
    game: SP2HeadlessSession, action: ActionSetPaused | ActionSetGameSpeed
):
    state = game.state
    if not authorized(state, action.player_id, game.player_country_id):
        return ActionOutcome(False, "Missing player grant")
    if isinstance(action, ActionSetPaused):
        if type(action.is_paused) is not bool:
            return ActionOutcome(False, "Invalid pause state")
        state.time.is_paused = action.is_paused
        message = "Paused" if action.is_paused else "Resumed"
    else:
        if type(action.speed_level) is not int or not 1 <= action.speed_level <= 5:
            return ActionOutcome(False, "Invalid speed level")
        state.time.speed_level = action.speed_level
        message = f"Speed {action.speed_level}"
    return ActionOutcome(True, message)


def _advance_free_play(game: SP2HeadlessSession, seconds: float) -> None:
    state = game.state
    if state.time.is_paused or seconds <= 0:
        return
    rate = _MINUTES_PER_SECOND[state.time.speed_level - 1]
    # Preserve sub-minute credit across speed changes and checkpoints.
    credit = state.globals.get("sp2_minute_millionths", 0)
    minutes, remainder = divmod(credit + round(seconds * 1_000_000) * rate, 1_000_000)
    if minutes:
        game.advance_minutes(minutes)
    state.globals["sp2_minute_millionths"] = remainder


def _create(request: SessionRequest, services: HeadlessServices) -> SP2HeadlessSession:
    installation = discover_sp2_installation()
    source = os.environ.get("OPENPOWER_SP2_SAVE")
    path = Path(source) if source else installation.mod_dir / "save" / "usa_day0.gss"
    world = build_sp2_world(path, installation.root)
    selection = request.selection or os.environ.get("OPENPOWER_SP2_COUNTRY_ID")
    active = world.tables["sp2_countries"].filter(pl.col("activated"))
    if active.is_empty():
        raise ValueError("No active countries in the supplied world")
    country = int(selection) if selection else int(active["id"].min())
    return SP2HeadlessSession.create(
        world,
        player_country_id=country,
        player_id=request.player,
        services=services,
    )


def _graph_needs_restore(
    saved: pl.DataFrame, previous: pl.DataFrame | None
) -> tuple[bool, bool]:
    if previous is None:
        return True, False
    if not {"source_id", "target_id"}.issubset(previous.columns):
        return False, False
    water = saved.filter(pl.col("id") == 0)["node_index"].implode()
    sources = previous["source_id"].is_in(water)
    sea_routes = bool(sources.any())
    if sea_routes and "coastal_node" in saved:
        return False, sea_routes
    # The legacy importer kept domains separate. Never replace a custom
    # graph that already supplies its own land-to-water connections.
    if (sources != previous["target_id"].is_in(water)).any():
        return False, sea_routes
    return True, sea_routes


def _restore_legacy_graph(game: SP2HeadlessSession) -> None:
    """Add missing links only when the installed graph matches the checkpoint."""
    tables = game.state.tables
    saved = tables.get("sp2_regions")
    if (
        saved is None
        or saved.is_empty()
        or not {"id", "node_index"}.issubset(saved.columns)
    ):
        return
    if not (saved["id"] == 0).any():
        return
    previous = tables.get("sp2_region_adjacency")
    should_restore, sea_routes = _graph_needs_restore(saved, previous)
    if not should_restore:
        return
    try:
        nodes, edges = load_movement_graph(discover_sp2_installation().root)
    except (OSError, ValueError):
        # An older save remains playable without inventing a route.
        return
    old_nodes = (
        nodes.drop("coastal_node")
        if "coastal_node" in nodes and "coastal_node" not in saved
        else nodes
    )
    water = saved.filter(pl.col("id") == 0)["node_index"].implode()
    expected = edges if sea_routes else edges.filter(~pl.col("source_id").is_in(water))
    if not saved.equals(old_nodes) or (
        previous is not None and not previous.equals(expected)
    ):
        return
    if "coastal_node" in nodes and "coastal_node" not in saved:
        game.state.update_table("sp2_regions", nodes)
    if not sea_routes:
        game.state.update_table("sp2_region_adjacency", edges)


def _military_prefix(action: SP2MilitaryAction) -> str:
    if (
        action.action_type != "move_unit_group"
        or type(action.group_id) is not int
        or type(action.target_region_id) is not int
    ):
        return ""
    if type(action.naval_node) is int:
        return f"Fleet {action.group_id} to sea waypoint {action.naval_node} — "
    if type(action.attack_country_id) is int and action.attack_country_id:
        destination = (
            f"fleet {action.attack_group_id}"
            if not action.target_region_id and action.attack_group_id
            else f"region {action.target_region_id}"
        )
        return f"Group {action.group_id} attacking {destination} — "
    if type(action.merge_with_group_id) is int and action.merge_with_group_id:
        return f"Group {action.group_id} to merge with group {action.merge_with_group_id} — "
    return f"Group {action.group_id} to region {action.target_region_id} — "


def _execute_military(
    game: SP2HeadlessSession, action: SP2MilitaryAction
) -> ActionOutcome:
    prefix = _military_prefix(action)
    if action.action_type in ORDER_TYPES:
        blocker = order_blocker(
            game.state.tables,
            action,
            nuclear=game.state.globals.get("sp2_nuclear_allowed", True) is not False,
        )
        if blocker:
            return ActionOutcome(False, prefix + blocker)
    elif action.action_type not in ("train_unit", "sell_unit", "split_group"):
        return ActionOutcome(False, "Unsupported military action")
    result = execute_military_action(game.state, action)
    return ActionOutcome(result.accepted, prefix + result.reason)


def _execute_domestic_order(
    game: SP2HeadlessSession, action: DomesticAction
) -> ActionOutcome:
    # Single-field clients must obey the same sector ownership checks as Apply.
    if action.field in RESOURCE_FIELDS:
        if action.party_id is not None:
            return ActionOutcome(False, "Unexpected party")
        result = execute_economy(
            game.state,
            ResourcePolicyAction(
                action.player_id,
                action.actor_country_id,
                ((action.field, action.value),),
            ),
        )
        return ActionOutcome(result.accepted, result.reason)
    # Old clients cannot bypass the effects of a law by writing only its mirror.
    if (
        action.field in LAW_FIELDS
        and "internal_laws" in game.state.tables["sp2_countries"]
    ):
        if action.party_id is not None:
            return ActionOutcome(False, "Unexpected party")
        if type(action.value) is not bool:
            return ActionOutcome(False, "Boolean law value required")
        result = execute_laws(
            game.state,
            InternalLawsAction(
                action.player_id,
                action.actor_country_id,
                ((action.field, 0, action.value),),
            ),
        )
        return ActionOutcome(result.accepted, result.reason)
    result = execute_domestic(game.state, action)
    return ActionOutcome(result.accepted, result.reason)


def _execute_save(
    game: SP2HeadlessSession, directory: Path, action: ActionSaveGame
) -> ActionOutcome:
    name = checkpoint_name(action.save_name)
    target = directory / "saves" / name
    # A folder without metadata is invisible in the overwrite picker.
    if target.exists() and not (target / "meta.json").is_file():
        return ActionOutcome(False, "Name already in use outside the checkpoint list")
    automatic = isinstance(action, AutoCheckpoint)
    if automatic:
        validate_autosave_target(target)
    game.save(directory, name, automatic=automatic)
    return ActionOutcome(True, "Checkpoint saved")


def _execute_diplomacy(
    game: SP2HeadlessSession, action: SP2DiplomaticAction
) -> ActionOutcome:
    # A legacy invitation must never silently become a declaration.
    if action.action_type == "create_treaty" and action.treaty_type == TREATY_WAR:
        return ActionOutcome(False, "Confirm a declaration in Treaty Details")
    result = execute_diplomatic_action(game.state, action)
    if result.accepted and action.action_type == "create_treaty":
        # An imported member list alone cannot establish who issued an invitation.
        proposals = cast(
            list[object], game.state.globals.setdefault("sp2_player_proposals", [])
        )
        if result.treaty_id not in proposals:
            proposals.append(result.treaty_id)
    return ActionOutcome(result.accepted, result.reason)


def _dispatch_policy_action(
    game: SP2HeadlessSession, action: GameAction
) -> ActionOutcome | None:
    if isinstance(
        action, (ResourcePolicyAction, TradeAction, ProductionIncreaseAction)
    ):
        res = execute_economy(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, ResearchAction):
        res = execute_research(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, CapitalAction):
        res = execute_capital(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, ConstitutionalAction):
        res = execute_constitutional(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, InternalLawsAction):
        res = execute_laws(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, BudgetAction):
        res = execute_budget(game.state, action)
        return ActionOutcome(res.accepted, res.reason)
    if isinstance(action, AdvisorSettingsAction):
        ares = execute_advisor_settings(game.state, action)
        return ActionOutcome(ares.accepted, ares.reason)
    if isinstance(action, AdvisorPlanDecisionAction):
        ares = execute_advisor_plan_decision(game.state, action)
        return ActionOutcome(ares.accepted, ares.reason)
    return None


def _dispatch_domain_action(
    game: SP2HeadlessSession, action: GameAction
) -> ActionOutcome | None:
    if isinstance(action, SP2CovertAction):
        blocker = cell_blocker(game.state.tables, action)
        if blocker:
            return ActionOutcome(False, blocker)
        result = execute_covert_action(game.state, action)
        return ActionOutcome(result.accepted, result.reason)
    if isinstance(action, SP2MilitaryAction):
        return _execute_military(game, action)
    if isinstance(action, SP2DiplomaticAction):
        return _execute_diplomacy(game, action)
    if isinstance(action, DomesticAction):
        return _execute_domestic_order(game, action)
    return _dispatch_policy_action(game, action)


def _dispatch_action(
    game: SP2HeadlessSession, directory: Path, action: GameAction
) -> ActionOutcome:
    game.validate_player_action(action)
    if isinstance(action, ai_options.ChangeAIAggressiveness):
        return ai_options.change_level(game.state, directory, action)
    if isinstance(action, ManageForeignCountries):
        return configure(game.state, action)
    if isinstance(action, (ActionSetGameSpeed, ActionSetPaused)):
        return _clock_order(game, action)
    if isinstance(action, ActionSaveGame):
        return _execute_save(game, directory, action)
    outcome = _dispatch_domain_action(game, action)
    return (
        outcome
        if outcome is not None
        else ActionOutcome(False, "Unsupported player action")
    )


def _validate_free_play_state(
    game: SP2HeadlessSession, directory: Path, checkpoint: str | None, player: str, managed: bool
) -> None:
    data = game.state.globals
    if data.get("sp2_mode", "free_play") != "free_play":
        raise ValueError("Free play requires an unscripted world")
    validate_management(game.state)
    level: object = cast(object, data.get(ai_options.KEY, ai_options.DEFAULT_LEVEL))
    data[ai_options.KEY] = (
        ai_options.checked_level(level)
        if checkpoint
        else ai_options.initial_level(directory, level)
    )
    for value, limit in (
        (data.get("sp2_pending_minutes", 0), 1440),
        (data.get("sp2_minute_millionths", 0), 1_000_000),
    ):
        if type(value) is not int or not 0 <= value < limit:
            raise ValueError("Invalid free play clock checkpoint")
    speed = game.state.time.speed_level
    if type(speed) is not int or not 1 <= speed <= 5:
        raise ValueError("Invalid free play speed")
    data["sp2_mode"] = "free_play"
    game.state.time.is_paused = True
    # Changing launch settings must never replace checkpoint grants.
    if not checkpoint and managed:
        result = configure(game.state, ManageForeignCountries(player, True))
        if not result.accepted:
            raise ValueError(result.message)
    record_player_day(game.state)


def start(request: SessionRequest, services: HeadlessServices) -> InteractiveSession:
    directory = request.user_data / "sp2"
    checkpoint = request.save_name
    # An explicit new-game preview or selection overrides a launch-time resume.
    if not checkpoint and request.selection is None:
        checkpoint = os.environ.get("OPENPOWER_SP2_RESUME")
    managed = False
    if checkpoint:
        game = SP2HeadlessSession.load(
            directory, checkpoint_name(checkpoint), services=services
        )
        if game.player_id != request.player:
            raise PermissionError("Checkpoint belongs to another player")
        _restore_legacy_graph(game)
    else:
        country, managed = decode_selection(request.selection)
        game = _create(replace(request, selection=country), services)

    _validate_free_play_state(game, directory, checkpoint, request.player, managed)

    def execute(action: GameAction) -> ActionOutcome:
        try:
            return _dispatch_action(game, directory, action)
        except (ValueError, PermissionError, OSError, RuntimeError) as exc:
            return ActionOutcome(False, str(exc))

    return InteractiveSession(
        game.state, execute, lambda seconds: _advance_free_play(game, seconds)
    )
