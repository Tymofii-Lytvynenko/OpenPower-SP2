"""Unit list confirmation using the installed Generic_Question_Window."""

from dataclasses import dataclass

from sp2.systems.sp2_military import SP2MilitaryAction
from sp2.systems.sp2_production_and_market import training_terms
from src.shared.ui_sdk import Frame

_TEMPLATE = "Generic_Question_Window"


@dataclass(frozen=True)
class TrainingQuestion:
    order: SP2MilitaryAction
    source: str

    def answer(self, frame: Frame) -> bool | None:
        # SDK sp2_data_control_layer.cpp:2108–2151 asks once for the total
        # charge and longest course. Individual deadlines remain independent.
        cost, days = training_terms(self.order.training_units)
        ui = frame.ui
        with ui.window(
            "Confirm training##" + self.source,
            x=max(0, int((ui.viewport_width() - 267) / 2)),
            y=max(0, int((ui.viewport_height() - 130) / 2)),
            w=267,
            h=130,
            closable=False,
            frameless=True,
            layout_template=_TEMPLATE,
            test_id=self.source + ".training.question",
        ) as opened:
            if not opened:
                return None
            slots = ui.slots(_TEMPLATE)
            slots.text_at("lblMessage", "Train selected units?", font_size=14, offset=(2, 4))
            slots.text_at(
                "lblMessage", f"Up to {days:.0f} days", font_size=14, offset=(2, 30), test_id=self.source + ".training.days",
            )
            slots.text_at(
                "lblMessage", f"${cost:,.0f}", font_size=14, offset=(2, 54), test_id=self.source + ".training.cost",
            )
            if slots.button("btnCancel", "CANCEL", self.source + ".training.cancel"):
                return False
            if slots.button("btnOk", "OK", self.source + ".training.ok"):
                return True
        return None
