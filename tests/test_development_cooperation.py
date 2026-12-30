"""Authority, bounded invitations and deterministic review scheduling."""

import polars as pl
import pytest
from sp2 import development_cooperation as cooperation
from sp2.country_management import (
    DEVELOPMENT_INTERVAL,
    ManageForeignCountries,
    configure,
    validate_management,
)
from sp2.development_cooperation import review_development
from sp2.domestic import RATIO_EXPENSE_COLUMNS
from sp2.politics_ui_diplomacy import Treaties
from sp2.systems.sp2_budget_system import EXPENSE_COLUMNS, REVENUE_COLUMNS
from sp2.systems.sp2_diplomacy import (
    SP2DiplomaticAction,
    SP2DiplomaticActionResult,
    execute_diplomatic_action,
)
from sp2.treaty_finance import annual_transfers
from src.shared.state import GameState
from test_politics_panels import _frame


def world(*, human=1, hdi=(0.8, 0.4, 0.5), relations=(30.0, 30.0)):
    state = GameState(tables={
        "sp2_countries": pl.DataFrame({
            "id": [1, 2, 3], "activated": [True] * 3, "gvt_type": [9] * 3,
            "human_development": list(hdi), "gvt_stability": [0.8] * 3,
            **{key: [0.0] * 3 for key in (*EXPENSE_COLUMNS, *REVENUE_COLUMNS, *RATIO_EXPENSE_COLUMNS)},
            "available_money": [100.0] * 3, "budget_revenue_tax": [100e6] * 3,
            "economic_strength": [1.0] * 3,
        }),
        "sp2_relations": pl.DataFrame({
            "country_a": [1, 3], "country_b": [2, 1], "relation": list(relations),
        }),
        "sp2_treaties": pl.DataFrame(schema={
            "treaty_id": pl.Int64, "treaty_type": pl.Int64, "is_active": pl.Boolean,
            "side_a_active": pl.List(pl.Int64), "side_b_active": pl.List(pl.Int64),
            "country_costs": pl.List(pl.Float64), "cost_country_ids": pl.List(pl.Int64),
        }),
    })
    state.globals.update(
        sp2_player_country_id=human, sp2_player_id="owner",
        sp2_controller_countries={"owner": human}, sp2_controllers={},
    )
    state.time.is_paused = True
    assert configure(state, ManageForeignCountries("owner", True)).accepted
    state.time.is_paused = False
    return state


def test_pending_blocks_competing_offer_and_refusal_survives_next_review():
    state = world()
    review_development(state)
    offer = state.tables["sp2_treaties"].row(0, named=True)
    assert offer["side_a_active"] == [2] and offer["side_a_pending"] == [1]
    assert not offer["is_active"] and not offer["side_b_pending"]
    assert "sp2_player_proposals" not in state.globals
    state.time.total_minutes += DEVELOPMENT_INTERVAL
    review_development(state)
    assert state.tables["sp2_treaties"].height == 1
    assert execute_diplomatic_action(state, SP2DiplomaticAction("owner", "leave_treaty", 1, treaty_id=0)).accepted
    review_development(state)
    assert state.tables["sp2_treaties"].height == 1
    state.time.total_minutes += DEVELOPMENT_INTERVAL
    review_development(state)
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[2], [3]]
    assert state.tables["sp2_treaties"]["side_a_pending"].to_list() == [[], [1]]


@pytest.mark.parametrize("issue", [
    "paused", "off", "legacy", "grant", "owner", "war", "missing", "unstable", "anarchy", "emergency",
])
def test_ineligible_parties_never_commit_an_offer(issue):
    state = world(relations=(31.0, 20.0))
    if issue == "paused":
        state.time.is_paused = True
    elif issue == "off":
        state.globals["sp2_foreign_management"] = False
    elif issue == "legacy":
        del state.globals["sp2_next_development_review"]
    elif issue == "grant":
        state.globals["sp2_controller_countries"]["ai_fiscal_2"] = 1
    elif issue == "owner":
        state.globals["sp2_controller_countries"]["owner"] = 2
    elif issue == "war":
        state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    elif issue == "missing":
        state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(pl.lit(float("nan")).alias("relation"))
    else:
        field, value = {"unstable": ("gvt_stability", 0.0), "anarchy": ("gvt_type", 1),
                        "emergency": ("available_money", -3e9)}[issue]
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(pl.lit(value).alias(field))
    review_development(state)
    assert state.tables["sp2_treaties"].is_empty()


def test_partner_consent_uses_own_principal_and_zero_is_an_observation(monkeypatch):
    state = world(human=3, hdi=(0.4, 0.0, 0.2), relations=(30.0, 5.0))
    calls = []

    def record(game, action):
        calls.append((action.player_id, action.action_type, action.actor_country_id))
        return execute_diplomatic_action(game, action)

    monkeypatch.setattr(cooperation, "execute_diplomatic_action", record)
    review_development(state)
    assert calls == [("ai_fiscal_2", "create_treaty", 2), ("ai_fiscal_1", "join_treaty", 1)]
    assert state.tables["sp2_treaties"]["side_a_active"].to_list() == [[2, 1]]
    assert not state.globals.get("sp2_player_proposals")
    state.time.total_minutes += DEVELOPMENT_INTERVAL
    review_development(state)
    assert state.tables["sp2_treaties"].height == 1


def test_failed_counterparty_command_rolls_back_the_proposal(monkeypatch):
    state = world(human=3, relations=(30.0, 10.0))
    before = state.tables["sp2_treaties"].clone()
    revisions = state._table_revisions.copy()
    calls = []

    def fail(game, action):
        calls.append(action.action_type)
        if action.action_type == "join_treaty":
            return SP2DiplomaticActionResult(False, "declined by host")
        return execute_diplomatic_action(game, action)

    monkeypatch.setattr(cooperation, "execute_diplomatic_action", fail)
    review_development(state)
    assert calls == ["create_treaty", "join_treaty"]
    assert state.tables["sp2_treaties"].equals(before)
    assert state._table_revisions == revisions
    assert state.globals["sp2_next_development_review"] == DEVELOPMENT_INTERVAL


def test_toggle_does_not_restart_cooldown_and_corrupt_due_is_rejected():
    state = world()
    review_development(state)
    state.time.is_paused = True
    for enabled in (False, True):
        assert configure(state, ManageForeignCountries("owner", enabled)).accepted
        validate_management(state)
        assert state.globals["sp2_next_development_review"] == DEVELOPMENT_INTERVAL
    for due in (True, -1, 0.5, DEVELOPMENT_INTERVAL + 1):
        state.globals["sp2_next_development_review"] = due
        with pytest.raises(ValueError, match="development review"):
            validate_management(state)


@pytest.mark.parametrize(("human", "incomes", "count"), [
    (1, [0.0, 60e6, 0.0], 1),
    (1, [100e6, 60e6 - 1, 0.0], 0),
    (3, [60e6 - 1, 100e6, 0.0], 0),
    (3, [60e6, 100e6, 0.0], 1),
])
def test_fees_are_checked_for_each_ai_before_pairing(human, incomes, count):
    state = world(human=human, relations=(30.0, 0.0))
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("budget_revenue_tax", incomes)
    )
    review_development(state)
    assert state.tables["sp2_treaties"].height == count


def test_human_sees_exact_prospective_share_before_consent():
    state = world(relations=(30.0, 0.0))
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("economic_strength", [3.0, 1.0, 1.0]),
        pl.Series("budget_revenue_tax", [0.0, 30e6, 0.0]),
    )
    review_development(state)
    frame = _frame()
    frame.net_client.player_id = "owner"
    details = Treaties()
    details.inspect_invitation(0)
    details.render(state, frame)
    frame.ui.slots.return_value.text.assert_any_call(
        "frmMain/frmDescription/txtDetail", "Your estimated dues $90.0M/year",
        test_id="treaties.details.description",
    )

    def fees():
        return annual_transfers(
            state.tables["sp2_countries"], state.tables["sp2_treaties"], [0.0] * 3
        )["budget_expense_diplomacy"].to_list()

    assert fees() == [0.0] * 3
    assert execute_diplomatic_action(state, SP2DiplomaticAction("owner", "join_treaty", 1, treaty_id=0)).accepted
    assert fees() == [90e6, 30e6, 0.0]
