"""Repeat year five from a retained Block 18 recovery trace and its paused save."""

import json
import sys
from contextlib import ExitStack
from math import fsum
from pathlib import Path
from unittest.mock import patch

from production_free_play import PLAYER, issue
from recovery_observations import annual_metrics
from sp2 import resource_ai
from sp2.interactive import start
from sp2.production_increase import ProductionIncreaseAction
from src.server.session import headless_services
from src.shared.actions import ActionSetPaused
from src.shared.headless import SessionRequest
from src.shared.resource_production_policy import estimate_production_increase_cost
from test_session_lifecycle import _config


def step(game, duration):
    issue(game, ActionSetPaused(PLAYER, False))
    game.advance(duration)
    issue(game, ActionSetPaused(PLAYER, True))


def sdk_sector(row, _cap):
    return resource_ai._select_investment_resource(row)


def year_five(trace):
    with trace.open(encoding="utf-8") as stream:
        for day, line in enumerate(stream, 1):
            if day >= 1460:
                entry = json.loads(line)
                assert entry["day"] == day
                yield entry


def balances(state):
    return {
        str(cid): cash
        for cid, cash in state.tables["sp2_countries"]
        .select("id", "available_money")
        .iter_rows()
    }


def replay(trace, mode):
    assert mode in {"control", "sector", "investment"}
    root = trace.parent
    services = headless_services(_config(Path(__file__).resolve().parents[1], root))
    game = start(SessionRequest(root, "recovery_1460", PLAYER, None), services)
    state = game.state
    records = year_five(trace)
    opening = next(records)
    original = resource_ai.plan_production_increase

    def prior(*args, **kwargs):
        return original(*args, **(kwargs | {"market": None}))

    # Complete the common opening day with the original policy, including
    # any decisions due during the remaining 20 hours of the checkpoint.
    with patch.object(resource_ai, "plan_production_increase", prior):
        step(game, 0.5)
    assert balances(state) == opening["cash"]
    assert state.time.total_minutes == opening["minute"]
    assert (
        state.tables["sp2_fiscal_history"].to_dicts() == opening["last_eight_postings"]
    )
    assert (
        state.tables["sp2_country_resources"].to_dicts() == opening["country_resources"]
    )
    execute = resource_ai.execute_economy
    payments = []
    player = state.globals["sp2_player_country_id"]

    def observe(current, order):
        assert order.actor_country_id != player
        result = execute(current, order)
        if result.accepted and isinstance(order, ProductionIncreaseAction):
            cost = estimate_production_increase_cost(
                order.expected_output, order.percent
            )
            assert cost and cost > 0
            payments.append(cost)
        return result

    with ExitStack() as stack:
        stack.enter_context(patch.object(resource_ai, "execute_economy", observe))
        if mode in {"control", "sector"}:
            stack.enter_context(
                patch.object(resource_ai, "plan_production_increase", prior)
            )
        if mode == "sector":
            stack.enter_context(
                patch.object(resource_ai, "_traded_production", sdk_sector)
            )
        for record in records:
            step(game, 0.6)
            assert state.time.total_minutes == record["minute"]
            assert not state.globals.get("sp2_game_over")
            if mode == "control":
                assert balances(state) == record["cash"], record["day"]
            if record["day"] % 90 == 0:
                print(mode, record["day"], len(payments), flush=True)
    assert record["day"] == 1825
    if mode == "control":
        assert (
            state.tables["sp2_country_resources"].to_dicts()
            == record["country_resources"]
        )
    countries = state.tables["sp2_countries"].to_dicts()
    results = annual_metrics(countries, state.tables["sp2_fiscal_history"].to_dicts())
    results.update(purchases=len(payments), cost=fsum(payments))
    results["gdp_by_country"] = {
        c["id"]: c["gdp_value"] for c in countries if c["id"] in (81, 184)
    }
    print("REPLAY", mode, json.dumps(results), flush=True)


if __name__ == "__main__":
    for scenario in ("control", "sector", "investment"):
        replay(Path(sys.argv[1]), scenario)
