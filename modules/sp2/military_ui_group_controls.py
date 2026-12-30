"""Player controls for group cancellation and missile carrier assignment."""

from dataclasses import dataclass

from sp2.military_orders import order_blocker
from sp2.pillars import owned, target_id
from sp2.strategic_dialogs import _player_missiles
from sp2.systems.sp2_military import SP2MilitaryAction


@dataclass
class GroupControls:
    opened: bool = False
    missile_id: int | None = None

    def render(self, state, frame, inventory, rows):
        if not self.opened or not owned(state, frame):
            return
        country = target_id(state, frame)
        groups = {row["group_id"] for row in rows}
        group = (
            inventory.group_id
            if inventory.group_id is not None
            else (next(iter(groups)) if len(groups) == 1 else None)
        )
        unit = rows[0]["unit_id"] if len(rows) == 1 else 0
        with frame.ui.window(
            "GROUP ORDERS",
            x=30,
            y=80,
            w=350,
            h=400,
            test_id="unit_list.orders.panel",
        ) as opened:
            if not opened:
                self.opened = False
                return
            ui = frame.ui
            ui.text(f"Group: #{group}" if group else "Select one group")
            for action, label in (
                ("cancel_move", "Cancel movement"),
                ("cancel_deployment", "Cancel deployment"),
            ):
                request = SP2MilitaryAction(
                    frame.net_client.player_id,
                    action,
                    country or 0,
                    group_id=group or 0,
                )
                reason = (
                    order_blocker(
                        state.tables,
                        request,
                        nuclear=state.globals.get("sp2_nuclear_allowed", True),
                    )
                    if group and country
                    else "Select one group"
                )
                enabled = bool(
                    frame.is_own_country
                    and not inventory.pending
                    and not inventory.training_question
                    and not reason
                )
                if (
                    ui.button(
                        label, test_id="unit_list.orders." + action, enabled=enabled
                    )
                    and enabled
                ):
                    inventory._dispatch(frame, [request], label)
                if reason:
                    ui.text_disabled(reason)
            missiles = _player_missiles(state, country) if country else []
            ids = [row[0] for row in missiles]
            if self.missile_id not in ids:
                self.missile_id = ids[0] if ids else None
            if ids and self.missile_id is not None:
                labels = tuple(
                    f"#{mid} · {qty} · " + (f"sub #{sid}" if sid else "unassigned")
                    for mid, qty, _, sid in missiles
                )
                changed, index = ui.combo(
                    "Missile",
                    ids.index(self.missile_id),
                    labels,
                    test_id="unit_list.orders.missile",
                )
                if changed and 0 <= index < len(ids):
                    self.missile_id = ids[index]
            else:
                ui.text_disabled("No owned missiles available")
            for carrier, label, key in (
                (unit, "Assign to selected submarine", "assign"),
                (0, "Remove carrier assignment", "unassign"),
            ):
                request = SP2MilitaryAction(
                    frame.net_client.player_id,
                    "assign_missile_sub",
                    country or 0,
                    missile_id=self.missile_id or 0,
                    unit_id=carrier,
                )
                reason = (
                    order_blocker(
                        state.tables,
                        request,
                        nuclear=state.globals.get("sp2_nuclear_allowed", True),
                    )
                    if self.missile_id and country
                    else "Select a missile"
                )
                if key == "assign" and not unit:
                    reason = "Select one submarine"
                enabled = bool(
                    frame.is_own_country
                    and not inventory.pending
                    and not inventory.training_question
                    and not reason
                )
                if (
                    ui.button(label, test_id="unit_list.orders." + key, enabled=enabled)
                    and enabled
                ):
                    inventory._dispatch(frame, [request], label)
                if reason:
                    ui.text_disabled(reason)
            if inventory.feedback:
                ui.text(inventory.feedback)
