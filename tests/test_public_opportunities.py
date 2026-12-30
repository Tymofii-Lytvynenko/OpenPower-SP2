"""Player-initiated public membership from private Mail."""

from types import SimpleNamespace

import polars as pl
import pytest
from sp2.budget_panel import compact_amount
from sp2.politics_ui_diplomacy import Treaties
from sp2.service_records import _notices
from sp2.systems.sp2_diplomacy import (
    TREATY_ECONOMIC_PARTNERSHIP,
    SP2DiplomaticAction,
    execute_diplomatic_action,
)
from sp2.treaty_finance import treaty_dues
from test_open_membership import public_world
from test_player_notices import notices
from test_politics_panels import _frame


def opportunities(state):
    return [item for item in notices(state, "owner") if item.key.startswith("public.")]


def test_real_join_matches_quote_and_retires_the_suggestion():
    state = public_world(human=2, relation=40.0, name="Neighbours")
    before = state.create_checkpoint()
    (item,) = opportunities(state)
    assert item.key == "public.6" and item.treaty_id == 6
    assert "Neighbours" in item.message
    assert not notices(state, "observer")
    frame = SimpleNamespace(net_client=SimpleNamespace(player_id="owner"))
    assert not _notices(state, frame, feed=True)
    details = Treaties()
    details.inspect_invitation(6)
    panel_frame = _frame()
    panel_frame.net_client.player_id = "owner"
    details.render(state, panel_frame)
    panel_frame.ui.slots.return_value.text.assert_any_call(
        "frmMain/frmDescription/txtDetail", "Your estimated dues $43.3M/year",
        test_id="treaties.details.description",
    )
    assert before.globals == state.globals
    assert all(table.equals(state.tables[key]) for key, table in before.tables.items())
    result = execute_diplomatic_action(
        state, SP2DiplomaticAction("owner", "join_treaty", 2, treaty_id=6)
    )
    assert result.accepted and not opportunities(state)
    treaty = state.tables["sp2_treaties"].row(0, named=True)
    actual = treaty_dues(treaty, {1: 1.0, 2: 1.0, 3: 1.0})
    assert f"{compact_amount(actual[2])}/year" in item.message


@pytest.mark.parametrize(
    "changes",
    [
        {"is_private": True},
        {"is_active": False},
        {"side_a_pending": [2]},
        {"side_a_originals": [1, 2, 3]},
        {"side_a_suspended": [2]},
        {"eligible_countries": [1, 3]},
        {"pressure_members": [2]},
    ],
)
def test_not_an_open_opportunity(changes):
    state = public_world(human=2, relation=40.0, **changes)
    assert not opportunities(state)
    if "side_a_pending" in changes:
        assert [n.key for n in notices(state, "owner")] == ["treaty.6"]


def test_checks_current_relations_hostilities_and_opt_in():
    state = public_world(human=2, relation=40.0)
    ties = state.tables["sp2_relations"]
    state.tables["sp2_relations"] = ties.head(1)
    assert not opportunities(state)
    state.tables["sp2_relations"] = ties.with_columns(pl.lit(-1.0).alias("relation"))
    assert not opportunities(state)
    state.tables["sp2_relations"] = ties
    state.tables["sp2_wars"] = pl.DataFrame(
        {
            "is_active": [True],
            "attacking_side": [[1]],
            "defending_side": [[2]],
        }
    )
    assert not opportunities(state)
    del state.tables["sp2_wars"]
    assert opportunities(state)
    state.globals["sp2_foreign_management"] = False
    assert not opportunities(state)


def test_one_per_kind_and_stable_tie_break_even_after_reordering():
    state = public_world(human=2, relation=40.0)
    table = state.tables["sp2_treaties"]
    extra = table.with_columns(pl.lit(7, dtype=pl.Int64).alias("treaty_id"))
    other = table.with_columns(
        pl.lit(8, dtype=pl.Int64).alias("treaty_id"),
        pl.lit(TREATY_ECONOMIC_PARTNERSHIP, dtype=pl.Int64).alias("treaty_type"),
    )
    for rows in ([table, extra, other], [other, extra, table]):
        state.tables["sp2_treaties"] = pl.concat(rows)
        assert [n.treaty_id for n in opportunities(state)] == [6, 8]
