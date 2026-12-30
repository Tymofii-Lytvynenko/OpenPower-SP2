"""Tab2 technology selectors in the original bilateral trade window."""

import re
from dataclasses import dataclass

import polars as pl
from sp2.budget_panel import compact_amount
from sp2.research_orders import BRANCHES, METRICS
from sp2.trade_items import cash_label
from sp2.trade_technology import REFERENCE_COSTS, RESEARCH, Technology, levels, maxima
from src.shared.ui_sdk import LayoutSlots, Snapshot

_TYPES = tuple(branch.title() for branch in BRANCHES)
_NAMES = tuple(re.sub(r"(?<!^)([A-Z])", r" \1", metric) for metric in METRICS)


@dataclass(frozen=True)
class TechnologyItem:
    terms: Technology

    @property
    def label(self) -> str:
        category, metric, level = self.terms
        return f"{_TYPES[category - 1]} {_NAMES[metric]} L{level} (est.)"

    @property
    def estimate(self) -> float:
        return REFERENCE_COSTS[self.terms[2] - 1]


class TechnologyPicker:
    def __init__(self) -> None:
        self.category = 0
        self.metric = 0
        self.level: int | None = None
        self._snapshot: pl.DataFrame | None = None
        self._parties: tuple[int, int] | None = None
        self._source: dict[str, int] = {}
        self._target: dict[str, int] = {}

    def refresh(self, state: Snapshot, source: int, target: int) -> None:
        research = state.tables.get(RESEARCH)
        if self._snapshot is research and self._parties == (source, target):
            return
        self._snapshot = research
        self._parties = (source, target)
        self._source = maxima(research, source)
        self._target = maxima(research, target)

    def price(self, item: TechnologyItem) -> float | None:
        category, metric, level = item.terms
        return item.estimate if level in levels(self._source, self._target, category, metric) else None

    def pick(self, ui: LayoutSlots, key: str, offered: tuple[Technology, ...]) -> TechnologyItem | None:
        # SDK GTradeDetailedWindow::UpdateTechLevelsDisplay compares whole
        # levels for the selected track in the two directions independently.
        branch_changed, self.category = ui.combo_at(
            "cboType", "##" + key + ".type", self.category, _TYPES, key + ".technology_type",
        )
        metric_changed, self.metric = ui.combo_at(
            "cboTechnology", "##" + key + ".name", self.metric, _NAMES, key + ".technology",
        )
        branch = self.category + 1
        choices = levels(self._source, self._target, branch, self.metric)
        if branch_changed or metric_changed or self.level not in choices:
            self.level = choices[0] if choices else None
        _, index = ui.combo_at(
            "cboLevel", "##" + key + ".level", choices.index(self.level) if choices else 0,
            tuple(f"Level {n}" for n in choices) or ("No upgrade",), key + ".technology_level", enabled=bool(choices),
        )
        self.level = choices[index] if choices else None
        item = TechnologyItem((branch, self.metric, self.level)) if self.level is not None else None
        ui.text(
            "txtPrice", "N/A" if item is None else "Est. " + compact_amount(item.estimate),
            test_id=key + ".technology_value", font_size=10,
            tooltip="No transferable level" if item is None else "Level reference cost " + cash_label(item.estimate),
        )
        enabled = item is not None and item.terms not in offered
        if ui.button("btnAdd", "ADD", key + ".add_technology", enabled=enabled) and enabled:
            return item
        return None
