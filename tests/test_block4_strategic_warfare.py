"""Tests for Block 4 (N-04): StrategicForces upkeep, SSBN lifecycle, interactive launch, and Strategic_Launch_Window."""

from __future__ import annotations

import copy
from pathlib import Path

import polars as pl
import pytest
from _sp2_synthetic_world import build_synthetic_sp2_world
from sp2.client_presentation import build_ui
from sp2.interactive import start as start_interactive_session
from sp2.military_orders import order_blocker
from sp2.session_host import SP2HeadlessSession
from sp2.systems.roster_costs import (
    FOR_SALE,
    IN_TRAINING,
    UPKEEP_STATUS_PARKED,
    _unit_charge,
)
from sp2.systems.sp2_deployment import DEPLOYING, finish_deployments
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_military_status import STATUS_READY, STATUS_READY_TO_DEPLOY
from sp2.systems.ssbn_missiles import (
    NUCLEAR_SUBMARINE_TYPE_ID,
    missile_rearming_delay_days,
    purge_destroyed_submarine_missiles,
    reload_submarines_due,
)
from sp2.world_provider import build_sp2_world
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

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.ui_layout_assets import compile_sp2_ui_layouts

ROOT = Path(__file__).resolve().parents[1]


def _ssbn_world() -> GameState:
    state = build_synthetic_sp2_world(player_id="player")
    state.globals["sp2_nuclear_allowed"] = True
    state.globals["sp2_game_time_days"] = 10.0

    # Add SSBN (type 18) and ICBM (type 20) designs & type characteristics.
    designs = state.tables["sp2_unit_designs"]
    extra_designs = pl.DataFrame(
        {
            "design_id": [180, 200],
            "designer_id": [1, 1],
            "unit_type_id": [NUCLEAR_SUBMARINE_TYPE_ID, 20],
            "name": ["Typhoon SSBN", "Minuteman ICBM"],
            "cost": [1_000_000_000.0, 50_000_000.0],
            "missile_payload": [2, 1],
            "missile_range": [4, 5],
            "missile_damage": [4, 4],
        }
    )
    state.update_table(
        "sp2_unit_designs", pl.concat([designs, extra_designs], how="diagonal_relaxed")
    )

    defs = state.tables["sp2_unit_type_defs"]
    if defs.filter(pl.col("id") == NUCLEAR_SUBMARINE_TYPE_ID).is_empty():
        extra_def = pl.DataFrame(
            {
                "id": [NUCLEAR_SUBMARINE_TYPE_ID],
                "name_stid": [100260],
                "hp": [600],
                "category": [3],
                "gun_fire_rate": [-1.0],
                "missile_fire_rate": [-1.0],
                "missile_rearming_delay": [43200.0],
            }
        )
        state.update_table(
            "sp2_unit_type_defs",
            pl.concat([defs, extra_def], how="diagonal_relaxed"),
        )

    chars = state.tables["sp2_unit_type_characteristics"]
    if chars.filter(
        (pl.col("unit_type_id") == NUCLEAR_SUBMARINE_TYPE_ID) & (pl.col("level") == 2)
    ).is_empty():
        extra_char = pl.DataFrame(
            {
                "unit_type_id": [NUCLEAR_SUBMARINE_TYPE_ID],
                "level": [2],
                "missile_payload": [12.0],
                "missile_range": [3500.0],
                "missile_damage": [200.0],
            }
        )
        state.update_table(
            "sp2_unit_type_characteristics",
            pl.concat([chars, extra_char], how="diagonal_relaxed"),
        )

    # Add a ground missile (id=9001) and a deployed SSBN group (group 500, unit 5000).
    missiles = pl.DataFrame(
        {
            "missile_id": [9001, 9002],
            "design_id": [200, 200],
            "country_id": [1, 1],
            "quantity": [1, 1],
            "from_sub": [False, False],
            "sub_id": [0, 0],
        }
    )
    state.update_table("sp2_missiles", missiles)

    # Ensure regions have coastal_node pointing to water node 3 so naval deployments work.
    state.update_table(
        "sp2_regions",
        state.tables["sp2_regions"].with_columns(
            pl.when(pl.col("id") > 0)
            .then(pl.lit(3, dtype=pl.Int64))
            .otherwise(pl.lit(-1, dtype=pl.Int64))
            .alias("coastal_node")
        ),
    )

    groups = state.tables["sp2_unit_groups"]
    sub_group = pl.DataFrame(
        {
            "group_id": [99, 500],
            "owner_id": [1, 1],
            "region_id": [0, 0],
            "longitude": [15.0, 15.0],
            "latitude": [40.0, 40.0],
            "status": [STATUS_READY_TO_DEPLOY, STATUS_READY],
            "unit_count": [0, 1],
            "deploy_due_day": [0.0, 0.0],
        }
    )
    state.update_table(
        "sp2_unit_groups", pl.concat([groups, sub_group], how="diagonal_relaxed")
    )

    units = state.tables["sp2_units"]
    sub_unit = pl.DataFrame(
        {
            "unit_id": [5000],
            "owner_id": [1],
            "group_id": [500],
            "design_id": [180],
            "qty": [1],
            "training": [1],
        }
    )
    state.update_table(
        "sp2_units", pl.concat([units, sub_unit], how="diagonal_relaxed")
    )
    return state


def test_ssbn_deployment_provisioning_reload_and_destruction_upkeep() -> None:
    state = _ssbn_world()
    # Deploy a new SSBN (unit 5001, qty=2 -> 2 * 12 = 24 SLBMs) finishing on day 10.
    groups = state.tables["sp2_unit_groups"]
    deploying_group = pl.DataFrame(
        {
            "group_id": [501],
            "owner_id": [1],
            "region_id": [0],
            "longitude": [15.0],
            "latitude": [40.0],
            "status": [DEPLOYING],
            "unit_count": [1],
            "deploy_due_day": [10.0],
            "deploy_node": [3],
        }
    )
    state.update_table(
        "sp2_unit_groups", pl.concat([groups, deploying_group], how="diagonal_relaxed")
    )
    units = state.tables["sp2_units"]
    deploying_unit = pl.DataFrame(
        {
            "unit_id": [5001],
            "owner_id": [1],
            "group_id": [501],
            "design_id": [180],
            "qty": [2],
            "training": [1],
        }
    )
    state.update_table(
        "sp2_units", pl.concat([units, deploying_unit], how="diagonal_relaxed")
    )
    # Give country 1 a controlled shore link to water node 3 so naval deployment succeeds.
    state.update_table(
        "sp2_shore_links", pl.DataFrame({"region_id": [1], "coastal_node": [3]})
    )

    upkeep_before = float(
        state.tables["sp2_countries"].filter(pl.col("id") == 1)[
            "budget_expense_unit_upkeep"
        ][0]
    )
    finish_deployments(state, 10.0, STATUS_READY)

    # 2 ships * 12 payload = 24 SLBMs provisioned on unit 5001.
    attached = state.tables["sp2_missiles"].filter(pl.col("sub_id") == 5001)
    assert attached.height == 24
    assert attached["from_sub"].all()
    assert attached["design_id"].unique().to_list() == [180]
    # Upkeep increased by both DEPLOYING->READY ship transition and 24 * 1B * 0.10 SLBM upkeep.
    upkeep_after_deploy = float(
        state.tables["sp2_countries"].filter(pl.col("id") == 1)[
            "budget_expense_unit_upkeep"
        ][0]
    )
    assert upkeep_after_deploy == pytest.approx(
        upkeep_before + 24 * 1_000_000_000.0 * UPKEEP_STATUS_PARKED, rel=1e-6
    )

    # Launch one SLBM from unit 5001: starts reload clock, reduces upkeep by 0.10 * 1B = 100M, declares war.
    slbm_id = int(attached["missile_id"][0])
    res = execute_military_action(
        state,
        SP2MilitaryAction(
            "player",
            "launch_nuke",
            1,
            target_country_id=2,
            target_region_id=2,
            missile_id=slbm_id,
        ),
    )
    assert res.accepted
    assert "1" in state.globals["sp2_sub_reload_clocks"]
    assert state.tables["sp2_missiles"].filter(pl.col("sub_id") == 5001).height == 23
    upkeep_after_launch = float(
        state.tables["sp2_countries"].filter(pl.col("id") == 1)[
            "budget_expense_unit_upkeep"
        ][0]
    )
    assert upkeep_after_launch == pytest.approx(
        upkeep_after_deploy - 1_000_000_000.0 * UPKEEP_STATUS_PARKED, rel=1e-6
    )

    # Reload before delay elapses is a no-op; after delay elapses refills unit 5000 (12) + unit 5001 (1).
    delay = missile_rearming_delay_days(state.tables)
    assert delay == pytest.approx(47.2766, rel=1e-3)
    assert reload_submarines_due(state, 10.0 + delay - 1.0) == 0
    reloaded = reload_submarines_due(state, 10.0 + delay + 0.1)
    assert reloaded == 13  # 12 for unit 5000 + 1 missing on unit 5001
    assert state.tables["sp2_missiles"].filter(pl.col("sub_id") == 5001).height == 24
    assert state.tables["sp2_missiles"].filter(pl.col("sub_id") == 5000).height == 12
    assert "sp2_sub_reload_clocks" not in state.globals

    # Destroying SSBN 5001 purges its 24 SLBMs and refunds 2.4B upkeep.
    before_units = state.tables["sp2_units"]
    upkeep_pre_sink = float(
        state.tables["sp2_countries"].filter(pl.col("id") == 1)[
            "budget_expense_unit_upkeep"
        ][0]
    )
    state.update_table("sp2_units", before_units.filter(pl.col("unit_id") != 5001))
    removed = purge_destroyed_submarine_missiles(state, before_units)
    assert removed == 24
    assert state.tables["sp2_missiles"].filter(pl.col("sub_id") == 5001).is_empty()
    upkeep_post_sink = float(
        state.tables["sp2_countries"].filter(pl.col("id") == 1)[
            "budget_expense_unit_upkeep"
        ][0]
    )
    assert upkeep_post_sink == pytest.approx(
        upkeep_pre_sink - 24 * 1_000_000_000.0 * UPKEEP_STATUS_PARKED, rel=1e-6
    )


def test_interactive_launch_nuke_and_assign_missile_sub_authority(
    tmp_path: Path,
) -> None:
    state = _ssbn_world()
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
    seed.save(tmp_path / "sp2", "nuke_seed")
    session = start_interactive_session(
        SessionRequest(tmp_path, "nuke_seed", "player", None), services
    )

    # Assign missile 9001 to deployed SSBN 5000, then unassign back to land silo.
    assign = SP2MilitaryAction(
        "player", "assign_missile_sub", 1, missile_id=9001, unit_id=5000
    )
    assert order_blocker(session.state.tables, assign, nuclear=True) is None
    assert session.execute(assign).accepted
    row = (
        session.state.tables["sp2_missiles"]
        .filter(pl.col("missile_id") == 9001)
        .row(0, named=True)
    )
    assert row["from_sub"] is True and row["sub_id"] == 5000

    # Reject assigning to a non-SSBN unit (unit 101 is infantry/ground).
    bad_assign = SP2MilitaryAction(
        "player", "assign_missile_sub", 1, missile_id=9001, unit_id=101
    )
    assert not session.execute(bad_assign).accepted

    # Reject spoofed principal on launch_nuke.
    spoof = SP2MilitaryAction(
        "intruder",
        "launch_nuke",
        1,
        target_country_id=2,
        target_region_id=2,
        missile_id=9001,
    )
    assert not session.execute(spoof).accepted

    # Reject wrong target region (region 3 belongs to country 3, not country 2).
    bad_region = SP2MilitaryAction(
        "player",
        "launch_nuke",
        1,
        target_country_id=2,
        target_region_id=3,
        missile_id=9001,
    )
    assert not session.execute(bad_region).accepted

    # Valid interactive launch_nuke succeeds, declares war, and persists deterministic RNG.
    launch = SP2MilitaryAction(
        "player",
        "launch_nuke",
        1,
        target_country_id=2,
        target_region_id=2,
        missile_id=9001,
    )
    outcome = session.execute(launch)
    assert outcome.accepted
    assert (
        session.state.tables["sp2_missiles"]
        .filter(pl.col("missile_id") == 9001)
        .is_empty()
    )
    assert not session.state.tables["sp2_wars"].filter(pl.col("is_active")).is_empty()
    assert "sp2_nuclear_order_rng" in session.state.globals

    # Also verify reserve SSBN cannot receive assignments interactively.
    reserve_gid = int(
        session.state.tables["sp2_unit_groups"].filter(
            (pl.col("owner_id") == 1) & (pl.col("status") == STATUS_READY_TO_DEPLOY)
        )["group_id"][0]
    )
    session.state.update_table(
        "sp2_units",
        session.state.tables["sp2_units"].with_columns(
            pl.when(pl.col("unit_id") == 5000)
            .then(reserve_gid)
            .otherwise(pl.col("group_id"))
            .alias("group_id")
        ),
    )
    assert (
        order_blocker(
            session.state.tables,
            SP2MilitaryAction(
                "player", "assign_missile_sub", 1, missile_id=9002, unit_id=5000
            ),
            nuclear=True,
        )
        == "Submarine must be deployed"
    )


def test_strategic_launch_window_ui_flow_and_slot_contract() -> None:
    state = _ssbn_world()
    crawler = HeadlessUICrawler.from_factory(lambda: build_ui(Resources(ROOT)))
    ctx = CrawlContext(
        player_id="player",
        target_tag="1",
        is_own_country=True,
        selected_region_id=2,
    )

    steps = crawler.probe_sequence(
        "STRATEGIC_WARFARE",
        (
            ActivationTrigger(test_id="strategic.planner.open"),
            ActivationTrigger(test_id="strategic.target.increase"),
            ActivationTrigger(test_id="strategic.target.prepare"),
            ActivationTrigger(test_id="strategic.launch.abort"),
            ActivationTrigger(test_id="strategic.target.prepare"),
            ActivationTrigger(test_id="strategic.launch.confirm"),
        ),
        state,
        context=ctx,
    )
    assert steps[0].surface_changed, "Target planner should open"
    assert steps[1].surface_changed, "Increase missile count should update selection"
    assert steps[2].surface_changed, "Prepare should open Strategic_Launch_Window"
    assert steps[3].surface_changed, "Abort should return to target country window"
    assert not steps[3].effects.dispatched_actions
    assert steps[4].surface_changed, "Prepare should re-open Strategic_Launch_Window"
    dispatched = steps[5].effects.dispatched_actions
    assert len(dispatched) == 1
    action = dispatched[0]
    assert isinstance(action, SP2MilitaryAction)
    assert action.action_type == "launch_nuke"
    assert action.actor_country_id == 1
    assert action.target_country_id == 2
    assert action.target_region_id == 2
    assert action.missile_id == 9001

    # Verify all accessed slots across Strategic_Warfare + Strategic_Target_Country_Window
    # + Strategic_Launch_Window against compiled BYOD dialogs when installed.
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        return
    dialogs_path = installation.mod_dir / "data" / "dialogs.gml"
    if not dialogs_path.is_file():
        return
    layouts, rows = compile_sp2_ui_layouts(dialogs_path)
    discovered = crawler.discover_surface("STRATEGIC_WARFARE", state, context=ctx)
    issues = validate_slot_accesses(discovered.slot_accesses, layouts["windows"], rows)
    assert issues == (), f"Invalid strategic layout slots: {issues}"


@pytest.mark.byod
def test_strategic_forces_upkeep_matches_all_194_countries_on_day0_save() -> None:
    """Empirical proof against live usa_day0.gss: UPKEEP_STATUS_PARKED * TotalMissileValue."""
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    save_path = installation.mod_dir / "save" / "usa_day0.gss"
    if not save_path.is_file():
        pytest.skip("Local SP2 usa_day0.gss not present")

    world = build_sp2_world(save_path, installation.root)
    countries = world.tables["sp2_countries"].filter(pl.col("activated"))
    units = world.tables["sp2_units"]
    groups = world.tables["sp2_unit_groups"]
    designs = world.tables["sp2_unit_designs"]
    missiles = world.tables["sp2_missiles"]
    selling = (
        set(world.tables["sp2_selling_units"]["unit_id"].to_list())
        if "sp2_selling_units" in world.tables
        else set()
    )
    training = (
        set(world.tables["sp2_training_queue"]["unit_id"].to_list())
        if "sp2_training_queue" in world.tables
        else set()
    )

    design_costs = dict(designs.select("design_id", "cost").iter_rows())
    g_status = dict(groups.select("group_id", "status").iter_rows())
    hdi_map = dict(countries.select("id", "human_development").iter_rows())
    gvt_map = dict(countries.select("id", "gvt_type").iter_rows())
    saved_upk = dict(countries.select("id", "budget_expense_unit_upkeep").iter_rows())

    calc = dict.fromkeys(hdi_map, 0.0)
    for uid, owner, gid, did, qty, grade in units.select(
        "unit_id", "owner_id", "group_id", "design_id", "qty", "training"
    ).iter_rows():
        if owner not in calc or qty <= 0:
            continue
        status = g_status.get(gid, 1)
        mod = (
            FOR_SALE
            if (status == STATUS_READY_TO_DEPLOY and uid in selling)
            else (
                IN_TRAINING
                if (status == STATUS_READY_TO_DEPLOY and uid in training)
                else 1.0
            )
        )
        calc[owner] += (
            _unit_charge(
                design_costs[did], qty, status, grade, hdi_map[owner], gvt_map[owner]
            )
            * mod
        )

    missile_vals = dict(
        missiles.join(designs.select("design_id", "cost"), on="design_id", how="left")
        .group_by("country_id")
        .agg((pl.col("quantity") * pl.col("cost")).sum())
        .iter_rows()
    )
    assert len(saved_upk) == 194
    assert len(missile_vals) == 6
    for cid, want in saved_upk.items():
        got = calc[cid] + UPKEEP_STATUS_PARKED * float(missile_vals.get(cid, 0.0))
        assert got == pytest.approx(want, rel=1e-4, abs=1.0)
