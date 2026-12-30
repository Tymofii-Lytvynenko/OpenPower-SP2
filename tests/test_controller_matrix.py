"""Check every registered objective at the queue and scheduler boundaries."""

import json
from dataclasses import asdict, replace

import pytest
from sp2.controllers import (
    OBJECTIVES,
    Controller,
    advance_controllers,
    queue_command,
    register_controller,
)
from sp2.domestic import FLAGS, RESOURCE_FLAGS, DomesticAction
from test_controller_host import scenario


def _intent(objective, operation):
    if objective.command is DomesticAction:
        switch = operation in (*FLAGS, *RESOURCE_FLAGS, "party_banned")
        party = 3 if operation == "party_banned" else None
        return DomesticAction("foreign", 2, operation, True if switch else 0.35, party)
    return objective.command("foreign", operation, 2)


@pytest.mark.parametrize("name", sorted(OBJECTIVES))
def test_controller_rechecks_every_restored_intent_before_catch_up(name):
    state = scenario()
    state.globals["sp2_player_id"] = "human"
    state.globals["sp2_player_country_id"] = 1
    state.globals["sp2_controller_countries"] = {"human": 1, "foreign": 2}
    register_controller(state, Controller("foreign", 2, name, 60, 60))
    objective = OBJECTIVES[name]
    orders = [_intent(objective, operation) for operation in objective.fields]
    assert orders
    for order in orders:
        with pytest.raises(PermissionError):
            queue_command(state, replace(order, actor_country_id=1))
        queue_command(state, order)

    state.globals = json.loads(json.dumps(state.globals, allow_nan=False))
    entry = state.globals["sp2_controllers"]["foreign"]
    expected = json.loads(json.dumps([asdict(order) for order in orders]))
    assert entry["pending"] == expected
    state.time.total_minutes = 59
    advance_controllers(state)
    assert not state.current_actions and entry["pending"] == expected
    state.time.total_minutes = 180
    grants = state.globals["sp2_controller_countries"]
    del grants["foreign"]
    advance_controllers(state)
    assert not state.current_actions and entry["pending"] == expected
    grants["foreign"] = 2

    # A stale entry anywhere in a pending batch must block the whole batch.
    for item in entry["pending"]:
        for key, bad in (("actor_country_id", 1), ("player_id", "human")):
            original = item[key]
            item[key] = bad
            with pytest.raises(PermissionError):
                advance_controllers(state)
            assert not state.current_actions and entry["config"]["decisions"] == 0
            item[key] = original
    advance_controllers(state)
    assert entry["config"]["decisions"] == 3
    assert entry["config"]["next_minute"] == 240
    assert not entry["pending"]
    assert json.loads(json.dumps([asdict(order) for order in state.current_actions])) == expected
    state.current_actions.clear()
    for minute in (180, 240):
        state.time.total_minutes = minute
        advance_controllers(state)
        assert not state.current_actions
    assert grants == {"human": 1, "foreign": 2}
