"""Regression tests for SP2 military foundations: upkeep, access, movement, wars, and save decoding."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import TREATY_ALLIANCE, TREATY_MILITARY_ACCESS
from sp2.systems.sp2_military import (
    GVT_MILITARY_DICTATORSHIP,
    STATUS_PARKED,
    STATUS_READY,
    SP2MilitaryAction,
    SP2MilitarySystem,
    can_enter_territory,
    compute_country_military_upkeep,
    compute_country_unit_values,
    execute_military_action,
)
from src.shared.state import GameState


def test_sdk_military_upkeep_and_unit_valuation() -> None:
    design_costs = {1: 1_000_000.0}
    hdi = {1: 0.75, 2: 0.75}
    gvt = {1: 9, 2: GVT_MILITARY_DICTATORSHIP}
    # Country 1: 10 Regular (1.0x) Ready (0.25) units, HDI+0.25=1.0 -> 10M * 0.25 = 2.5M
    # Country 2: 10 Elite (3.0x) Parked (0.10) units, MilitaryDictatorship (0.75), + 10M missiles (0.10)
    #   -> 10M * 3.0 * 0.10 * 1.0 * 0.75 + 1.0M = 2.25M + 1.0M = 3.25M
    units = [
        (1, STATUS_READY, 1, 10, 1),
        (2, STATUS_PARKED, 1, 10, 3),
    ]
    upkeep = compute_country_military_upkeep(units, design_costs, hdi, gvt, {2: 10_000_000.0})
    assert upkeep[1] == pytest.approx(2_500_000.0)
    assert upkeep[2] == pytest.approx(3_250_000.0)

    vals = compute_country_unit_values([(1, 1, 10), (2, 1, 5)], design_costs)
    assert vals[1] == pytest.approx(10_000_000.0)
    assert vals[2] == pytest.approx(5_000_000.0)


def test_military_access_war_lifecycle_unmanaged_ally_and_capture() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame({"id": [1, 2, 3], "is_at_war": [False, False, False]}),
            "sp2_territories": pl.DataFrame(
                {"id": [10, 20, 30], "country_id": [1, 2, 3], "military_owner_id": [1, 2, 3]}
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1, 2],
                    "name": ["Defense Alliance", "Transit"],
                    "treaty_type": [TREATY_ALLIANCE, TREATY_MILITARY_ACCESS],
                    "is_active": [True, True],
                    "side_a_active": [[2, 3], [1]],
                    "side_b_active": [[], [3]],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [10.0, 20.0, 80.0],
                    "expected_relation": [10.0, 20.0, 80.0],
                }
            ),
            "sp2_unit_groups": pl.DataFrame(
                {"group_id": [100], "owner_id": [1], "region_id": [10], "move_region_id": [10], "status": [STATUS_READY]}
            ),
            "sp2_units": pl.DataFrame(
                {"unit_id": [500], "group_id": [100], "owner_id": [1], "qty": [5], "training": [1], "design_id": [1]}
            ),
        }
    )

    # Neutral entry into country 2 is DENIED; MilitaryAccess entry into country 3 is ALLOWED peacefully
    assert can_enter_territory(1, 2, state.tables["sp2_treaties"], None) == (False, False)
    assert can_enter_territory(1, 3, state.tables["sp2_treaties"], None) == (True, False)
    denied = execute_military_action(
        state, SP2MilitaryAction(action_type="move_unit_group", actor_country_id=1, group_id=100, target_region_id=20)
    )
    assert denied.accepted is False

    # An alliance alone does not authorize decisions on behalf of country 3.
    mil = SP2MilitarySystem()
    state.current_actions = [
        SP2MilitaryAction(action_type="declare_war", actor_country_id=1, target_country_id=2),
        SP2MilitaryAction(action_type="move_unit_group", actor_country_id=1, group_id=100, target_region_id=20, travel_days=1.0),
    ]
    mil.update(state, 1.0)
    assert mil.total_military_actions == 2
    assert all(r["accepted"] for r in state.globals["sp2_military_action_results"])

    # Movement must NOT teleport prematurely at day 0.0!
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 20)["military_owner_id"][0]) == 2
    # Advance simulation by 1.0 day -> group arrives and captures uncontested region 20!
    state.current_actions = []
    state.globals["sp2_game_time_days"] = 1.0
    mil.update(state, 1.0)

    w = state.tables["sp2_wars"]
    assert w.height == 1
    assert set(w["defending_side"][0]) == {2}
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [True, True, False]
    assert state.tables["sp2_relations"]["relation"].to_list() == [-100.0, 20.0, 80.0]
    assert float(state.tables["sp2_relations"]["expected_relation"][0]) == pytest.approx(-100.0)
    assert int(state.tables["sp2_territories"].filter(pl.col("id") == 20)["military_owner_id"][0]) == 1

    # Offer peace -> clears is_at_war; disband unit removes unit 500
    war_id = int(w["war_id"][0])
    assert execute_military_action(
        state, SP2MilitaryAction(action_type="offer_peace", actor_country_id=1, war_id=war_id)
    ).accepted is True
    assert state.tables["sp2_countries"]["is_at_war"].to_list() == [False, False, False]
    assert execute_military_action(
        state, SP2MilitaryAction(action_type="disband_unit", actor_country_id=1, unit_id=500)
    ).accepted is True
    assert state.tables["sp2_units"].is_empty()

    # Checkpoint round-trip
    ckpt = mil.export_persistent_state()
    mil2 = SP2MilitarySystem()
    mil2.import_persistent_state(ckpt)
    assert mil2.total_military_actions == 2


def test_real_save_semantic_military_decoding() -> None:
    from sp2_importer.combat_data_parser import parse_unit_type_definitions

    save_dir = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save")
    d0 = save_dir / "usa_day0.gss"
    d15 = save_dir / "usa_day15.gss"
    if not (d0.is_file() and d15.is_file()):
        pytest.skip("Local SP2 reference saves unavailable")

    from sp2_importer.country_save_decoder import parse_countries
    from sp2_importer.military_save_decoder import (
        parse_unit_designs_semantic,
        parse_unit_groups_and_units_semantic,
        parse_wars_section,
        unit_designs_to_polars,
        unit_groups_to_polars,
        units_to_polars,
    )
    from sp2_importer.save_importer import (
        parse_cities,
        parse_regions,
        parse_server_save_block,
    )
    from sp2_importer.treaty_save_decoder import parse_treaty_section

    def _load(p: Path):
        raw = p.read_bytes()
        h = parse_server_save_block(raw)
        designs, d_end, grp_cnt = parse_unit_designs_semantic(raw, 181, h.dal_unit_design_count)
        groups, units, ug_end, city_cnt = parse_unit_groups_and_units_semantic(raw, d_end + 4, grp_cnt)
        _, c_end, nb_reg = parse_cities(raw, ug_end + 4, city_cnt)
        _regs, r_end, nb_c = parse_regions(raw, c_end + 4, nb_reg)
        _ctrs, c_end_off = parse_countries(raw, r_end + 4, nb_c)
        tsec = parse_treaty_section(raw, c_end_off, nb_c)
        wsec = parse_wars_section(raw, tsec.end_offset)
        return designs, groups, units, wsec

    des0, grp0, u0, w0 = _load(d0)
    _des15, grp15, _u15, w15 = _load(d15)

    assert unit_designs_to_polars(des0).height == 1022
    assert unit_groups_to_polars(grp0).height == 1785
    types = parse_unit_type_definitions(save_dir.parent / "data/military/unit_types.xml", strict=True)
    roster = units_to_polars(u0, des0, types)
    assert roster.height == 9362
    assert roster.filter(pl.col("unit_id") == 50).select("hp", "qty").row(0) == (120, 1)
    assert roster.filter(pl.col("unit_id") == 54).select("hp", "qty").row(0) == (400, 10)
    assert w0.active_war_count == 0 and w15.active_war_count == 0
    assert sum(1 for g in grp0 if g.waypoint_count > 0) == 0
    assert sum(1 for g in grp15 if g.waypoint_count > 0) == 1
    design_ids = {d.design_id for d in des0}
    assert all(u.design_id in design_ids for u in u0)
