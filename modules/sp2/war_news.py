"""Public war events for Event_Log, independent of private command receipts."""

from collections.abc import Sequence

import polars as pl
from sp2.capital_location import capital_position
from src.shared.state import GameState

# SDK 1.5.7 Client/Include/sp2_event_log_window.h:16, per sphere.
NEWS_LIMIT = 50


def _capital(state: GameState, country: int) -> tuple[float, float] | None:
    """Freeze Country A's position at publication, as in InsertPendingNews."""
    countries = state.tables.get("sp2_countries")
    if countries is None or not {"id", "capital_id"} <= set(countries.columns):
        return None
    ids = countries.filter(pl.col("id") == country)["capital_id"]
    return capital_position(state.tables, ids.item() if len(ids) == 1 else None)


def order_minute(state: GameState, actor: int) -> int:
    # A scheduled turn can run in a batch with unused credit already booked
    # for a later day. Only manual orders occur at the displayed cursor.
    pending = state.globals.get("sp2_pending_minutes", 0)
    manual = actor == state.globals.get("sp2_player_country_id", actor)
    return state.time.total_minutes + (pending if manual else 0)


def publish_war_news(
    state: GameState, war_id: int, country: int, opponents: Sequence[int], *, minute: int, peace: bool = False,
) -> None:
    """SDK sp2_data_control_layer.cpp:1835–1844 and 1929–1938."""
    if not opponents:
        return
    data = state.globals
    history = data.get("sp2_war_events", [])
    sequence = history[-1]["sequence"] if history else 0
    position = _capital(state, country)
    entries = [
        {
            "sequence": sequence + offset, "minute": minute, "war_id": war_id,
            "country": country, "other": opponent, "kind": "settled" if peace else "declared",
            "position": list(position) if position is not None else None,
        }
        for offset, opponent in enumerate(sorted(set(opponents)), start=1)
    ]
    data["sp2_war_events"] = (history + entries)[-NEWS_LIMIT:]
