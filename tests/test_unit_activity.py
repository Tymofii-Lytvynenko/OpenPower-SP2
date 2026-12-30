"""Country-indexed v7 mover queues with synthetic deadlines and roster checks."""

from struct import pack, unpack

import polars as pl
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from sp2_importer.unit_activity import unit_activity

RESERVES = pl.DataFrame({"owner_id": [3, 1], "group_id": [14, 12]})
DEPLOYING = pl.DataFrame({"owner_id": [1, 3], "group_id": [25, 27]})
AVAILABLE = pl.DataFrame({"unit_id": [91, 92], "owner_id": [1, 3], "training": [0, 2]})
ANCHOR = pack("<4I", 3, 12, 0, 14)


def block(*, arrivals=((25, 123.5), (27, 127.25)), courses=((91, 129.125, 110.0, 0),), tail=0):
    first, last = arrivals
    return b"".join((
        ANCHOR, pack("<I", 3),
        pack("<IIId", 1, first[0], 0x12345678, first[1]),
        pack("<I", 0), pack("<IIId", 1, last[0], 0xFFFFFFFF, last[1]),
        pack("<I", len(courses)), *(pack("<IffI", *course) for course in courses),
        pack("<4I", 2, 31, 32, tail),
    ))


def decode(raw, *, reserves=RESERVES, deploying=DEPLOYING, available=AVAILABLE):
    return unit_activity(
        b"prefix" + raw + b"producer", end=len(raw) + 6, day=120.25, countries=3,
        reserves=reserves, deploying=deploying, available=available,
    )


def test_sparse_owners_and_independent_course_deadlines():
    raw = block(courses=[(92, 171.5, 50.0, 2), (91, 131.0, 101.0, 0)])
    due, training = decode(raw)
    assert due == {25: 123.5, 27: 127.25}
    assert training.rows() == [(92, 3, 2, 3, 50.0, 171.5), (91, 1, 0, 1, 101.0, 131.0)]
    assert training.schema["completion_day"] == pl.Float64
    for offset in range(len(raw)):
        with pytest.raises(ValueError):
            decode(raw[:offset])


@given(
    st.floats(min_value=120.5, max_value=5000, allow_infinity=False, allow_nan=False),
    st.floats(min_value=121, max_value=6000, allow_infinity=False, allow_nan=False),
)
@settings(max_examples=50, deadline=None)
def test_deployment_uses_real64_and_training_uses_real32(arrival, completion):
    due, training = decode(block(arrivals=((25, arrival), (27, 127.25)), courses=[(91, completion, 10, 0)]))
    assert due[25] == arrival
    assert training["completion_day"].item() == unpack("<f", pack("<f", completion))[0]


@pytest.mark.parametrize("raw", [
    ANCHOR + block(), block() + b"x", block(tail=1), block().replace(ANCHOR, pack("<4I", 3, 14, 0, 12)),
    block(arrivals=((27, 122), (25, 123))), block(arrivals=((25, 122), (25, 123))),
    block(arrivals=((25, 122), (22, 123))), block(arrivals=((25, float("nan")), (27, 123))),
    block(arrivals=((25, float("inf")), (27, 123))), block(arrivals=((25, 0), (27, 123))),
    block(courses=[(91, 150, 100, 0)] * 2), block(courses=[(92, 150, 100, 0)]),
    block(courses=[(10, 150, 100, 0)]), block(courses=[(91, 100, 100, 0)]),
    block(courses=[(91, 150, 140, 0)]), block(courses=[(91, float("nan"), 100, 0)]),
    block(courses=[(91, float("inf"), 100, 0)]), block(courses=[(91, 140, float("nan"), 0)]),
])
def test_reject_ambiguous_boundaries_foreign_groups_and_unverified_courses(raw):
    with pytest.raises(ValueError):
        decode(raw)


def test_roster_must_match_the_queues():
    with pytest.raises(ValueError):
        decode(block(), deploying=DEPLOYING.head(1))
    with pytest.raises(ValueError):
        decode(block(), deploying=pl.concat([DEPLOYING, DEPLOYING.head(1)]))
    with pytest.raises(ValueError):
        decode(block(), reserves=pl.concat([RESERVES, RESERVES.head(1)]))
    with pytest.raises(ValueError):
        decode(block(), available=AVAILABLE.tail(1))
    with pytest.raises(ValueError):
        decode(block(), available=AVAILABLE.with_columns(training=pl.lit(3)))
