from dataclasses import replace
from math import ulp
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.battle_review import Withdrawal, review_battles
from sp2.battle_window import BattleOverview
from sp2.military_orders import order_blocker
from sp2.systems.sp2_combat import (
    _fall_back,
    create_combat_arena,
    resolve_combat_rounds,
)
from sp2.systems.sp2_combat_tables import BATTLE_ARENA_SIZE
from sp2.systems.sp2_military import SP2MilitaryAction, execute_military_action
from src.shared.state import GameState
from test_sp2_combat_fidelity import _synthetic_combat_tables
from test_sp2_pillars import ui_frame

from sp2_importer.combat_data_parser import battle_strategies


@pytest.fixture
def encounter(tmp_path):
    config = tmp_path / "battle.xml"
    config.write_text(
        """<Config><Strategies>
        <Manual><StringID>10</StringID></Manual>
        <Advance><StringID>11</StringID><BattleType>Ground</BattleType>
        <Actions><Infantry>Attack</Infantry><Tank>Attack</Tank></Actions></Advance>
        <Screen><StringID>12</StringID><BattleType>Ground</BattleType>
        <Actions><Infantry>Attack</Infantry><Tank>Defend</Tank></Actions></Screen>
        <Sea><StringID>13</StringID><BattleType>Naval</BattleType>
        <Actions><Destroyer>Attack</Destroyer></Actions></Sea>
        <Retreat><StringID>14</StringID>
        <Actions><Infantry>Defend</Infantry><Tank>Defend</Tank></Actions></Retreat>
        </Strategies></Config>"""
    )
    state = GameState(
        tables={
            **_synthetic_combat_tables(),
            "sp2_battle_strategies": pl.DataFrame(
                battle_strategies(config, {12: "Screening"})
            ),
            "sp2_countries": pl.DataFrame({"id": [1, 2, 3]}),
            "sp2_territories": pl.DataFrame(
                {"id": [1, 2], "military_owner_id": [2, 2], "country_id": [2, 2]}
            ),
            "sp2_unit_groups": pl.DataFrame(
                {
                    "group_id": [10, 11, 20, 21, 30],
                    "owner_id": [1, 1, 2, 2, 3],
                    "region_id": [1, 1, 1, 2, 2],
                    "status": [5, 5, 2, 2, 5],
                    "longitude": [18.0] * 5,
                    "latitude": [35.0] * 5,
                }
            ),
            "sp2_units": pl.DataFrame(
                {
                    "unit_id": list(range(5)),
                    "group_id": [10, 11, 20, 21, 30],
                    "owner_id": [1, 1, 2, 2, 3],
                    "design_id": [5, 1, 1, 1, 5],
                    "qty": [10] * 5,
                    "training": [1] * 5,
                }
            ),
        },
        globals={"sp2_controller_countries": {"player": 1, "other": 2, "third": 3}},
    )
    create_combat_arena(state, 1, 1, 2)
    create_combat_arena(state, 2, 3, 2)
    resolve_combat_rounds(state, dt_days=1.0)
    return state


ORDER = SP2MilitaryAction(
    action_type="battle_strategy", actor_country_id=1, arena_id=1, strategy_id=12
)


@pytest.mark.parametrize("attacker", [False, True])
def test_withdrawal_rounding_does_not_skip_remaining_travel(attacker):
    edge = BATTLE_ARENA_SIZE if attacker else 0.0
    direction = -1 if attacker else 1
    step = 2.417155698085115
    position = edge
    for _ in range(3):
        position += direction * step
    for _ in range(3):
        position = _fall_back(position, step, attacker)
    assert position == edge
    remaining = edge + direction * (step + 10 * ulp(BATTLE_ARENA_SIZE))
    assert _fall_back(remaining, step, attacker) != edge
    assert _fall_back(remaining, 0, attacker) == remaining


def _managed_encounter(state):
    state.time.is_paused = False
    state.globals.update(sp2_foreign_management=True, sp2_player_country_id=2, sp2_controllers={})
    for cid in (1, 2, 3):
        principal = f"ai_fiscal_{cid}"
        state.globals["sp2_controller_countries"][principal] = cid
        state.globals["sp2_controllers"][principal] = {
            "config": {"country_id": cid, "player_id": principal, "objective": "pilot"}
        }
    tables = state.tables
    tables["sp2_countries"] = tables["sp2_countries"].with_columns(pl.lit(True).alias("activated"))
    tables["sp2_wars"] = pl.DataFrame({
        "attacking_side": [[1, 3]], "defending_side": [[2]], "is_active": [True],
    })
    tables["sp2_combat_efficiency"] = pl.DataFrame({
        "attacker_type_id": [1, 5], "target_type_id": [1, 1],
        "gun_efficiency": [0.0, 0.0], "missile_efficiency": [0.0, 0.0],
    })


@pytest.mark.parametrize(("attacker", "defender", "leaving"), [
    (0.0, 0.0, [(1, 1)]),
    (0.0, 1.0, [(1, 1)]),
    (1.0, 0.0, [(2, 1), (2, 2)]),
    (1.0, 1.0, []),
    (None, 0.0, []),
    (1.0, None, []),
])
def test_only_attackers_give_way_in_a_mutual_stalemate(encounter, attacker, defender, leaving):
    _managed_encounter(encounter)
    encounter.globals["sp2_player_country_id"] = 3
    tables = encounter.tables
    # Type 1 has been lost by country 1 but is still in the formation history.
    tables["sp2_units"] = tables["sp2_units"].filter(pl.col("group_id") != 11)
    tables["sp2_combat_efficiency"] = pl.DataFrame({
        "attacker_type_id": [5, 1], "target_type_id": [1, 5],
        "gun_efficiency": [attacker, defender], "missile_efficiency": [0.0, 0.0],
    })
    decisions = list(review_battles(encounter, {1, 2}))
    assert [(order.country, order.arena_id) for order in decisions] == leaving
    for order in decisions:
        assert order.strategy_id == 14
        assert execute_military_action(encounter, SP2MilitaryAction(
            order.principal, "battle_strategy", order.country, arena_id=order.arena_id, strategy_id=14,
        )).accepted
        assert formations(encounter, order.country, order.arena_id)["is_retreating"].all()


def test_managed_retreat_uses_existing_command_and_keeps_other_battles_untouched(encounter):
    _managed_encounter(encounter)
    protected = formations(encounter, 2)
    other = formations(encounter, 3, 2)
    assert list(review_battles(encounter, {1, 2})) == [Withdrawal("ai_fiscal_1", 1, 1, 14)]
    assert list(review_battles(encounter, {3})) == [Withdrawal("ai_fiscal_3", 3, 2, 14)]
    assert execute_military_action(encounter, replace(ORDER, player_id="ai_fiscal_1", strategy_id=14)).accepted
    assert not list(review_battles(encounter, {1, 2}))
    assert formations(encounter)["is_retreating"].all()
    assert formations(encounter, 2).equals(protected)
    assert formations(encounter, 3, 2).equals(other)


@pytest.mark.parametrize("change", [
    "capable", "duplicate", "missing", "unknown", "invalid", "pause", "disabled", "principal",
    "peace", "no_strategy", "no_positions", "ambiguous_strategy", "wrong_country", "player",
])
def test_incomplete_or_ineligible_battle_never_grants_a_retreat(encounter, change):
    _managed_encounter(encounter)
    tables = encounter.tables
    matrix = tables["sp2_combat_efficiency"]
    if change == "capable":
        matrix = matrix.with_columns(pl.Series("missile_efficiency", [0.0, 1.0]))
    elif change == "duplicate":
        matrix = matrix.vstack(matrix.tail(1))
    elif change == "missing":
        matrix = matrix.head(1)
    elif change in ("unknown", "invalid"):
        matrix = matrix.with_columns(pl.Series("gun_efficiency", [0.0, None if change == "unknown" else float("nan")]))
    elif change == "pause":
        encounter.time.is_paused = True
    elif change == "disabled":
        encounter.globals["sp2_foreign_management"] = False
    elif change == "principal":
        del encounter.globals["sp2_controllers"]["ai_fiscal_1"]
    elif change == "peace":
        tables["sp2_wars"] = tables["sp2_wars"].clear()
    elif change == "no_strategy":
        del tables["sp2_battle_strategies"]
    elif change == "no_positions":
        del tables["sp2_arena_unit_positions"]
    elif change == "ambiguous_strategy":
        strategies = tables["sp2_battle_strategies"]
        tables["sp2_battle_strategies"] = strategies.vstack(strategies.filter("retreat"))
    elif change == "wrong_country":
        encounter.globals["sp2_controller_countries"]["ai_fiscal_1"] = 3
    elif change == "player":
        encounter.globals["sp2_player_country_id"] = 1
    tables["sp2_combat_efficiency"] = matrix
    assert not list(review_battles(encounter, {1}))


def formations(state, actor=1, arena=1):
    rows = state.tables["sp2_arena_unit_positions"]
    return rows.filter(
        (pl.col("country_id") == actor) & (pl.col("arena_id") == arena)
    ).sort("unit_type_id")


def test_presets_manual_cancellation_and_isolation(encounter):
    assert order_blocker(encounter.tables, ORDER) is None
    result = execute_military_action(encounter, ORDER)
    assert result.accepted and "Screening" in result.reason
    assert formations(encounter)["action"].to_list() == ["attacking", "defending"]
    assert formations(encounter, 2)["action"].item() == "attacking"
    manual = replace(ORDER, strategy_id=10, unit_type_id=1, posture="defending")
    assert execute_military_action(encounter, manual).accepted
    assert formations(encounter)["action"].to_list() == ["defending", "defending"]
    assert execute_military_action(encounter, replace(ORDER, strategy_id=14)).accepted
    assert formations(encounter)["is_retreating"].all()
    assert execute_military_action(encounter, replace(ORDER, strategy_id=11)).accepted
    assert not formations(encounter)["is_retreating"].any()
    assert formations(encounter)["action"].to_list() == ["attacking", "attacking"]
    assert encounter.tables["sp2_combat_arenas"]["rounds_resolved"].to_list() == [1, 1]


@pytest.mark.parametrize(
    "invalid",
    [
        {"actor_country_id": 2},
        {"actor_country_id": 3, "player_id": "third"},
        {"arena_id": 2},
        {"arena_id": True},
        {"strategy_id": 13},
        {"strategy_id": 99},
        {"strategy_id": 10, "posture": "attacking", "unit_type_id": 10},
        {"strategy_id": 12, "posture": "attacking", "unit_type_id": 5},
        {"target_region_id": 2},
        {"group_id": 11},
        {
            "action_type": "retreat_group",
            "group_id": 10,
            "target_region_id": 2,
            "arena_id": 0,
            "strategy_id": 0,
        },
    ],
)
def test_rejects_stale_and_cross_country_orders_without_mutation(encounter, invalid):
    before = dict(encounter.tables)
    assert not execute_military_action(encounter, replace(ORDER, **invalid)).accepted
    assert all(table.equals(encounter.tables[key]) for key, table in before.items())


@pytest.mark.parametrize("actor", [1, 2])
def test_exit_waits_for_every_survivor_and_only_settles_its_own_arena(encounter, actor):
    order = replace(
        ORDER,
        strategy_id=14,
        actor_country_id=actor,
        player_id="player" if actor == 1 else "other",
    )
    if actor == 2:
        movement = SP2MilitaryAction(
            "other", "move_unit_group", 2, group_id=20, target_region_id=2
        )
        assert order_blocker(encounter.tables, movement)
        assert not execute_military_action(encounter, movement).accepted
    assert execute_military_action(encounter, order).accepted
    before = encounter.tables["sp2_unit_groups"]
    assert formations(encounter, 2, 2)["action"].item() == "attacking"
    assert encounter.tables["sp2_combat_arenas"]["rounds_resolved"].to_list() == [1, 1]
    resolve_combat_rounds(encounter, dt_days=0.25)
    assert encounter.tables["sp2_combat_arenas"]["is_active"].all()
    assert before.equals(encounter.tables["sp2_unit_groups"])
    resolve_combat_rounds(encounter, dt_days=1.0)
    arenas = encounter.tables["sp2_combat_arenas"]
    assert arenas["is_active"].to_list() == [False, True]
    assert arenas["winner_country_id"].to_list() == [3 - actor, 0]
    assert encounter.tables["sp2_territories"]["military_owner_id"].to_list() == [
        3 - actor,
        2,
    ]
    assert formations(encounter, actor).is_empty()
    groups = encounter.tables["sp2_unit_groups"]
    left = groups.filter((pl.col("owner_id") == actor) & (pl.col("region_id") == 1))
    assert left.height == (2 if actor == 1 else 1)
    assert (left["status"] == 1).all() and (left["longitude"] == 18.06875).all()
    assert not execute_military_action(encounter, order).accepted
    assert len(encounter.globals["sp2_combat_news"]) == 1


@pytest.mark.parametrize("width,height", [(1280, 720), (1024, 576), (853, 480), (800, 450), (1920, 1080)])
def test_original_battle_controls_fit_the_logical_viewport(encounter, width, height):
    encounter.globals.update(sp2_player_country_id=2, sp2_player_id="me")
    encounter.tables["sp2_battle_layout"] = pl.DataFrame({
        "theme": ["Plains", "Plains"], "ally": [True, False], "unit_type_id": [1, 5],
        "x": [0.0, 895.0], "y": [0.0, 475.0],
    })
    frame = replace(ui_frame("1"), selected_region_id=2)
    frame.ui.viewport_width.return_value = width
    frame.ui.viewport_height.return_value = height
    assert BattleOverview().render(encounter, frame)
    window = frame.ui.window.call_args.kwargs
    assert window["size_override"] == (min(1024, width), min(768, height))
    assert window["fit_layout_width"] and window["layout_template"] == "Battle_Window"
    scene_width = 1005 * min(1, width / 1024)
    scene_height = 512 - max(0, 768 - height)
    slots = frame.ui.slots.return_value
    assert slots.button_at.call_count == 2
    for call in slots.button_at.call_args_list:
        x, y = call.kwargs["offset"]
        w, h = call.kwargs["size"]
        assert 0 <= x <= scene_width - w and 0 <= y <= scene_height - h
    for call in slots.text_at.call_args_list:
        if call.args[0] == "frmBattle/frm3D":
            x, y = call.kwargs["offset"]
            assert 0 <= x <= scene_width - call.kwargs["max_width"] and 0 <= y <= scene_height - 10
        if call.args[0] == "frmBattle/frmMap":
            assert 0 <= call.kwargs["offset"][0] < scene_width
    frame.net_client.send_action.assert_not_called()


@pytest.mark.parametrize("snap", ["paused", "reduce_motion"])
def test_tactical_strip_interpolates_only_while_running(encounter, monkeypatch, snap):
    encounter.globals.update(sp2_player_country_id=2, sp2_player_id="me")
    frame = replace(ui_frame("1"), selected_region_id=2)
    panel = BattleOverview()
    slots = frame.ui.slots.return_value
    key = "sp2_arena_unit_positions"

    def render_at(now):
        monkeypatch.setattr("sp2.battle_window.monotonic", lambda: now)
        slots.text_at.reset_mock()
        assert panel.render(encounter, frame)
        return [
            call.kwargs["offset"][0] for call in slots.text_at.call_args_list
            if call.args[0] == "frmBattle/frmMap"
        ]

    start = render_at(0)
    assert start
    confirmed = encounter.tables[key].with_columns(
        pl.lit(50).cast(encounter.tables[key].schema["position"]).alias("position")
    )
    encounter.tables[key] = confirmed
    assert render_at(1) == start
    midpoint = render_at(1.175)
    if snap == "paused":
        encounter.time.is_paused = True
    else:
        frame = replace(frame, preferences=replace(frame.preferences, reduce_motion=True))
    end = render_at(1.2)
    assert start != end
    assert midpoint == pytest.approx([(a + b) / 2 for a, b in zip(start, end, strict=True)])
    assert render_at(2) == end
    assert encounter.tables[key] is confirmed
    frame.net_client.send_action.assert_not_called()


def test_battle_window_targets_only_selected_live_battle(encounter):
    encounter.globals.update(sp2_player_country_id=2, sp2_player_id="other")
    encounter.tables["sp2_battle_layout"] = pl.DataFrame(
        {
            "theme": ["Plains", "Plains"],
            "ally": [True, False],
            "unit_type_id": [1, 5],
            "x": [100.0, 700.0],
            "y": [100.0, 200.0],
        }
    )
    frame = ui_frame("1", "battle.retreat")
    frame.net_client.player_id = "other"
    panel = BattleOverview()
    assert panel.render(encounter, frame)
    frame.net_client.send_action.assert_not_called()
    frame = replace(frame, selected_region_id=2, is_own_country=False)
    assert panel.render(encounter, frame)
    frame.ui.adjust_layout.assert_any_call("Battle_Window/frmBattle/btnRetreat", y=-48)
    order = frame.net_client.send_action.call_args.args[0]
    assert (order.actor_country_id, order.arena_id, order.strategy_id) == (2, 2, 14)
    assert execute_military_action(encounter, order).accepted
    assert not formations(encounter, 2, 1)["is_retreating"].any()
    frame.net_client.send_action.reset_mock()
    encounter.journal.append_command_result({"command_id": "unrelated", "status": "executed"})
    assert panel.render(encounter, frame)
    frame.net_client.send_action.assert_not_called()
    encounter.journal.append_command_result({"command_id": "ticket", "status": "executed"})
    frame.net_client.send_action.return_value = "next"
    frame.ui.slots.return_value.button_at.side_effect = lambda *a, **kw: (
        a[2] == "battle.posture.2.1"
    )
    assert panel.render(encounter, frame)
    manual = frame.net_client.send_action.call_args.args[0]
    assert manual.unit_type_id == 1 and manual.posture == "attacking"
    assert execute_military_action(encounter, manual).accepted
    assert not formations(encounter, 2, 2)["is_retreating"].any()
    frame.net_client.send_action.reset_mock()
    assert panel.render(encounter, frame)
    frame.net_client.send_action.assert_not_called()
    encounter.journal.append_command_result({
        "command_id": "next", "status": "rejected", "message": "Battle has ended",
    })
    notice = Mock()
    idle = replace(ui_frame("1"), net_client=frame.net_client, show_message=notice)
    for _ in range(2):
        assert panel.render(encounter, idle)
        assert any(
            call.args[1].endswith("Order rejected")
            for call in idle.ui.slots.return_value.text.call_args_list
            if call.kwargs.get("test_id") == "battle.title"
        )
        idle.ui.slots.return_value.text.reset_mock()
    notice.assert_called_once_with("Battle order", "Battle has ended")
    frame = replace(frame, net_client=Mock(player_id="third"))
    frame.ui.slots.return_value.combo_at.return_value = (True, 2)
    assert panel.render(encounter, frame)
    frame.net_client.send_action.assert_not_called()


def test_unselected_battles_offer_a_read_only_picker(encounter):
    encounter.globals.update(sp2_player_country_id=2, sp2_player_id="other")
    frame = ui_frame("2")
    frame.net_client.player_id = "other"
    frame.ui.table.return_value = 1
    panel = BattleOverview()
    assert panel.render(encounter, frame)
    assert frame.ui.table.call_args.kwargs["row_ids"] == ("battle.contact.1", "battle.contact.2")
    assert panel.selected == 2 and panel.ally == 2
    frame.net_client.send_action.assert_not_called()


def test_malformed_strategy_does_not_create_fictitious_orders(tmp_path):
    path = tmp_path / "bad.xml"
    path.write_text(
        "<X><Strategies><Broken><StringID>2</StringID><Actions>"
        "<Tank>Unknown</Tank></Actions></Broken></Strategies></X>"
    )
    with pytest.raises(ValueError, match="Invalid battle order"):
        battle_strategies(path, {})


@pytest.mark.parametrize("reverse", [False, True])
def test_ceasefire_releases_only_the_local_attacker_without_another_round(encounter, reverse):
    player, actor, target = ("other", 2, 1) if reverse else ("player", 1, 2)
    result = execute_military_action(encounter, SP2MilitaryAction(player, "declare_war", actor, target))
    assert result.accepted
    tables = encounter.tables
    before = tables["sp2_combat_arenas"].to_dicts()
    territory = tables["sp2_territories"]
    units = tables["sp2_units"]
    untouched = formations(encounter, 3, 2)
    assert execute_military_action(
        encounter, SP2MilitaryAction(player, "offer_peace", actor, war_id=result.war_id)
    ).accepted
    after = tables["sp2_combat_arenas"].to_dicts()
    assert not after[0]["is_active"] and after[1] == before[1]
    assert after[0]["rounds_resolved"] == before[0]["rounds_resolved"]
    assert after[0]["attacker_participants"] == [1] and after[0]["attacker_countries"] == []
    assert tables["sp2_territories"].equals(territory) and tables["sp2_units"].equals(units)
    assert formations(encounter, 1).is_empty() and untouched.equals(formations(encounter, 3, 2))
    groups = tables["sp2_unit_groups"].filter(pl.col("owner_id") == 1)
    assert (groups["status"] == 1).all() and (groups["longitude"] == 18.06875).all()
    resolve_combat_rounds(encounter, dt_days=1.0)
    assert tables["sp2_combat_arenas"].row(0, named=True) == after[0]


def test_overlapping_war_prevents_early_disengagement(encounter):
    result = execute_military_action(encounter, SP2MilitaryAction("player", "declare_war", 1, 2))
    wars = encounter.tables["sp2_wars"]
    encounter.update_table("sp2_wars", wars.vstack(wars.with_columns(
        pl.lit(42, dtype=pl.Int64).alias("war_id")
    )))
    arenas = encounter.tables["sp2_combat_arenas"]
    assert execute_military_action(
        encounter, SP2MilitaryAction("player", "offer_peace", 1, war_id=result.war_id)
    ).accepted
    assert encounter.tables["sp2_combat_arenas"].equals(arenas)
    assert encounter.tables["sp2_countries"]["is_at_war"].to_list() == [True, True, False]


def test_ceasefire_with_one_defender_withdraws_from_arena_only(encounter):
    # SDK DeclarePeace:1975–1991 withdraws the local attacker as a country.
    # Remaining at the front would let it keep firing at the neutral defender.
    first = execute_military_action(encounter, SP2MilitaryAction("player", "declare_war", 1, 2))
    second = execute_military_action(encounter, SP2MilitaryAction("player", "declare_war", 1, 3))
    assert first.accepted and second.accepted
    arenas = encounter.tables["sp2_combat_arenas"]
    encounter.update_table("sp2_combat_arenas", arenas.with_columns(
        pl.Series("defender_countries", [[2, 3], [2]])
    ))
    assert execute_military_action(
        encounter, SP2MilitaryAction("player", "offer_peace", 1, war_id=first.war_id)
    ).accepted
    assert encounter.tables["sp2_combat_arenas"]["is_active"].to_list() == [False, True]
    assert encounter.tables["sp2_countries"]["is_at_war"].to_list() == [True, False, True]
    assert encounter.tables["sp2_wars"]["is_active"].to_list() == [False, True]


@pytest.mark.parametrize("ceasefire", [False, True])
def test_coalition_remains_engaged_after_leader_leaves(encounter, ceasefire):
    tables = encounter.tables
    arenas = tables["sp2_combat_arenas"]
    tables["sp2_combat_arenas"] = arenas.with_columns(
        pl.Series("attacker_countries", [[1, 3], [3]])
    )
    groups = tables["sp2_unit_groups"]
    units = tables["sp2_units"]
    tables["sp2_unit_groups"] = groups.vstack(
        groups.tail(1).with_columns(
            pl.lit(31, dtype=pl.Int64).alias("group_id"),
            pl.lit(1, dtype=pl.Int64).alias("region_id"),
        )
    )
    tables["sp2_units"] = units.vstack(
        units.tail(1).with_columns(
            pl.lit(31, dtype=pl.Int64).alias("group_id"),
            pl.lit(11, dtype=pl.Int64).alias("unit_id"),
        )
    )
    if ceasefire:
        first = execute_military_action(encounter, SP2MilitaryAction("player", "declare_war", 1, 2))
        assert first.accepted
        assert execute_military_action(encounter, SP2MilitaryAction("third", "declare_war", 3, 2)).accepted
        assert execute_military_action(
            encounter, SP2MilitaryAction("player", "offer_peace", 1, war_id=first.war_id)
        ).accepted
    else:
        assert execute_military_action(encounter, replace(ORDER, strategy_id=14)).accepted
    resolve_combat_rounds(encounter, dt_days=2.0)
    arena = tables["sp2_combat_arenas"].row(0, named=True)
    assert arena["attacker_countries"] == [3] and arena["attacker_country_id"] == 3
    assert arena["is_active"] and formations(encounter, 1).is_empty()
    assert not execute_military_action(encounter, ORDER).accepted
    assert execute_military_action(
        encounter, replace(ORDER, player_id="third", actor_country_id=3)
    ).accepted
    assert formations(encounter, 3, 2)["action"].item() == "attacking"


def test_missing_or_stale_design_prevents_partial_formation_orders(encounter):
    designs = encounter.tables["sp2_unit_designs"]
    encounter.tables["sp2_unit_designs"] = designs.filter(pl.col("design_id") != 5)
    assert not execute_military_action(encounter, ORDER).accepted
    assert formations(encounter)["action"].to_list() == ["attacking", "attacking"]


@pytest.mark.parametrize("operation", ("sell_unit", "train_unit", "disband_unit"))
def test_fortified_defender_cannot_leave_via_inventory(encounter, operation):
    groups = encounter.tables["sp2_unit_groups"]
    encounter.tables["sp2_unit_groups"] = groups.vstack(
        pl.DataFrame(
            {
                "group_id": [90],
                "owner_id": [2],
                "region_id": [0],
                "status": [10],
                "longitude": [0.0],
                "latitude": [0.0],
            }
        )
    )
    before = dict(encounter.tables)
    result = execute_military_action(
        encounter, SP2MilitaryAction("other", operation, 2, unit_id=2)
    )
    assert not result.accepted and "combat" in result.reason
    assert all(table.equals(encounter.tables[key]) for key, table in before.items())


def test_summary_follows_settled_arena_and_preserves_departed_actor(encounter):
    encounter.globals.update(sp2_player_country_id=1, sp2_player_id="player")
    panel = BattleOverview()
    frame = ui_frame("1")
    frame.net_client.player_id = "player"
    assert panel.render(encounter, frame)
    assert execute_military_action(encounter, replace(ORDER, strategy_id=14)).accepted
    resolve_combat_rounds(encounter, dt_days=2.)
    assert panel.render(encounter, frame)
    assert frame.ui.window.call_args.kwargs["layout_template"] == "Battle_Summary_Window"
    labels = {
        item.kwargs["test_id"]: item.args[1]
        for item in frame.ui.slots.return_value.text.call_args_list if item.kwargs.get("test_id")
    }
    assert labels["battle.result.defender"] == "VICTORIOUS"
    assert labels["battle.result.attacker"] == "DEFEATED"
    assert labels["battle.losses.attacker.G"] == "0"
    assert frame.ui.table.call_args.args[2] == (("Country 1",),)
    frame.net_client.send_action.assert_not_called()


def test_partial_loss_history_does_not_present_false_zeros(encounter):
    encounter.globals.update(sp2_player_country_id=1, sp2_player_id="player")
    panel = BattleOverview(selected=1)
    frame = ui_frame("1")
    frame.net_client.player_id = "player"
    encounter.tables["sp2_combat_arenas"] = encounter.tables["sp2_combat_arenas"].with_columns(
        pl.lit(False).alias("is_active"), pl.lit(4).alias("casualties_attacker")
    )
    assert panel.render(encounter, frame)
    values = [
        item.args[1] for item in frame.ui.slots.return_value.text.call_args_list
        if item.kwargs.get("test_id", "").startswith("battle.losses.attacker.")
    ]
    assert values == ["—"] * 4
