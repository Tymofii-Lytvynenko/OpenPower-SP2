"""Full budget reviews are scoped to explicit foreign administration grants."""

import polars as pl
import pytest
from sp2.budget_review import REVIEW_MONTHS, plan_programs, rank_programs
from sp2.controllers import advance_controllers, queue_command
from sp2.country_management import (
    ManageForeignCountries,
    configure,
    validate_management,
)
from sp2.domestic import (
    PROGRAM_REVIEW,
    RATIO_EXPENSE_COLUMNS,
    BudgetAction,
    dispatch_domestic,
)
from sp2.pilot import DAY, feedback, ledger, review
from src.shared.state import GameState
from test_controller_host import engine, resume

R = "budget_expense_ratio_"
FOREIGN = "ai_fiscal_2"


def country():
    return {
        "available_money": 500.0,
        "budget_revenue_tax": 100.0,
        "resource_demand_total": 1000.0,
        "corruption_level": 0.0,
        "gvt_approval": 0.8,
        "gvt_stability": 0.6,
        "ai_individualism": 0.5,
        "ai_hierarchical_distance": 0.5,
        "ai_male_female": 0.5,
        **{field: 0.5 for field in RATIO_EXPENSE_COLUMNS},
    }


def plan(row, blocked=frozenset(), war=False):
    return plan_programs(row, ledger(row), blocked, war, 0.05)


def world():
    state = GameState(
        tables={
            "sp2_countries": pl.DataFrame(
                [country() | {"id": i, "activated": True} for i in [1, 2]]
            ),
            "sp2_relations": pl.DataFrame(
                {"country_a": [1], "country_b": [2], "relation": [0.0]}
            ),
        }
    )
    state.globals.update(
        sp2_player_id="user",
        sp2_player_country_id=1,
        sp2_controller_countries={"user": 1},
    )
    state.time.is_paused = True
    assert configure(state, ManageForeignCountries("user", True)).accepted
    state.time.total_minutes = DAY
    state.time.is_paused = False
    return state


def test_ranking_changes_with_preferences_and_war_and_keeps_equal_priorities_stable():
    def rank(**values):
        return rank_programs(country() | values, increase=True, at_war=False)

    first = rank()
    assert set(first) == set(RATIO_EXPENSE_COLUMNS)
    assert first.index(R + "healthcare") < first.index(R + "education")
    assert rank(ai_male_female=1.0, ai_hierarchical_distance=1.0) != first
    wartime = rank_programs(country(), increase=True, at_war=True)
    assert wartime.index(R + "research") < first.index(R + "research")
    assert wartime.index(R + "tourism") > first.index(R + "tourism")
    assert wartime.index(R + "imf") > first.index(R + "imf")
    assert (
        rank_programs(country(), increase=False, at_war=True).index(R + "research") >= 8
    )


@pytest.mark.parametrize(
    ("receipts", "reason", "step"), [(100.0, "fund", 0.05), (45.0, "cut", -0.10)]
)
def test_one_decision_adjusts_ten_lines_in_priority_order(receipts, reason, step):
    row = country() | {"budget_revenue_tax": receipts}
    decision = plan(row)
    assert decision.reason == reason
    assert len(decision.changes) == 10
    for rank, (key, target) in enumerate(decision.changes):
        amount = abs(step) - 0.005 * rank
        assert target == pytest.approx(row[key] + (amount if step > 0 else -amount))
    assert ledger(row | dict(decision.changes))["balance"] - ledger(row)[
        "balance"
    ] == pytest.approx(decision.annual_change)


def test_funding_respects_reserve_debt_and_avoids_imaginary_tourism():
    row = country() | {"budget_revenue_tax": 79.0, "tourism_funding_basis": 1e7}
    result = plan(row)
    assert result.changes
    assert ledger(row | dict(result.changes))["balance"] == pytest.approx(0.05 * 79)
    assert not plan(country() | {"available_money": -1.0}).changes
    assert not plan(country() | {"budget_revenue_tax": 78.0}).changes
    assert not plan(country() | {"gvt_stability": None}).changes
    assert not plan(country() | {"resource_demand_total": 0.0}).changes


def test_cut_stops_after_break_even_and_urgent_halving_preserves_receipts():
    row = country() | {"budget_revenue_tax": 74.99}
    assert len(plan(row).changes) == 1
    urgent = country() | {"available_money": -1001.0}
    assert plan(urgent).reason == "debt_service"
    assert dict(plan(urgent).changes) == {k: 0.25 for k in RATIO_EXPENSE_COLUMNS}
    locked = {R + "imf"}
    protected = plan(urgent | {"tourism_funding_basis": 2.0}, locked)
    assert len(protected.changes) == 8
    assert locked.union({R + "tourism"}).isdisjoint(dict(protected.changes))


@pytest.mark.parametrize(
    "amounts,emergency,limit",
    [
        ([20.0] * 7, False, 0.0),
        ([20.0] * 7 + [-1.0], False, 0.0),
        ([20.0] * 7 + [4.0], False, 0.0),
        ([20.0] * 7 + [5.25], False, 0.25),
        ([20.0] * 8, False, 0.75),
        ([20.0] * 8, True, 0.0),
    ],
)
def test_recovery_preserves_service_reserve_and_released_capacity(
    amounts, emergency, limit
):
    state = world()
    entry = state.globals["sp2_controllers"][FOREIGN]
    # At a fully funded cost of 150, 0.005 in released share permits 0.75.
    entry["pilot"]["allocation_ceiling"] = 0.505
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(-2600.0 if emergency else -20.0).alias("available_money"),
        pl.lit(260.0 if emergency else 0.0).alias("budget_revenue_exports"),
    )
    state.tables["sp2_fiscal_history"] = pl.DataFrame(
        {
            "country_id": [2] * len(amounts),
            "before": [-100.0] * len(amounts),
            "after": [-100.0 + x / 365 for x in amounts],
            "elapsed_days": [1.0] * len(amounts),
        }
    )
    review(state)
    order = entry["pilot"]["last"]["choice"]
    if not limit:
        assert order is None and not entry["pending"]
        return
    assert order["goal"] == "recover"
    assert order["annual_change"] == pytest.approx(-limit)
    assert min(amounts) + order["annual_change"] >= 5.0 - 1e-9
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    assert state.globals["sp2_fiscal_review_diagnostics"]["program_recover"] == 1
    assert state.tables["sp2_countries"]["available_money"].to_list() == [-20.0, -20.0]


def test_review_is_one_authorized_budget_with_one_receipt_and_one_cooldown_per_field():
    state = world()
    before = state.tables["sp2_countries"]
    review(state)
    registry = state.globals["sp2_controllers"]
    assert set(registry) == {FOREIGN}
    entry = registry[FOREIGN]
    assert len(entry["pending"]) == 1
    assert len(entry["pending"][0]["changes"]) == 10
    assert state.tables["sp2_countries"].equals(before)
    advance_controllers(state)
    assert len(state.current_actions) == 1 and isinstance(
        state.current_actions[0], BudgetAction
    )
    dispatch_domestic(state)
    feedback(state)
    validate_management(state)
    assert state.tables["sp2_countries"].row(0) == before.row(0)
    pilot = entry["pilot"]
    assert pilot["changes"] == 1
    assert pilot["last"]["result"]["accepted"]
    assert pilot["last"]["choice"]["field"] == PROGRAM_REVIEW
    assert set(pilot["until"]) == set(RATIO_EXPENSE_COLUMNS)
    assert state.globals["sp2_fiscal_review_diagnostics"]["program_fields"] == 10
    for i in range(1, REVIEW_MONTHS + 1):
        state.time.total_minutes = (1 + 30 * i) * DAY
        state.current_actions = []
        review(state)
        advance_controllers(state)
        assert len(state.current_actions) == int(i == REVIEW_MONTHS)
    assert state.globals["sp2_fiscal_review_diagnostics"]["program_reviews"] == 2


def test_failed_packet_rolls_back_earlier_edits_and_backs_off_once():
    state = world()
    state.tables.pop("sp2_relations")
    previous = state.tables["sp2_countries"]
    revisions = dict(state.table_revisions)
    review(state)
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    assert state.tables["sp2_countries"].equals(previous)
    assert dict(state.table_revisions) == revisions
    stats = state.globals["sp2_fiscal_review_diagnostics"]
    assert (stats["accepted"], stats["rejected"]) == (0, 1)
    pilot = state.globals["sp2_controllers"][FOREIGN]["pilot"]
    assert pilot["changes"] == 0
    assert set(pilot["until"].values()) == {361 * DAY}
    validate_management(state)


@pytest.mark.parametrize(
    "bad",
    [
        (),
        (("personal_income_tax", 0.2),),
        (("martial_law", 0.2),),
        ((R + "imf", 0.3), (R + "imf", 0.4)),
        ((R + "infra", True),),
        ((R + "tourism", float("nan")),),
    ],
)
def test_budget_queue_restricts_programs_and_rechecks_grants(bad):
    state = world()
    with pytest.raises(ValueError):
        queue_command(state, BudgetAction(FOREIGN, 2, bad))
    changes = ((R + "infra", 0.5),)
    with pytest.raises(PermissionError):
        queue_command(state, BudgetAction(FOREIGN, 1, changes))
    queue_command(state, BudgetAction(FOREIGN, 2, changes))
    state.globals["sp2_foreign_management"] = False
    with pytest.raises(PermissionError):
        advance_controllers(state)
    assert not state.current_actions


def test_queued_budget_survives_a_real_checkpoint_and_retains_authority(tmp_path):
    state = world()
    order = BudgetAction(FOREIGN, 2, ((R + "infra", 0.5), (R + "telecom", 0.3)))
    queue_command(state, order)
    _, loaded = resume(engine(), state, tmp_path)
    for branch in (state, loaded):
        advance_controllers(branch)
        assert branch.current_actions == [order]
        assert not branch.globals["sp2_controllers"][FOREIGN]["pending"]
        dispatch_domestic(branch)
        assert branch.globals["sp2_domestic_action_results"][-1]["accepted"]
        assert branch.tables["sp2_countries"].filter(pl.col("id") == 2).select(
            R + "infra", R + "telecom",
        ).row(0) == (0.5, 0.3)
    assert state.tables["sp2_countries"].equals(loaded.tables["sp2_countries"])


def test_recovery_reopens_closed_services_before_top_ups_with_original_rank_steps():
    from sp2.budget_review import Recovery

    row = country() | {
        "available_money": -20.0,
        R + "healthcare": 0.0,
        R + "education": 0.0,
        R + "infra": 0.0,
        R + "telecom": 0.0,
    }
    book = ledger(row)
    order = rank_programs(row, increase=True, at_war=False)
    closed = [key for key in order if row[key] == 0]
    decision = plan_programs(row, book, set(), False, 0.05, Recovery(50.0, 40.0))
    assert decision.reason == "recover"
    assert [key for key, _ in decision.changes[:4]] == closed
    for key, target in decision.changes:
        assert target == pytest.approx(row[key] + 0.05 - 0.005 * order.index(key))
    assert ledger(row | dict(decision.changes))["balance"] - book["balance"] == pytest.approx(
        decision.annual_change
    )


def test_small_repayment_surplus_honors_cooldowns_and_preserves_wartime_ranking():
    from sp2.budget_review import Recovery

    row = country() | {
        "available_money": -20.0,
        R + "infra": 0.0,
        R + "telecom": 0.0,
        "ai_individualism": 0.0,
    }
    book = ledger(row)
    limit = Recovery(5.01, 1.0)
    blocked = {R + "infra"}
    decision = plan_programs(row, book, blocked, False, 0.05, limit)
    assert [key for key, _ in decision.changes] == [R + "telecom"]
    assert decision.annual_change == pytest.approx(-0.01)
    assert not plan_programs(row, book, blocked, False, 0.05).changes
    war = plan_programs(row, book, blocked, True, 0.05, limit)
    first = next(key for key in rank_programs(row, increase=True, at_war=True) if key not in blocked)
    assert [key for key, _ in war.changes] == [first]
    assert first != R + "telecom"
    assert war.annual_change == pytest.approx(decision.annual_change)


def test_manager_restores_service_through_granted_command_without_spending_player_money():
    state = world()
    rows = state.tables["sp2_countries"].with_columns(
        pl.when(pl.col("id") == 2).then(0.0).otherwise(0.5).alias(R + "infra"),
        pl.when(pl.col("id") == 2).then(-10.0).otherwise(500.0).alias("available_money"),
    )
    state.tables["sp2_countries"] = rows
    state.tables["sp2_fiscal_history"] = pl.DataFrame({
        "country_id": [2] * 8, "before": [-10.0] * 8,
        "after": [-10.0 + 5.01 / 365] * 8, "elapsed_days": [1.0] * 8,
    })
    data = state.globals["sp2_controllers"][FOREIGN]["pilot"]
    data["allocation_ceiling"] = 0.5
    review(state)
    command = data["last"]["choice"]
    assert command["goal"] == "recover"
    assert list(command["value"]) == [R + "infra"]
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    result = state.tables["sp2_countries"]
    assert result.row(0) == rows.row(0)
    assert result["available_money"].equals(rows["available_money"])
    assert result[R + "infra"][1] > 0
    assert data["until"][R + "infra"] == 91 * DAY
    assert state.globals["sp2_fiscal_review_diagnostics"]["program_recover"] == 1


def idle_month():
    state = world()
    entry = state.globals["sp2_controllers"][FOREIGN]
    entry["config"]["decisions"] = 1
    state.time.total_minutes += 30 * DAY
    entry["config"]["next_minute"] = state.time.total_minutes
    entry["pilot"]["allocation_ceiling"] = 0.5
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(-10.0).alias("available_money"), pl.lit(0.0).alias(R + "infra"),
        pl.lit(0.0).alias(R + "education"),
    )
    state.tables["sp2_fiscal_history"] = pl.DataFrame({
        "country_id": [2] * 8, "before": [-10.0] * 8,
        "after": [-10.0 + 12.0 / 365] * 8, "elapsed_days": [1.0] * 8,
    })
    return state, entry


@pytest.mark.parametrize("cash", [-10.0, 0.0, 500.0])
def test_idle_month_reopens_only_eligible_services_at_their_original_rank(cash):
    state, entry = idle_month()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(cash).alias("available_money")
    )
    before = state.tables["sp2_countries"]
    data = entry["pilot"]
    data["until"][R + "education"] = 45 * DAY
    review(state)
    order = data["last"]["choice"]
    assert order["goal"] == "reopen"
    rank = rank_programs(before.row(1, named=True), increase=True, at_war=False)
    step = 0.05 - 0.005 * rank.index(R + "infra")
    assert order["value"] == {R + "infra": pytest.approx(step)}
    assert len(entry["pending"]) == 1
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    validate_management(state)
    after = state.tables["sp2_countries"]
    assert after.row(0) == before.row(0)
    assert after["available_money"].equals(before["available_money"])
    assert after[R + "infra"][1] == pytest.approx(step)
    assert after[R + "education"][1] == 0
    assert data["until"][R + "infra"] == 121 * DAY
    assert data["until"][R + "education"] == 45 * DAY
    stats = state.globals["sp2_fiscal_review_diagnostics"]
    assert stats["program_reopen"] == stats["program_fields"] == 1
    assert stats.get("program_reviews", 0) == 0


@pytest.mark.parametrize("floor,room,amount", [
    (4.0, 1.0, 0.0), (5.01, 1.0, 0.01), (12.0, 0.0, 0.0), (12.0, 0.001, 0.15),
])
def test_solvent_reopening_keeps_both_history_and_released_capacity_limits(floor, room, amount):
    from sp2.funding import WEIGHTS

    state, entry = idle_month()
    countries = state.tables["sp2_countries"].with_columns(pl.lit(500.0).alias("available_money"))
    state.tables["sp2_countries"] = countries
    row = countries.row(1, named=True)
    entry["pilot"]["allocation_ceiling"] = sum(row[k] * WEIGHTS[k] for k in RATIO_EXPENSE_COLUMNS) + room
    state.tables["sp2_fiscal_history"] = pl.DataFrame({
        "country_id": [2] * 8, "before": [500.0] * 8,
        "after": [500.0 + x / 365 for x in (floor, *([12.0] * 7))],
        "elapsed_days": [1.0] * 8,
    })
    review(state)
    choice = entry["pilot"]["last"]["choice"]
    if not amount:
        assert choice is None and not entry["pending"]
        return
    assert choice["goal"] == "reopen"
    assert set(choice["value"]) <= {R + "education", R + "infra"}
    assert choice["annual_change"] == pytest.approx(-amount)
    advance_controllers(state)
    dispatch_domestic(state)
    feedback(state)
    validate_management(state)
    new = state.tables["sp2_countries"].row(1, named=True)
    assert ledger(row)["balance"] - ledger(new)["balance"] == pytest.approx(amount)
    assert new["available_money"] == row["available_money"]


def test_restored_manager_reopens_each_service_when_its_cooldown_expires(tmp_path):
    state, entry = idle_month()
    infra, education = R + "infra", R + "education"
    entry["pilot"]["until"][education] = 75 * DAY
    before = state.tables["sp2_countries"]

    def month(branch, day):
        branch.time.total_minutes = day * DAY
        branch.current_actions.clear()
        review(branch)
        advance_controllers(branch)
        dispatch_domestic(branch)
        feedback(branch)
        validate_management(branch)
        rows = branch.tables["sp2_countries"]
        assert rows.row(0) == before.row(0)
        assert rows["available_money"].equals(before["available_money"])
        return rows.select(infra, education).row(1)

    funded, waiting = month(state, 31)
    assert funded > 0 and waiting == 0
    _, restored = resume(engine(), state, tmp_path)
    for branch in (state, restored):
        assert month(branch, 61) == (funded, 0)
        kept, reopened = month(branch, 91)
        assert kept == funded and reopened > 0
        assert branch.globals["sp2_fiscal_review_diagnostics"]["program_reopen"] == 2
    assert state.globals["sp2_controllers"] == restored.globals["sp2_controllers"]


def test_solvent_annual_review_still_uses_full_ranked_budget_without_history():
    state, entry = idle_month()
    entry["config"]["decisions"] = 0
    entry["pilot"]["allocation_ceiling"] = 0.0
    state.tables.pop("sp2_fiscal_history")
    rows = state.tables["sp2_countries"].with_columns(pl.lit(500.0).alias("available_money"))
    state.tables["sp2_countries"] = rows
    expected = plan(rows.row(1, named=True))
    assert expected.reason == "fund" and expected.changes
    review(state)
    choice = entry["pilot"]["last"]["choice"]
    assert choice["goal"] == "fund"
    assert choice["value"] == dict(expected.changes)
    assert choice["annual_change"] == expected.annual_change


@pytest.mark.parametrize("cash", [-10.0, 500.0])
def test_idle_review_preserves_an_existing_monthly_order(cash):
    state, entry = idle_month()
    state.tables["sp2_country_resources"] = pl.DataFrame({"id": [2], "cereals_taxes": [0.4]})
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.lit(0.1).alias("economic_health"), pl.lit(cash).alias("available_money")
    )
    review(state)
    assert entry["pilot"]["last"]["choice"]["field"] == "cereals_taxes"
    assert len(entry["pending"]) == 1


def test_idle_review_respects_the_lowest_observed_surplus_and_blocks_top_ups():
    state, entry = idle_month()
    history = state.tables["sp2_fiscal_history"]
    history[0, "after"] = -10.0 + 5.01 / 365
    review(state)
    order = entry["pilot"]["last"]["choice"]
    assert order["annual_change"] == pytest.approx(-0.01)
    assert len(order["value"]) == 1
    assert set(order["value"]) <= {R + "education", R + "infra"}


@pytest.mark.parametrize("case", [
    "war", "cooldown", "no_room", "short_history", "low_history", "debt_guard",
    "solvent_without_history", "deficit", "reserve", "already_funded",
])
def test_extra_review_cannot_cut_top_up_or_bypass_repayment_guards(case):
    state, entry = idle_month()
    if case == "war":
        state.tables["sp2_wars"] = pl.DataFrame({"attacking_side": [[1]], "defending_side": [[2]]})
    elif case == "cooldown":
        entry["pilot"]["until"] = {R + k: 90 * DAY for k in ("education", "infra")}
    elif case == "no_room":
        entry["pilot"]["allocation_ceiling"] = 0.0
    elif case == "solvent_without_history":
        state.tables.pop("sp2_fiscal_history")
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(1.0).alias("available_money")
        )
    elif case == "short_history":
        state.tables["sp2_fiscal_history"] = state.tables["sp2_fiscal_history"].head(7)
    elif case == "low_history":
        state.tables["sp2_fiscal_history"] = state.tables["sp2_fiscal_history"].with_columns(
            pl.lit(-10.0 + 4.9 / 365).alias("after")
        )
    else:
        changes = {
            "debt_guard": {"available_money": -2600.0, "budget_revenue_exports": 260.0},
            "deficit": {"budget_expense_security": 80.0},
            "reserve": {"budget_expense_security": 45.0},
            "already_funded": {R + "education": 0.1, R + "infra": 0.1},
        }[case]
        state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
            pl.lit(value).alias(key) for key, value in changes.items()
        )
    review(state)
    assert not entry["pending"]
    assert entry["pilot"]["last"]["choice"] is None


def test_sustained_distress_prioritizes_other_cuts_but_keeps_original_steps():
    row = country() | {"available_money": -20.0, "budget_revenue_tax": 65.0}
    original = rank_programs(row, increase=False, at_war=False)
    stressed = row | {"fiscal_sustained_distress": 1.0}
    result = plan(stressed)
    keys = [key for key, _ in result.changes]
    assert keys and keys[0] not in {R + "healthcare", R + "education", R + "infra", R + "telecom"}
    for key, target in result.changes:
        assert target == pytest.approx(max(0.0, row[key] - (0.10 - 0.005 * original.index(key))))
    assert plan(stressed, war=True) == plan(row, war=True)
    urgent = stressed | {"available_money": -1001.0}
    assert plan(urgent) == plan(row | {"available_money": -1001.0})


def test_sustained_distress_requires_eight_primary_losses_and_current_deficit():
    state = world()
    state.tables["sp2_countries"] = state.tables["sp2_countries"].with_columns(
        pl.when(pl.col("id") == 2).then(-20.0).otherwise(500.0).alias("available_money"),
        pl.when(pl.col("id") == 2).then(74.0).otherwise(100.0).alias("budget_revenue_tax"),
    )
    entry = state.globals["sp2_controllers"][FOREIGN]
    row = state.tables["sp2_countries"].row(1, named=True)
    normal = dict(plan(row).changes)
    stressed = dict(plan(row | {"fiscal_sustained_distress": 1.0}).changes)
    assert normal != stressed
    for count, expected in [(7, normal), (8, stressed)]:
        state.tables["sp2_fiscal_history"] = pl.DataFrame({
            "country_id": [2] * count, "before": [-20.0] * count,
            "after": [-21.0] * count, "elapsed_days": [1.0] * count,
        })
        review(state)
        assert entry["pilot"]["last"]["choice"]["value"] == expected
        entry["pending"].clear()
