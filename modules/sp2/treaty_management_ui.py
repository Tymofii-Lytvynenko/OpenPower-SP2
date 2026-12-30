"""Player controls for treaty administrator actions."""

from sp2.country_labels import country_label
from sp2.pillars import owned, target_id
from sp2.systems.sp2_diplomacy import (
    ONE_TIME_OFFERS,
    SP2DiplomaticAction,
    side_b_can_leave,
    treaty_administrator,
)


def authority(state, frame, row):
    actor = target_id(state, frame)
    a = tuple(row.get("side_a_active") or ())
    b = tuple(row.get("side_b_active") or ())
    return (
        owned(state, frame)
        and frame.net_client.player_id == state.globals.get("sp2_player_id")
        and actor == treaty_administrator(a, b)
    )


class TreatyManagement:
    def __init__(self):
        self.treaty_id = None
        self.member = None
        self.confirming = None
        self.pending = ""
        self.message = ""

    def open(self, row):
        self.treaty_id = row["treaty_id"]
        self.member = None
        self.confirming = None
        self.message = ""

    def render(self, state, frame, row):
        if self.treaty_id is None:
            return
        if self.pending:
            for result in reversed(state.journal.command_results):
                if result.get("command_id") == self.pending and result.get(
                    "status"
                ) in ("executed", "rejected"):
                    self.message = str(result.get("message") or result["status"])
                    self.pending = ""
                    break
        ui = frame.ui
        with ui.window(
            "Treaty management",
            x=500,
            y=220,
            w=360,
            h=240,
            test_id="treaties.management.dialog",
        ) as opened:
            if not opened:
                if not self.pending:
                    self.treaty_id = None
                return
            ui.text("Treaty management")
            if self.message:
                ui.text_wrapped(self.message)
            if self.pending:
                ui.text("Awaiting the server")
                return
            actor = target_id(state, frame)
            if (
                actor is None
                or row is None
                or row["treaty_id"] != self.treaty_id
                or not authority(state, frame, row)
            ):
                self.confirming = None
                ui.text_disabled(
                    "Treaty or administrator authority is no longer available"
                )
                if ui.button("Close", test_id="treaties.management.close"):
                    self.treaty_id = None
                return
            members = tuple(
                dict.fromkeys(
                    (
                        *(row.get("side_a_active") or ()),
                        *(row.get("side_b_active") or ()),
                    )
                )
            )
            if self.confirming == "suspend_member" and self.member not in members:
                self.confirming = None
                self.message = "Membership changed. Select a member again."
            if members and not self.confirming:
                index = members.index(self.member) if self.member in members else 0
                _, index = ui.combo(
                    "Member",
                    index,
                    tuple(country_label(state, cid) for cid in members),
                    test_id="treaties.management.member",
                )
                self.member = members[index]
            can_suspend = bool(members) and row["treaty_type"] not in ONE_TIME_OFFERS
            can_terminate = side_b_can_leave(row["treaty_type"]) or target_id(
                state, frame
            ) not in (row.get("side_b_active") or ())
            if self.confirming:
                target_valid = (
                    (can_suspend and self.member in members)
                    if self.confirming == "suspend_member"
                    else can_terminate
                )
                label = (
                    "Suspend " + country_label(state, self.member) + "?"
                    if self.confirming == "suspend_member" and self.member is not None
                    else "Terminate this treaty?"
                )
                ui.text_wrapped(label)
                if (
                    ui.button(
                        "Confirm",
                        test_id="treaties.management.confirm",
                        enabled=target_valid,
                    )
                    and target_valid
                ):
                    self.pending = frame.net_client.send_action(
                        SP2DiplomaticAction(
                            player_id=frame.net_client.player_id,
                            action_type=self.confirming,
                            actor_country_id=actor,
                            treaty_id=self.treaty_id,
                            target_country_id=(self.member or 0)
                            if self.confirming == "suspend_member"
                            else 0,
                        )
                    )
                    self.confirming = None
                    self.message = ""
                if ui.button("Back", test_id="treaties.management.back"):
                    self.confirming = None
            else:
                if (
                    ui.button(
                        "Suspend member",
                        test_id="treaties.management.suspend",
                        enabled=can_suspend,
                    )
                    and can_suspend
                ):
                    self.confirming = "suspend_member"
                if (
                    ui.button(
                        "Terminate treaty",
                        test_id="treaties.management.terminate",
                        enabled=can_terminate,
                    )
                    and can_terminate
                ):
                    self.confirming = "terminate_treaty"
            if ui.button("Close", test_id="treaties.management.close"):
                self.treaty_id = None
