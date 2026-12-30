"""Automated headless UI crawler, navigation graph, and authority verification for SP2."""

from __future__ import annotations

import copy
from dataclasses import replace
from multiprocessing.reduction import ForkingPickler
from pathlib import Path

import pytest
from _sp2_synthetic_world import build_synthetic_sp2_world
from sp2.client_presentation import build_ui
from sp2.interactive import start as start_interactive_session
from sp2.schema import build_sp2_schema_registry
from sp2.session_host import SP2HeadlessSession
from src.server.session import headless_services
from src.shared.config import GameConfig
from src.shared.headless import SessionRequest
from src.shared.state import GameState
from src.shared.ui_sdk import Resources
from src.shared.ui_testing import (
    ActivationTrigger,
    CrawlContext,
    HeadlessUICrawler,
    validate_slot_accesses,
)

ROOT = Path(__file__).resolve().parents[1]

# Controls that are intentionally idempotent in the initial cold state or
# strictly display-only tables. Keep this set minimal, categorized, and verified.
KNOWN_PRECONDITION_CONTROLS: frozenset[tuple[str, str]] = frozenset(
    {
        # Already-active default tabs/filters on initial panel open (clicking
        # the currently selected tab is intentionally a no-op).
        ("UNIT_RESERVES", "unit_reserves.category.ground"),
        ("UNIT_RESERVES", "unit_reserves.category.air"),
        ("UNIT_RESERVES", "unit_reserves.category.strategic"),
        ("UNIT_PRODUCTION", "unit_production.category.ground"),
        ("UNIT_RESEARCH", "unit_research.branch.ground"),
        ("UNIT_RESEARCH", "unit_research.tab.technology"),
        ("UNIT_DESIGN", "unit_design.tab.unit_view"),
        ("OBJECTIVES", "objectives.tab.description"),
        ("INTERNAL_LAWS", "identity.tab.religion"),
        ("INTERNAL_LAWS", "identity.tab.language"),
        ("MIGRATION", "identity.tab.religion"),
        ("MIGRATION", "identity.tab.language"),
        # Resource table row 1 is the already-selected default resource; row 0
        # collapse & row 2 selection are verified explicitly in
        # test_multi_step_ui_flows_exercise_precondition_controls.
        ("RESOURCES", "resources.list"),
        # Decrement/clear controls at zero floor on an empty draft (verified
        # non-idempotent after incrementing in the multi-step test).
        ("TRADE", "trade.offer.cash.down"),
        ("TRADE", "trade.request.cash.down"),
        ("TRADE", "trade.cancel"),
        # Display-only summary tables whose return value is intentionally unused.
        ("WAR_LIST", "war_list.attacker.width.9"),
        ("WAR_LIST", "war_list.defender.width.9"),
        ("POLITICAL_OVERVIEW", "political_overview.parties"),
    }
)


def _compose_crawler() -> HeadlessUICrawler:
    return HeadlessUICrawler.from_factory(lambda: build_ui(Resources(ROOT)))


def _interactive_session(tmp_path: Path, state: GameState):
    config = GameConfig(
        ROOT.parent / "OpenPower-Core",
        module_dirs=[ROOT / "modules"],
        requested_mods=["sp2"],
        user_data_dir=tmp_path,
    )
    services = headless_services(config)
    seed = SP2HeadlessSession.create(
        copy.deepcopy(state),
        player_country_id=1,
        player_id="player",
        services=services,
    )
    seed.save(tmp_path / "sp2", "crawl_seed")
    return start_interactive_session(
        SessionRequest(
            user_data=tmp_path,
            player="player",
            selection=None,
            save_name="crawl_seed",
        ),
        services,
    )


def test_synthetic_world_satisfies_full_sp2_schema() -> None:
    state = build_synthetic_sp2_world()
    issues = build_sp2_schema_registry().validate_state(state)
    assert issues == []


def test_all_sp2_panels_render_purely_and_have_zero_broken_navigation_links() -> None:
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    assert len(crawler.panel_ids) >= 30

    own_ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
    )
    report = crawler.crawl_all(state, context=own_ctx)

    # Render purity: no panel, HUD, or context menu may mutate authoritative state.
    assert report.mutated_on_render == ()
    # Every open_panel/toggle_panel target must exist in the composed registry.
    assert report.broken_panel_links == ()

    # Core navigation edges must be live and discovered automatically.
    nav_targets = {target for _, _, target in report.navigation_edges}
    for required in (
        "POL",
        "MIL",
        "ECO",
        "BUDGET",
        "RESOURCES",
        "TRADE",
        "ECONOMIC_HEALTH",
        "RELATIONS",
        "COUNTRY_MORE_INFO",
        "MAIL",
        "NEWS_LOG",
        "HISTORY",
        "SETTINGS",
        "INSPECTOR",
    ):
        assert required in nav_targets, f"No live UI control opens panel {required}"


def test_foreign_country_inspection_never_emits_foreign_actor_mutations() -> None:
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    foreign_ctx = CrawlContext(
        player_id="player",
        target_tag="2",
        is_own_country=False,
        selected_region_id=2,
    )
    report = crawler.crawl_all(state, context=foreign_ctx)

    assert report.mutated_on_render == ()
    assert report.broken_panel_links == ()

    for surface, control_id, action in report.action_edges:
        actor = getattr(action, "actor_country_id", None)
        if actor is not None:
            assert actor == 1, (
                f"Foreign inspection on {surface}/{control_id} emitted action "
                f"{type(action).__name__} targeting foreign actor_country_id={actor}"
            )


def test_ui_emitted_actions_are_ipc_safe_supported_and_reject_spoofed_principal(
    tmp_path: Path,
) -> None:
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    own_ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
    )
    report = crawler.crawl_all(state, context=own_ctx)
    assert report.action_edges, "Crawler should discover live GameAction dispatches"

    for surface, control_id, action in report.action_edges:
        # Must survive multiprocessing IPC queue serialization cleanly.
        roundtripped = ForkingPickler.loads(ForkingPickler.dumps(action))
        assert roundtripped == action

        # Execute against real SP2 interactive server handler on isolated session.
        session = _interactive_session(
            tmp_path / f"ok_{surface}_{abs(hash(control_id))}", state
        )
        outcome = session.execute(roundtripped)
        assert outcome.message not in {
            "Unsupported player action",
            "Unsupported military action",
        }, f"UI control {surface}/{control_id} dispatched unsupported {action!r}"

        # Spoofed principal must be rejected with zero state mutation.
        spoof_session = _interactive_session(
            tmp_path / f"spoof_{surface}_{abs(hash(control_id))}", state
        )
        before_revisions = dict(spoof_session.state.table_revisions)
        spoofed = replace(roundtripped, player_id="intruder")
        denied = spoof_session.execute(spoofed)
        assert not denied.accepted, (
            f"Spoofed principal accepted for {surface}/{control_id} -> {action!r}"
        )
        assert dict(spoof_session.state.table_revisions) == before_revisions


def test_no_dead_enabled_controls_across_sp2_ui() -> None:
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    own_ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
    )
    report = crawler.crawl_all(state, context=own_ctx)
    still_dead = {(p.control.surface, p.control.test_id) for p in report.dead_controls}
    unexpected_dead = [
        (p.control.surface, p.control.test_id, p.control.kind, p.control.label)
        for p in report.dead_controls
        if (p.control.surface, p.control.test_id) not in KNOWN_PRECONDITION_CONTROLS
    ]
    assert unexpected_dead == [], (
        f"Dead enabled UI controls detected: {unexpected_dead}"
    )
    stale_allowlist = sorted(KNOWN_PRECONDITION_CONTROLS - still_dead)
    assert stale_allowlist == [], (
        f"Remove now-live controls from KNOWN_PRECONDITION_CONTROLS: {stale_allowlist}"
    )


def test_multi_step_ui_flows_and_nested_dialogs() -> None:
    """Verify precondition controls, nested modals, and unit-group context menu."""
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    own_ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
    )
    # 1. RESOURCES: row 0 collapses category, row 2 selects second resource,
    # and Increase Production opens its nested modal dialog.
    res_steps = crawler.probe_sequence(
        "RESOURCES",
        (
            ActivationTrigger(test_id="resources.list", option_index=0),
            ActivationTrigger(test_id="resources.list", option_index=0),
            ActivationTrigger(test_id="resources.list", option_index=2),
            ActivationTrigger(test_id="resources.increase_production"),
        ),
        state,
        context=own_ctx,
    )
    assert res_steps[0].surface_changed, "Row 0 should collapse resource category"
    assert res_steps[2].surface_changed, "Row 2 should switch active resource"
    assert res_steps[3].surface_changed, "Increase Production should open nested modal"

    # 2. TRADE: incrementing offer/request cash makes '-' and 'CLEAR' live.
    trade_steps = crawler.probe_sequence(
        "TRADE",
        (
            ActivationTrigger(test_id="trade.offer.cash.up"),
            ActivationTrigger(test_id="trade.offer.cash.down"),
            ActivationTrigger(test_id="trade.request.cash.up"),
            ActivationTrigger(test_id="trade.request.cash.down"),
            ActivationTrigger(test_id="trade.offer.cash.up"),
            ActivationTrigger(test_id="trade.cancel"),
        ),
        state,
        context=own_ctx,
    )
    assert all(step.surface_changed for step in trade_steps), (
        "All trade draft increment/decrement/clear steps must update UI state"
    )

    # 3. COVERT_OPS: Create Cell button opens the cell creation sub-dialog.
    covert_steps = crawler.probe_sequence(
        "COVERT_OPS",
        (ActivationTrigger(test_id="covert_ops.open_cell_creation"),),
        state,
        context=own_ctx,
    )
    assert covert_steps[0].surface_changed, (
        "Create Cell should open cell creation modal"
    )

    # 4. Unit-group context menu branch (context_unit_id == selected_unit_id).
    unit_ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
        context_unit_id="101",
    )
    unit_menu_report = crawler.crawl_all(
        state,
        context=unit_ctx,
        panel_ids=(),
        include_hud=False,
        include_context=True,
    )
    assert unit_menu_report.mutated_on_render == ()
    assert unit_menu_report.broken_panel_links == ()
    assert unit_menu_report.controls, "Unit-group context menu should expose controls"
    assert unit_menu_report.dead_controls == (), (
        f"Dead controls in unit-group context menu: {unit_menu_report.dead_controls}"
    )


def test_byod_layout_slots_match_compiled_templates_when_installed() -> None:
    from sp2_importer.discovery import discover_sp2_installation
    from sp2_importer.ui_layout_assets import compile_sp2_ui_layouts

    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    dialogs_path = installation.mod_dir / "data" / "dialogs.gml"
    if not dialogs_path.is_file():
        pytest.skip("Local SP2 dialogs.gml not present")

    layouts, rows = compile_sp2_ui_layouts(dialogs_path)
    crawler = _compose_crawler()
    state = build_synthetic_sp2_world()
    report = crawler.crawl_all(
        state,
        context=CrawlContext(
            player_id="player",
            target_tag="1",
            is_own_country=True,
            selected_region_id=1,
        ),
        probe_enabled=False,
    )
    issues = validate_slot_accesses(report.slot_accesses, layouts["windows"], rows)
    assert issues == (), f"Invalid layout slot references: {issues}"
