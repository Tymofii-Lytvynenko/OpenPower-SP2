from types import SimpleNamespace

import polars as pl
import pytest
from sp2.economy_orders import review_trade_offers
from sp2.response_history import append_response
from sp2.service_records import _notices
from sp2.treaty_responses import review_treaty_invitations
from test_trade_responses import world as trade_world
from test_treaty_responses import world as treaty_world


def notices(state, principal="player"):
    return _notices(
        state, SimpleNamespace(net_client=SimpleNamespace(player_id=principal), is_own_country=principal == "player")
    )


def test_only_committed_trade_response_notifies_player():
    state = trade_world()
    review_trade_offers(state)
    rows = state.tables["sp2_response_history"].to_dicts()
    assert [(r["kind"], r["outcome"]) for r in rows] == [("trade", "accept")]
    assert any(
        n.key == "response.1" and "accepted" in n.subject for n in notices(state)
    )
    assert not any(n.key.startswith("response.") for n in notices(state, "observer"))
    review_trade_offers(state)
    assert state.tables["sp2_response_history"].height == 1


def test_successful_treaty_response_recorded():
    state = treaty_world()
    review_treaty_invitations(state)
    record = state.tables["sp2_response_history"].row(0, named=True)
    assert (record["kind"], record["outcome"], record["proposal_id"]) == (
        "treaty",
        "accept",
        0,
    )
    assert any(n.key == "response.1" for n in notices(state))


def test_election_mail_is_private_but_the_public_feed_covers_both_countries():
    from sp2.service_records import _feed

    state = trade_world()
    state.tables["sp2_election_history"] = pl.DataFrame(
        {
            "country_id": [1, 2],
            "simulation_day": [100.0, 100.0],
            "previous_leader": [5, 7],
            "resulting_leader": [6, 8],
        }
    )
    result = notices(state)
    assert [n.key for n in result if n.key.startswith("election.")] == [
        "election.1.100.0"
    ]
    assert not any(n.key.startswith("election.") for n in notices(state, "observer"))
    for principal in ("player", "observer"):
        context = SimpleNamespace(net_client=SimpleNamespace(player_id=principal), is_own_country=True)
        events = [item for item in _feed(state, context, set()) if item.key.startswith("election.")]
        assert [item.country for item in events] == [1, 2]
        assert not any(e.key.startswith("election.") for e in _feed(state, context, {"political"}))


def test_response_log_is_bounded_and_sequence_survives_checkpoint(tmp_path):
    from pathlib import Path

    from src.server.io.data_load_manager import DataLoader
    from src.server.io.save_writer import SaveWriter
    from src.shared.config import GameConfig

    state = trade_world()
    for i in range(130):
        append_response(
            state, player=1, responder=2, kind="trade", proposal=i, outcome="accept"
        )
    assert state.tables["sp2_response_history"]["sequence"].to_list() == list(
        range(3, 131)
    )
    config = GameConfig(
        tmp_path,
        module_dirs=[Path(__file__).resolve().parents[1] / "modules"],
        requested_mods=["sp2"],
        profile="notices",
        user_data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
    )
    assert SaveWriter(config).save_game(state, "events")
    state = DataLoader(config).load_save("events")
    append_response(
        state, player=1, responder=2, kind="trade", proposal=130, outcome="reject"
    )
    assert state.tables["sp2_response_history"]["sequence"].to_list() == list(
        range(4, 132)
    )


def test_logging_failure_rolls_back_trade(monkeypatch):
    import sp2.economy_orders as orders

    state = trade_world()
    before_countries = state.tables["sp2_countries"]
    before_offers = state.tables["sp2_trade_offers"]

    def fail(*args, **kwargs):
        raise ValueError("injected failure")

    monkeypatch.setattr(orders, "append_response", fail)
    with pytest.raises(ValueError, match="injected failure"):
        review_trade_offers(state)
    assert state.tables["sp2_countries"].equals(before_countries)
    assert state.tables["sp2_trade_offers"].equals(before_offers)
    assert "sp2_response_history" not in state.tables
    assert "sp2_response_sequence" not in state.globals


def test_logging_failure_rolls_back_treaty(monkeypatch):
    import sp2.treaty_responses as responses

    state = treaty_world()
    before = state.tables["sp2_treaties"]

    def fail(*args, **kwargs):
        raise ValueError("injected failure")

    monkeypatch.setattr(responses, "append_response", fail)
    with pytest.raises(ValueError, match="injected failure"):
        review_treaty_invitations(state)
    assert state.tables["sp2_treaties"].equals(before)
    assert "sp2_response_history" not in state.tables
    assert "sp2_response_sequence" not in state.globals


def test_denied_executor_does_not_create_response(monkeypatch):
    import sp2.economy_orders as orders
    from sp2.domestic import DomesticResult

    state = trade_world()
    monkeypatch.setattr(
        orders, "execute_economy", lambda *_: DomesticResult(False, "denied")
    )
    review_trade_offers(state)
    assert "sp2_response_history" not in state.tables
    assert "sp2_response_sequence" not in state.globals


def test_foreign_country_records_are_not_shown():
    state = trade_world()
    append_response(
        state, player=3, responder=2, kind="trade", proposal=1, outcome="accept"
    )
    assert not any(n.key.startswith("response.") for n in notices(state))
