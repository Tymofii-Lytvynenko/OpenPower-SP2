"""Session-local label projection for the UI. Commands always retain their original IDs."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from functools import lru_cache
from types import MappingProxyType
from typing import cast

import polars as pl
from sp2.byod_assets import load_sp2_locale
from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES
from src.shared.geo_names import get_geo_name_resolver
from src.shared.ui_sdk import (
    CommandJournal,
    Draw,
    Frame,
    Panel,
    PanelContribution,
    PresentationPreferences,
    Snapshot,
    SnapshotTime,
    UIFeature,
)

_UK_RESOURCES = (
    "Зернові", "Овочі та фрукти", "М’ясо", "Молочні продукти", "Тютюн", "Наркотики",
    "Електроенергія", "Викопне паливо", "Деревина й папір", "Мінерали", "Залізо і сталь",
    "Коштовне каміння", "Тканини", "Пластмаси", "Хімікати", "Ліки", "Побутова техніка",
    "Транспорт", "Машини й обладнання", "Побутові товари", "Предмети розкоші",
    "Будівництво", "Інженерні послуги", "Охорона здоров’я", "Роздрібна торгівля",
    "Юридичні послуги", "Маркетинг і реклама",
)


@lru_cache(maxsize=8)
def _catalog(code: str) -> dict[str, dict[str, str]]:
    if code == "uk":
        return {
            "sp2_resource_labels": dict(zip(SP2_RESOURCE_PREFIXES, _UK_RESOURCES, strict=True)),
            "sp2_resource_map_labels": {"menu": "Виробництво за регіонами", "legend": "Ресурс · "},
        }
    return load_sp2_locale(code)


def _countries(labels: Mapping[str, str], code: str) -> dict[str, str]:
    installed = _catalog(code).get("sp2_country_labels", {})
    resolver = get_geo_name_resolver(code)
    result = {}
    for key, label in labels.items():
        name, sep, suffix = label.rpartition(" (")
        if key in installed:
            result[key] = installed[key]
        elif sep and suffix.endswith(")"):
            translated = resolver.country_name(suffix[:-1], name)
            result[key] = f"{translated} ({suffix}"
        else:
            result[key] = label
    return result


@dataclass(frozen=True)
class DisplaySnapshot:
    time: SnapshotTime
    globals: Mapping[str, object]
    journal: CommandJournal
    tables: Mapping[str, pl.DataFrame]


class ClientLabels:
    def __init__(self) -> None:
        self._source: Snapshot | None = None
        self._preferences = PresentationPreferences()
        self._view: Snapshot | None = None

    def project(self, state: Snapshot, preferences: PresentationPreferences) -> Snapshot:
        lang, geo = preferences.language_code, preferences.geo_language_code
        if lang == geo == "en":
            return state
        if state is self._source and preferences == self._preferences and self._view is not None:
            return self._view
        data = dict(state.globals)
        countries = data.get("sp2_country_labels")
        if geo != "en" and isinstance(countries, Mapping):
            names = _countries(cast(Mapping[str, str], countries), geo)
            data["sp2_country_labels"] = MappingProxyType(names)
        for key, code in (
            ("sp2_region_labels", geo), ("sp2_resource_labels", lang),
            ("sp2_resource_map_labels", lang),
        ):
            values = data.get(key)
            overrides = _catalog(code).get(key)
            if overrides and isinstance(values, Mapping):
                original = cast(Mapping[str, str], values)
                data[key] = MappingProxyType({k: overrides.get(k, v) for k, v in original.items()})
        self._view = DisplaySnapshot(state.time, MappingProxyType(data), state.journal, state.tables)
        self._source, self._preferences = state, preferences
        return self._view

    def _draw(self, draw: Draw | None) -> Draw | None:
        if draw is None:
            return None
        return lambda state, frame: draw(self.project(state, frame.preferences), frame)

    def _panel(self, item: PanelContribution) -> PanelContribution:
        return replace(item, factory=lambda: _LocalizedPanel(item.factory(), self))

    def bind(self, features: tuple[UIFeature, ...]) -> tuple[UIFeature, ...]:
        return tuple(
            replace(feature, panels=tuple(self._panel(item) for item in feature.panels),
                    hud=self._draw(feature.hud), context_actions=self._draw(feature.context_actions),
                    map_overlay=self._draw(feature.map_overlay))
            for feature in features
        )


@dataclass
class _LocalizedPanel:
    panel: Panel
    labels: ClientLabels

    @property
    def request_close(self) -> Callable[[], object] | None:
        callback = getattr(self.panel, "request_close", None)
        return callback if callable(callback) else None

    def render(self, state: Snapshot, context: Frame) -> bool:
        return self.panel.render(self.labels.project(state, context.preferences), context)
