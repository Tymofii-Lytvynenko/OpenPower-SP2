"""Weekly bilateral observations, separate from the daily relation targets."""

from collections.abc import Mapping
from math import isfinite
from struct import unpack

import polars as pl

TABLE = "sp2_relation_history"
PERIOD = 7.0
SLOTS = 20
_FIELDS = tuple(f"week_{i}" for i in range(SLOTS))
_KEYS = ["country_a", "country_b"]


def imported(
    pairs: pl.DataFrame, samples: tuple[bytes, ...], due: float, size: int
) -> pl.DataFrame:
    """Decode v7 symmetric triangles in the same order as the current pair rows."""
    # SDK sp2_data_access_layer.cpp:2486–2498 writes slot zero first. Its
    # strict upper bound leaves every pair involving the last ID unwritten.
    if not isfinite(due):
        raise ValueError("Invalid relation observation time")
    a, b = pairs["country_a"], pairs["country_b"]
    indices = (b - 1) * (b - 2) // 2 + (a - 1)
    result = pairs.select(_KEYS)
    count = size * (size - 1) // 2
    series = []
    for age, name in enumerate(_FIELDS):
        if age >= len(samples) or due < (age + 1) * PERIOD:
            break
        raw = samples[age]
        if len(raw) != count * 4:
            raise ValueError("Invalid relation observation size")
        column = pl.Series(name, unpack(f"<{count}f", raw), dtype=pl.Float32).gather(
            indices
        )
        column = column.set(b == size, None)
        if (
            not (column.is_finite() & column.is_between(-100, 100))
            .fill_null(True)
            .all()
        ):
            raise ValueError("Invalid relation history values")
        series.append(column)
    return result.with_columns(series)


def sample(
    pairs: pl.DataFrame,
    previous: pl.DataFrame | None,
    elapsed: int,
) -> pl.DataFrame:
    """Keep the newest observation once even if a bulk advance crossed several deadlines."""
    current = pairs.select(
        *_KEYS, pl.col("relation").cast(pl.Float32).alias(_FIELDS[0])
    )
    if previous is None or elapsed >= SLOTS:
        return current
    # Do not associate observations by row offset after a world or ownership edit.
    kept = [
        pl.col(name).alias(_FIELDS[i + elapsed])
        for i, name in enumerate(_FIELDS[:-elapsed])
        if name in previous
    ]
    if not kept:
        return current
    older = previous.select(*_KEYS, *kept)
    if current.select(_KEYS).equals(older.select(_KEYS)):
        return current.hstack(older.drop(_KEYS))
    return current.join(
        older, on=_KEYS, how="left", validate="1:1", maintain_order="left"
    )


def points(
    tables: Mapping[str, pl.DataFrame], left: int, right: int
) -> tuple[tuple[int, float], ...]:
    history = tables.get(TABLE)
    if history is None or not set(_KEYS).issubset(history.columns):
        return ()
    a, b = sorted((left, right))
    rows = history.filter((pl.col("country_a") == a) & (pl.col("country_b") == b))
    if rows.height != 1:
        return ()
    row = rows.row(0, named=True)
    return tuple(
        (index, value)
        for index, key in enumerate(reversed(_FIELDS))
        if (value := row.get(key)) is not None and isfinite(value)
    )
