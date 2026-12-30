"""Free Play orders crossing the player/session boundary."""

from dataclasses import replace

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction
from sp2.systems.sp2_military import SP2MilitaryAction
from test_block4_strategic_warfare import _ssbn_world
from test_block8_simulation_parity import _military_world
from test_globe_diplomacy import setup_menu
from test_politics_panels import _frame
from test_reserve_rows import choose, reserves, ui_frame
from test_treaty_management_ui import setup_panel
from test_ui_crawler_sp2 import _interactive_session
from test_war_opinions import countries


def session_for(tmp_path, state):
    state.globals.update(sp2_controller_countries={"player": 1}, sp2_player_id="player")
    return _interactive_session(tmp_path, state)


def test_split_stack_from_selection_and_preserve_counts(tmp_path):
    state, panel = reserves()
    choose(state, panel, 1)
    issue = ui_frame(click="unit_reserves.split")
    issue.net_client.player_id = "player"
    panel.render(state, issue)
    action = issue.net_client.send_action.call_args.args[0]
    assert action == SP2MilitaryAction("player", "split_units", 1, unit_id=1, qty=200)
    session = session_for(tmp_path, state)
    assert session.execute(action).accepted
    tables = session.state.tables
    assert tables["sp2_units"].filter(pl.col("group_id") == 1)["qty"].to_list() == [
        200,
        400,
        400,
        200,
    ]
    assert tables["sp2_unit_groups"]["unit_count"][0] == 4
    assert not session.execute(action).accepted


def test_invasion_requires_explicit_opt_in_then_confirmation(tmp_path):
    state, menu = setup_menu("map.treaty.1")
    state.update_table("sp2_countries", countries())
    proposal = Proposal()
    diplomacy_menu(state, menu, 2, Relations(), proposal)
    select = _frame()
    select.ui.slots.return_value.toggle.side_effect = lambda slot, value, key, **kw: (
        True,
        key == "treaty.proposal.invade",
    )
    proposal.render(state, select)
    select.net_client.send_action.assert_not_called()
    confirm = _frame("treaty.proposal.submit")
    confirm.net_client.player_id = "player"
    proposal.render(state, confirm)
    action = confirm.net_client.send_action.call_args.args[0]
    assert action == SP2MilitaryAction("player", "one_click_invade", 1, 2)
    session = session_for(tmp_path, _military_world())
    result = session.execute(action)
    assert result.accepted and "1 groups dispatched" in result.message
    assert not session.execute(action).accepted


def test_cancel_deployment_returns_stack_and_survives_reload(tmp_path):
    session = session_for(tmp_path, _military_world())
    order = SP2MilitaryAction("player", "cancel_deployment", 1, group_id=101)
    assert session.execute(order).accepted
    assert not session.execute(order).accepted
    loaded = session_for(tmp_path / "reload", session.state)
    assert (
        loaded.state.tables["sp2_units"]
        .filter(pl.col("unit_id") == 1001)["group_id"]
        .item()
        == 100
    )
    assert 101 not in loaded.state.tables["sp2_unit_groups"]["group_id"]


@pytest.mark.parametrize(
    "action",
    [
        SP2MilitaryAction("player", "cancel_deployment", 1, group_id=101),
        SP2MilitaryAction("player", "split_units", 1, unit_id=1000, qty=3),
        SP2MilitaryAction("player", "one_click_invade", 1, 2),
    ],
)
def test_orders_reject_extra_fields_and_impersonation(tmp_path, action):
    session = session_for(tmp_path, _military_world())
    before = dict(session.state.table_revisions)
    assert not session.execute(replace(action, design_id=4)).accepted
    assert not session.execute(replace(action, actor_country_id=2)).accepted
    assert session.state.table_revisions == before


@pytest.mark.parametrize(
    "operation",
    ["suspend_member", "terminate_treaty", "cancel_move", "assign_missile_sub"],
)
def test_player_order_persists_across_interactive_reload(tmp_path, operation):
    if operation == "cancel_move":
        session = session_for(tmp_path, _military_world())
        assert session.execute(
            SP2MilitaryAction("player", "one_click_invade", 1, 2)
        ).accepted
        action = SP2MilitaryAction("player", operation, 1, group_id=102)
        table = "sp2_unit_groups"
    elif operation == "assign_missile_sub":
        session = session_for(tmp_path, _ssbn_world())
        action = SP2MilitaryAction(
            "player", operation, 1, missile_id=9001, unit_id=5000
        )
        table = "sp2_missiles"
    else:
        session = session_for(tmp_path, setup_panel()[0])
        action = SP2DiplomaticAction(
            "player",
            operation,
            1,
            treaty_id=0,
            target_country_id=2 if operation == "suspend_member" else 0,
        )
        table = "sp2_treaties"
    before = session.state.tables[table]
    assert session.execute(action).accepted
    changed = session.state.tables[table]
    assert not changed.equals(before)
    loaded = session_for(tmp_path / "reload", session.state)
    assert loaded.state.tables[table].equals(changed)
