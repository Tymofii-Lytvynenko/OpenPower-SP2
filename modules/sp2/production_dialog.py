"""Resource investment uses the five toggles in Increase_Production_Window."""

from dataclasses import dataclass, field

from sp2.budget_panel import compact_amount
from sp2.production_increase import ProductionIncreaseAction
from src.shared.resource_production_policy import (
    PRODUCTION_INCREASE_PERCENTAGES,
    estimate_production_increase_cost,
)
from src.shared.ui_sdk import Frame, LayoutSlots, Snapshot

_KEY = "resources.increase_production"
_TEMPLATE = "Increase_Production_Window"


@dataclass
class ProductionDialog:
    active: bool = False
    pending: str | None = None
    output: float | None = None
    choices: set[int] = field(default_factory=set)
    error: str = ""

    def update(self, state: Snapshot) -> None:
        if self.pending is None:
            return
        for result in reversed(state.journal.command_results):
            if result["command_id"] == self.pending:
                self.pending = None
                self.active = self.active and result["status"] != "executed"
                self.error = (
                    str(result.get("message") or "Rejected") if self.active else ""
                )
                self.choices.clear()
                break

    def launcher(self, ui: LayoutSlots, output: float | None, editable: bool) -> None:
        quoted = (
            output is not None
            and estimate_production_increase_cost(output, 25) is not None
        )
        enabled = editable and quoted and not self.active
        if (
            ui.button(
                "btnIncreaseProduction",
                "INCREASE PRODUCTION",
                _KEY,
                enabled=enabled,
                tooltip="Estimate expansion cost"
                if quoted
                else "Positive production required",
            )
            and enabled
        ):
            self.active = True
            self.output = output
            self.choices.clear()
            self.error = ""

    def render(
        self, frame: Frame, actor: int, resource: str, output: float | None
    ) -> None:
        if not self.active:
            return
        if self.output != output and not self.pending:
            self.output = output
            self.choices.clear()
            self.error = "Production changed. Review the new quote."
        name = resource.replace("_", " ").title()
        title = "REVIEW QUOTE" if self.error else "INCREASE PRODUCTION"
        with frame.ui.window(
            f"{title} - {name}",
            x=max(0, int(frame.ui.viewport_width() - 340) // 2),
            y=max(0, int(frame.ui.viewport_height() - 164) // 2),
            w=340,
            h=164,
            closable=not self.pending,
            test_id=_KEY + ".dialog",
            layout_template=_TEMPLATE,
        ) as opened:
            if not opened:
                if not self.pending:
                    self.active = False
                return
            slots = frame.ui.slots(_TEMPLATE + "/frmInner/frmInner")
            for percent in PRODUCTION_INCREASE_PERCENTAGES:
                price = (
                    estimate_production_increase_cost(output, percent)
                    if output
                    else None
                )
                key = f"{_KEY}.{percent}"
                enabled = price is not None and self.pending is None
                changed, selected = slots.toggle(
                    f"togIncrease{percent}",
                    percent in self.choices,
                    key,
                    icon=f"+{percent}%",
                    color=(0.40, 0.85, 1.0, 1.0),
                    tooltip=self.error or None,
                    enabled=enabled,
                )
                if changed and enabled:
                    self.error = ""
                    if selected:
                        self.choices.add(percent)
                    else:
                        self.choices.discard(percent)
                label = "--"
                tip = "Positive output required"
                if price is not None:
                    label = f"~${price:,.2f}"
                    if len(label) > 17:
                        label = "~" + compact_amount(price)
                    tip = f"OpenPower estimate: ${price:,.2f} for one year of added output"
                slots.text(
                    f"txtIncrease{percent}",
                    label,
                    right=True,
                    font_size=14.0,
                    tooltip=tip,
                    test_id=key + ".price",
                )
            # SDK sp2_increase_production_window.cpp:66–86 checks toggles in
            # ascending order. The last checked percentage replaces earlier ones.
            chosen = max(self.choices, default=0)
            enabled = chosen > 0 and self.pending is None and output is not None
            hint = f"Apply +{chosen}% to {name}" if chosen else "Select a percentage"
            if (
                frame.ui.slots(_TEMPLATE + "/frmTitle").button(
                    "btnApply",
                    "\uf00c",
                    _KEY + ".apply",
                    enabled=enabled,
                    tooltip=self.error or hint,
                )
                and enabled
                and output is not None
            ):
                client = frame.net_client
                self.pending = client.send_action(
                    ProductionIncreaseAction(
                        client.player_id, actor, resource, chosen, output
                    )
                )
