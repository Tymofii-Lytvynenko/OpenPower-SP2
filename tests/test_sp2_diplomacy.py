"""Regression tests for SP2 diplomatic relations, treaty lifecycle, embargoes, and actions."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import (
    RELATION_HISTORY_PERIOD_DAYS,
    TREATY_ECONOMIC_EMBARGO,
    TREATY_ECONOMIC_PARTNERSHIP,
    TREATY_HUMAN_DEV_COLLAB,
    SP2DiplomacySystem,
    SP2DiplomaticAction,
    compute_embargo_pairs_from_treaties,
    compute_expected_relation_pair,
    compute_human_development_bonuses,
    compute_overall_relations,
    execute_diplomatic_action,
)
from src.shared.state import GameState


def test_expected_relations_hd_bonuses_and_embargoes() -> None:
    # Hostile pair is always -100.0
    assert (
        compute_expected_relation_pair(
            is_hostile=True,
            db_history_mod=50.0,
            gvt_type_mod=20.0,
            laws_a=[True] * 9,
            laws_b=[True] * 9,
            econ_model_a=0.5,
            econ_model_b=0.5,
        )
        == pytest.approx(-100.0)
    )
    # 9 matching laws (+45) - |0.8 - 0.3|*10 (-5) = +40.0
    assert (
        compute_expected_relation_pair(
            is_hostile=False,
            db_history_mod=0.0,
            gvt_type_mod=0.0,
            laws_a=[True] * 9,
            laws_b=[True] * 9,
            econ_model_a=0.8,
            econ_model_b=0.3,
        )
        == pytest.approx(40.0)
    )

    # Human Development Collaboration (type 13): higher HDI helps lower HDI by 0.001*(hdi_A - hdi_B)
    hd = compute_human_development_bonuses(
        [(TREATY_HUMAN_DEV_COLLAB, True, [1, 2]), (TREATY_HUMAN_DEV_COLLAB, False, [1, 3])],
        {1: 0.90, 2: 0.40, 3: 0.20},
    )
    assert hd[1] == pytest.approx(0.0)
    assert hd[2] == pytest.approx(0.001 * 0.50)
    assert hd[3] == pytest.approx(0.0)  # inactive treaty must not contribute

    # Directional embargoes from active EconomicEmbargo (type 10)
    emb = compute_embargo_pairs_from_treaties(
        [(TREATY_ECONOMIC_EMBARGO, True, [1], [2, 3]), (TREATY_ECONOMIC_EMBARGO, False, [2], [1])]
    )
    assert emb == {(1, 2), (1, 3)}


def test_treaty_lifecycle_actions_and_diplomacy_system_persistence() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {"id": [1, 2, 3], "human_development": [0.90, 0.50, 0.30]}
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [0.0, 0.0, 0.0],
                    "expected_relation": [100.0, -50.0, 50.0],
                }
            ),
        }
    )

    # Create inactive 1-member treaty -> join activates -> duplicate join rejected -> suspend deactivates -> terminate
    res_c = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(action_type="create_treaty", actor_country_id=1, treaty_type=TREATY_HUMAN_DEV_COLLAB, name="HD Pact"),
    )
    assert res_c.accepted is True
    assert bool(state.tables["sp2_treaties"]["is_active"][0]) is False

    res_j = execute_diplomatic_action(
        state, SP2DiplomaticAction(action_type="join_treaty", actor_country_id=2, treaty_id=res_c.treaty_id)
    )
    assert res_j.accepted is True
    assert bool(state.tables["sp2_treaties"]["is_active"][0]) is True

    res_dup = execute_diplomatic_action(
        state, SP2DiplomaticAction(action_type="join_treaty", actor_country_id=2, treaty_id=res_c.treaty_id)
    )
    assert res_dup.accepted is False

    # Step SP2DiplomacySystem by 14.5 days: relations converge (14.5/3650), 2 weekly history snapshots fire,
    # HD bonus & overall_diplomatic_relations synchronize.
    dip = SP2DiplomacySystem()
    state.globals["sp2_game_time_days"] = 14.5
    dip.update(state, 1.0)
    assert dip.relation_history_snapshots == 2
    assert dip.next_relation_history_day == pytest.approx(3.0 * RELATION_HISTORY_PERIOD_DAYS)
    r = state.tables["sp2_relations"]
    assert float(r["relation"][0]) == pytest.approx(100.0 * (14.5 / 3650.0))
    c = state.tables["sp2_countries"]
    assert float(c["human_development_bonus"][1]) == pytest.approx(0.001 * 0.40)

    # Checkpoint round-trip
    ckpt = dip.export_persistent_state()
    dip2 = SP2DiplomacySystem()
    dip2.import_persistent_state(ckpt)
    assert dip2.last_relation_day == pytest.approx(14.5)
    assert dip2.next_relation_history_day == pytest.approx(21.0)
    assert dip2.relation_history_snapshots == 2

    # Suspend member 2 -> treaty becomes inactive; terminate removes it
    res_s = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(action_type="suspend_member", actor_country_id=1, treaty_id=res_c.treaty_id, target_country_id=2),
    )
    assert res_s.accepted is True
    assert bool(state.tables["sp2_treaties"]["is_active"][0]) is False

    res_t = execute_diplomatic_action(
        state, SP2DiplomaticAction(action_type="terminate_treaty", actor_country_id=1, treaty_id=res_c.treaty_id)
    )
    assert res_t.accepted is True
    assert state.tables["sp2_treaties"].is_empty()

    overall = compute_overall_relations(state.tables["sp2_relations"], [1, 2, 3])
    assert len(overall) == 3


def test_real_save_diplomatic_relations_history_and_hd_bonus_fidelity() -> None:
    save_dir = Path(r"C:\Program Files (x86)\Steam\steamapps\common\SuperPower 2\MODS\SP2\save")
    d0 = save_dir / "usa_day0.gss"
    d15 = save_dir / "usa_day15.gss"
    if not (d0.is_file() and d15.is_file()):
        pytest.skip("Local SP2 reference saves unavailable")

    from sp2_importer.country_save_decoder import parse_countries
    from sp2_importer.save_importer import (
        parse_cities,
        parse_regions,
        parse_server_save_block,
        parse_unit_designs,
        parse_unit_groups,
    )
    from sp2_importer.treaty_save_decoder import (
        parse_treaty_section,
        relations_to_polars,
    )

    def _load(p: Path):
        raw = p.read_bytes()
        h = parse_server_save_block(raw)
        _, end, grp_count = parse_unit_designs(raw, 181, h.dal_unit_design_count)
        ug = parse_unit_groups(raw, end + 4, grp_count)
        _, c_end, nb_reg = parse_cities(raw, ug.end_offset + 4, ug.next_city_count)
        _regs, r_end, nb_c = parse_regions(raw, c_end + 4, nb_reg)
        ctrs, c_end_off = parse_countries(raw, r_end + 4, nb_c)
        tsec = parse_treaty_section(raw, c_end_off, nb_c)
        return h, ctrs, tsec

    _h0, c0, t0 = _load(d0)
    h15, _, t15 = _load(d15)

    # 1. HumanDevelopmentBonus exact match across 194 countries
    t_specs = [(t.treaty_type, t.is_active, t.side_a_active) for t in t0.treaties]
    hdi_map = {c.country_id: c.human_development for c in c0 if c.activated}
    hd_calc = compute_human_development_bonuses(t_specs, hdi_map)
    assert max(abs(hd_calc[cid] - t0.human_development_bonus[cid]) for cid in hdi_map) < 2e-5

    # Day zero must be the oldest populated observation two weeks later.
    from sp2.relation_series import imported

    old = imported(relations_to_polars(t0), t0.relation_samples, t0.next_relation_history_time, 194)
    recent = imported(relations_to_polars(t15), t15.relation_samples, t15.next_relation_history_time, 194)
    assert old.width == 3 and recent.width == 5
    assert old["week_0"].equals(recent["week_2"])
    assert old["week_0"].null_count() == 193
    assert (old["week_0"] - relations_to_polars(t0)["relation"]).abs().mean() < 0.02

    # 2. Weekly relation history cadence (7.0 -> 21.0)
    dip = SP2DiplomacySystem()
    dip.next_relation_history_day = t0.next_relation_history_time
    st = GameState(tables={})
    st.globals["sp2_game_time_days"] = h15.game_time_days
    dip.update(st, 1.0)
    assert dip.next_relation_history_day == pytest.approx(t15.next_relation_history_time)

    # 3. 18,721 lower-triangle bilateral relations in [-100, 100] with smooth convergence
    r0 = relations_to_polars(t0)
    r15 = relations_to_polars(t15)
    assert r0.height == 18_721 and r15.height == 18_721
    assert float(r0["relation"].min()) >= -100.0 and float(r0["relation"].max()) <= 100.0
    assert int(((r15["relation"] - r0["relation"]).abs() > 1e-6).sum()) > 18_000
    assert len(t0.trade_embargo_pairs) == 1


def test_cultural_penalties_treaty_mods_auto_suspension_and_action_dispatch() -> None:
    from sp2.systems.sp2_diplomacy import (
        TREATY_CULTURAL_EXCHANGES,
        TREATY_NOBLE_CAUSE,
        compute_treaty_relation_modifiers,
        iterate_treaty_suspensions,
        relation_between_government_types,
    )

    # 1. Illegal religion (-10), illegal language (-10), emigration border mismatch (-5), gvt_type (-20)
    assert relation_between_government_types(5, 9) == pytest.approx(-20.0)
    assert relation_between_government_types(9, 9) == pytest.approx(10.0)
    exp = compute_expected_relation_pair(
        is_hostile=False,
        db_history_mod=0.0,
        gvt_type_mod=relation_between_government_types(5, 9),
        laws_a=[True] * 9,
        laws_b=[True] * 9,
        econ_model_a=0.5,
        econ_model_b=0.5,
        religions_a=[1],
        religions_b=[2],
        illegal_religions_a=[2],  # -10
        languages_a=[10],
        languages_b=[20],
        illegal_languages_b=[10],  # -10
        emigration_closed_a=True,
        emigration_closed_b=False,  # -5
    )
    # +45 (9 laws) - 20 (gvt) - 10 (rel) - 10 (lang) - 5 (emig) = 0.0
    assert exp == pytest.approx(0.0)

    # 2. CulturalExchanges (+1 per unordered member pair) and NobleCause:
    # member-vs-member gains twice per shared treaty (SDK scans each member),
    # member-vs-non-member loses -2 once.
    tmods = compute_treaty_relation_modifiers(
        [(TREATY_CULTURAL_EXCHANGES, True, [1, 2]), (TREATY_NOBLE_CAUSE, True, [1, 2])],
        [1, 2, 3],
    )
    assert tmods[(1, 2)] == pytest.approx(3.0)
    assert tmods[(1, 3)] == pytest.approx(-2.0)
    assert tmods[(2, 3)] == pytest.approx(-2.0)

    # 3. Automatic ExecuteSuspension & OpenPower Mod API state.current_actions dispatch
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame({"id": [1, 2, 3], "human_development": [0.8, 0.5, 0.4]}),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "name": ["Test Pact"],
                    "treaty_type": [TREATY_ECONOMIC_PARTNERSHIP],
                    "is_active": [True],
                    "is_private": [False],
                    "side_a_active": [[1, 2]],
                    "side_a_suspended": [[]],
                    "side_b_active": [[]],
                    "eligible_countries": [[1]],  # Country 2 lost eligibility!
                }
            ),
        }
    )
    assert iterate_treaty_suspensions(state) == 1
    t = state.tables["sp2_treaties"]
    assert list(t["side_a_active"][0]) == [1]
    assert list(t["side_a_suspended"][0]) == [2]
    assert bool(t["is_active"][0]) is False

    # Restore eligibility -> automatic reactivation on next SP2DiplomacySystem.update() + action dispatch
    state.update_table(
        "sp2_treaties",
        t.with_columns(pl.Series("eligible_countries", [[1, 2]])),
    )
    state.current_actions = [
        SP2DiplomaticAction(
            action_type="create_treaty",
            actor_country_id=1,
            treaty_type=TREATY_CULTURAL_EXCHANGES,
            name="Cultural Accord",
            target_country_id=3,
        )
    ]
    dip = SP2DiplomacySystem()
    dip.update(state, 1.0)
    t_after = state.tables["sp2_treaties"]
    assert t_after.height == 2
    assert bool(t_after.filter(pl.col("treaty_id") == 1)["is_active"][0]) is True
    assert state.globals["sp2_diplomatic_action_results"][0]["accepted"] is True


def test_noble_cause_member_pairs_gain_twice_per_shared_treaty() -> None:
    from sp2.systems.sp2_diplomacy import (
        TREATY_CULTURAL_EXCHANGES,
        TREATY_NOBLE_CAUSE,
        compute_treaty_relation_modifiers,
    )

    # SDK sp2_data_access_layer.cpp L3283-3310 scans the whole world once per
    # Side A member, so a member-vs-member pair receives +1 per shared treaty
    # from each of its two members (+2 total). A non-member is only reached by
    # the single member iteration, so it loses -2 once.
    single = compute_treaty_relation_modifiers(
        [(TREATY_NOBLE_CAUSE, True, [1, 2, 3])], [1, 2, 3, 4]
    )
    assert single[(1, 2)] == pytest.approx(2.0)
    assert single[(1, 3)] == pytest.approx(2.0)
    assert single[(2, 3)] == pytest.approx(2.0)
    assert single[(1, 4)] == pytest.approx(-2.0)
    assert single[(3, 4)] == pytest.approx(-2.0)

    # Two shared NobleCause treaties accumulate +2 each; CulturalExchanges
    # stays at +1 per pair because its inner loop starts at the first member.
    doubled = compute_treaty_relation_modifiers(
        [
            (TREATY_NOBLE_CAUSE, True, [1, 2]),
            (TREATY_NOBLE_CAUSE, True, [1, 2]),
            (TREATY_CULTURAL_EXCHANGES, True, [1, 2]),
            (TREATY_NOBLE_CAUSE, False, [1, 2]),
        ],
        [1, 2],
    )
    assert doubled[(1, 2)] == pytest.approx(5.0)

    # Inactive treaties contribute nothing.
    inactive = compute_treaty_relation_modifiers(
        [(TREATY_NOBLE_CAUSE, False, [1, 2])], [1, 2, 3]
    )
    assert inactive == {}
# --- Treaty consent, succession, conflicts, rollback and persistence regressions ---

from sp2.systems.sp2_diplomacy import TREATY_CULTURAL_EXCHANGES


def _consent_world(**tables: pl.DataFrame) -> GameState:
    state = GameState(
        tables=tables
        or {
            "sp2_countries": pl.DataFrame(
                {"id": [1, 2, 3], "human_development": [0.9, 0.5, 0.4]}
            )
        }
    )
    state.globals["sp2_controller_countries"] = {"a": 1, "b": 2, "c": 3}
    return state


def _state_signature(state: GameState):
    return (
        {k: v.clone() for k, v in state.tables.items()},
        dict(state.globals),
        dict(state.table_revisions),
    )


def _assert_state_unchanged(state: GameState, before) -> None:
    before_tables, before_globals, before_revisions = before
    assert set(state.tables) == set(before_tables)
    for key, frame in before_tables.items():
        assert state.tables[key].equals(frame), key
    assert state.globals == before_globals
    assert state.table_revisions == before_revisions


def test_counterparty_consent_cannot_be_bypassed() -> None:
    # SDK CreateNewTreaty (sp2_data_control_layer.cpp L3708-3720): an invited member
    # is added inactive and the treaty only activates once the counterparty accepts.
    state = _consent_world()
    res = execute_diplomatic_action(
        state,
        SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2, name="Accord"),
    )
    assert res.accepted
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert bool(row["is_active"]) is False
    assert list(row["side_a_active"]) == [1]
    assert list(row["side_b_active"]) == []
    assert list(row["side_b_pending"]) == [2]

    # A third party cannot join while the invited counterparty has not consented.
    before = _state_signature(state)
    rejected = execute_diplomatic_action(
        state, SP2DiplomaticAction("c", "join_treaty", 3, treaty_id=res.treaty_id)
    )
    assert not rejected.accepted and rejected.reason == "Consent pending"
    _assert_state_unchanged(state, before)

    # The invited country's acceptance activates the treaty (SDK JoinTreaty L3812+).
    accepted = execute_diplomatic_action(
        state, SP2DiplomaticAction("b", "join_treaty", 2, treaty_id=res.treaty_id)
    )
    assert accepted.accepted and accepted.reason == "Treaty accepted"
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert bool(row["is_active"]) is True
    assert list(row["side_b_active"]) == [2]
    assert list(row["side_b_pending"]) == []


def test_invitation_decline_reenables_creation_and_duplicate_guard() -> None:
    state = _consent_world()
    res = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    # Duplicate conflicting command: same type and member set already exists.
    dup = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert not dup.accepted and dup.reason == "Duplicate treaty command"
    # A different member set is not a duplicate.
    other = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=3)
    )
    assert other.accepted

    # Declining removes the outstanding invitation; creation succeeds again.
    declined = execute_diplomatic_action(
        state, SP2DiplomaticAction("b", "leave_treaty", 2, treaty_id=res.treaty_id)
    )
    assert declined.accepted and declined.reason == "Invitation declined"
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_pending"]) == []
    recreated = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert recreated.accepted


@pytest.mark.parametrize(
    "player,operation,actor,kwargs,expected_reason",
    [
        ("z", "create_treaty", 1, {}, "Unauthorized actor"),  # no grant for player z
        ("b", "terminate_treaty", 2, {"treaty_id": 1}, "Treaty administrator required"),
        (
            "b",
            "suspend_member",
            2,
            {"treaty_id": 1, "target_country_id": 3},
            "Treaty administrator required",
        ),
        ("c", "join_treaty", 3, {"treaty_id": 1}, "Country not eligible"),
        ("a", "join_treaty", 1, {"treaty_id": 1}, "Country already a member"),
        (
            "a",
            "suspend_member",
            1,
            {"treaty_id": 1, "target_country_id": 3},
            "Country is not an active member",
        ),
        ("c", "leave_treaty", 3, {"treaty_id": 1}, "Country is not an active member"),
    ],
)
def test_unauthorized_or_rejected_commands_leave_state_unchanged(
    player: str, operation: str, actor: int, kwargs: dict, expected_reason: str
) -> None:
    state = _consent_world(
        sp2_countries=pl.DataFrame({"id": [1, 2, 3], "human_development": [0.9, 0.5, 0.4]}),
        sp2_treaties=pl.DataFrame(
            {
                "treaty_id": [1],
                "name": ["Pact"],
                "treaty_type": [TREATY_ECONOMIC_PARTNERSHIP],
                "is_active": [True],
                "is_private": [False],
                "side_a_active": [[1]],
                "side_b_active": [[2]],
                "eligible_countries": [[1, 2]],  # country 3 is not eligible
            }
        ),
    )
    before = _state_signature(state)
    result = execute_diplomatic_action(
        state, SP2DiplomaticAction(player, operation, actor, **kwargs)
    )
    assert not result.accepted and result.reason == expected_reason
    _assert_state_unchanged(state, before)


def test_administrator_succession_preserves_treaty_integrity() -> None:
    # Succession within side A when the administrator leaves.
    state = _consent_world()
    created = execute_diplomatic_action(
        state,
        SP2DiplomaticAction("a", "create_treaty", 1, treaty_type=TREATY_CULTURAL_EXCHANGES),
    )
    assert created.accepted
    for player, actor in (("b", 2), ("c", 3)):
        assert execute_diplomatic_action(
            state, SP2DiplomaticAction(player, "join_treaty", actor, treaty_id=created.treaty_id)
        ).accepted
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "leave_treaty", 1, treaty_id=created.treaty_id)
    ).accepted
    # Country 2 inherited the administrator role; country 3 did not.
    assert not execute_diplomatic_action(
        state, SP2DiplomaticAction("c", "terminate_treaty", 3, treaty_id=created.treaty_id)
    ).accepted
    assert execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "b", "suspend_member", 2, treaty_id=created.treaty_id, target_country_id=3
        ),
    ).accepted

    # Fallback to side B when the only side A administrator leaves.
    two_sided = _consent_world()
    created2 = execute_diplomatic_action(
        two_sided, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert execute_diplomatic_action(
        two_sided, SP2DiplomaticAction("b", "join_treaty", 2, treaty_id=created2.treaty_id)
    ).accepted
    assert execute_diplomatic_action(
        two_sided, SP2DiplomaticAction("a", "leave_treaty", 1, treaty_id=created2.treaty_id)
    ).accepted
    # Side A is now empty; the surviving side B member retains management authority.
    assert execute_diplomatic_action(
        two_sided, SP2DiplomaticAction("b", "terminate_treaty", 2, treaty_id=created2.treaty_id)
    ).accepted
    assert two_sided.tables["sp2_treaties"].is_empty()


def test_conflicting_batch_commands_resolve_deterministically() -> None:
    def run_batch() -> tuple[list[dict], pl.DataFrame]:
        state = _consent_world()
        state.current_actions = [
            SP2DiplomaticAction("a", "create_treaty", 1, treaty_type=TREATY_CULTURAL_EXCHANGES),
            SP2DiplomaticAction("b", "join_treaty", 2),
            SP2DiplomaticAction("a", "suspend_member", 1, treaty_id=0, target_country_id=2),
            SP2DiplomaticAction("b", "join_treaty", 2),  # rejoin after administrative suspend
            SP2DiplomaticAction("c", "join_treaty", 3),  # open join onto side A
        ]
        SP2DiplomacySystem().update(state, 1.0)
        return list(state.globals["sp2_diplomatic_action_results"]), state.tables["sp2_treaties"]

    results_a, treaties_a = run_batch()
    results_b, treaties_b = run_batch()
    assert results_a == results_b
    assert treaties_a.equals(treaties_b)
    assert [r["accepted"] for r in results_a] == [True, True, True, True, True]
    row = treaties_a.to_dicts()[0]
    assert list(row["side_a_active"]) == [1, 2, 3]
    assert list(row["side_b_active"]) == []
    assert bool(row["is_active"]) is True


class _FaultInjectingSchemaRegistry:
    """Raises on sp2_treaties persistence after `fail_after` successful writes."""

    def __init__(self, fail_after: int) -> None:
        self._calls = 0
        self._fail_after = fail_after

    def normalize(self, table_name: str, frame: pl.DataFrame) -> pl.DataFrame:
        if table_name == "sp2_treaties":
            self._calls += 1
            if self._calls > self._fail_after:
                raise RuntimeError("injected treaty persistence failure")
        return frame

    def versions(self) -> dict[str, int]:
        return {}


def test_injected_failure_rolls_back_multi_actor_transaction() -> None:
    # Single command: an injected write failure must restore tables, globals and revisions.
    state = _consent_world()
    state.bind_schema_registry(_FaultInjectingSchemaRegistry(fail_after=0))
    before = _state_signature(state)
    with pytest.raises(RuntimeError, match="injected"):
        execute_diplomatic_action(
            state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
        )
    _assert_state_unchanged(state, before)

    # Multi-actor transaction: the first actor's committed command persists while the
    # second actor's failing command is fully rolled back.
    state2 = _consent_world()
    state2.bind_schema_registry(_FaultInjectingSchemaRegistry(fail_after=1))
    first = execute_diplomatic_action(
        state2, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert first.accepted
    committed = _state_signature(state2)
    with pytest.raises(RuntimeError, match="injected"):
        execute_diplomatic_action(
            state2, SP2DiplomaticAction("b", "join_treaty", 2, treaty_id=first.treaty_id)
        )
    _assert_state_unchanged(state2, committed)
    row = state2.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_pending"]) == [2]
    assert list(row["side_b_active"]) == []


def test_pending_diplomatic_state_survives_save_load(tmp_path) -> None:
    from pathlib import Path

    from src.server.io.data_load_manager import DataLoader
    from src.server.io.save_writer import SaveWriter
    from src.shared.config import GameConfig

    sp2_repo = Path(__file__).resolve().parents[1]
    config = GameConfig(
        tmp_path,
        module_dirs=[sp2_repo / "modules"],
        requested_mods=["sp2"],
        profile="sp2_diplomacy_pending",
        user_data_dir=tmp_path / "user_data",
        cache_dir=tmp_path / "cache",
    )
    state = _consent_world()
    created = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert created.accepted
    assert SaveWriter(config).save_game(state, "pending_consult") is True

    reloaded = DataLoader(config).load_save("pending_consult")
    row = reloaded.tables["sp2_treaties"].to_dicts()[0]
    assert int(row["treaty_id"]) == created.treaty_id
    assert list(row["side_b_pending"]) == [2]
    assert bool(row["is_active"]) is False
    # The persisted invitation remains consensual after reload.
    assert execute_diplomatic_action(
        reloaded, SP2DiplomaticAction("b", "join_treaty", 2, treaty_id=created.treaty_id)
    ).accepted
    assert bool(reloaded.tables["sp2_treaties"]["is_active"][0]) is True# --- Discrete diplomatic events: pressure loss, government-change deltas, participation ---

from sp2.systems.sp2_diplomacy import (
    TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
    TREATY_WAR,
    apply_government_change_relation_effects,
    compute_pressure_relation_losses,
    government_change_relation_delta,
)


def _discrete_world(gvt: list[int]) -> GameState:
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {"id": [1, 2, 3], "gvt_type": gvt, "activated": [True, True, True]}
            ),
            "sp2_relations": pl.DataFrame(
                {
                    "country_a": [1, 1, 2],
                    "country_b": [2, 3, 3],
                    "relation": [0.0, 0.0, 0.0],
                }
            ),
        }
    )


def test_government_change_relation_delta_uses_sdk_table() -> None:
    # ChangeGovernmentType (sp2_data_control_layer.cpp L630-637): delta is
    # RelationBetweenGovernmentType(other, new) - RelationBetweenGovernmentType(other, old).
    # MultiParty(9)->Anarchy(1): vs MultiParty observer 0 - 10 = -10; vs Theocracy(4) 0 - (-10) = +10.
    assert government_change_relation_delta(9, 9, 1) == pytest.approx(-10.0)
    assert government_change_relation_delta(4, 9, 1) == pytest.approx(10.0)
    # No transition -> no delta; the verified symmetric table is the only input.
    assert government_change_relation_delta(7, 9, 9) == pytest.approx(0.0)
    assert government_change_relation_delta(9, 9, 7) == pytest.approx(-15.0 - 10.0)


def test_government_change_applies_once_and_survives_save_load() -> None:
    state = _discrete_world([9, 9, 9])
    dip = SP2DiplomacySystem()
    dip.update(state, 1.0)
    # First observation seeds the snapshot; no invented deltas for imported worlds.
    assert dip.gvt_type_snapshot == {1: 9, 2: 9, 3: 9}
    assert state.tables["sp2_relations"]["relation"].to_list() == [0.0, 0.0, 0.0]

    # Political transition (SP2PoliticsSystem writes gvt_type): one-shot delta per pair.
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.Series("gvt_type", [1, 9, 9], dtype=pl.Int64)
        ),
    )
    dip.update(state, 1.0)
    rel = state.tables["sp2_relations"]["relation"].to_list()
    assert rel[0] == pytest.approx(-10.0)  # pair (1,2), observer gvt 9
    assert rel[1] == pytest.approx(-10.0)  # pair (1,3)
    assert rel[2] == pytest.approx(0.0)  # unrelated pair untouched
    assert dip.gvt_type_snapshot[1] == 1

    # Duplicate application across ticks is impossible: the snapshot advanced.
    dip.update(state, 1.0)
    assert state.tables["sp2_relations"]["relation"].to_list() == rel

    # Persistence: a reloaded system must not re-apply the transition.
    restored = SP2DiplomacySystem()
    restored.import_persistent_state(dip.export_persistent_state())
    assert restored.gvt_type_snapshot == dip.gvt_type_snapshot
    restored.update(state, 1.0)
    assert state.tables["sp2_relations"]["relation"].to_list() == rel


def test_apply_government_change_effects_respects_inactive_countries() -> None:
    state = _discrete_world([1, 9, 9])
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.Series("activated", [True, False, True])
        ),
    )
    adjusted = apply_government_change_relation_effects(state, {1: (9, 1)})
    # Pair (1,2) skipped: observer country 2 is inactive; only (1,3) adjusted.
    assert adjusted == 1
    assert state.tables["sp2_relations"]["relation"].to_list() == [0.0, -10.0, 0.0]


def test_pressure_relation_loss_cadence_and_capture_shape() -> None:
    # SDK IterateLossRelationsFromPressure: 15/yr between a pressure member and each
    # original member that has not accepted, per 2.0-day news iteration.
    treaty = {
        "treaty_id": 1,
        "treaty_type": TREATY_ECONOMIC_PARTNERSHIP,
        "side_a_active": [1],
        "side_b_active": [],
        "side_a_originals": [1, 2],
        "side_b_originals": [],
        "pressure_members": [1],
    }
    losses = compute_pressure_relation_losses([treaty])
    assert losses == {(1, 2): pytest.approx((2.0 / 365.0) * 15.0)}
    assert compute_pressure_relation_losses([treaty], periods=3)[(1, 2)] == pytest.approx(
        3.0 * (2.0 / 365.0) * 15.0
    )
    # Active members are never penalized; accepted invitations drop out of the loss set.
    accepted = dict(treaty, side_a_active=[1, 2], side_b_pending=[])
    assert compute_pressure_relation_losses([accepted]) == {}
    # RequestMilitaryPresenceRemoval without pressure members: 50/yr between the two sides.
    removal = {
        "treaty_id": 2,
        "treaty_type": TREATY_REQUEST_MILITARY_PRESENCE_REMOVAL,
        "side_a_active": [],
        "side_b_active": [],
        "side_a_originals": [1],
        "side_b_originals": [2],
        "pressure_members": [],
    }
    assert compute_pressure_relation_losses([removal]) == {
        (1, 2): pytest.approx((2.0 / 365.0) * 50.0)
    }
    # Captures carry no pressure members at all (investigated across all eight GSS files),
    # so the native pressure pass had no observable effect there.
    assert compute_pressure_relation_losses(
        [{"treaty_type": 6, "side_a_active": [1], "side_b_active": [2], "pressure_members": []}]
    ) == {}

    # System cadence: due periods apply once, then the persisted counter blocks duplicates.
    state = _discrete_world([9, 9, 9])
    state.globals["sp2_game_time_days"] = 5.0
    state.tables["sp2_treaties"] = pl.DataFrame([treaty])
    dip = SP2DiplomacySystem()
    dip.update(state, 1.0)
    assert dip.last_pressure_loss_day == pytest.approx(4.0)  # 5.0 // 2.0 = 2 periods
    expected = -(2.0 * (2.0 / 365.0) * 15.0)
    assert state.tables["sp2_relations"]["relation"].to_list()[0] == pytest.approx(expected)
    dip.update(state, 1.0)
    assert state.tables["sp2_relations"]["relation"].to_list()[0] == pytest.approx(expected)
    restored = SP2DiplomacySystem()
    restored.import_persistent_state(dip.export_persistent_state())
    assert restored.last_pressure_loss_day == pytest.approx(4.0)
    restored.update(state, 1.0)
    assert state.tables["sp2_relations"]["relation"].to_list()[0] == pytest.approx(expected)


def test_war_participants_cannot_be_invited_or_join() -> None:
    # SDK mandatory participation restriction: CountryCanJoinThoseConditions RelationsNotAtWar
    # (sp2_data_control_layer.cpp L4656-4668); punctual war treaties are exempt (L4821).
    state = _consent_world()
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "war_id": [1],
            "attacking_side": [[1]],
            "defending_side": [[2]],
            "is_active": [True],
        }
    )
    before = _state_signature(state)
    rejected = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=2)
    )
    assert not rejected.accepted and rejected.reason == "At war with target"
    _assert_state_unchanged(state, before)

    # Punctual war declaration remains possible between belligerents.
    war_treaty = execute_diplomatic_action(
        state,
        SP2DiplomaticAction("a", "create_treaty", 1, treaty_type=TREATY_WAR, target_country_id=2),
    )
    assert war_treaty.accepted

    # An invitation issued before a war breaks out cannot bypass the restriction on acceptance.
    created = execute_diplomatic_action(
        state, SP2DiplomaticAction("a", "create_treaty", 1, target_country_id=3)
    )
    assert created.accepted
    state.update_table(
        "sp2_wars",
        pl.DataFrame(
            {
                "war_id": [1, 2],
                "attacking_side": [[1], [1]],
                "defending_side": [[2], [3]],
                "is_active": [True, True],
            }
        ),
    )
    blocked = execute_diplomatic_action(
        state, SP2DiplomaticAction("c", "join_treaty", 3, treaty_id=created.treaty_id)
    )
    assert not blocked.accepted and blocked.reason == "At war with member"
    row = state.tables["sp2_treaties"].filter(
        pl.col("treaty_id") == created.treaty_id
    ).to_dicts()[0]
    assert list(row["side_b_pending"]) == [3]  # invitation stays unaccepted


def test_treaty_decoder_preserves_pressure_and_original_sets() -> None:
    from sp2_importer.treaty_save_decoder import treaties_to_polars

    class _T:
        treaty_id = 1
        name = "T"
        treaty_type = 6
        is_active = False
        is_private = False
        side_a = (1, 3)
        side_a_active = (1,)
        side_b = ()
        side_b_active = ()
        side_a_originals = (1, 2)
        side_b_originals = ()
        pressure_members = (1,)
        conditions = (2, 1, 2, 1, 3, 1)
        eligible_countries = (1, 2)

    class _Section:
        treaties = (_T(),)

    frame = treaties_to_polars(_Section())
    assert frame.columns == [
        "treaty_id",
        "name",
        "treaty_type",
        "is_active",
        "is_private",
        "side_a_active",
        "side_b_active",
        "side_a_suspended",
        "side_b_suspended",
        "side_a_originals",
        "side_b_originals",
        "pressure_members",
        "conditions",
        "eligible_countries",
    ]
    assert list(frame["side_a_suspended"][0]) == [3]
    assert list(frame["side_a_originals"][0]) == [1, 2]
    assert list(frame["pressure_members"][0]) == [1]
    assert list(frame["conditions"][0]) == [2, 1, 2, 1, 3, 1]
    assert list(frame["eligible_countries"][0]) == [1, 2]

def test_government_change_flows_from_politics_transition_into_diplomacy_delta() -> None:
    # End-to-end wiring: SP2PoliticsSystem owns the gvt_type transition; SP2DiplomacySystem
    # detects it against its snapshot and applies the one-shot ChangeGovernmentType delta.
    from sp2.systems.sp2_politics_system import SP2PoliticsSystem

    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2],
                    "gvt_type": [9, 9],
                    "activated": [True, True],
                    "gvt_stability": [0.01, 0.5],
                    "gvt_stability_expected": [0.01, 0.5],
                    "gvt_approval": [0.5, 0.5],
                    "gvt_approval_expected": [0.5, 0.5],
                    "corruption_level": [0.0, 0.0],
                    "corruption_level_expected": [0.0, 0.0],
                    "freedom_of_speech": [True, True],
                    "freedom_of_demonstration": [True, True],
                }
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [0.0]}
            ),
        }
    )
    state.globals["sp2_game_time_days"] = 1.0
    dip = SP2DiplomacySystem()
    dip.update(state, 1.0)  # seed snapshot at gvt 9
    assert dip.gvt_type_snapshot == {1: 9, 2: 9}

    SP2PoliticsSystem().update(state, 1.0)  # country 1 stability collapse -> anarchy
    assert int(state.tables["sp2_countries"]["gvt_type"][0]) == 1

    dip.update(state, 1.0)  # detect 9->1 and apply the delta once
    # Pair (1,2): observer gvt 9, RBT(9,1)-RBT(9,9) = 0 - 10 = -10.
    assert float(state.tables["sp2_relations"]["relation"][0]) == pytest.approx(-10.0)
    assert dip.gvt_type_snapshot[1] == 1

    # No duplicate application on further ticks.
    dip.update(state, 1.0)
    assert float(state.tables["sp2_relations"]["relation"][0]) == pytest.approx(-10.0)


def _condition_world() -> GameState:
    """Fixture with 4 countries spanning economic, military, political, research, and geo traits."""
    return GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [1, 2, 3, 4],
                    "activated": [True, True, True, False],
                    "military_rank": [5, 20, 60, 1],
                    "economic_rank": [8, 30, 80, 2],
                    "gvt_type": [9, 8, 7, 9],  # MultiParty, SingleParty, Communist, MultiParty(inactive)
                    "budget_expense_ratio_research": [0.80, 0.55, 0.20, 0.90],
                }
            ),
            "sp2_territories": pl.DataFrame(
                {
                    "id": [101, 102, 103, 104],
                    "country_id": [1, 2, 3, 4],
                    "continent_id": [2, 2, 3, 2],   # Europe, Europe, Asia, Europe
                    "geo_group_id": [1, 4, 5, 1],   # WesternEurope, EasternEurope, EasternAsia, WesternEurope
                }
            ),
            "sp2_wars": pl.DataFrame(
                schema={
                    "war_id": pl.Int64,
                    "is_active": pl.Boolean,
                    "attacking_side": pl.List(pl.Int64),
                    "defending_side": pl.List(pl.Int64),
                }
            ),
        },
        globals={
            "sp2_controller_countries": {"p1": 1, "p2": 2, "p3": 3, "p4": 4},
        },
    )


def test_treaty_conditions_decode_and_evaluate_all_six_categories() -> None:
    from sp2.treaty_conditions import (
        compute_eligible_countries,
        decode_conditions,
        normalize_conditions,
    )

    state = _condition_world()

    # Decode roundtrip & validation
    decoded = decode_conditions((2, 1, 2, 1, 3, 1))
    assert decoded.has_any is True
    assert decoded.as_tuple() == (2, 1, 2, 1, 3, 1)
    with pytest.raises(ValueError):
        normalize_conditions((0, 0, 0))
    with pytest.raises(ValueError):
        normalize_conditions((99, 0, 0, 0, 0, 0))

    # Geographic: Europe (2) -> countries 1, 2 (country 4 is inactive)
    assert compute_eligible_countries(state, (2, 0, 0, 0, 0, 0), ()) == [1, 2]
    # Geographic: WesternEurope (6 -> geo_group 1) -> country 1 only
    assert compute_eligible_countries(state, (6, 0, 0, 0, 0, 0), ()) == [1]
    # Military rank: Top10 (1) -> country 1; Top25 (2) -> countries 1, 2
    assert compute_eligible_countries(state, (0, 1, 0, 0, 0, 0), ()) == [1]
    assert compute_eligible_countries(state, (0, 2, 0, 0, 0, 0), ()) == [1, 2]
    # Economic rank: Top10 (1) -> country 1; Top50 (3) -> countries 1, 2
    assert compute_eligible_countries(state, (0, 0, 1, 0, 0, 0), ()) == [1]
    assert compute_eligible_countries(state, (0, 0, 3, 0, 0, 0), ()) == [1, 2]
    # Political: AllDemocracies (1) -> 1, 2; Communism (2) -> 3; MultiParty (5) -> 1
    assert compute_eligible_countries(state, (0, 0, 0, 1, 0, 0), ()) == [1, 2]
    assert compute_eligible_countries(state, (0, 0, 0, 2, 0, 0), ()) == [3]
    assert compute_eligible_countries(state, (0, 0, 0, 5, 0, 0), ()) == [1]
    # Research: Low (1 >= 0.25) -> 1, 2; Average (2 >= 0.50) -> 1, 2; High (3 >= 0.75) -> 1
    assert compute_eligible_countries(state, (0, 0, 0, 0, 1, 0), ()) == [1, 2]
    assert compute_eligible_countries(state, (0, 0, 0, 0, 3, 0), ()) == [1]
    # RelationsNotAtWar: country 2 hostile to member 1 -> excluded
    assert compute_eligible_countries(
        state, (0, 0, 0, 0, 0, 1), (1,), hostile_pairs={(1, 2), (2, 1)}
    ) == [1, 3]


def test_consent_cannot_bypass_mandatory_treaty_conditions() -> None:
    state = _condition_world()
    # Condition: AllDemocracies (slot 3 = 1) + Average research (slot 4 = 2)
    conds = (0, 0, 0, 1, 2, 0)

    # Ineligible target (country 3 is Communist with 0.20 research) cannot be invited.
    bad_invite = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "p1", "create_treaty", 1, treaty_type=TREATY_ECONOMIC_PARTNERSHIP,
            target_country_id=3, conditions=conds,
        ),
    )
    assert not bad_invite.accepted
    assert bad_invite.reason == "Target not eligible for treaty conditions"

    # Eligible target (country 2: SinglePartyDemocracy, 0.55 research) can be invited.
    ok_invite = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "p1", "create_treaty", 1, treaty_type=TREATY_ECONOMIC_PARTNERSHIP,
            target_country_id=2, conditions=conds,
        ),
    )
    assert ok_invite.accepted

    # Country 2 drops research spending below 0.50 before accepting -> consent cannot bypass!
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 2)
            .then(0.10)
            .otherwise(pl.col("budget_expense_ratio_research"))
            .alias("budget_expense_ratio_research")
        ),
    )
    blocked_accept = execute_diplomatic_action(
        state, SP2DiplomaticAction("p2", "join_treaty", 2, treaty_id=ok_invite.treaty_id)
    )
    assert not blocked_accept.accepted and blocked_accept.reason == "Country not eligible"

    # Restoring research spending allows acceptance.
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 2)
            .then(0.60)
            .otherwise(pl.col("budget_expense_ratio_research"))
            .alias("budget_expense_ratio_research")
        ),
    )
    ok_accept = execute_diplomatic_action(
        state, SP2DiplomaticAction("p2", "join_treaty", 2, treaty_id=ok_invite.treaty_id)
    )
    assert ok_accept.accepted and ok_accept.reason == "Treaty accepted"


def test_deterministic_condition_reevaluation_suspension_reactivation_and_save_load() -> None:
    state = _condition_world()
    conds = (0, 0, 0, 1, 2, 0)  # AllDemocracies + Average research (>=0.50)

    created = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "p1", "create_treaty", 1, treaty_type=TREATY_ECONOMIC_PARTNERSHIP,
            target_country_id=2, conditions=conds,
        ),
    )
    assert created.accepted
    accepted = execute_diplomatic_action(
        state, SP2DiplomaticAction("p2", "join_treaty", 2, treaty_id=created.treaty_id)
    )
    assert accepted.accepted

    # Country 2 loses eligibility (gvt_type -> Communist=7) -> suspended on Side B.
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 2).then(7).otherwise(pl.col("gvt_type")).alias("gvt_type")
        ),
    )
    dip = SP2DiplomacySystem()
    state.globals["sp2_game_time_days"] = 1.0
    dip.update(state, 1.0)
    row = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row["side_b_active"]) == []
    assert list(row["side_b_suspended"]) == [2]
    assert bool(row["is_active"]) is False

    # Save/load continuation preserves suspended state and conditions; restoring eligibility reactivates.
    ckpt = dip.export_persistent_state()
    dip_restored = SP2DiplomacySystem()
    dip_restored.import_persistent_state(ckpt)
    state.update_table(
        "sp2_countries",
        state.tables["sp2_countries"].with_columns(
            pl.when(pl.col("id") == 2).then(8).otherwise(pl.col("gvt_type")).alias("gvt_type")
        ),
    )
    state.globals["sp2_game_time_days"] = 2.0
    dip_restored.update(state, 1.0)
    row2 = state.tables["sp2_treaties"].to_dicts()[0]
    assert list(row2["side_b_active"]) == [2]
    assert list(row2["side_b_suspended"]) == []
    assert bool(row2["is_active"]) is True


def test_simultaneous_government_changes_apply_exact_sequential_delta() -> None:
    from sp2.systems.sp2_diplomacy import (
        apply_government_change_relation_effects,
        relation_between_government_types,
    )

    # Countries 1 and 2 both change from MultiParty(9) to Communist(7) in the same tick.
    # Exact change for pair (1, 2): RBT(7,7) - RBT(9,9) = 15 - 10 = +5.0.
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {"id": [1, 2], "gvt_type": [7, 7], "activated": [True, True]}
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [0.0]}
            ),
        }
    )
    apply_government_change_relation_effects(state, {1: (9, 7), 2: (9, 7)})
    expected = relation_between_government_types(7, 7) - relation_between_government_types(9, 9)
    assert float(state.tables["sp2_relations"]["relation"][0]) == pytest.approx(expected)


def test_pressure_loss_seeded_from_relation_epoch_avoids_retroactive_burst() -> None:
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame({"id": [1, 2], "gvt_type": [9, 9]}),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [50.0]}
            ),
            "sp2_treaties": pl.DataFrame(
                {
                    "treaty_id": [1],
                    "treaty_type": [TREATY_ECONOMIC_PARTNERSHIP],
                    "is_active": [False],
                    "side_a_active": [[1]],
                    "side_b_active": [[]],
                    "side_a_originals": [[1]],
                    "side_b_originals": [[2]],
                    "pressure_members": [[1]],
                }
            ),
        },
        globals={"sp2_game_time_days": 14.5, "sp2_relation_epoch": 14.5},
    )
    dip = SP2DiplomacySystem()
    dip.update(state, 0.5)
    # No retroactive burst on import day 14.5.
    assert float(state.tables["sp2_relations"]["relation"][0]) == pytest.approx(50.0)
    assert dip.last_pressure_loss_day == pytest.approx(14.5)
