"""Recipient and public records for committed missions, SDK 1.5.7 DCL 6711–6770."""

from typing import Any

from sp2.capital_location import capital_position
from sp2.cell_effects import MISSION_ESPIONAGE
from sp2.war_news import NEWS_LIMIT, order_minute
from src.shared.state import GameState


def publish_mission(state: GameState, report: dict[str, Any], capital: int | None) -> None:
    owner, target = report["owner_id"], report["target_country_id"]
    attribution = report["attributed_country_id"]
    success = report["succeeded"]
    if success and not attribution and report["mission_type"] == MISSION_ESPIONAGE:
        return
    data = state.globals
    events = data.get("sp2_cell_events", [])
    position = capital_position(state.tables, capital)
    public = {
        "sequence": events[-1]["sequence"] + 1 if events else 1,
        "minute": order_minute(state, owner),
        "country": target,
        "other": attribution if success else owner,
        "position": list(position) if position is not None else None,
        "mission_type": report["mission_type"],
        "target_sector": report["target_sector"],
        "succeeded": success,
    }
    data["sp2_cell_events"] = [*events, public][-NEWS_LIMIT:]

    player = data.get("sp2_player_country_id")
    if not player or player == owner or player not in (target, attribution):
        return
    # The recipient dialog never discloses the source of a successful mission.
    letter = {
        "sequence": public["sequence"],
        "recipient": player,
        "framed": player == attribution,
        "country": target if player == attribution else (0 if success else owner),
        "mission_type": report["mission_type"],
        "target_sector": report["target_sector"],
        "specific_target": report["specific_target"],
        "succeeded": success,
        "captured": report["captured"],
        "effect_changed": report["effect_changed"],
    }
    data["sp2_cell_mail"] = [*data.get("sp2_cell_mail", ()), letter][-NEWS_LIMIT:]
