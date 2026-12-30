import json

import polars as pl
import pytest
from sp2.controllers import queue_command
from sp2.domestic import DomesticAction
from sp2.pilot import Candidate, Policy, Profile, decide, enable, ledger, review
from test_controller_host import engine, resume, scenario


def sample():
    return {
        "budget_revenue_tax": 100.0,
        "available_money": 10.0,
        "economic_health": 0.2,
        "human_development": 0.25,
        "cereals_taxes": 0.4,
        "budget_expense_ratio_propaganda": 0.55,
        "budget_expense_ratio_healthcare": 0.1,
        "personal_income_tax": 0.5,
        "gvt_approval": 0.4,
    }


def test_competing_goals_and_savings():
    row = sample()
    social = Profile(social=3.0)
    assert decide(row, social, set(), headroom=0.1)["choice"]["goal"] == "welfare"
    assert (
        decide(row, Profile(growth=5.0), set(), headroom=0.1)["choice"]["goal"]
        == "growth"
    )
    assert decide(row, social, set())["choice"]["goal"] != "welfare"
    row["available_money"] = -3000.0
    assert decide(row, social, set(), headroom=1.0)["choice"]["goal"] == "fiscal"
    assert decide(row, social, {"budget_expense_ratio_propaganda"})["choice"] is None


def test_inertia_and_replaceable_components():
    row = sample()

    def evaluate(view, p):
        with pytest.raises(TypeError):
            view["available_money"] = 0
        return {"growth": 0.05}

    def provider(view, p, scores):
        return [Candidate("growth", "cereals_taxes", 0.39, scores["growth"])]

    custom = Policy(evaluate, provider, lambda choices: next(iter(choices), None))
    assert (
        decide(row, Profile.from_defaults({"inertia": 1}), set(), custom)["choice"]
        is None
    )
    assert (
        decide(row, Profile.from_defaults({"inertia": 0}), set(), custom)["choice"][
            "value"
        ]
        == 0.39
    )
    assert row["available_money"] == 10.0


def test_settlement_units():
    row = sample() | {
        "budget_expense_security": 10.0,
        "available_money": -100.0,
        "interest_level": 0.02,
    }
    for rate in (0.0, 0.02, 0.2):
        parts = ledger(row | {"interest_level": rate})
        assert parts["interest"] == pytest.approx(10.0, abs=1e-6)
        assert parts["balance"] == pytest.approx(15.0, abs=1e-6)


@pytest.mark.parametrize("owner, income, blocked", [(1, 50.0, True), (1, 1.0, False), (2, 50.0, False)])
def test_pilot_checks_controlled_receipts_before_cutting_tourism(owner, income, blocked):
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        budget_expense_ratio_tourism=0.9, resource_demand_total=1000.0,
        available_money=-5000.0,
    )
    state.tables["sp2_territories"] = state.tables["sp2_territories"].with_columns(
        pl.Series("military_owner_id", [owner, 2]),
        pl.Series("tourism_income", [income, 50.0]),
        pl.Series("resource_production", [[40.0] * 27, [40.0] * 27]),
    )
    state.globals["sp2_controller_countries"] = {"ai": 1}
    enable(state, "ai", 1, Profile(), 1)
    state.time.total_minutes = 1440
    review(state)
    entry = state.globals["sp2_controllers"]["ai"]
    trace = entry["pilot"]["last"]
    proposal = next(c for c in trace["candidates"] if c["field"] == "budget_expense_ratio_tourism")
    assert proposal["blocked"] == ("tourism receipts" if blocked else "")
    assert state.globals["sp2_fiscal_review_diagnostics"]["blocked_tourism_receipts"] == int(blocked)
    if not blocked:
        assert trace["choice"]["field"] == proposal["field"]


def test_pending_and_cooldown(tmp_path):
    state = scenario()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.8).alias("budget_expense_ratio_government")
    )
    with pytest.raises(PermissionError):
        enable(state, "ai", 1, Profile())
    state.globals["sp2_controller_countries"] = {"ai": 1}
    enable(state, "ai", 1, Profile(), 1)
    with pytest.raises(ValueError):
        queue_command(state, DomesticAction("ai", 1, "martial_law", True))
    state.time.total_minutes = 1440
    review(state)
    entry = state.globals["sp2_controllers"]["ai"]
    assert len(entry["pending"]) == 1
    runtime, loaded = resume(engine(), state, tmp_path)
    for host, game in ((runtime, loaded), (engine(), state)):
        assert host.step(game, [], 0.0).success
        entry = game.globals["sp2_controllers"]["ai"]
        assert entry["pilot"]["changes"] == 1
        assert entry["pilot"]["last"]["result"]["accepted"]
        assert host.step(game, [], 24.0).success
        assert entry["pilot"]["last"]["choice"] is None
        assert not entry["pending"]
    assert json.dumps(state.globals["sp2_controllers"], sort_keys=True) == json.dumps(
        loaded.globals["sp2_controllers"], sort_keys=True
    )


def test_reference_interval_tick_partition():
    from sp2.systems.sp2_clock_system import SP2ClockSystem
    from sp2.systems.sp2_scheduler_system import SP2SchedulerSystem

    start = 0.22825124
    end = 14.46326684

    def collect(minutes):
        state = scenario()
        state.tables["sp2_countries"] = pl.DataFrame({"id": range(1, 195)})
        state.time.total_minutes = round(start * 1440)
        clock = SP2ClockSystem()
        cursor = SP2SchedulerSystem(internal_counter=5)
        cursor.next_iteration_days = start + cursor.iteration_step_days
        turns = []
        while state.time.total_minutes < round(end * 1440):
            step = min(minutes, round(end * 1440) - state.time.total_minutes)
            clock.update(state, step / 60)
            cursor.update(state, step / 60)
            turns.extend(state.globals["sp2_scheduled_countries"])
        return turns

    batch = collect(30000)
    assert len(batch) == 201
    assert collect(60) == collect(1440) == batch


def test_rejection_backoff_and_scope():
    state = scenario()
    state.globals["sp2_controller_countries"] = {"m": 1}
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(1, dtype=pl.Int64).alias("budget_expense_ratio_government")
    )
    enable(state, "m", 1, Profile(), 1)
    runtime = engine()
    assert runtime.step(state, [], 24.0).success
    data = state.globals["sp2_controllers"]["m"]["pilot"]
    assert data["last"]["result"]["accepted"] is False
    assert data["changes"] == 0
    assert runtime.step(state, [], 24.0).success
    assert not state.globals["sp2_domestic_action_results"]
    assert state.tables["sp2_countries"][
        "budget_expense_ratio_government"
    ].to_list() == [1, 1]


def test_political_cost_changes_fiscal_priority():
    row = sample() | {
        "budget_expense_ratio_government": 0.45,
        "economic_health": 1.0,
        "available_money": -100.0,
        "gvt_stability": 1.0,
        "gvt_approval": 1.0,
    }
    assert (
        decide(row, Profile(), set())["choice"]["field"]
        == "budget_expense_ratio_propaganda"
    )
    for factor in ("gvt_approval", "gvt_stability"):
        assert (
            decide(row | {factor: 0.1}, Profile(), set())["choice"]["field"]
            == "budget_expense_ratio_government"
        )


def test_fiscal_review_budget_refresh_and_adaptation(tmp_path):
    # Prolonged equilibrium exhausts the change budget; a material economic shock
    # (debt emergency) must be answered once the burst budget refreshes.
    state = scenario()
    state.globals["sp2_controller_countries"] = {"p1": 1}
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.8).alias("budget_expense_ratio_government")
    )
    enable(state, "p1", 1, Profile(max_changes=1, cooldown_days=2), 1)
    runtime = engine()

    state.time.total_minutes = 1440
    assert runtime.step(state, [], 0.0).success
    data = state.globals["sp2_controllers"]["p1"]["pilot"]
    assert data["changes"] == 1
    assert data["last"]["result"]["accepted"] is True

    state.time.total_minutes = 2880  # inside the idle window: silent and explained
    assert runtime.step(state, [], 0.0).success
    diag = state.globals["sp2_fiscal_review_diagnostics"]
    assert diag["skipped_budget_exhausted"] >= 1
    assert data["last_skip"]["reason"] == "budget_exhausted"

    # Material economic shock while saturated: debt emergency raises fiscal need.
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.when(pl.col("id") == 1)
        .then(-3000.0)
        .otherwise(pl.col("available_money"))
        .alias("available_money")
    )
    state.time.total_minutes = 1440 + 2880  # full idle window: budget refreshes
    before = state.tables["sp2_countries"].filter(pl.col("id") == 1).to_dicts()[0]
    assert runtime.step(state, [], 0.0).success
    assert diag["budget_refreshed"] >= 1
    choice = data["last"]["choice"]
    assert choice is not None and choice["field"].startswith("budget_expense_ratio_")
    after = state.tables["sp2_countries"].filter(pl.col("id") == 1).to_dicts()[0]
    assert float(after[choice["field"]]) < float(before[choice["field"]])  # cut executed
    assert data["last"]["result"]["accepted"] is True
    assert data["changes"] == 1  # refreshed budget, one accepted change


def test_fiscal_safeguard_semantics_distinguish_tradeoffs_from_violations():
    base = sample() | {"resource_demand_total": 0.0}
    # Positive balance: increases judged by reserve headroom, not blanket-blocked.
    blocked = decide(base, Profile(), set(), headroom=0.0)
    reasons = {c["field"]: c["blocked"] for c in blocked["candidates"]}
    assert reasons.get("budget_expense_ratio_healthcare") == "reserve guard"
    allowed = decide(base, Profile(), set(), headroom=1.0)
    reasons_ok = {c["field"]: c["blocked"] for c in allowed["candidates"]}
    assert not reasons_ok.get("budget_expense_ratio_healthcare")
    # Debt emergency: increases are violations of the debt guard; ratio cuts are the
    # legitimate reduction path and stay eligible.
    emergency = decide(base | {"available_money": -3000.0}, Profile(), set(), headroom=1.0)
    reasons_em = {c["field"]: c["blocked"] for c in emergency["candidates"]}
    assert reasons_em.get("budget_expense_ratio_healthcare") == "debt guard"
    assert not reasons_em.get("budget_expense_ratio_propaganda")
    assert emergency["emergency"] is True
    # Tax relief while cash negative is deferred (protects the cash floor); with
    # positive cash the same cut is a legitimate approval trade-off.
    deferred = decide(base | {"available_money": -100.0}, Profile(), set())
    reasons_def = {c["field"]: c["blocked"] for c in deferred["candidates"]}
    assert reasons_def.get("personal_income_tax") == "tax relief deferred"
    ok = decide(base, Profile(), set())
    reasons_ok2 = {c["field"]: c["blocked"] for c in ok["candidates"]}
    assert not reasons_ok2.get("personal_income_tax")
    assert ledger(base)["balance"] >= 0.0
