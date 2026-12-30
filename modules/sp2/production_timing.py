"""Read-only delivery estimates for the original production queue and order form."""

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ProductionWork:
    request: int
    setup: float
    age: float
    wanted: int
    shipped: int
    accumulated: float
    points: int
    rate: float


@dataclass(frozen=True, slots=True)
class ProductionStatus:
    days: int | None
    preparing: bool
    fraction: float


def estimate_delivery(work: list[ProductionWork], capacity: float) -> dict[int, ProductionStatus]:
    """Advance between setup and delivery boundaries at constant producer capacity."""
    # Each active order has already been placed by the authoritative queue.
    # Held orders keep aging but occupy no points. Never iterate a day per unit.
    pending = [job for job in work if job.points > 0]
    remaining = {job.request: job.wanted - job.accumulated for job in pending}
    ready = {job.request: max(0, math.floor(job.setup - job.age)) for job in pending}
    finished: dict[int, int] = {}
    day = 0
    while pending and capacity > 0:
        rates: dict[int, float] = {}
        step: int | None = None
        available = capacity
        for job in pending:
            if available <= 0:
                break
            key = job.request
            if ready[key] > day:
                wait = ready[key] - day
            else:
                points = min(available, job.points)
                available -= points
                rates[key] = points * job.rate
                wait = max(1, math.ceil(remaining[key] / rates[key]))
            step = wait if step is None else min(step, wait)
        if step is None:
            break
        day += step
        # Points used on the last day of a request become available tomorrow.
        for key, rate in rates.items():
            if remaining[key] / rate <= step:
                finished[key] = day
            else:
                remaining[key] -= rate * step
        pending = [job for job in pending if job.request not in finished]

    # SDK sp2_unit_productor.cpp:675–707 and sp2_unit_production_window.cpp:783–803
    # use the same bar first for setup, then for the delivered fraction.
    return {
        job.request: ProductionStatus(
            finished.get(job.request),
            job.age < job.setup,
            job.age / job.setup if job.age < job.setup else job.shipped / job.wanted,
        )
        for job in work
    }
