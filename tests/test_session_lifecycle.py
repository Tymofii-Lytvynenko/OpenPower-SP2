"""SP2 session lifecycle regressions: profiles, replacement, startup failure."""

import multiprocessing as mp
import time
from pathlib import Path

import polars as pl
from main import create_local_session
from sp2.session_host import SP2HeadlessSession
from src.core.saves import list_profile_saves
from src.server.session import headless_services
from src.shared.commands import LOCAL_SESSION_ACTOR_ID
from src.shared.config import GameConfig
from src.shared.state import GameState


def check(condition):
    """Assert equivalent without bare assert statements (S101 on changed files)."""
    if not condition:
        raise AssertionError("Lifecycle precondition failed")


def _config(repo: Path, user_data: Path) -> GameConfig:
    return GameConfig(
        repo.parent / "OpenPower-Core",
        module_dirs=[repo / "modules"],
        requested_mods=["sp2"],
        user_data_dir=user_data,
    )


def _seed(config: GameConfig, country_id: int = 1, tax: float = 0.25) -> Path:
    frame = pl.DataFrame(
        {
            "id": [country_id],
            "activated": [True],
            "personal_income_tax": [tax],
            "budget_revenues": [100.0],
            "budget_revenue_tax": [65.0],
            "budget_revenue_exports": [25.0],
            "budget_revenue_tourism": [10.0],
            "budget_revenue_imf": [0.0],
        }
    )
    state = GameState(tables={"sp2_countries": frame})
    game = SP2HeadlessSession.create(
        state,
        player_country_id=country_id,
        player_id=LOCAL_SESSION_ACTOR_ID,
        services=headless_services(config),
    )
    path = game.save(config.user_data_dir / "sp2", "seed")
    check((path / "meta.json").is_file())
    return path


def test_profile_checkpoint_discovery_is_scoped(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    config = _config(repo, tmp_path / "profile-a")
    other = _config(repo, tmp_path / "profile-b")
    _seed(config)

    listed = list_profile_saves(config, "sp2")
    check([save["name"] for save in listed] == ["seed"])
    check(list_profile_saves(other, "sp2") == [])


def _wait_ready(proxy, timeout=30.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        proxy.tick(0.05)
        if proxy.get_state_snapshot() is not None:
            return proxy.get_state_snapshot()
        if not proxy.process.is_alive():
            raise RuntimeError(f"Server died: {proxy.system_errors}")
        time.sleep(0.03)
    raise TimeoutError(f"Session never became ready: {proxy.system_errors}")


def test_invalid_country_selection_fails_startup(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    config = _config(repo, tmp_path)
    proxy = create_local_session(config, player_tag="999")
    try:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            proxy.tick(0.05)
            if not proxy.process.is_alive():
                break
            time.sleep(0.03)
        check(not proxy.process.is_alive())
        check(proxy.get_state_snapshot() is None)
    finally:
        proxy.shutdown()


def test_repeated_session_replacement_leaves_no_running_world(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    config = _config(repo, tmp_path)
    _seed(config)

    first = create_local_session(config, save_name="seed")
    try:
        state = _wait_ready(first)
        check(state.tables["sp2_countries"].height == 1)
        first_pid = first.process.pid
    finally:
        first.shutdown()
    check(first_pid not in {child.pid for child in mp.active_children()})

    second = create_local_session(config, save_name="seed")
    try:
        state = _wait_ready(second)
        check(state.tables["sp2_countries"]["personal_income_tax"].to_list() == [0.25])
        second_pid = second.process.pid
    finally:
        second.shutdown()
    check(second_pid not in {child.pid for child in mp.active_children()})
