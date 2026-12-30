import polars as pl
import pytest
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.treaty_responses import review_treaty_invitations
from src.shared.state import GameState


def world():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame({"id": [1, 2], "activated": [True, True]}),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [30.0]}
            ),
        }
    )
    state.globals.update(
        {
            "sp2_foreign_management": True,
            "sp2_player_country_id": 1,
            "sp2_controller_countries": {"player": 1, "ai_fiscal_2": 2},
            "sp2_controllers": {
                "ai_fiscal_2": {
                    "config": {
                        "player_id": "ai_fiscal_2",
                        "country_id": 2,
                        "objective": "pilot",
                    }
                }
            },
        }
    )
    result = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            player_id="player",
            action_type="create_treaty",
            actor_country_id=1,
            target_country_id=2,
        ),
    )
    assert result.accepted
    state.globals["sp2_player_proposals"] = [result.treaty_id]
    return state


def test_player_peaceful_invitation_is_accepted_once():
    state = world()
    review_treaty_invitations(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_b_active"] == [2]
    assert row["side_b_pending"] == []
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)


@pytest.mark.parametrize(
    "guard",
    [
        "off",
        "provenance",
        "grant",
        "principal",
        "objective",
        "inactive",
        "human",
        "foreign_creator",
        "no_relations",
    ],
)
def test_guarded_invitation_is_unchanged(guard):
    state = world()
    if guard == "off":
        state.globals["sp2_foreign_management"] = False
    if guard == "no_relations":
        del state.tables["sp2_relations"]
    if guard == "provenance":
        state.globals["sp2_player_proposals"] = []
    if guard == "grant":
        state.globals["sp2_controller_countries"].pop("ai_fiscal_2")
    if guard == "principal":
        state.globals["sp2_controllers"]["ai_fiscal_2"]["config"]["player_id"] = "other"
    if guard == "objective":
        state.globals["sp2_controllers"]["ai_fiscal_2"]["config"]["objective"] = (
            "treaties"
        )
    if guard == "inactive":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(False).alias("activated")
        )
    if guard == "human":
        state.globals["sp2_player_country_id"] = 2
    if guard == "foreign_creator":
        state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
            pl.lit([2]).alias("side_a_originals")
        )
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)


def test_hostility_declines_invitation():
    state = world()
    state.tables["sp2_wars"] = pl.DataFrame(
        {"is_active": [True], "attacking_side": [[1]], "defending_side": [[2]]}
    )
    review_treaty_invitations(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert row["side_b_pending"] == []
    assert row["side_b_active"] == []


def test_unmet_explicit_eligibility_never_auto_consents():
    state = world()
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit([1]).alias("eligible_countries")
    )
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)


def test_disallowed_treaty_is_untouched():
    state = world()
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit(999).alias("treaty_type")
    )
    before = state.tables["sp2_treaties"]
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)


def test_terminated_proposal_cannot_authorize_an_unrelated_reused_id():
    state = world()
    identifier = state.globals["sp2_player_proposals"][0]
    result = execute_diplomatic_action(
        state,
        SP2DiplomaticAction(
            player_id="player",
            action_type="terminate_treaty",
            actor_country_id=1,
            treaty_id=identifier,
        ),
    )
    assert result.accepted and not state.globals["sp2_player_proposals"]
