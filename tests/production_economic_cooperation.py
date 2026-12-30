"""A real supply-driven offer through two checkpoints and the next settlement."""

import os
from pathlib import Path

import polars as pl
import pytest
from sp2.interactive import start
from sp2.systems.sp2_diplomacy import TREATY_ECONOMIC_PARTNERSHIP, SP2DiplomaticAction
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from sp2.treaty_finance import annual_transfers, proposal_budgets
from src.server.session import headless_services
from src.shared.actions import ActionSaveGame, ActionSetGameSpeed, ActionSetPaused
from src.shared.commands import LOCAL_SESSION_ACTOR_ID as PLAYER
from src.shared.headless import SessionRequest
from test_session_lifecycle import _config


def prepare(profile: Path):
    if (profile / "sp2").exists():
        raise FileExistsError("Economic cooperation requires an unused test profile")
    services = headless_services(_config(Path(__file__).resolve().parents[1], profile))
    game = start(SessionRequest(profile, None, PLAYER, "184"), services)
    assert game.execute(ActionSetGameSpeed(PLAYER, 5)).accepted
    assert game.execute(ActionSetPaused(PLAYER, False)).accepted
    for _ in range(90):
        game.advance(0.6)
    game.advance(0.5)
    state = game.state
    assert state.globals["sp2_pending_minutes"] == 1200
    assert state.time.total_minutes == state.globals["sp2_next_membership_review"]
    prior = state.tables["sp2_treaties"]["treaty_id"].to_list()
    assert game.execute(ActionSaveGame(PLAYER, "before-partnership")).accepted
    game.advance(0.1)
    assert game.execute(ActionSetPaused(PLAYER, True)).accepted
    offers = state.tables["sp2_treaties"].filter(
        ~pl.col("treaty_id").is_in(prior), pl.col("treaty_type") == TREATY_ECONOMIC_PARTNERSHIP
    )
    assert offers.height == 1
    row = offers.row(0, named=True)
    assert row["side_a_active"] == [104] and row["side_a_pending"] == [184]
    assert row["is_private"] and not row["is_active"]
    assert not state.globals.get("sp2_player_proposals")
    assert game.execute(ActionSaveGame(PLAYER, "invitation")).accepted
    print("OFFER", row["treaty_id"], row["name"], flush=True)
    return services, game, row["treaty_id"]


def test_economic_invitation_and_impact(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENPOWER_SP2_SAVE", raising=False)
    monkeypatch.setenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT", "1")
    services, original, ident = prepare(tmp_path)
    monkeypatch.delenv("OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    replay = start(SessionRequest(tmp_path, "before-partnership", PLAYER, None), services)
    assert replay.execute(ActionSetPaused(PLAYER, False)).accepted
    replay.advance(0.1)
    assert replay.execute(ActionSetPaused(PLAYER, True)).accepted
    refused = start(SessionRequest(tmp_path, "invitation", PLAYER, None), services)
    def forecast(game):
        tables = game.state.tables
        return proposal_budgets(tables["sp2_countries"], tables["sp2_treaties"])

    pending = forecast(original)
    for game in (replay, refused):
        assert game.state.tables["sp2_treaties"].equals(original.state.tables["sp2_treaties"])
        assert forecast(game) == pending
    for game in (original, replay, refused):
        assert game.state.globals["sp2_player_country_id"] == 184
        assert "ai_fiscal_184" not in game.state.globals["sp2_controllers"]
        action = "leave_treaty" if game is refused else "join_treaty"
        receipt = game.execute(SP2DiplomaticAction(PLAYER, action, 184, treaty_id=ident))
        assert receipt.accepted, receipt
        row = game.state.tables["sp2_treaties"].filter(pl.col("treaty_id") == ident).row(0, named=True)
        assert not row["side_a_pending"] and row["is_active"] == (game is not refused)
        assert game.execute(ActionSetPaused(PLAYER, False)).accepted

    def quote(game, country):
        tables = game.state.tables
        countries = tables["sp2_countries"]
        projected = annual_transfers(countries, tables["sp2_treaties"], countries["budget_revenue_imf_pool"].to_list())
        return projected.filter(pl.col("id") == country)["budget_expense_diplomacy"].item()

    # Compare at the same instant. Later settlements can use different economic weights.
    declined = forecast(refused)
    reserved = pending[104][1] - declined[104][1]
    sponsor = quote(original, 104) - quote(refused, 104)
    player = quote(original, 184) - quote(refused, 184)
    assert reserved > 0 and reserved == pytest.approx(sponsor, abs=0.001)
    assert player > 0 and pending[184] == declined[184]
    print("DUES", reserved, sponsor, player, flush=True)

    def cost(game):
        countries = game.state.tables["sp2_countries"]
        return countries.filter(pl.col("id") == 104)["budget_expense_diplomacy"].item()

    def production(game):
        resources = game.state.tables["sp2_country_resources"].filter(pl.col("id") == 104)
        return resources.select([p + "_export_desired" for p in SP2_RESOURCE_PREFIXES]).row(0)

    assert cost(original) == cost(refused) and production(original) == production(refused)
    for day in range(92, 116):
        original.advance(0.6)
        refused.advance(0.6)
        for _ in range(6):
            replay.advance(0.1)
        if cost(original) > cost(refused) and production(original) != production(refused):
            break
    assert original.state.time == replay.state.time
    assert original.state.tables.keys() == replay.state.tables.keys()
    for name, table in original.state.tables.items():
        assert table.equals(replay.state.tables[name]), name
    for key in ("sp2_next_membership_review", "sp2_controllers", "sp2_controller_countries"):
        assert original.state.globals[key] == replay.state.globals[key]
    gains = [a - b for a, b in zip(production(original), production(refused), strict=True)]
    print("EFFECT", day, cost(original), cost(refused), gains, len(original.state.tables), flush=True)
    assert cost(original) > cost(refused)
    assert max(gains) > 0


if __name__ == "__main__":
    os.environ["OPENPOWER_SP2_FOREIGN_MANAGEMENT"] = "1"
    prepare(Path(os.environ["OPENPOWER_USER_DATA_DIR"]))
