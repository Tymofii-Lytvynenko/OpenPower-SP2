"""Consent, eligibility and reciprocal movement for a military access agreement."""

import polars as pl
import pytest
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.treaty_responses import review_treaty_invitations
from test_globe_diplomacy import setup_menu
from test_politics_panels import _frame
from test_treaty_responses import world


def test_hostility_overrides_access_and_a_partial_agreement_never_grants_it():
    state, _ = _access()
    review_treaty_invitations(state)
    treaties = state.tables["sp2_treaties"].tail(1)
    wars = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    for a, b in ((1, 2), (2, 1)):
        assert can_enter_territory(a, b, treaties, wars) == (True, True)
        for invalid in (
            treaties.with_columns(pl.lit(False).alias("is_active")),
            treaties.with_columns(pl.lit([2, 3]).alias("side_a_active")),
            treaties.with_columns(pl.lit([]).alias("side_b_active")),
        ):
            assert can_enter_territory(a, b, invalid, None) == (False, False)


def _access(request=True, relation=40.0, affinity=0.0, attitude=0.0):
    state = world()
    state.tables["sp2_countries"] = pl.DataFrame(
        {"id": [1, 2, 3], "activated": [True] * 3}
    )
    state.tables["sp2_relations"] = pl.DataFrame(
        {
            "country_a": [1, 2, 1],
            "country_b": [2, 3, 3],
            "relation": [relation, affinity, attitude],
        }
    )
    state.globals["sp2_controller_countries"]["third"] = 3
    action = SP2DiplomaticAction(
        "player",
        "create_treaty",
        1,
        treaty_type=2,
        side="B" if request else "A",
        side_a_invitees=(2,) if request else (),
        target_country_id=0 if request else 2,
        is_private=False,
    )
    result = execute_diplomatic_action(state, action)
    assert result.accepted
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state, result.treaty_id


@pytest.mark.parametrize("request_access", [True, False])
def test_bilateral_access_requires_consent_and_ends_on_withdrawal(request_access):
    state, ident = _access(request_access)

    def check(expected):
        treaties = state.tables["sp2_treaties"]
        for a, b in ((1, 2), (2, 1)):
            assert can_enter_territory(a, b, treaties, None) == (expected, False)
            assert can_enter_territory(3, b, treaties, None) == (False, False)

    check(False)
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    check(True)
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["accept"]
    for side in ("A", "B"):
        join = SP2DiplomaticAction(
            "third", "join_treaty", 3, treaty_id=ident, side=side
        )
        assert not execute_diplomatic_action(state, join).accepted
    reverse = SP2DiplomaticAction(
        "player", "create_treaty", 1, treaty_type=2, target_country_id=2
    )
    assert not execute_diplomatic_action(state, reverse).accepted
    leave = SP2DiplomaticAction("player", "leave_treaty", 1, treaty_id=ident)
    assert execute_diplomatic_action(state, leave).accepted
    check(False)


@pytest.mark.parametrize(
    ("relation", "affinity", "attitude", "outcome"),
    [
        (39.9, 0.0, 0.0, "reject"),
        (40.0, 41.0, -80.1, "reject"),
        (40.0, 40.0, -99.0, "accept"),
        (40.0, 41.0, -80.0, "accept"),
        (40.0, 41.0, None, None),
        (None, 0.0, 0.0, None),
    ],
)
def test_friend_veto_and_missing_observations(relation, affinity, attitude, outcome):
    state, _ = _access(True, relation, affinity, attitude)
    review_treaty_invitations(state)
    if outcome:
        assert state.tables["sp2_response_history"]["outcome"].to_list() == [outcome]
    else:
        assert "sp2_response_history" not in state.tables
        assert state.tables["sp2_treaties"].row(-1, named=True)["side_a_pending"] == [2]


def test_access_pressure_uses_invitees_unit_value_and_cannot_override_war():
    for hostile in (False, True):
        state, ident = _access(relation=10.0)
        sponsor = SP2DiplomaticAction("third", "sponsor_treaty", 3, treaty_id=ident)
        assert execute_diplomatic_action(state, sponsor).accepted
        state.tables["sp2_units"] = pl.DataFrame(
            {"owner_id": [2, 3], "design_id": [1, 1], "qty": [1, 2]}
        )
        state.tables["sp2_unit_designs"] = pl.DataFrame(
            {"design_id": [1], "cost": [100.0]}
        )
        if hostile:
            state.tables["sp2_wars"] = pl.DataFrame(
                {"attacking_side": [[1]], "defending_side": [[2]]}
            )
        review_treaty_invitations(state)
        assert state.tables["sp2_response_history"]["outcome"].item() == (
            "reject" if hostile else "accept"
        )


@pytest.mark.parametrize("guard", ["management", "grant", "provenance", "player"])
def test_unauthorized_response_remains_pending(guard):
    state, _ = _access()
    if guard == "management":
        state.globals["sp2_foreign_management"] = False
    elif guard == "grant":
        del state.globals["sp2_controller_countries"]["ai_fiscal_2"]
    elif guard == "provenance":
        state.globals["sp2_player_proposals"] = []
    else:
        state.globals["sp2_player_country_id"] = 2
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)
    assert "sp2_response_history" not in state.tables


@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"side_a_invitees": (2,)},
        {"side": "B", "target_country_id": 2},
        {"side": "B", "side_a_invitees": (2, 3)},
        {"side_b_invitees": (2, 3)},
    ],
)
def test_one_member_per_side_even_for_direct_commands(kwargs):
    state, _ = _access()
    before = state.tables["sp2_treaties"]
    action = SP2DiplomaticAction("player", "create_treaty", 1, treaty_type=2, **kwargs)
    assert not execute_diplomatic_action(state, action).accepted
    assert state.tables["sp2_treaties"].equals(before)


@pytest.mark.parametrize("reason", ["granted", "hostile"])
def test_context_hides_access_if_already_in_force_or_hostile(reason):
    state, frame = setup_menu("map.treaty.2")
    if reason == "granted":
        granted, _ = _access()
        review_treaty_invitations(granted)
        state.tables["sp2_treaties"] = granted.tables["sp2_treaties"]
    else:
        state.tables["sp2_wars"] = pl.DataFrame(
            {"attacking_side": [[1]], "defending_side": [[2]]}
        )
    diplomacy_menu(state, frame, 2, Relations(), Proposal())
    assert "map.treaty.2" not in dict(frame.ui.submenu.call_args.args[1])
    frame.open_panel.assert_not_called()


def test_editing_quick_request_preserves_the_player_and_restricts_guest_slot():
    state, frame = setup_menu("map.treaty.2")
    state.globals["sp2_country_labels"] = {"1": "Albania (ALB)"}
    proposal = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    assert proposal.name == "Military trespassing right - ALB"
    proposal.render(state, _frame("treaty.proposal.edit_participants"))
    proposal.render(
        state, _frame("treaty.participants.side_a.2", "treaty.participants.move_a_to_b")
    )
    assert proposal.editor.side_a == [2] and proposal.editor.side_b == []
    proposal.render(
        state, _frame("treaty.participants.side_a.2", "treaty.participants.remove_a")
    )
    apply = _frame("treaty.participants.apply")
    proposal.render(state, apply)
    assert proposal.editor is None and proposal.side_a == ()
    apply.net_client.send_action.assert_not_called()
    submit = _frame("treaty.proposal.submit")
    proposal.render(state, submit)
    submit.net_client.send_action.assert_not_called()
    proposal.render(state, _frame("treaty.proposal.edit_participants"))
    proposal.render(
        state, _frame("treaty.participants.available.2", "treaty.participants.add_a")
    )
    proposal.render(state, _frame("treaty.participants.apply"))
    assert proposal.editor is None and proposal.side_a == (2,) and proposal.sponsor_on_b
    proposal._set_type(state, 1, 6)
    assert not proposal.sponsor_on_b and proposal.side_a == ()
