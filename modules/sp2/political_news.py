"""Public political changes, recorded with their historical locations."""

from typing import Literal

import polars as pl
from sp2.capital_location import capital_position
from sp2.war_news import NEWS_LIMIT, order_minute
from src.shared.state import GameState

MARTIAL_LAW_REPORTS = {"martial_on": "Martial law declared", "martial_off": "Martial law lifted"}
BORDER_REPORTS = {
    "emigration_closed": "Emigration closed", "emigration_open": "Emigration opened",
    "immigration_closed": "Immigration closed", "immigration_open": "Immigration opened",
}


def _append(state: GameState, events: list[dict]) -> None:
    history = state.globals.get("sp2_political_events", [])
    sequence = history[-1]["sequence"] if history else 0
    for index, event in enumerate(events, start=sequence + 1):
        event["sequence"] = index
    state.globals["sp2_political_events"] = (history + events)[-NEWS_LIMIT:]


def publish_transfers(
    state: GameState, transfers: list[tuple[int, int, int]], *, minute: int,
) -> None:
    # SDK ConfirmChangePoliticalControl (sp2_data_control_layer.cpp:4411–4440)
    # reports each political handover, even under continued third-party occupation.
    _append(state, [
        {"kind": "territory", "minute": minute, "region": region, "country": country, "previous": old}
        for region, country, old in transfers
    ])


def _publish(
    state: GameState, country: int, kind: str,
    minute: int, capital: int | None, previous: int | None = None,
    **details: str | int | bool,
) -> None:
    point = capital_position(state.tables, capital)
    event = {
        "minute": minute, "country": country, "kind": kind,
        "capital": capital, "previous": previous,
        "position": list(point) if point is not None else None,
        **details,
    }
    _append(state, [event])


def publish_policy(
    state: GameState, country: dict, field: str, key: int, old: bool | str, new: bool | str,
) -> None:
    actor = country["id"]
    _publish(
        state, actor, "policy", order_minute(state, actor), country.get("capital_id"),
        field=field, key=key, old=old, new=new,
    )


def publish_party_status(
    state: GameState, actor: int, party: int, name: int | None, banned: bool, capital: int | None,
) -> None:
    point = capital_position(state.tables, capital)
    _append(state, [{
        "minute": order_minute(state, actor), "country": actor,
        "kind": "party_banned" if banned else "party_legal",
        "party": party, "name_id": name, "position": list(point) if point is not None else None,
    }])


def publish_border(state: GameState, actor: int, field: str, closed: bool, capital: int | None) -> str:
    kind = field if closed else field.removesuffix("_closed") + "_open"
    _publish(state, actor, kind, order_minute(state, actor), capital)
    return BORDER_REPORTS[kind]


def publish_martial_law(state: GameState, actor: int, enabled: bool, capital: int | None) -> str:
    # SDK sp2_politic_event_handler.cpp:62–67 applies martial law before
    # the capital move, so a combined command can have two different pins.
    kind: Literal["martial_on", "martial_off"] = "martial_on" if enabled else "martial_off"
    _publish(state, actor, kind, order_minute(state, actor), capital)
    return MARTIAL_LAW_REPORTS[kind]


def publish_capital_change(state: GameState, actor: int, old: int, new: int) -> None:
    _publish(state, actor, "capital", order_minute(state, actor), new, old)


def publish_relocations(state: GameState, before: pl.DataFrame, *, minute: int) -> None:
    """Report only net capital changes after the whole territorial transfer."""
    after = state.tables["sp2_countries"]
    if "capital_id" not in before or "capital_id" not in after:
        return
    # ConfirmChangeCapitalID (SDK sp2_data_control_layer.cpp:4313–4348)
    # also runs on loss and recovery of the last controlled region.
    changes = (
        before.select("id", previous="capital_id")
        .join(after.select("id", "capital_id"), on="id")
        .filter(pl.col("previous") != pl.col("capital_id"))
        .sort("id")
    )
    for actor, old, new in changes.iter_rows():
        _publish(state, actor, "capital", minute, new, old)
