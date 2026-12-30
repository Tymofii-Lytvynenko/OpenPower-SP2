"""Real local server and snapshot transport with synthetic, non-BYOD input."""

import time
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import Mock

import polars as pl
from main import create_local_session
from sp2.country_management import ManageForeignCountries, configure
from sp2.domestic import DomesticAction
from sp2.session_host import SP2HeadlessSession
from src.client.services.network_client_service import NetworkClient
from src.client.ui.components.hud.panel_manager import PanelManager
from src.client.ui.core.panel_context import PanelRenderContext
from src.client.ui.module_ui import ModuleUI
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame
from src.shared.commands import LOCAL_SESSION_ACTOR_ID
from src.shared.config import GameConfig
from src.shared.state import GameState


def _snapshot(proxy, count=0):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        proxy.tick(0.05)
        state = proxy.get_state_snapshot()
        if state is not None and len(state.journal.command_results) >= count:
            return state
        if not proxy.process.is_alive():
            raise RuntimeError(
                f"Server exited during synchronization: {proxy.system_errors}"
            )
        time.sleep(0.03)
    raise TimeoutError(f"No acknowledged command {count}: {proxy.system_errors}")


def _seed(config):
    frame = pl.DataFrame(
        {
            "id": [1, 2],
            "activated": [True, True],
            "available_money": [500.0, 700.0],
            "personal_income_tax": [0.25, 0.35],
            "budget_revenues": [100.0, 200.0],
            "budget_revenue_tax": [65.0, 125.0],
            "budget_revenue_exports": [25.0, 50.0],
            "budget_revenue_tourism": [10.0, 25.0],
            "budget_revenue_imf": [0.0, 0.0],
        }
    )
    resources = pl.DataFrame(
        {"id": [1], "cereals_gvt_ctrl": [True], "cereals_taxes": [0.1]}
    )
    state = GameState(tables={"sp2_countries": frame, "sp2_country_resources": resources})
    game = SP2HeadlessSession.create(
        state,
        player_country_id=1,
        player_id=LOCAL_SESSION_ACTOR_ID,
        services=headless_services(config),
    )
    state.time.is_paused = True
    assert configure(state, ManageForeignCountries(LOCAL_SESSION_ACTOR_ID, True)).accepted
    path = game.save(config.user_data_dir / "sp2", "seed")
    assert (path / "meta.json").is_file()


def test_economic_health_authority_and_resume(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    config = GameConfig(
        repo.parent / "OpenPower-Core",
        module_dirs=[repo / "modules"],
        requested_mods=["sp2"],
        user_data_dir=tmp_path,
    )
    _seed(config)
    proxy = create_local_session(config, save_name="seed")
    try:
        assert proxy.map_data is None
        state = _snapshot(proxy)
        assert "countries" not in state.tables and "regions" not in state.tables
        manager = PanelManager()
        ui = Mock()
        ui.viewport_width.return_value = 1280
        ui.function_key.return_value = False
        ui.dock.return_value = nullcontext(
            Mock(
                button=Mock(return_value=False), toggle=Mock(return_value=(False, True))
            )
        )
        ui.window.side_effect = lambda *a, **kw: nullcontext(True)
        slots = ui.slots.return_value
        slots.input_float.side_effect = [(True, 42.0), (False, 42.0), (False, 42.0)]
        slots.button.side_effect = lambda slot, label, key, **kw: (
            key == "economic_health.apply" and kw["enabled"]
        )
        host = ModuleUI(proxy.ui_plan, manager, NetworkClient(proxy), ui)
        context = PanelRenderContext("", True)
        assert not manager.is_visible("ECONOMIC_HEALTH")
        host.open_panel("ECONOMIC_HEALTH")
        host.render_frame(state, context)
        host.render_frame(state, context)
        changed = _snapshot(proxy, 1)
        assert changed.journal.command_results[-1]["status"] == "executed"
        assert changed.journal.command_results[-1]["message"] == "Applied"
        assert changed.tables["sp2_countries"]["personal_income_tax"].to_list() == [
            0.42,
            0.35,
        ]
        assert state.tables["sp2_countries"]["personal_income_tax"][0] == 0.25
        host.render_frame(changed, context)
        assert slots.input_float.call_args.args[3] == "economic_health.tax.value"
        assert slots.input_float.call_args.args[2] == 42.0
        slots.button.side_effect = None
        slots.button.return_value = False
        slots.input_float.side_effect = [(True, 55.0)]
        host.render_frame(changed, context)
        manager.set_visible("ECONOMIC_HEALTH", False)
        ui.confirm_close.side_effect = [None, False]
        host.render_frame(changed, context)
        assert manager.is_visible("ECONOMIC_HEALTH")
        host.render_frame(changed, context)
        assert not manager.is_visible("ECONOMIC_HEALTH")
        assert ui.confirm_close.call_args.args[0] == "economic_health.close"
        for actor, country, value in (
            (LOCAL_SESSION_ACTOR_ID, 2, 0.7),
            ("ai_fiscal_2", 2, 0.5),
            (LOCAL_SESSION_ACTOR_ID, 1, 1.5),
        ):
            proxy.receive_action(
                DomesticAction(actor, country, "personal_income_tax", value)
            )
        rejected = _snapshot(proxy, 4)
        assert [r["status"] for r in rejected.journal.command_results[1:]] == [
            "rejected"
        ] * 3
        assert rejected.tables["sp2_countries"]["personal_income_tax"].to_list() == [
            0.42,
            0.35,
        ]
        proxy.receive_action(ActionSaveGame(LOCAL_SESSION_ACTOR_ID, "resume"))
        assert _snapshot(proxy, 5).journal.command_results[-1]["status"] == "executed"
    finally:
        proxy.shutdown()

    resumed = create_local_session(config, save_name="resume")
    try:
        state = _snapshot(resumed)
        assert state.tables["sp2_countries"]["personal_income_tax"].to_list() == [
            0.42,
            0.35,
        ]
        assert state.globals["sp2_controller_countries"] == {
            LOCAL_SESSION_ACTOR_ID: 1,
            "ai_fiscal_2": 2,
        }
        assert state.globals["sp2_controllers"]["ai_fiscal_2"]["config"]["country_id"] == 2
        count = len(state.journal.command_results)
        resumed.receive_action(
            DomesticAction(LOCAL_SESSION_ACTOR_ID, 1, "personal_income_tax", 0.30)
        )
        assert (
            _snapshot(resumed, count + 1).journal.command_results[-1]["status"]
            == "executed"
        )
        resumed.receive_action(
            DomesticAction(LOCAL_SESSION_ACTOR_ID, 1, "cereals_taxes", 0.8)
        )
        denied = _snapshot(resumed, count + 2)
        assert denied.journal.command_results[-1]["status"] == "rejected"
        assert "private management" in denied.journal.command_results[-1]["message"]
        assert denied.tables["sp2_country_resources"]["cereals_taxes"][0] == 0.1
    finally:
        resumed.shutdown()
