"""Bilateral military withdrawal, SDK 1.5.7 sp2_unit_mover.cpp:2454–2520."""

from collections.abc import Mapping

import polars as pl
from sp2.systems.land_routes import controller_column, overland_roster
from sp2.systems.sp2_military_status import STATUS_MOVING, preparing_move
from sp2.systems.sp2_movement import cancel_group_movement, order_group_movement
from sp2.systems.treaty_access import allied_value, improved_relations
from src.shared.state import GameState

WITHDRAWAL_UNAVAILABLE = "Cannot safely withdraw all groups"


def presence(tables: Mapping[str, pl.DataFrame], host: int, guest: int) -> dict[int, bool]:
    """Group IDs inside the host (True) or approaching from outside (False)."""
    territories = tables.get("sp2_territories")
    groups = tables.get("sp2_unit_groups")
    if (
        not host or not guest or host == guest
        or territories is None or "id" not in territories or controller_column(territories) not in territories
        or groups is None or not {"group_id", "owner_id", "region_id", "status"} <= set(groups.columns)
    ):
        return {}
    controlled = set(territories.filter(pl.col(controller_column(territories)) == host)["id"])
    affected = {}
    for group in groups.filter(pl.col("owner_id") == guest).iter_rows(named=True):
        if not group["region_id"] or group.get("withdraw_from") == host or not group["group_id"]:
            continue
        inside = group["region_id"] in controlled
        path = group.get("path_waypoints") or ()
        if inside or (
            path and path[-1] in controlled and (group["status"] == STATUS_MOVING or preparing_move(group))
        ):
            affected[group["group_id"]] = inside
    return affected


def withdraw(state: GameState, host: int, guest: int) -> bool:
    """Apply within the caller's transaction. A missing route must not leave a partial order."""
    affected = presence(state.tables, host, guest)
    relations = improved_relations(state.tables.get("sp2_relations"), host, guest, 10.0)
    if not affected or relations is None:
        return False
    for gid, inside in sorted(affected.items()):
        if not overland_roster(state, guest, gid):
            return False
        if inside:
            accepted, _ = order_group_movement(state, guest, gid, 0, withdraw_from=host)
        else:
            accepted, _ = cancel_group_movement(state, guest, gid)
        if not accepted:
            return False
    # SDK sp2_data_control_layer.cpp:3996–4012 rewards the requesting party.
    state.update_table("sp2_relations", relations)
    return True


def agrees_to_withdraw(
    host: int, guest: int, relation: float, treaties: pl.DataFrame,
    values: dict[int, float] | None,
) -> bool | None:
    """SDK sp2_ai.cpp:3134–3166, invitation to the country on side B."""
    if relation > -40.0:
        return True
    if values is None:
        return None

    asking = allied_value(treaties, values, host)
    inside = allied_value(treaties, values, guest)
    ratio = inside / asking if asking else (10.0 if inside else 1.0)
    threshold = 0.5 + 0.5 * ((relation + 40.0) / -60.0)
    return ratio < threshold
