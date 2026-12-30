"""Hypothesis property-based fuzzing for registered SP2 operations.

Verifies four universal invariants across valid, boundary, malformed, and
unauthorized inputs:
1. No uncaught runtime crashes (KeyError, IndexError, TypeError, PolarsError...).
2. Unauthorized principals or foreign actors are never accepted.
3. Every rejected command rolls back tables, table_revisions, globals, events,
   and time bit-for-bit via @atomic.
4. No accepted command injects NaN/Inf into authoritative float columns.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Callable

import polars as pl
from _sp2_synthetic_world import build_synthetic_sp2_world
from command_audit import _expected as expected_sp2_operations
from command_catalog import DISPATCH, operations
from hypothesis import given, settings
from hypothesis import strategies as st
from sp2 import economy_orders
from sp2.advisors import (
    AdvisorPlanDecisionAction,
    AdvisorSettingsAction,
    execute_advisor_plan_decision,
    execute_advisor_settings,
)
from sp2.capital import CapitalAction, execute_capital
from sp2.domestic import (
    FLAGS,
    RATES,
    BudgetAction,
    DomesticAction,
    execute_budget,
    execute_domestic,
)
from sp2.economy_orders import (
    ResourcePolicyAction,
    TradeAction,
    execute_economy,
)
from sp2.government_change import ConstitutionalAction, execute_constitutional
from sp2.internal_laws import LAW_FIELDS, InternalLawsAction, execute_laws
from sp2.production_increase import ProductionIncreaseAction
from sp2.research_orders import ResearchAction, execute_research
from sp2.systems.sp2_covert import SP2CovertAction, execute_covert_action
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.actions import GameAction
from src.shared.state import GameState

_BASE_WORLD = build_synthetic_sp2_world(player_id="player")

_MILITARY_OPS = tuple(sorted(DISPATCH["military"][2]))
_COVERT_OPS = tuple(sorted(DISPATCH["covert"][2]))
_DIPLOMACY_OPS = tuple(sorted(DISPATCH["diplomacy"][2]))
_TRADE_OPS = tuple(sorted(operations(economy_orders)))
_SINGLE_ACTIONS = (
    "DomesticAction",
    "BudgetAction",
    "ResourcePolicyAction",
    "ProductionIncreaseAction",
    "ResearchAction",
    "CapitalAction",
    "ConstitutionalAction",
    "InternalLawsAction",
    "AdvisorSettingsAction",
    "AdvisorPlanDecisionAction",
)

# Bias toward authorized ("player", 1) so Hypothesis exercises deep validation
# logic inside every handler while still fuzzing spoofed principals and actors.
_PRINCIPALS = st.sampled_from(["player", "player", "player", "", "intruder"])
_ACTORS = st.sampled_from([1, 1, 1, 2, 3, 0, -1, 999])
_IDS = st.sampled_from([-5, 0, 1, 2, 3, 10, 11, 101, 102, 1001, 9999])
_ADVERSARIAL_FLOATS = st.one_of(
    st.sampled_from(
        [
            float("nan"),
            float("inf"),
            float("-inf"),
            -1e12,
            -1.0,
            -0.01,
            0.0,
            0.25,
            0.5,
            1.0,
            1.5,
            1e9,
        ]
    ),
    st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
)
_SMALL_INTS = st.sampled_from([-10, -1, 0, 1, 2, 3, 5, 10, 50, 1000, 10_000])


def _fresh_world() -> GameState:
    return copy.deepcopy(_BASE_WORLD)


def _assert_exact_state_equal(left: GameState, right: GameState) -> None:
    assert left.tables.keys() == right.tables.keys()
    for name, frame in left.tables.items():
        other = right.tables[name]
        assert frame.schema == other.schema, f"Schema drift on rollback: {name}"
        assert frame.equals(other), f"Table data mutated on rollback: {name}"
    assert left.table_revisions == right.table_revisions
    assert left.globals == right.globals
    assert left.events == right.events
    assert left.time == right.time


def _assert_countries_finite(state: GameState) -> None:
    countries = state.tables["sp2_countries"]
    for col, dtype in countries.schema.items():
        if dtype in (pl.Float32, pl.Float64):
            for value in countries[col].to_list():
                if value is not None:
                    assert math.isfinite(value), (
                        f"Non-finite float {value!r} written to sp2_countries.{col}"
                    )


def _run_and_verify(
    handler: Callable[[GameState, GameAction], object],
    action: GameAction,
    *,
    expect_unauthorized: bool,
) -> None:
    state = _fresh_world()
    before = copy.deepcopy(state)

    result = handler(state, action)
    accepted = bool(getattr(result, "accepted", False))

    if expect_unauthorized:
        assert not accepted, f"Unauthorized action accepted: {action!r}"

    if not accepted:
        _assert_exact_state_equal(before, state)
    else:
        _assert_countries_finite(state)


def test_fuzz_catalog_covers_every_registered_sp2_operation() -> None:
    covered = (
        {f"SP2MilitaryAction.{op}" for op in _MILITARY_OPS}
        | {f"SP2CovertAction.{op}" for op in _COVERT_OPS}
        | {f"SP2DiplomaticAction.{op}" for op in _DIPLOMACY_OPS}
        | {f"TradeAction.{op}" for op in _TRADE_OPS}
        | set(_SINGLE_ACTIONS)
    )
    expected = set(expected_sp2_operations())
    missing = sorted(expected - covered)
    assert missing == [], f"Operations missing from fuzz catalog: {missing}"


@settings(max_examples=120, deadline=None)
@given(
    op=st.sampled_from((*_MILITARY_OPS, "", "unknown_op")),
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    target=_ACTORS,
    group_id=_IDS,
    region_id=_IDS,
    unit_id=_IDS,
    design_id=_IDS,
    qty=_SMALL_INTS,
    travel_days=_ADVERSARIAL_FLOATS,
    priority=_SMALL_INTS,
    posture=st.sampled_from(["", "ready", "fortified", "parked", "invalid"]),
)
def test_military_operations_fuzz_atomic_rollback_and_authorization(
    op: str,
    player_id: str,
    actor: int,
    target: int,
    group_id: int,
    region_id: int,
    unit_id: int,
    design_id: int,
    qty: int,
    travel_days: float,
    priority: int,
    posture: str,
) -> None:
    action = SP2MilitaryAction(
        player_id=player_id,
        action_type=op,
        actor_country_id=actor,
        target_country_id=target,
        war_id=target,
        group_id=group_id,
        target_region_id=region_id,
        unit_id=unit_id,
        travel_days=travel_days,
        design_id=design_id,
        unit_type_id=design_id,
        qty=qty,
        production_speed=priority,
        priority=priority,
        request_id=group_id,
        design_name="FuzzDesign",
        missile_id=design_id,
        arena_id=design_id,
        strategy_id=design_id,
        posture=posture,
    )
    _run_and_verify(
        execute_military_action,
        action,
        expect_unauthorized=(player_id != "player" or actor != 1),
    )


@settings(max_examples=80, deadline=None)
@given(
    op=st.sampled_from((*_COVERT_OPS, "", "unknown_covert")),
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    cell_id=_IDS,
    target=_ACTORS,
    frame_country=_ACTORS,
    mission_type=_SMALL_INTS,
    complexity=_SMALL_INTS,
    training=_SMALL_INTS,
)
def test_covert_operations_fuzz_atomic_rollback_and_authorization(
    op: str,
    player_id: str,
    actor: int,
    cell_id: int,
    target: int,
    frame_country: int,
    mission_type: int,
    complexity: int,
    training: int,
) -> None:
    action = SP2CovertAction(
        player_id=player_id,
        action_type=op,
        actor_country_id=actor,
        cell_id=cell_id,
        cell_name="FuzzCell",
        target_country_id=target,
        country_to_frame=frame_country,
        mission_type=mission_type,
        mission_complexity=complexity,
        initial_training=training,
    )
    _run_and_verify(
        execute_covert_action,
        action,
        expect_unauthorized=(player_id != "player" or actor != 1),
    )


@settings(max_examples=80, deadline=None)
@given(
    op=st.sampled_from((*_DIPLOMACY_OPS, "", "unknown_diplomacy")),
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    treaty_id=_IDS,
    treaty_type=_SMALL_INTS,
    target=_ACTORS,
    side=st.sampled_from(["A", "B", "", "C"]),
    is_private=st.booleans(),
)
def test_diplomatic_operations_fuzz_atomic_rollback_and_authorization(
    op: str,
    player_id: str,
    actor: int,
    treaty_id: int,
    treaty_type: int,
    target: int,
    side: str,
    is_private: bool,
) -> None:
    action = SP2DiplomaticAction(
        player_id=player_id,
        action_type=op,
        actor_country_id=actor,
        treaty_id=treaty_id,
        treaty_type=treaty_type,
        name="Fuzz Treaty",
        side=side,
        target_country_id=target,
        is_private=is_private,
        side_a_invitees=(actor,) if actor > 0 else (),
        side_b_invitees=(target,) if target > 0 else (),
        region_ids=(target,) if target > 0 else (),
    )
    _run_and_verify(
        execute_diplomatic_action,
        action,
        expect_unauthorized=(player_id != "player" or actor != 1),
    )


@settings(max_examples=60, deadline=None)
@given(
    op=st.sampled_from((*_TRADE_OPS, "", "unknown_trade")),
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    target=_ACTORS,
    offer_id=_IDS,
    give_cash=_ADVERSARIAL_FLOATS,
    request_cash=_ADVERSARIAL_FLOATS,
    days=_SMALL_INTS,
)
def test_trade_operations_fuzz_atomic_rollback_and_authorization(
    op: str,
    player_id: str,
    actor: int,
    target: int,
    offer_id: int,
    give_cash: float,
    request_cash: float,
    days: int,
) -> None:
    action = TradeAction(
        player_id=player_id,
        actor_country_id=actor,
        action_type=op,
        target_country_id=target,
        offer_id=offer_id,
        give_cash=give_cash,
        request_cash=request_cash,
        days=days,
    )
    _run_and_verify(
        execute_economy,
        action,
        expect_unauthorized=(player_id != "player" or actor != 1),
    )


@settings(max_examples=100, deadline=None)
@given(
    kind=st.sampled_from(_SINGLE_ACTIONS),
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    rate=_ADVERSARIAL_FLOATS,
    flag=st.booleans(),
    field_name=st.sampled_from(
        (*RATES[:4], *FLAGS[:4], *LAW_FIELDS[:3], "nonexistent_field")
    ),
    resource=st.sampled_from((*SP2_RESOURCE_PREFIXES[:4], "unknown_res")),
    int_val=_IDS,
)
def test_single_action_handlers_fuzz_atomic_rollback_and_authorization(
    kind: str,
    player_id: str,
    actor: int,
    rate: float,
    flag: bool,
    field_name: str,
    resource: str,
    int_val: int,
) -> None:
    unauth = player_id != "player" or actor != 1
    if kind == "DomesticAction":
        value: float | bool = flag if field_name in FLAGS else rate
        _run_and_verify(
            execute_domestic,
            DomesticAction(player_id, actor, field_name, value),
            expect_unauthorized=unauth,
        )
    elif kind == "BudgetAction":
        _run_and_verify(
            execute_budget,
            BudgetAction(player_id, actor, ((field_name, rate),)),
            expect_unauthorized=unauth,
        )
    elif kind == "ResourcePolicyAction":
        _run_and_verify(
            execute_economy,
            ResourcePolicyAction(player_id, actor, ((f"{resource}_taxes", rate),)),
            expect_unauthorized=unauth,
        )
    elif kind == "ProductionIncreaseAction":
        _run_and_verify(
            execute_economy,
            ProductionIncreaseAction(player_id, actor, resource, rate, rate),
            expect_unauthorized=unauth,
        )
    elif kind == "ResearchAction":
        _run_and_verify(
            execute_research,
            ResearchAction(player_id, actor, (("budget_ground", rate),)),
            expect_unauthorized=unauth,
        )
    elif kind == "CapitalAction":
        _run_and_verify(
            execute_capital,
            CapitalAction(player_id, actor, int_val, flag),
            expect_unauthorized=unauth,
        )
    elif kind == "ConstitutionalAction":
        _run_and_verify(
            execute_constitutional,
            ConstitutionalAction(
                player_id,
                actor,
                gvt_type=None if flag else int_val,
                override_election=flag,
            ),
            expect_unauthorized=unauth,
        )
    elif kind == "InternalLawsAction":
        _run_and_verify(
            execute_laws,
            InternalLawsAction(player_id, actor, ((field_name, 0, flag),)),
            expect_unauthorized=unauth,
        )


def test_all_registered_operations_reject_spoofed_principals_with_exact_rollback() -> None:
    """Deterministic sweep ensuring every registered operation enforces authority."""
    cases: list[tuple[Callable[[GameState, GameAction], object], GameAction]] = [
        *(
            (
                execute_military_action,
                SP2MilitaryAction(
                    player_id="intruder", action_type=op, actor_country_id=1
                ),
            )
            for op in _MILITARY_OPS
        ),
        *(
            (
                execute_covert_action,
                SP2CovertAction(
                    player_id="intruder", action_type=op, actor_country_id=1
                ),
            )
            for op in _COVERT_OPS
        ),
        *(
            (
                execute_diplomatic_action,
                SP2DiplomaticAction(
                    player_id="intruder", action_type=op, actor_country_id=1
                ),
            )
            for op in _DIPLOMACY_OPS
        ),
        *(
            (
                execute_economy,
                TradeAction(player_id="intruder", actor_country_id=1, action_type=op),
            )
            for op in _TRADE_OPS
        ),
        (
            execute_domestic,
            DomesticAction("intruder", 1, "personal_income_tax", 0.3),
        ),
        (
            execute_budget,
            BudgetAction("intruder", 1, (("personal_income_tax", 0.3),)),
        ),
        (
            execute_economy,
            ResourcePolicyAction("intruder", 1, (("cereals_taxes", 0.2),)),
        ),
        (
            execute_economy,
            ProductionIncreaseAction("intruder", 1, "cereals", 0.1, 100.0),
        ),
        (
            execute_research,
            ResearchAction("intruder", 1, (("budget_ground", 100.0),)),
        ),
        (execute_capital, CapitalAction("intruder", 1, 1)),
        (
            execute_constitutional,
            ConstitutionalAction("intruder", 1, gvt_type=7),
        ),
        (
            execute_laws,
            InternalLawsAction("intruder", 1, (("freedom_of_speech", 0, False),)),
        ),
        (
            execute_advisor_settings,
            AdvisorSettingsAction("intruder", 1, "automatic", "manual", "confirmation"),
        ),
        (
            execute_advisor_plan_decision,
            AdvisorPlanDecisionAction("intruder", 1, 1, True),
        ),
    ]
    assert len(cases) == 65
    for handler, action in cases:
        _run_and_verify(handler, action, expect_unauthorized=True)


@settings(max_examples=40, deadline=None)
@given(
    player_id=_PRINCIPALS,
    actor=_ACTORS,
    mode=st.sampled_from(["manual", "automatic", "confirmation", "", "invalid"]),
    plan_id=_IDS,
    accept=st.booleans(),
)
def test_fuzz_advisor_actions_rollback_cleanly(
    player_id: str,
    actor: int,
    mode: str,
    plan_id: int,
    accept: bool,
) -> None:
    unauthorized = not (player_id == "player" and actor == 1)
    _run_and_verify(
        execute_advisor_settings,
        AdvisorSettingsAction(player_id, actor, mode, mode, mode),
        expect_unauthorized=unauthorized,
    )
    _run_and_verify(
        execute_advisor_plan_decision,
        AdvisorPlanDecisionAction(player_id, actor, plan_id, accept),
        expect_unauthorized=unauthorized,
    )
