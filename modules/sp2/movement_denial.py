"""Surface server refusals for this session's globe movement orders."""

from sp2.systems.sp2_military import SP2MilitaryAction
from src.shared.ui_sdk import Frame, Snapshot

_TEMPLATE = "Unit_Movement_Denial"


class MovementDenials:
    def __init__(self) -> None:
        self._pending: dict[str, int] = {}
        self._messages: list[str] = []
        self._owner: tuple[str, int] | None = None
        self._cursor = 0

    def send(self, state: Snapshot, frame: Frame, orders: tuple[SP2MilitaryAction, ...]) -> None:
        if not orders:
            return
        owner = (orders[0].player_id, orders[0].actor_country_id)
        if self._owner != owner:
            self._pending.clear()
            self._messages.clear()
            self._owner = owner
        if not self._pending:
            self._cursor = len(state.journal.command_results)
        for order in orders:
            ticket = frame.net_client.send_action(order)
            self._pending[ticket] = order.group_id

    def _receive(self, state: Snapshot) -> None:
        # The journal is append-only and survives reload. Only tickets
        # issued by the current view may open the denial window.
        results = state.journal.command_results
        received: list[str] = []
        for row in results[self._cursor:]:
            ticket = row.get("command_id")
            if (
                not isinstance(ticket, str) or ticket not in self._pending
                or row.get("actor_id") != state.globals["sp2_player_id"]
                or row.get("action_type") != "SP2MilitaryAction"
                or row.get("status") not in ("executed", "rejected")
            ):
                continue
            group = self._pending.pop(ticket)
            if row["status"] == "rejected":
                message = str(row.get("message") or row.get("code") or "Movement rejected")
                if not message.startswith((f"Group {group} ", f"Fleet {group} ")):
                    message = f"Group {group} — {message}"
                received.append(message)
        if received:
            self._messages[:0] = received
        self._cursor = len(results)

    def render(self, state: Snapshot, frame: Frame) -> None:
        if self._owner is None:
            return
        if (
            self._owner != (frame.net_client.player_id, state.globals.get("sp2_player_country_id"))
            or self._owner[0] != state.globals.get("sp2_player_id")
        ):
            self._pending.clear()
            self._messages.clear()
            self._owner = None
            return
        if self._pending:
            self._receive(state)
        if not self._messages:
            return
        ui = frame.ui
        # SDK sp2_unit_movement_denial_window.cpp:50–80 anchors the list
        # at the top right. Keep partial replies together until dismissed.
        with ui.window(
            "Unit Movement Denial", x=0, y=10, horizontal_anchor="right", horizontal_margin=10,
            w=200, h=113, closable=False, frameless=True, layout_template=_TEMPLATE,
            # Leave room below btnClose for the native frame. Otherwise
            # an outer scrollbar clips the right edge of lstDenialList.
            size_override=(200, 116),
            test_id="unit.movement.denial",
        ) as opened:
            if not opened:
                return
            slots = ui.slots(_TEMPLATE)
            slots.text("lblRegion", "Unit Movement Denial")
            slots.text("lblNormal1", "Unable to move", test_id="unit.movement.heading")
            ui.scroll_text(_TEMPLATE + "/lstDenialList", "\n".join(self._messages), test_id="unit.movement.reasons")
            if slots.button("btnClose", "CLOSE", "unit.movement.close"):
                self._messages.clear()
