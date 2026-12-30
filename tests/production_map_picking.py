"""Opt-in picking sweep over visible markers from the installed world."""

from pathlib import Path

import polars as pl
from sp2.interactive import start
from sp2.map_groups import deployed_groups
from src.client.controllers.camera_controller import CameraController
from src.client.renderers.unit_projection import UnitProjectionService
from src.client.renderers.unit_renderer import UnitRenderer
from src.server.session import headless_services
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def test_installed_flag_centers_remain_pickable_across_zoom(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", raising=False)
    services = headless_services(_config(Path(__file__).resolve().parents[1], tmp_path))
    state = start(SessionRequest(tmp_path, None, PLAYER, "2"), services).state
    owners = state.tables["sp2_countries"].filter(pl.col("activated"))["id"].to_list()
    assert len(owners) == 194
    camera = CameraController()
    projection = UnitProjectionService(camera, 360, 180, 1.0)
    renderer = UnitRenderer.__new__(UnitRenderer)
    expected = set()
    seen = set()
    misses = []
    checks = 0
    for owner in owners:
        rows = deployed_groups(state, owner).to_dicts()
        expected.update(row["id"] for row in rows)
        focus = next((row for row in rows if row["owner"] == str(owner)), rows[0])
        camera.look_at_pixel_coords(180 + focus["longitude"], 90 - focus["latitude"], 360, 180)
        prepared = projection.prepare_units(rows, {})
        for width, height in ((1280, 720), (1920, 1080)):
            for distance in (1.2, 1.55, 2.6, 4.0, 6.0):
                camera.distance = distance
                flags = projection.project_prepared_units(prepared, width, height)
                assert any(flag.unit_id == focus["id"] for flag in flags), (owner, width, distance)
                renderer._billboards = flags
                for flag in flags:
                    x, y = round(flag.screen_x), round(flag.screen_y)
                    if not (0 <= x < width and 0 <= y < height):
                        continue
                    seen.add(flag.unit_id)
                    checks += 1
                    if renderer.get_unit_at(x, y) is not flag:
                        misses.append((owner, width, distance, flag.unit_id, x, y))
    print("PICK SWEEP", len(owners), "countries", len(seen), "groups", checks, "centers", len(misses), "misses")
    assert len(expected) == 1591
    assert seen == expected
    assert not misses, misses[:10]
    assert state.globals["sp2_player_country_id"] == 2
