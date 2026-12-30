"""Build an isolated BYOD test world with a conflict predating player selection."""

import os
from pathlib import Path

from sp2.session_host import SP2HeadlessSession
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.world_provider import build_sp2_world
from src.server.session import headless_services
from src.shared.commands import LOCAL_SESSION_ACTOR_ID
from test_session_lifecycle import _config

from sp2_importer.discovery import discover_sp2_installation


def prepare(profile: Path) -> None:
    if (profile / "sp2").exists():
        raise FileExistsError("War observer requires an unused test profile")
    installation = discover_sp2_installation()
    world = build_sp2_world(installation.mod_dir / "save" / "usa_day0.gss", installation.root)
    result = execute_military_action(world, SP2MilitaryAction("player", "declare_war", 1, 161))
    if not result.accepted:
        raise AssertionError(result.reason)
    config = _config(Path(__file__).resolve().parents[1], profile)
    session = SP2HeadlessSession.create(
        world, player_country_id=2, player_id=LOCAL_SESSION_ACTOR_ID,
        services=headless_services(config),
    )
    session.save(profile / "sp2", "observer")


if __name__ == "__main__":
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
