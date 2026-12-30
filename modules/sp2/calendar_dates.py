"""Conversion between v7 calendar fields and elapsed simulation days."""

from calendar import monthrange
from datetime import datetime, timedelta

from src.shared.state import GAME_EPOCH


def display_date(total_minutes: int, pending: object) -> str:
    """Use accepted time on both the HUD and the checkpoint list."""
    minutes = total_minutes + (pending if type(pending) is int else 0)
    return (GAME_EPOCH + timedelta(minutes=minutes)).strftime("%Y-%m-%d %H:%M")


def decode_date(value: object) -> datetime | None:
    if type(value) is not int or value <= 0:
        return None
    # SDK Hector/golem_date_time.h uses tenths of a second and fixed 31-day
    # slots. Subtracting packed values would count nonexistent calendar days.
    slot, remainder = divmod(value, 864_000)
    year, month_day = divmod(slot, 12 * 31)
    month, day = divmod(month_day, 31)
    try:
        return datetime(year, month + 1, day + 1) + timedelta(
            milliseconds=remainder * 100
        )
    except (ValueError, OverflowError):
        return None


def election_day(value: object, epoch: datetime) -> float | None:
    scheduled = decode_date(value)
    if scheduled is None or scheduled < epoch:
        return None
    return (scheduled - epoch) / timedelta(days=1)


def next_election_day(day: float, epoch_year: int) -> float:
    """Keep the anniversary when the four-year term crosses a leap day."""
    epoch = datetime(epoch_year, 1, 1)
    current = epoch + timedelta(days=day)
    year = current.year + 4
    anniversary = current.replace(
        year=year, day=min(current.day, monthrange(year, current.month)[1])
    )
    return (anniversary - epoch) / timedelta(days=1)
