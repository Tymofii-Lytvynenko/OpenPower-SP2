from datetime import datetime

import pytest
from sp2.calendar_dates import decode_date, election_day, next_election_day


def packed(year, month, day, ticks=0):
    return ((year * 12 + month - 1) * 31 + day - 1) * 864_000 + ticks


def test_packed_slots_are_calendar_dates():
    epoch = decode_date(643137408000)
    assert epoch == datetime(2001, 1, 1)
    assert decode_date(644289552000) == datetime(2004, 8, 1, 12)
    assert election_day(packed(2001, 3, 1, 432_000), epoch) == 59.5
    assert election_day(packed(2004, 3, 1), epoch) == 1155
    assert election_day(packed(2000, 12, 31), epoch) is None


@pytest.mark.parametrize(
    "value", [0, None, -1, True, 10**50, packed(2001, 2, 29), packed(2001, 4, 31)]
)
def test_unknown_dates_do_not_schedule_elections(value):
    assert decode_date(value) is None
    assert election_day(value, datetime(2001, 1, 1)) is None


def test_calendar_anniversary_preserves_fraction_and_leap_years():
    assert next_election_day(100.25, 2001) == 1561.25
    assert next_election_day(59.5, 2096) == 1519.5
