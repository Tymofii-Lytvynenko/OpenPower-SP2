"""Synthetic v7 producer queues, event vectors and market boundaries."""

from struct import pack

import polars as pl
import pytest

from sp2_importer.market_save_decoder import production_market, sale_listings


def order(
    rid=4, quantity=23, sent=5, accumulated=5.125, design=56, builder=1, buyer=2,
    age=16.5, bonus=1.25, speed=2, priority=3,
):
    # A stale UI timestamp and nonzero alignment bytes cannot affect production.
    return pack(
        "<3If3I3fBBHI", rid, quantity, sent, accumulated, design, builder, buyer, age,
        float("nan"), bonus, speed, 1, 0xABCD, priority,
    )


def block(listings=(13, 7), *, dirty=1, count=3, requests=None, capacity=1.0):
    if requests is None:
        requests = [order()]
    return b"".join((
        pack("<dII", 14.5, 9, 2),
        pack("<I", len(requests)), *requests, pack("<BI", dirty, 1), bytes(32), pack("<f", capacity),
        pack("<IBIf", 0, 0, 0, 1),
        pack("<6I", 1, 2, 0, 1, 1, 2),
        pack("<4Iq", 1, 1, 1, 2, 900),
        pack("<I", len(listings)), b"".join(pack("<I", i) for i in listings),
        pack("<dI", 15.0, count),
    ))


def decode(data):
    return sale_listings(data, 14.5, 2, pl.Series([7, 8, 13]))


def test_sale_set_is_independent_of_reserve_membership_and_hash_order():
    assert decode(b"prefix" + block()).rows() == [(1, 7), (2, 13)]
    assert decode(block((7, 13))).equals(decode(block()))
    assert decode(block(())).schema == {"id": pl.Int64, "unit_id": pl.Int64}
    assert decode(block(())).is_empty()


def test_saved_requests_preserve_priority_order_and_partial_shipments():
    data = block(requests=[order(7), order(2, buyer=1, priority=0)], capacity=0.625)
    result = production_market(data, 14.5, 2, pl.Series([7, 8, 13]))
    assert result.next_id == 9
    assert result.remaining == {"1": 0.625, "2": 1.0}
    assert result.requests.rows() == [
        (7, 1, 2, 56, 23, 5, 5.125, 16.5, 2, 3, 1.25),
        (2, 1, 1, 56, 23, 5, 5.125, 16.5, 2, 0, 1.25),
    ]
    empty = production_market(block(requests=[]), 14.5, 2, pl.Series([7, 8, 13]))
    assert empty.next_id == 9
    assert empty.requests.is_empty() and empty.requests.schema == result.requests.schema


@pytest.mark.parametrize("requests", [
    [order(), order()], [order(0)], [order(9)], [order(builder=2)], [order(buyer=0)],
    [order(buyer=3)], [order(design=0)], [order(quantity=5)], [order(accumulated=4.99)],
    [order(accumulated=24)], [order(accumulated=6.25)], [order(accumulated=float("nan"))], [order(age=-1)],
    [order(age=float("inf"))], [order(speed=4)], [order(priority=4)], [order(bonus=0)],
    [order(bonus=float("nan"))], [order(bonus=5.1)],
])
def test_bad_active_records_cannot_fund_a_delivery_or_refund(requests):
    with pytest.raises(ValueError, match="Invalid production request"):
        decode(block(requests=requests))


@pytest.mark.parametrize("capacity", [-0.01, 1.01, float("nan"), float("inf")])
def test_invalid_capacity_cannot_be_published(capacity):
    with pytest.raises(ValueError, match="Invalid production capacity"):
        decode(block(capacity=capacity))


@pytest.mark.parametrize("data", [
    b"", block() * 2, block()[:-1], block((13, 13)), block((14,)),
    block((7, 8, 13, 14)), block(dirty=2), block(count=4),
])
def test_unverified_or_malformed_listings_do_not_generate_available_stock(data):
    with pytest.raises(ValueError):
        decode(data)
