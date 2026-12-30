"""Existing co-defenders are invited to negotiate passage through normal treaty authority."""

import polars as pl
import pytest
from sp2.defense_access import review_defense_access
from sp2.systems.land_routes import can_enter_territory
from sp2.systems.sp2_diplomacy import SP2DiplomaticAction, execute_diplomatic_action
from sp2.systems.treaty_access import TREATY_MILITARY_ACCESS
from test_player_notices import notices
from test_treaty_responses import world


def _state(*, managed_guest=False):
    state = world()
    state.time.is_paused = False
    state.time.total_minutes = 1440
    state.globals.update(sp2_scheduled_countries=[(2, 1.0)], sp2_player_id="player")
    if managed_guest:
        state.globals["sp2_player_country_id"] = 3
        state.globals["sp2_controller_countries"].update(player=3, ai_fiscal_1=1)
        state.globals["sp2_controllers"]["ai_fiscal_1"] = {
            "config": {"country_id": 1, "player_id": "ai_fiscal_1", "objective": "pilot"},
        }
    t = state.tables
    t["sp2_countries"] = pl.DataFrame({
        "id": [1, 2, 3, 4], "activated": [True] * 4, "military_rank": [1, 3, 2, 4],
    })
    t["sp2_relations"] = pl.DataFrame({
        "country_a": [1, 1, 1, 2, 2, 3], "country_b": [2, 3, 4, 3, 4, 4],
        "relation": [45.0, -100.0, 0.0, -100.0, -90.0, 12.0],
    })
    t["sp2_treaties"] = t["sp2_treaties"].clear()
    t["sp2_wars"] = pl.DataFrame({
        "war_id": [7], "declared_minute": [60], "is_active": [True],
        "master_attacking": [3], "master_defending": [2], "attacking_side": [[3]], "defending_side": [[2, 1]],
        "attacker_wants_peace": [False], "defender_wants_peace": [True],
    })
    return state


def _passage(state):
    t = state.tables
    return [can_enter_territory(a, b, t["sp2_treaties"], t["sp2_wars"]) for a, b in ((1, 2), (2, 1))]


@pytest.mark.parametrize("accept", [False, True])
def test_player_invitation_is_private_and_never_accepts_itself(accept):
    state = _state()
    review_defense_access(state)
    row = state.tables["sp2_treaties"].row(0, named=True)
    assert not row["is_active"] and row["is_private"] and row["treaty_type"] == TREATY_MILITARY_ACCESS
    assert row["side_a_active"] == [2] and row["side_b_pending"] == [1]
    assert row["conditions"] == [0, 0, 0, 0, 0, 1]
    ident = row["treaty_id"]
    assert any(n.key == f"treaty.{ident}" for n in notices(state))
    assert not any(n.key == f"treaty.{ident}" for n in notices(state, "observer"))
    review_defense_access(state)
    assert state.tables["sp2_treaties"].height == 1
    assert _passage(state) == [(False, False)] * 2
    action = SP2DiplomaticAction("player", "join_treaty" if accept else "leave_treaty", 1, treaty_id=ident)
    assert execute_diplomatic_action(state, action).accepted
    assert _passage(state) == [(accept, False)] * 2
    before = state.tables["sp2_treaties"]
    review_defense_access(state)
    assert state.tables["sp2_treaties"].equals(before)
    state.update_table("sp2_wars", state.tables["sp2_wars"].with_columns(pl.lit(False).alias("is_active")))
    review_defense_access(state)
    assert not state.globals["sp2_defense_access_offers"]


@pytest.mark.parametrize("reason", [
    "paused", "disabled", "unscheduled", "future", "settled", "legacy", "unknown_rank", "tie", "weaker",
    "anarchy", "player_host", "revoked", "neutral_tie", "conflicting_tie", "allies", "already_hostile", "outside",
])
def test_no_offer_without_current_evidence_and_authority(reason):
    state = _state()
    t = state.tables
    if reason == "paused":
        state.time.is_paused = True
    elif reason == "disabled":
        state.globals["sp2_foreign_management"] = False
    elif reason == "unscheduled":
        state.globals["sp2_scheduled_countries"] = [(1, 1.0)]
    elif reason == "future":
        state.globals["sp2_scheduled_countries"] = [(2, 0.0)]
    elif reason == "settled":
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.lit(False).alias("is_active"))
    elif reason == "legacy":
        t["sp2_wars"] = t["sp2_wars"].drop("declared_minute")
    elif reason in ("unknown_rank", "tie", "weaker"):
        rank = {"unknown_rank": 0, "tie": 3, "weaker": 4}[reason]
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("military_rank", [rank, 3, 2, 1]))
    elif reason == "anarchy":
        t["sp2_countries"] = t["sp2_countries"].with_columns(pl.Series("gvt_type", [3, 1, 3, 3]))
    elif reason == "player_host":
        state.globals["sp2_player_country_id"] = 2
        state.globals["sp2_controller_countries"]["player"] = 2
    elif reason == "revoked":
        del state.globals["sp2_controller_countries"]["ai_fiscal_2"]
    elif reason == "neutral_tie":
        t["sp2_relations"] = t["sp2_relations"].with_columns(pl.lit(0.0).alias("relation"))
    elif reason == "conflicting_tie":
        t["sp2_relations"] = t["sp2_relations"].vstack(pl.DataFrame({"country_a": [2], "country_b": [1], "relation": [1.0]}))
    elif reason == "allies":
        t["sp2_treaties"] = pl.DataFrame({
            "treaty_id": [1], "treaty_type": [0], "is_active": [True],
            "side_a_active": [[1, 2]], "side_b_active": [[]],
        })
    elif reason == "already_hostile":
        war = t["sp2_wars"]
        t["sp2_wars"] = war.vstack(war.with_columns(
            pl.lit(8, dtype=pl.Int64).alias("war_id"), pl.lit(1, dtype=pl.Int64).alias("master_attacking"),
            pl.Series("attacking_side", [[1]]), pl.Series("defending_side", [[2]]),
        ))
    else:
        t["sp2_wars"] = t["sp2_wars"].with_columns(pl.Series("defending_side", [[2]]))
    before = state.create_checkpoint()
    review_defense_access(state)
    assert state.tables["sp2_treaties"].equals(before.tables["sp2_treaties"])
    assert "sp2_defense_access_offers" not in state.globals


@pytest.mark.parametrize("case", ["accept", "refuse", "third_country", "incomplete", "missing_grant"])
def test_managed_recipient_assesses_independently_or_rolls_back(case):
    state = _state(managed_guest=True)
    t = state.tables
    if case in ("refuse", "third_country"):
        relation = [5.0, -100.0, 0.0, -100.0, -90.0, 12.0] if case == "refuse" else [
            45.0, -100.0, 45.0, -100.0, -90.0, 12.0,
        ]
        t["sp2_relations"] = t["sp2_relations"].with_columns(pl.Series("relation", relation))
    elif case == "incomplete":
        t["sp2_relations"] = t["sp2_relations"].filter(pl.col("country_b") != 4)
    elif case == "missing_grant":
        del state.globals["sp2_controller_countries"]["ai_fiscal_1"]
    before = state.create_checkpoint()
    review_defense_access(state)
    assert _passage(state) == [(case == "accept", False)] * 2
    if case in ("incomplete", "missing_grant"):
        assert state.tables["sp2_treaties"].equals(before.tables["sp2_treaties"])
        assert state._table_revisions == before.table_revisions
        assert "sp2_defense_access_offers" not in state.globals
    else:
        assert state.globals["sp2_defense_access_offers"] == {"7": [1]}
    assert "sp2_response_history" not in state.tables


@pytest.mark.parametrize("status", ["active", "pending", "suspended"])
def test_existing_passage_in_reverse_order_does_not_prompt_again(status):
    state = _state()
    state.tables["sp2_treaties"] = pl.DataFrame({
        "treaty_id": [1], "treaty_type": [TREATY_MILITARY_ACCESS], "is_active": [status == "active"],
        "side_a_active": [[1]], "side_b_active": [[2] if status == "active" else []],
        "side_b_pending": [[2] if status == "pending" else []],
        "side_b_suspended": [[2] if status == "suspended" else []],
    })
    before = state.tables["sp2_treaties"]
    review_defense_access(state)
    assert state.tables["sp2_treaties"] is before
    assert "sp2_defense_access_offers" not in state.globals
