from copy import deepcopy

import pytest
from gameplay_observations import observations


def test_daily_counts_keep_old_events_without_counting_them_again():
    war = dict(war_id=1, attacking_side=[1], defending_side=[2], is_active=True)
    treaty = dict(
        treaty_id=4,
        treaty_type=10,
        side_a_active=[2, 3],
        side_b_active=[1],
        is_active=True,
    )
    event = dict(hour=5, region=2, event="drought", country=1)
    base = dict(fiscal={}, elections=0, pending=[])
    entries = [
        dict(base, day=0, treaties=[treaty]),
        dict(
            base,
            day=1,
            pending=[6],
            wars=[war],
            economic=[event],
            treaties=[treaty, dict(treaty, treaty_id=5)],
        ),
        dict(base, day=2, pending=[6], economic=[event, dict(event, hour=36)]),
        dict(
            base,
            day=3,
            wars=[dict(war, is_active=False)],
            economic=[dict(event, hour=36)],
        ),
        dict(base, day=4, pending=[7]),
    ]
    original = deepcopy(entries)
    summary = observations(entries, 1)
    assert entries == original
    assert summary["events"] == summary["player_events"] == {"drought": 2}
    assert summary["conflict_days"] == 2
    assert summary["settled"] == summary["wars"] == 1
    assert summary["settled_duration_days"] == {2: 1}
    assert summary["player_wars"] == [1]
    assert summary["invitation_days"] == {6: 1, 7: 4}
    assert summary["longest_gap_without_new_invitation"] == 2
    assert summary["embargo_days"] == {5: 1}
    assert summary["active_embargo_pairs_by_type"] == {10: 2}
    assert summary["new_treaty_ids_by_type"] == {10: 1}


def test_missing_day_cannot_be_counted_as_quiet():
    with pytest.raises(ValueError, match="Missing or duplicate day"):
        observations([{"day": 1}], 1)


def test_debt_relapse_caps_and_distinct_repeat_wars():
    treaties = [
        dict(
            treaty_id=kind,
            treaty_type=kind,
            side_a_active=[1, 2],
            side_b_active=[3, 4],
            is_active=True,
        )
        for kind in (10, 12)
    ]
    war = dict(
        war_id=1,
        master_attacking=1,
        master_defending=2,
        attacking_side=[1],
        defending_side=[2],
        is_active=False,
    )
    second = dict(
        war,
        war_id=2,
        master_attacking=2,
        master_defending=1,
        attacking_side=[2],
        defending_side=[1],
    )
    base = dict(fiscal={}, elections=0, pending=[], treaties=treaties)
    summary = observations(
        [
            dict(base, day=0, negative_cash=[2, 3], wars=[war]),
            dict(base, day=1, negative_cash=[], wars=[war]),
            dict(base, day=2, negative_cash=[3, 4], wars=[war, second]),
        ],
        1,
    )
    assert summary["foreign_at_both_caps"] == 1
    assert summary["repeat_wars"] == 1
    assert summary["negative_cash_ever"] == 3
    assert summary["negative_cash_final"] == summary["returned_to_nonnegative"] == 2
    assert summary["still_nonnegative"] == 1
