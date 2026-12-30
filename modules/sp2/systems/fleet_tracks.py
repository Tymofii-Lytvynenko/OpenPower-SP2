"""Simultaneous closest approaches along the current directed water legs."""

from dataclasses import dataclass

from sp2.systems.land_routes import Point
from sp2.systems.naval_routes import near_contact


@dataclass(frozen=True, slots=True)
class Passage:
    """Measure the encounter from a fixed waypoint to avoid interval-dependent subtraction."""

    anchor: float
    before_arrival: float

    @property
    def elapsed(self) -> float:
        return self.anchor - self.before_arrival

    def remaining(self, arrival: float) -> float:
        # The relative phase of two legs survives a scheduler split.
        # Remove sub-tick cancellation noise only from their difference.
        return self.before_arrival + round(arrival - self.anchor, 12)


@dataclass(frozen=True, slots=True)
class Track:
    origin: Point
    target: Point
    remaining: float
    duration: float

    @property
    def velocity(self) -> Point:
        # Four installed water links span exactly 180 degrees. Keep the
        # directed sign on that tie so reverse trips follow the same arc.
        dx = self.target[0] - self.origin[0]
        if abs(dx) > 180:
            dx -= 360 if dx > 0 else -360
        return dx / self.duration, (self.target[1] - self.origin[1]) / self.duration

    def at(self, passage: Passage) -> Point:
        left = passage.remaining(self.remaining)
        if left <= 1e-9:
            return self.target
        east, north = self.velocity
        # Preserve the full precision of the graph, including fractional
        # midpoints that would be lost by rounding geographic coordinates.
        lon = (self.target[0] - east * left + 180) % 360 - 180
        return lon, self.target[1] - north * left


def closest_passage(
    ship: Track, other: Track | Point, after: float, elapsed: float,
) -> Passage | None:
    """Find an interior pass missed by waypoint sampling. Both vessels share one clock."""
    # Solve backwards from the first vessel's fixed arrival instead of
    # recomputing the same encounter from a partially elapsed segment.
    a = ship.target
    vx, vy = ship.velocity
    end = ship.remaining
    if isinstance(other, Track):
        u, v = other.velocity
        skew = round(other.remaining - ship.remaining, 12)
        b = other.target[0] - skew * u, other.target[1] - skew * v
        vx, vy = vx - u, vy - v
        end = min(end, other.remaining)
    else:
        b = other
    speed_squared = vx * vx + vy * vy
    if not speed_squared:
        return None
    dy = a[1] - b[1]
    closest = None
    # Opposite tracks can cross the date line before approaching one another.
    # Consider adjacent longitude copies as well as the wrapped endpoint offset.
    dx = (a[0] - b[0] + 180) % 360 - 180
    for offset in (dx, dx - 360, dx + 360):
        left = (offset * vx + dy * vy) / speed_squared
        passage = Passage(ship.remaining, left)
        time = passage.elapsed
        if time <= after + 1e-9 or time > elapsed + 1e-9 or time >= end - 1e-9:
            continue
        # Only the nearest longitude copy can witness this approach.
        if abs(offset - vx * left) > 180:
            continue
        target = other.at(passage) if isinstance(other, Track) else other
        if near_contact(ship.at(passage), target) and (closest is None or time < closest.elapsed):
            closest = passage
    return closest
