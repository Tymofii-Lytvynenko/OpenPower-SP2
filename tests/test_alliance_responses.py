"""One-sided invitations, current diplomatic observations and explicit consent."""

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    active_allies,
    execute_diplomatic_action,
)
from sp2.treaty_responses import review_treaty_invitations
from test_globe_diplomacy import setup_menu
from test_treaty_responses import world

TERMS = (0, 0, 0, 0, 0, 1)


def _proposal(state, **kwargs):
    return execute_diplomatic_action(
        state,
        SP2DiplomaticAction("player", "create_treaty", 1, treaty_type=0, **kwargs),
    )


def _invite(score=60.0, *, third=False):
    state = world()
    state.tables["sp2_countries"] = pl.DataFrame(
        {"id": [1, 2, 3], "activated": [True] * 3}
    )
    state.globals["sp2_controller_countries"]["third"] = 3
    state.tables["sp2_relations"] = pl.DataFrame(
        {"country_a": [1, 2], "country_b": [2, 3], "relation": [score, 59.0]}
    )
    result = _proposal(
        state, side_a_invitees=(2, 3) if third else (2,), conditions=TERMS
    )
    assert result.accepted
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state, result.treaty_id


@pytest.mark.parametrize(
    "options",
    [
        {"side_a_invitees": (2,)},
        {"conditions": TERMS},
        {"conditions": TERMS, "target_country_id": 2},
        {"conditions": TERMS, "side_a_invitees": (2,), "side": "B"},
    ],
)
def test_transport_cannot_bypass_the_original_alliance_conditions(options):
    state = world()
    before = state.tables["sp2_treaties"]
    assert not _proposal(state, **options).accepted
    assert state.tables["sp2_treaties"].equals(before)


@pytest.mark.parametrize(
    "score,third,expected",
    [(59.99, False, "reject"), (60.0, False, "accept"), (91.0, True, "reject")],
)
def test_alliance_requires_every_partner_to_meet_the_threshold(score, third, expected):
    state, ident = _invite(score, third=third)
    assert not active_allies(state.tables["sp2_treaties"], 1)
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == [expected]
    assert active_allies(state.tables["sp2_treaties"], 1) == (
        {2} if expected == "accept" else set()
    )
    if expected == "accept":
        join = SP2DiplomaticAction("third", "join_treaty", 3, treaty_id=ident, side="B")
        assert not execute_diplomatic_action(state, join).accepted


@pytest.mark.parametrize("reason", ["missing", "human", "off", "imported", "grant"])
def test_no_inferred_consent(reason):
    state, _ = _invite()
    if reason == "missing":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].clear()
    if reason == "human":
        state.globals["sp2_player_country_id"] = 2
    if reason == "off":
        state.globals["sp2_foreign_management"] = False
    if reason == "imported":
        state.globals["sp2_player_proposals"] = []
    if reason == "grant":
        del state.globals["sp2_controller_countries"]["ai_fiscal_2"]
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)
    assert "sp2_response_history" not in state.tables


def test_pressure_can_lower_the_alliance_threshold_by_forty():
    state, ident = _invite(20.0)
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("third", "sponsor_treaty", 3, treaty_id=ident)
    ).accepted
    state.tables["sp2_units"] = pl.DataFrame(
        {"owner_id": [2, 3], "design_id": [1, 1], "qty": [1, 2]}
    )
    state.tables["sp2_unit_designs"] = pl.DataFrame({"design_id": [1], "cost": [5.0]})
    review_treaty_invitations(state)
    assert state.tables["sp2_response_history"]["outcome"].item() == "accept"


@pytest.mark.parametrize("reason", ["allied", "war"])
def test_no_quick_alliance_for_allies_or_opponents(reason):
    state, frame = setup_menu("map.treaty.0")
    if reason == "allied":
        accepted, _ = _invite()
        review_treaty_invitations(accepted)
        state.tables["sp2_treaties"] = accepted.tables["sp2_treaties"]
    else:
        state.tables["sp2_wars"] = pl.DataFrame(
            {"attacking_side": [[1]], "defending_side": [[2]]}
        )
    diplomacy_menu(state, frame, 2, Relations(), Proposal())
    assert "map.treaty.0" not in dict(frame.ui.submenu.call_args.args[1])
    frame.open_panel.assert_not_called()
