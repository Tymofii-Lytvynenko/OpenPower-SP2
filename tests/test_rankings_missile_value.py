"""Verify FG-5: TotalMissileValue inclusion in SP2RankingsSystem military_strength/rank."""

from __future__ import annotations

import polars as pl
import pytest
from sp2.systems.sp2_rankings_system import SP2RankingsSystem
from sp2.world_provider import build_sp2_world
from src.shared.state import GameState

from sp2_importer.discovery import discover_sp2_installation


def test_rankings_include_strategic_missile_value_in_military_strength_and_rank() -> (
    None
):
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "activated": [True, True],
                    "military_strength": [0.0, 0.0],
                    "military_rank": [2, 1],
                }
            ),
            "sp2_unit_designs": pl.DataFrame(
                {
                    "design_id": [10, 20],
                    "cost": [1_000_000.0, 50_000_000.0],
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": [1, 2],
                    "owner_id": [1, 2],
                    "design_id": [10, 10],
                    "qty": [100, 150],
                }
            ),
            "sp2_missiles": pl.DataFrame(
                {
                    "missile_id": [1],
                    "country_id": [1],
                    "design_id": [20],
                    "quantity": [10],
                }
            ),
        }
    )
    state.globals["sp2_scheduled_countries"] = [(1, 0.0), (2, 0.0)]

    SP2RankingsSystem().update(state, 24.0)

    ranked = state.tables["sp2_countries"].sort("id")
    # Country 1: 100M units + 500M missiles = 600M -> rank 1.
    # Country 2: 150M units + 0 missiles = 150M -> rank 2.
    assert ranked["military_strength"].to_list() == pytest.approx(
        [600_000_000.0, 150_000_000.0]
    )
    assert ranked["military_rank"].to_list() == [1, 2]


@pytest.mark.byod
def test_rankings_match_all_194_sdk_military_ranks_on_day0_save() -> None:
    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        pytest.skip("Local SP2 BYOD installation not present")

    save_path = installation.mod_dir / "save" / "usa_day0.gss"
    if not save_path.is_file():
        pytest.skip("Local SP2 usa_day0.gss not present")

    world = build_sp2_world(save_path, installation.root)
    expected = (
        world.tables["sp2_countries"]
        .filter(pl.col("activated"))
        .sort("id")
        .select("id", "military_rank", "military_strength")
    )
    world.time.is_paused = False
    world.globals["sp2_scheduled_countries"] = [(1, 0.0)]
    SP2RankingsSystem().update(world, 24.0)

    actual = (
        world.tables["sp2_countries"]
        .filter(pl.col("activated"))
        .sort("id")
        .select("id", "military_rank", "military_strength")
    )
    assert actual["military_rank"].to_list() == expected["military_rank"].to_list()
    for got, want in zip(
        actual["military_strength"].to_list(),
        expected["military_strength"].to_list(),
        strict=True,
    ):
        assert got == pytest.approx(want, rel=1e-4, abs=1.0)
