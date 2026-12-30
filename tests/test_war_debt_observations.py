import pytest
from sp2.treasury import DEBT_INTEREST_RATE
from war_debt_observations import debt_flows, peace_reviews


def snapshot(day, cash, *entries):
    return {
        "day": day,
        "minute": 1440 * day,
        "cash": cash,
        "settled": list(entries),
        "bankruptcies": [],
    }


def settlement(country, before, after, day=1):
    return {
        "country_id": country,
        "before": before,
        "after": after,
        "elapsed_days": 10,
        "commit_minute": day * 1440,
    }


def test_interest_and_nonbudget_changes_are_separate_from_repayment():
    opening = snapshot(0, {"1": -365.0, "2": 10.0, "3": -40.0})
    first = snapshot(
        1,
        {"1": -364.5, "2": -2.0, "3": 4.0},
        settlement(1, -364.0, -364.5),
        settlement(2, 10.0, -2.0),
        settlement(3, -40.0, 4.0),
    )
    last = snapshot(2, {"1": -364.5, "2": -2.0, "3": -1.0})
    result = debt_flows([opening, first, last])
    assert result["interest"] == pytest.approx(404 * DEBT_INTEREST_RATE * 10 / 365)
    assert result["primary"] == pytest.approx(31.5 + result["interest"])
    assert result["other"] == -4
    assert result["reduced_but_owing"] == 2
    assert result["interest_absorbs_surplus"] == 1
    assert result["new_since_opening"] == result["relapsed_by_end"] == 1
    assert result["cleared_from_opening"] == 0


def test_incomplete_or_stale_fiscal_evidence_is_rejected():
    opening = snapshot(0, {"1": -10})
    with pytest.raises(ValueError, match="Incomplete"):
        debt_flows([opening, snapshot(2, {"1": -10})])
    with pytest.raises(ValueError, match="Stale"):
        debt_flows([opening, snapshot(1, {"1": -10}, settlement(1, -10, -10, 0))])


def test_repeated_rows_do_not_duplicate_wars_or_settlement_dates():
    war = {
        "war_id": 1,
        "master_attacking": 2,
        "master_defending": 3,
        "declared_minute": 100,
        "is_active": True,
    }
    settled = dict(war, is_active=False)
    first = {"war": 1, "minute": 100 + 32 * 1440}
    rows = [
        {"day": 0, "minute": 100, "wars": [war], "reviews": []},
        {"day": 33, "wars": [settled], "reviews": [first]},
        {"day": 34, "wars": [settled], "reviews": []},
    ]
    (report,) = peace_reviews(rows)
    assert report["checks"] == 1 and report["eligible_age"] == 32
    assert report["settled_on_first"] and report["end"] == 33


def test_recent_recovery_is_distinct_from_clearing_principal():
    rows = [snapshot(0, {"1": -10.0, "2": -10.0})]
    rows.extend(
        snapshot(
            day,
            {"1": -10.0 + day, "2": -10.0 - day},
            settlement(1, -11.0 + day, -10.0 + day, day),
            settlement(2, -9.0 - day, -10.0 - day, day),
        )
        for day in range(1, 9)
    )
    result = debt_flows(rows)
    assert result["closing"] == 2
    assert result["eight_net_gains"] == result["eight_net_losses"] == 1
    assert result["covered_if_interest_refunded"] == 0
    assert debt_flows(rows[:-1])["eight_net_gains"] == 0
