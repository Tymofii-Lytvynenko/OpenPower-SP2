"""Administrator controls submit only confirmed, authorized treaty commands."""

from dataclasses import replace

import pytest
from sp2.politics_ui_diplomacy import Treaties
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from test_politics_panels import _frame
from test_treaty_withdrawal import _proposal


def setup_panel(actor=1):
    state = _proposal()
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("p2", "join_treaty", 2)
    ).accepted
    state.globals.update(sp2_player_country_id=actor, sp2_player_id=f"p{actor}")
    panel = Treaties()
    panel.inspect_invitation(0)
    return state, panel


def frame(actor, *clicks):
    f = replace(_frame(*clicks), target_tag=str(actor))
    f.net_client.player_id = f"p{actor}"
    f.net_client.send_action.return_value = "command-1"
    return f


@pytest.mark.parametrize("action", ["suspend", "terminate"])
def test_confirmed_administrator_commands_execute(action):
    state, panel = setup_panel()
    f = frame(1, "treaties.details.manage", f"treaties.management.{action}")
    panel.render(state, f)
    f.net_client.send_action.assert_not_called()
    f = frame(1, "treaties.management.confirm")
    panel.render(state, f)
    command = f.net_client.send_action.call_args.args[0]
    assert command.action_type == (
        "suspend_member" if action == "suspend" else "terminate_treaty"
    )
    assert command.actor_country_id == 1 and command.treaty_id == 0
    assert execute_diplomatic_action(state, command).accepted
    if action == "suspend":
        assert 1 not in state.tables["sp2_treaties"].row(0, named=True)["side_a_active"]
    else:
        assert state.tables["sp2_treaties"].is_empty()
    state.journal.command_results.append(
        {"command_id": "command-1", "status": "executed", "message": "Done"}
    )
    panel.render(state, frame(1))
    assert panel.management.message == "Done"


def test_nonadministrator_and_stale_authority_cannot_submit():
    state, panel = setup_panel(2)
    f = frame(
        2,
        "treaties.details.manage",
        "treaties.management.terminate",
        "treaties.management.confirm",
    )
    panel.render(state, f)
    f.net_client.send_action.assert_not_called()
    assert panel.management.treaty_id is None
    state, panel = setup_panel()
    panel.render(
        state, frame(1, "treaties.details.manage", "treaties.management.terminate")
    )
    state.globals["sp2_player_country_id"] = 2
    state.globals["sp2_player_id"] = "p2"
    f = frame(2, "treaties.management.confirm")
    panel.render(state, f)
    f.net_client.send_action.assert_not_called()


def test_denial_is_displayed_and_can_retry():
    state, panel = setup_panel()
    panel.render(
        state, frame(1, "treaties.details.manage", "treaties.management.terminate")
    )
    panel.render(state, frame(1, "treaties.management.confirm"))
    state.journal.command_results.append(
        {
            "command_id": "command-1",
            "status": "rejected",
            "message": "Treaty administrator required",
        }
    )
    panel.render(state, frame(1))
    assert panel.management.message == "Treaty administrator required"
    assert not panel.management.pending


def test_member_removed_before_confirmation_cannot_redirect_suspension():
    state, panel = setup_panel()
    issue = frame(1, "treaties.details.manage", "treaties.management.suspend")
    issue.ui.combo.side_effect = lambda *args, **kwargs: (True, 1)
    panel.render(state, issue)
    assert panel.management.member == 2
    assert execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            "p1", "suspend_member", 1, treaty_id=0, target_country_id=2
        ),
    ).accepted
    confirm = frame(1, "treaties.management.confirm")
    panel.render(state, confirm)
    confirm.net_client.send_action.assert_not_called()
    assert panel.management.confirming is None
