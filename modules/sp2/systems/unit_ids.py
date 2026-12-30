"""IDs shared by conventional unit stacks and the strategic inventory."""

from collections.abc import Mapping

import polars as pl
from src.shared.state import GameState

LAST_ID = "sp2_unit_last_id"


def highest_live_id(tables: Mapping[str, pl.DataFrame]) -> int:
    units = tables.get("sp2_units")
    inventory = tables.get("sp2_missiles")
    last_unit = units["unit_id"].max() if units is not None and "unit_id" in units else 0
    last_item = inventory["missile_id"].max() if inventory is not None and "missile_id" in inventory else 0
    return max(last_unit or 0, last_item or 0)


def next_unit_id(state: GameState) -> int:
    # SDK DeployMissileFromUnitGroup shares NewUnitID with conventional
    # production. A deleted item may still be named by a queued command.
    issued = state.globals.get(LAST_ID, 0)
    if type(issued) is not int or not 0 <= issued < 2**63:
        raise ValueError("Invalid unit ID counter")
    return max(issued, highest_live_id(state.tables)) + 1


def remember_unit_ids(state: GameState) -> None:
    """Seed legacy saves and retain the highest issued ID through later removals."""
    state.globals[LAST_ID] = next_unit_id(state) - 1
