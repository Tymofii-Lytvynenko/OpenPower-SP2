import json
from dataclasses import asdict

import polars as pl
import pytest
from command_catalog import DISPATCH
from sp2.controllers import Controller
from sp2.domestic import DomesticAction, execute_domestic
from sp2.systems.sp2_budget_system import SP2BudgetSystem
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from sp2.systems.sp2_random_events import SeededRandomSource
from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem
from src.shared.state import GameState


@pytest.fixture
def world():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                {
                    "id": [9, 2, 4],
                    "available_money": [-100.0, 0.0, 0.0],
                    "interest_level": [0.1, 0.0, 0.0],
                    "personal_income_tax": [0.2] * 3,
                    "freedom_of_speech": [False] * 3,
                    "leader_party_id": [5, 6, 7],
                    "budget_expense_ratio_healthcare": [0.0] * 3,
                    "budget_revenue_tax": [0.0, 100.0, 0.0],
                }
            ),
            "sp2_country_resources": pl.DataFrame(
                {"id": [9], "meat_taxes": [0.2], "meat_gvt_ctrl": [False]}
            ),
            "sp2_parties": pl.DataFrame(
                {
                    "country_id": [9, 9],
                    "party_id": [5, 8],
                    "status": [1, 1],
                    "in_power": [True, False],
                }
            ),
        }
    )
    state.globals["sp2_controller_countries"] = {"a": 9, "b": 2, "c": 4}
    return state


def test_accounting_and_dispatch(world):
    world.current_actions = [
        DomesticAction("b", 2, "budget_expense_ratio_healthcare", 0.25)
    ]
    SP2SchedulerSystem().update(world, 0.0)
    world.globals["sp2_global_cycles_elapsed_days"] = [365.0, 365.0]
    SP2BudgetSystem().update(world, 1.0)
    assert world.tables["sp2_countries"]["available_money"].to_list() == pytest.approx(
        [-121.0, 150.0, 0.0]
    )
    assert world.globals["sp2_domestic_action_results"][0]["accepted"]


def test_sparse_cursor(world):
    world.time.total_minutes = 250
    scheduler = SP2SchedulerSystem()
    scheduler.update(world, 1.0)
    assert [x for x, _ in world.globals["sp2_scheduled_countries"]] == [2, 4, 9]


def test_policy_scope(world):
    world.tables["sp2_countries"] = world.tables["sp2_countries"].with_columns(
        pl.lit(9).alias("gvt_type"), pl.lit(0.5).alias("gvt_approval"), pl.lit(0.8).alias("gvt_stability"),
    )
    parties = world.tables["sp2_parties"]
    world.tables["sp2_parties"] = pl.concat([
        parties, parties.tail(1).with_columns(pl.lit(12, dtype=pl.Int64).alias("party_id")),
    ]).with_columns(pl.lit(9).alias("gvt_type"), pl.Series("percentage", [0.6, 0.25, 0.15]))
    for field, value in (
        ("meat_taxes", 0.3),
        ("meat_gvt_ctrl", True),
        ("personal_income_tax", 0.4),
        ("freedom_of_speech", True),
    ):
        assert execute_domestic(world, DomesticAction("a", 9, field, value)).accepted
    assert execute_domestic(
        world, DomesticAction("a", 9, "party_banned", True, 8)
    ).accepted
    assert world.tables["sp2_parties"]["status"].to_list() == [1, 2, 1]
    assert world.tables["sp2_countries"]["gvt_stability"][0] == pytest.approx(0.7)
    assert world.tables["sp2_countries"]["personal_income_tax"].to_list() == [
        0.4,
        0.2,
        0.2,
    ]
    before = {key: frame.clone() for key, frame in world.tables.items()}
    for action in (
        DomesticAction("b", 9, "personal_income_tax", 0.5),
        DomesticAction("a", 9, "personal_income_tax", float("nan")),
        DomesticAction("a", 9, "party_banned", True, 5),
        DomesticAction("a", 9, "available_money", 1),
    ):
        assert not execute_domestic(world, action).accepted
        assert all(world.tables[k].equals(v) for k, v in before.items())


def test_outsider_cannot_settle(world):
    # The treaty is concluded during peace: the mandatory participation restriction
    # (SDK CountryCanJoinThoseConditions RelationsNotAtWar) forbids inviting a country
    # already at war, so the war is declared only after the treaty exists. Both setup
    # artefacts remain; only the order changes.
    assert execute_diplomatic_action(
        world, SP2DiplomaticAction("a", "create_treaty", 9, target_country_id=2)
    ).accepted
    assert execute_military_action(
        world, SP2MilitaryAction("a", "declare_war", 9, target_country_id=2)
    ).accepted
    before = {k: v.clone() for k, v in world.tables.items()}
    assert not execute_military_action(
        world, SP2MilitaryAction("c", "offer_peace", 4, war_id=1)
    ).accepted
    assert not execute_diplomatic_action(
        world, SP2DiplomaticAction("c", "terminate_treaty", 4)
    ).accepted
    assert all(world.tables[k].equals(v) for k, v in before.items())


def test_checkpoint(world):
    controller = Controller("a", 9, "laws", 5)
    view = controller.snapshot(world)["sp2_countries"]
    assert view.height == 1
    view[0, "id"] = 11
    assert world.tables["sp2_countries"][0, "id"] == 9
    due, cursor = controller.consume(10)
    assert list(due) == [0, 5, 10]
    restored = Controller(**json.loads(json.dumps(asdict(cursor))))
    assert list(restored.consume(21)[0]) == [15, 20]
    rng = SeededRandomSource(3)
    rng.uniform_unit()
    other = SeededRandomSource()
    other.import_state(json.loads(json.dumps(rng.export_state())))
    assert [rng.uniform_unit() for _ in range(10)] == [
        other.uniform_unit() for _ in range(10)
    ]


def test_calendar_checkpoint_and_fractional_ticks(world):
    from sp2.systems.sp2_clock_system import SP2ClockSystem

    world.tables["sp2_world_meta"] = pl.DataFrame({"starting_year": [2000]})
    clock = SP2ClockSystem()
    clock.update(world, 366 * 24)
    clock.update(world, 0)
    assert world.time.date_str == "2001-01-01 00:00"
    clock.update(world, 1 / 240)
    resumed = SP2ClockSystem()
    resumed.import_persistent_state(
        json.loads(json.dumps(clock.export_persistent_state()))
    )
    resumed.update(world, 3 / 240)
    assert world.time.date_str == "2001-01-01 00:01"


def test_registered_tick(world):
    from sp2.registration import contribute
    from src.engine.simulator import Engine

    systems = [
        factory()
        for feature in contribute().features
        for factory in feature.system_specs
    ]
    assert len(systems) == 13
    engine = Engine(dev_mode=True)
    engine.register_systems(systems)
    world.tables["sp2_countries"] = world.tables["sp2_countries"].with_columns(
        pl.Series("economic_health", [0.0, 1.0, 1.0]),
        pl.Series("gdp_value", [100.0, 10.0, 20.0]),
    )
    result = engine.step(
        world, [DomesticAction("a", 9, "personal_income_tax", 0.35)], 24.0
    )
    assert result.success, result
    assert world.globals["sp2_game_time_days"] == 1.0
    countries = world.tables["sp2_countries"]
    assert countries.filter(pl.col("id") == 9)["economic_rank"][0] == 3
    assert countries.filter(pl.col("id") == 9)["personal_income_tax"][0] == 0.35
    assert next(s for s in systems if s.id == "sp2.military").last_military_day == 1.0


def test_runtime_common_market_precedes_global_demand(world):
    from sp2.systems.sp2_diplomacy import TREATY_COMMON_MARKET
    from sp2.systems.sp2_market_system import SP2MarketSystem

    world.tables["sp2_country_resources"] = pl.DataFrame(
        {
            "id": [9, 2, 4],
            "meat_export_desired": [10.0, 0.0, 0.0],
            "meat_import_desired": [0.0, 10.0, 10.0],
        }
    )
    agreement = SP2DiplomaticAction(
        "a", "create_treaty", 9, treaty_type=TREATY_COMMON_MARKET
    )
    assert execute_diplomatic_action(world, agreement).accepted
    assert execute_diplomatic_action(
        world, SP2DiplomaticAction("c", "join_treaty", 4)
    ).accepted
    world.globals["sp2_global_cycles_elapsed_days"] = [1.0]
    market = SP2MarketSystem()
    market.update(world, 1.0)
    assert world.tables["sp2_country_resources"]["meat_import"].to_list() == [
        0.0,
        0.0,
        10.0,
    ]
    assert execute_diplomatic_action(
        world, SP2DiplomaticAction("a", "terminate_treaty", 9)
    ).accepted
    market.update(world, 1.0)
    assert world.tables["sp2_country_resources"]["meat_import"].to_list() == [
        0.0,
        10.0,
        0.0,
    ]


@pytest.mark.parametrize("ids", [[2], [1, 1], [1, 2, 3]])
def test_differential_cannot_silently_drop_entities(ids):
    from sp2_importer.comparison import compare_deltas, compare_tables

    initial = pl.DataFrame({"id": [1, 2], "amount": [0.0, 0.0]})
    broken = pl.DataFrame({"id": ids, "amount": [0.0] * len(ids)})
    with pytest.raises(ValueError):
        compare_tables("audit", "countries", initial, broken, fields=["amount"])
    with pytest.raises(ValueError):
        compare_deltas("audit", "countries", initial, broken, broken, fields=["amount"])


def test_invalid_read_preserves_cursor():
    from sp2_importer.save_importer import GolemBufferReader

    reader = GolemBufferReader(b"abc", 1)
    with pytest.raises(ValueError):
        reader.read_bytes(-1)
    assert reader.read_bytes(2) == b"bc"


@pytest.mark.parametrize(
    "kind,operations",
    [
        (
            "diplomacy",
            "create_treaty join_treaty leave_treaty suspend_member terminate_treaty",
        ),
        (
            "covert",
            "create_cell disband_cell set_dormant activate_cell train_cell deploy_cell prepare_mission execute_mission",
        ),
        (
            "military",
            "declare_war offer_peace move_unit_group cancel_move battle_strategy retreat_group disband_unit bombard_region create_design start_amds build_units cancel_production train_unit sell_unit buy_used_unit start_nuclear_research assign_missile_sub launch_nuke",
        ),
    ],
)
def test_command_authority_matrix(world, kind, operations):
    from sp2.systems.sp2_covert import SP2CovertAction, execute_covert_action

    factory, execute = {
        "diplomacy": (SP2DiplomaticAction, execute_diplomatic_action),
        "covert": (SP2CovertAction, execute_covert_action),
        "military": (SP2MilitaryAction, execute_military_action),
    }[kind]
    before = world.create_checkpoint()
    for operation in operations.split():
        for player, actor in (("a", 2), ("a", 9.0), ("", 9), ("unknown", 9)):
            result = execute(world, factory(player, operation, actor))
            assert not result.accepted and result.reason, operation
            assert world.globals == before.globals
            assert world.tables.keys() == before.tables.keys()
            assert all(world.tables[k].equals(v) for k, v in before.tables.items())
            assert world.create_checkpoint().table_revisions == before.table_revisions


@pytest.mark.parametrize(
    "kind,operation",
    [(kind, tag) for kind, (_, _, tags) in DISPATCH.items() for tag in sorted(tags)],
)
def test_restored_authority_for_every_dispatch_branch(world, kind, operation):
    # Keep the hand-authored minimum list above as an independent regression
    # check. Derive additional operations directly from the current handlers.
    factory, execute, _ = DISPATCH[kind]
    before = world.create_checkpoint()
    for player, actor in (("a", 2), ("a", 9.0), ("", 9), ("unknown", 9), ("a", True), ("a", 2**63)):
        order = factory(player, operation, actor)
        restored = factory(**json.loads(json.dumps(asdict(order))))
        for candidate in (order, restored):
            result = execute(world, candidate)
            assert not result.accepted and result.reason, (operation, player, actor)
            assert world.globals == before.globals
            assert world.tables.keys() == before.tables.keys()
            assert all(world.tables[k].equals(v) for k, v in before.tables.items())
            assert world.create_checkpoint().table_revisions == before.table_revisions


def test_imported_treasury_charge(world):
    from sp2.systems.sp2_covert import (
        CELL_CREATION_COST,
        SP2CovertAction,
        execute_covert_action,
    )

    result = execute_covert_action(world, SP2CovertAction("a", "create_cell", 9))
    assert result.accepted
    assert world.tables["sp2_countries"]["available_money"].to_list() == [
        -100.0 - CELL_CREATION_COST,
        0.0,
        0.0,
    ]


def test_bad_scheduler_checkpoint_is_atomic():
    scheduler = SP2SchedulerSystem(internal_counter=2)
    original = scheduler.export_persistent_state()
    for step in (-1.0, 0.0, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            scheduler.import_persistent_state({"iteration_step_days": step})
        assert scheduler.export_persistent_state() == original


def test_all_domestic_field_contracts(world):
    from sp2.domestic import FLAGS, RATES, RESOURCE_FLAGS, RESOURCE_RATES

    world.tables["sp2_relations"] = pl.DataFrame({
        "country_a": [2, 2, 4], "country_b": [4, 9, 9], "relation": [7.0, 10.0, -10.0],
    })
    world.tables["sp2_countries"] = world.tables["sp2_countries"].with_columns(
        pl.lit(0.5).alias("gvt_stability")
    )
    for table, flags, rates in (
        ("sp2_countries", FLAGS, RATES),
        ("sp2_country_resources", RESOURCE_FLAGS, RESOURCE_RATES),
    ):
        world.tables[table] = world.tables[table].with_columns(
            *[pl.lit(False).alias(f) for f in flags],
            *[pl.lit(0.1).alias(f) for f in rates],
        )
        for field in (*flags, *rates):
            value = True if field in flags else 0.25
            original = world.tables[table].clone()
            assert not execute_domestic(
                world, DomesticAction("b", 9, field, value)
            ).accepted
            assert world.tables[table].equals(original)
            assert execute_domestic(
                world, DomesticAction("a", 9, field, value)
            ).accepted
            assert world.tables[table][field][0] == value
            if field == "martial_law":
                assert world.tables[table]["gvt_stability"][0] == pytest.approx(0.54)
            if field == "emigration_closed":
                assert world.tables["sp2_relations"]["relation"].to_list() == [7, 5, -15]
            if field == "immigration_closed":
                assert world.tables["sp2_relations"]["relation"].to_list() == [7, 0, -20]
            assert world.tables[table].slice(1).equals(original.slice(1))
