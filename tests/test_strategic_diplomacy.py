from types import SimpleNamespace
from unittest.mock import Mock

import polars as pl
import pytest
from sp2.country_labels import country_label
from sp2.service_records import MailPanel, _feed
from sp2.systems.sp2_diplomacy import (
    EMBARGO_TYPES,
    TREATY_COMMON_MARKET,
    TREATY_ECONOMIC_AID,
)
from sp2.treaty_initiatives import review_treaty_initiatives
from test_block7_ai_depth import _diplomatic_world
from test_player_notices import notices
from test_service_panels import _fixture


def distant(score):
    return _diplomatic_world(
        relations=[(1, 2, score), (1, 3, 0.0), (2, 3, 0.0)],
        econ_ranks=[50, 1, 35],
        mil_ranks=[50, 1, 35],
    )


def connect(state):
    state.tables.update(
        sp2_territories=pl.DataFrame({"id": [10, 20], "country_id": [1, 2]}),
        sp2_regions=pl.DataFrame({"id": [10, 20], "node_index": [101, 102]}),
        sp2_region_adjacency=pl.DataFrame({"source_id": [101], "target_id": [102]}),
    )


def test_border_sanctions_and_relief_are_visible_only_to_target():
    state = distant(-85.0)
    review_treaty_initiatives(state)
    assert state.tables["sp2_treaties"].is_empty()
    connect(state)
    review_treaty_initiatives(state)
    restrictions = notices(state, "owner")
    assert {n.subject for n in restrictions} == {"Economic embargo", "Arms embargo"}
    assert {n.treaty_id for n in restrictions} == set(
        state.tables["sp2_treaties"]["treaty_id"]
    )
    assert all(country_label(state, 2) in n.message for n in restrictions)
    assert not notices(state, "observer")
    frame = SimpleNamespace(
        net_client=SimpleNamespace(player_id="owner"), is_own_country=True
    )
    assert [n.subject for n in _feed(state, frame, {"military"})] == [
        "Economic embargo"
    ]
    review_treaty_initiatives(state)
    assert notices(state, "owner") == restrictions
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(0.0).alias("relation")
    )
    review_treaty_initiatives(state)
    assert not notices(state, "owner")
    assert (
        state.tables["sp2_treaties"]
        .filter(pl.col("is_active"), pl.col("treaty_type").is_in(EMBARGO_TYPES))
        .is_empty()
    )


def test_market_can_cross_rank_gap_but_player_must_accept():
    state = distant(50.0)
    review_treaty_initiatives(state)
    assert state.tables["sp2_treaties"].is_empty()
    connect(state)
    review_treaty_initiatives(state)
    market = (
        state.tables["sp2_treaties"]
        .filter(pl.col("treaty_type") == TREATY_COMMON_MARKET)
        .row(0, named=True)
    )
    assert market["side_a_active"] == [2] and market["side_a_pending"] == [1]
    assert notices(state, "owner")[0].treaty_id == market["treaty_id"]


@pytest.mark.parametrize(("side", "role"), [("a", "provide"), ("b", "receive")])
def test_aid_invitation_explains_player_role(side, role):
    state = distant(50.0)
    other = "b" if side == "a" else "a"
    state.tables["sp2_treaties"] = pl.DataFrame(
        [
            {
                "treaty_type": TREATY_ECONOMIC_AID,
                "treaty_id": 3,
                f"side_{side}_pending": [1],
                f"side_{other}_active": [2],
            }
        ]
    )
    (item,) = notices(state, "owner")
    assert item.key == "treaty.3"
    assert country_label(state, 2) in item.message and f"You {role} aid" in item.message
    label = country_label(state, 2)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit(f"Economic aid — {label}").alias("name")
    )
    assert notices(state, "owner")[0].message.count(label) == 1


def test_recovered_relations_do_not_revoke_player_sanctions():
    state = distant(-85.0)
    connect(state)
    review_treaty_initiatives(state)
    original = state.tables["sp2_treaties"].with_columns(
        pl.col("side_b_active").alias("side_a_active"),
        pl.col("side_a_active").alias("side_b_active"),
        pl.col("side_b_originals").alias("side_a_originals"),
        pl.col("side_a_originals").alias("side_b_originals"),
    )
    state.tables["sp2_treaties"] = original
    state.tables["sp2_relations"] = state.tables["sp2_relations"].with_columns(
        pl.lit(0.0).alias("relation")
    )
    review_treaty_initiatives(state)
    assert state.tables["sp2_treaties"].equals(original)


def test_restriction_view_is_local_and_changed_issuers_reopen_notice(monkeypatch):
    state = distant(-85.0)
    connect(state)
    review_treaty_initiatives(state)
    _, frame, _ = _fixture()
    frame.net_client.player_id = "owner"
    item, other = notices(state, "owner")
    monkeypatch.setattr("sp2.service_records._regional_reports", lambda _: [other] * 60)
    feed = _feed(state, frame, set())
    assert feed[-2:] == [item, other]
    assert sum(n.category == other.category for n in feed) == 50
    inspect = Mock()
    panel = MailPanel(inspect)
    slots = frame.ui.slots.return_value
    slots.button.side_effect = lambda slot, label, key, **kwargs: key == f"mail.{item.key}.view"
    panel.render(state, frame)
    inspect.assert_called_once_with(item.treaty_id)
    frame.open_panel.assert_called_once_with("TREATIES")
    frame.net_client.send_action.assert_not_called()
    panel.render(state, frame)
    assert frame.ui.row_list.call_args.args[2] == (other.key,)
    state.tables["sp2_treaties"] = state.tables["sp2_treaties"].with_columns(
        pl.lit([2, 3]).alias("side_a_active")
    )
    panel.render(state, frame)
    assert len(frame.ui.row_list.call_args.args[2]) == 2
