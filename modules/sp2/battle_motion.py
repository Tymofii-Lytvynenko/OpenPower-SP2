"""Interpolate only the tactical strip between confirmed formation positions."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class _Move:
    origin: float
    destination: float
    started: float

    def at(self, now: float) -> float:
        t = min(1.0, max(0.0, (now - self.started) / 0.35))
        return self.origin + (self.destination - self.origin) * t * t * (3 - 2 * t)


@dataclass
class FormationMotion:
    _arena: int | None = None
    _moves: dict[tuple[str, int, int], _Move] = field(default_factory=dict)

    def sample(self, arena: int, rows: list[dict], now: float, animate: bool) -> list[float]:
        previous = self._moves if animate and self._arena == arena else {}
        self._arena = arena
        self._moves = {}
        positions = []
        for row in rows:
            key = (row["side"], row["country_id"], row["unit_type_id"])
            target = float(row["position"])
            move = previous.get(key)
            if move is None:
                move = _Move(target, target, now)
            elif move.destination != target:
                move = _Move(move.at(now), target, now)
            self._moves[key] = move
            positions.append(move.at(now))
        return positions
