"""The SDK globe's offshore bombardment command and its receipts."""

import polars as pl
from sp2.systems.offshore import capable_fleets, offshore_points
from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.ui_sdk import Frame, Snapshot


class MapBombardment:
    def __init__(self) -> None:
        self.pending: dict[str, int] = {}

    def render(self, state: Snapshot, frame: Frame) -> None:
        if not self.pending:
            return
        for result in state.journal.command_results:
            ticket = result["command_id"]
            if ticket not in self.pending:
                continue
            group = self.pending.pop(ticket)
            if result["status"] != "executed" and frame.show_message:
                frame.show_message(
                    "Bombard region", f"Fleet {group}: {result.get('message') or 'Order rejected'}"
                )

    def menu(self, state: Snapshot, frame: Frame, region: int) -> None:
        actor = state.globals.get("sp2_player_country_id")
        principal = state.globals.get("sp2_player_id")
        territories = state.tables.get("sp2_territories")
        if (
            type(actor) is not int or actor <= 0 or principal is None
            or frame.net_client.player_id != principal or frame.unit_drop is not None
            or territories is None or not {"id", "country_id"} <= set(territories.columns)
        ):
            return
        rows = territories.filter(pl.col("id") == region)
        if rows.height != 1:
            return
        owner = rows["country_id"].item()
        if type(owner) is not int or owner <= 0 or owner == actor or not offshore_points(state.tables, region):
            return
        # SDK sp2_background_earth.cpp:340, 8777-8794 uses string 102095.
        if not frame.ui.menu_item("Bombard region", test_id="map.bombard_region"):
            return
        capable = capable_fleets(state.tables, actor)
        selected = {int(gid) for gid in frame.selected_unit_ids if gid.isdecimal()}
        if not selected and isinstance(frame.selected_unit_id, str) and frame.selected_unit_id.isdecimal():
            selected.add(int(frame.selected_unit_id))
        # SDK sp2_data_control_layer.cpp:2211-2239 falls back when no selected group qualifies.
        groups = capable & selected or capable
        if not groups:
            if frame.show_message:
                frame.show_message("Bombard region", "No available fleet can bombard this region")
            return
        for group in sorted(groups):
            ticket = frame.net_client.send_action(SP2MilitaryAction(
                frame.net_client.player_id, "bombard_region", actor,
                group_id=group, target_region_id=region, target_country_id=owner,
            ))
            self.pending[ticket] = group
