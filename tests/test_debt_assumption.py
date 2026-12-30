"""Consent, single posting and replay for the globe's inverted debt offer."""

from pathlib import Path

import polars as pl
import pytest
from sp2.diplomatic_pilot import DiplomaticContext
from sp2.politics_ui_diplomacy import Proposal, Relations, diplomacy_menu
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.treasury import DEBT_INTEREST_RATE, annual_interest
from sp2.treaty_responses import _debt_response, review_treaty_invitations
from src.server.io.data_load_manager import DataLoader
from src.server.io.save_writer import SaveWriter
from src.shared.config import GameConfig
from src.shared.state import GameState
from test_globe_diplomacy import setup_menu
from test_politics_panels import _edit_proposal, _frame
from test_treaty_responses import world


def order(state, actor, action="join_treaty", ident=0, **options):
    return execute_diplomatic_action(state, SP2DiplomaticAction(
        player_id="player", actor_country_id=actor, action_type=action, treaty_id=ident,
        treaty_type=9, **options,
    ))


def pending():
    state = GameState(tables={
        "sp2_countries": pl.DataFrame({
            "id": [1, 2, 3, 4, 5], "activated": [True] * 5,
            "available_money": [5.0, -8.0, -20.0, 10.0, -60.0],
            "economic_strength": [1.0, 3.0, 2.0, 4.0, 6.0],
        }),
        "sp2_relations": pl.DataFrame({
            "country_a": [1, 1, 3, 2, 4], "country_b": [3, 5, 2, 5, 1],
            "relation": [99.0, 0.0, -100.0, 80.0, 50.0],
        }),
    })
    result = order(state, 1, "create_treaty", target_country_id=3,
                   side_a_invitees=(2,), side_b_invitees=(5, 4))
    assert result.accepted and result.treaty_id == 0
    for actor in (4, 2, 5):
        assert order(state, actor).accepted
        assert not state.tables["sp2_treaties"]["is_active"][0]
        assert state.tables["sp2_countries"]["available_money"][0] == 5
    return state


def test_checkpoint_before_and_after_payment(tmp_path):
    config = GameConfig(
        tmp_path, module_dirs=[Path(__file__).resolve().parents[1] / "modules"],
        requested_mods=["sp2"], profile="debt",
        user_data_dir=tmp_path / "user", cache_dir=tmp_path / "cache",
    )
    state = pending()
    assert SaveWriter(config).save_game(state, "offered")
    restored = DataLoader(config).load_save("offered")
    for branch in (state, restored):
        assert order(branch, 3).accepted
        assert branch.tables["sp2_treaties"].is_empty()
        countries = branch.tables["sp2_countries"]
        assert countries["available_money"].to_list() == [-15, -68, 0, 10, 0]
        assert countries.select(annual_interest("available_money")).to_series().to_list() == [
            15 * DEBT_INTEREST_RATE, 68 * DEBT_INTEREST_RATE, 0, 0, 0,
        ]
        assert branch.tables["sp2_relations"]["relation"].to_list() == [100, 10, -90, 90, 50]
    assert all(table.equals(restored.tables[key]) for key, table in state.tables.items())
    assert SaveWriter(config).save_game(restored, "paid")
    paid = DataLoader(config).load_save("paid")
    result = order(paid, 4, "create_treaty", target_country_id=1, side_b_invitees=(2,))
    assert result.accepted and result.treaty_id > 0
    assert not order(paid, 2, ident=0).accepted
    assert paid.tables["sp2_countries"].equals(state.tables["sp2_countries"])


@pytest.mark.parametrize("actor", [1, 2, 3])
def test_withdrawal_cancels_whole_deal(actor):
    state = pending()
    original = dict(state.tables)
    assert order(state, actor, "leave_treaty").accepted
    assert state.tables["sp2_treaties"].is_empty()
    assert not order(state, 3).accepted
    for key in ("sp2_countries", "sp2_relations"):
        assert state.tables[key].equals(original[key])


@pytest.mark.parametrize("issue", ["missing", "duplicate", "nan", "inactive", "forged"])
def test_bad_final_state_rolls_back(issue):
    state = pending()
    pairs = state.tables["sp2_relations"]
    if issue == "missing":
        state.tables["sp2_relations"] = pairs.slice(1)
    if issue == "duplicate":
        state.tables["sp2_relations"] = pl.concat([pairs.head(1), pairs.head(1), pairs.slice(2)])
    if issue == "nan":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(float("nan")).alias("economic_strength")
        )
    if issue == "inactive":
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            (pl.col("id") != 2).alias("activated")
        )
    if issue == "forged":
        state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
            pl.lit([1]).alias("side_a_originals")
        )
    before = dict(state.tables)
    assert not order(state, 3).accepted
    assert all(state.tables[key].equals(table) for key, table in before.items())


def test_zero_strength_only_affects_relations():
    state = pending()
    countries = state.tables["sp2_countries"].with_columns(pl.lit(0.0).alias("economic_strength"))
    state.tables["sp2_countries"] = countries
    assert order(state, 3).accepted
    assert state.tables["sp2_countries"].equals(countries)
    assert state.tables["sp2_relations"]["relation"].to_list() == [100, 10, -90, 90, 50]


@pytest.mark.parametrize("relation,accept", [(-80.0, True), (-80.01, False)])
def test_managed_recipient_consent(relation, accept):
    state = world()
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].clear()
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(relation).alias("relation")
    )
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("monetary_supply_amount", [1.0, -7.0]), pl.lit(1.0).alias("economic_strength")
    )
    assert order(state, 1, "create_treaty", target_country_id=2).accepted
    state.globals["sp2_foreign_management"] = False
    review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].height == 1
    state.globals["sp2_foreign_management"] = True
    review_treaty_invitations(state)
    review_treaty_invitations(state)
    assert not state.globals["sp2_player_proposals"]
    assert state.tables["sp2_treaties"].is_empty()
    assert state.tables["sp2_response_history"]["outcome"].to_list() == ["accept" if accept else "reject"]
    expected = [-6, 0] if accept else [1, -7]
    assert state.tables["sp2_countries"]["monetary_supply_amount"].to_list() == expected


def test_inverted_quick_offer_shows_player_charge_and_waits_for_confirmation():
    state, frame = setup_menu("map.treaty.9")
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("available_money", [-5.0, -3000.0]), pl.lit(1.0).alias("economic_strength")
    )
    proposal = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    assert proposal.kind == 9 and proposal.side_b == (2,) and not proposal.sponsor_on_b
    frame.net_client.send_action.assert_not_called()
    confirm = _frame("treaty.proposal.submit")
    assert proposal.render(state, confirm)
    confirm.ui.slots.return_value.text.assert_any_call(
        "frmMain/frmDescription/txtDetail", "Your share now $3.0K", test_id="treaty.proposal.result"
    )
    action = confirm.net_client.send_action.call_args.args[0]
    assert action.target_country_id == 2 and action.side == "A" and action.is_private
    assert execute_diplomatic_action(state, action).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [-5, -3000]


def test_new_treaty_same_sides_and_no_unsigned_debit():
    state, _ = setup_menu("")
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("available_money", [0.0, -30.0]), pl.lit(1.0).alias("economic_strength")
    )
    proposal = Proposal()
    _edit_proposal(state, proposal, "Assume foreign debt")
    proposal.render(state, _frame("treaty.participants.available.2", "treaty.participants.add_b"))
    proposal.render(state, _frame("treaty.participants.apply"))
    submit = _frame("treaty.proposal.submit")
    proposal.render(state, submit)
    action = submit.net_client.send_action.call_args.args[0]
    assert action.treaty_type == 9 and action.side == "A" and action.target_country_id == 2
    assert execute_diplomatic_action(state, action).accepted
    assert not execute_diplomatic_action(state, action).accepted
    assert not execute_diplomatic_action(state, SP2DiplomaticAction("p", "join_treaty", 2)).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [0, -30]


def test_request_relief_never_debits_foreign_country_without_consent():
    state, frame = setup_menu("map.treaty.9.request")
    state.globals["sp2_country_labels"] = {"1": "Albania (ALB)", "2": "United Kingdom (GBR)"}
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.Series("available_money", [-400.0, -10.0]), pl.lit(1.0).alias("economic_strength")
    )
    proposal = Proposal()
    diplomacy_menu(state, frame, 2, Relations(), proposal)
    assert proposal.sponsor_on_b and proposal.side_a == (2,) and not proposal.side_b
    proposal.render(state, _frame("treaty.proposal.edit_participants"))
    proposal.render(state, _frame("treaty.participants.apply"))
    submit = _frame("treaty.proposal.submit")
    proposal.render(state, submit)
    submit.ui.slots.return_value.text.assert_any_call(
        "frmMain/frmDescription/txtDetail", "Your debt now $400", test_id="treaty.proposal.result"
    )
    lists = submit.ui.row_list.call_args_list
    assert len(lists) == 2
    for request, side, code in zip(lists, "AB", ("GBR", "ALB"), strict=True):
        anchor, layout, _, draw = request.args
        assert anchor.endswith("/lstCountries" + side)
        assert layout.name == "lstCountryFlagCodeStatusItem"
        draw(0, submit.ui.slots.return_value)
        assert submit.ui.slots.return_value.text_at.call_args.args == ("txtCode", code)
    assert [c.args[1] for c in submit.ui.image_at.call_args_list] == ["2", "1"]
    action = submit.net_client.send_action.call_args.args[0]
    assert action.side == "B" and action.side_a_invitees == (2,) and not action.target_country_id
    result = execute_diplomatic_action(state, action)
    assert result.accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [-400, -10]
    assert execute_diplomatic_action(
        state, SP2DiplomaticAction("ai", "join_treaty", 2, treaty_id=result.treaty_id)
    ).accepted
    assert state.tables["sp2_countries"]["available_money"].to_list() == [0, -410]


@pytest.mark.parametrize("rank,relation,cost,accept", [
    (3, 80, 10, True), (1, 80, 9, False), (3, 79.99, 9, False), (3, 80, 11, False),
])
def test_invited_payer_ranking_affinity_and_budget(rank, relation, cost, accept):
    context = DiplomaticContext(
        2, {"economic_rank": 2}, {3: relation}, 0, (), frozenset(), (1, 2, 3),
        partner_rows={3: {"economic_rank": rank}},
    )
    row = {"side_a_originals": [1, 2], "side_b_originals": [3]}
    decision = _debt_response(context, row, {2: (10, cost)}, None)
    assert decision == ("join_treaty" if accept else "leave_treaty")
