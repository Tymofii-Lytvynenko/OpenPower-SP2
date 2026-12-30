"""Dedicated BYOD presentation asset adapter isolating sp2_importer from UI modules."""

from __future__ import annotations

from pathlib import Path

from sp2.systems.sp2_market_system import SP2_RESOURCE_PREFIXES

from sp2_importer.audio_assets import build_audio_assets
from sp2_importer.flag_assets import build_flag_assets
from sp2_importer.map_assets import build_region_assets
from sp2_importer.presentation_locales import load_presentation_locale
from sp2_importer.ui_layout_assets import build_ui_layout_assets


def build_sp2_audio_assets(cache_dir: Path) -> Path:
    return build_audio_assets(cache_dir)


def build_sp2_flag_assets(cache_dir: Path, *, include_market: bool = False) -> Path:
    return build_flag_assets(cache_dir, include_market=include_market)


def build_sp2_region_assets(cache_dir: Path) -> tuple[Path, Path]:
    return build_region_assets(cache_dir)


def build_sp2_ui_layout_assets(cache_dir: Path) -> Path:
    return build_ui_layout_assets(cache_dir)


def load_sp2_locale(locale: str) -> dict[str, dict[str, str]]:
    result = load_presentation_locale(locale)
    if result:
        strings = result["strings"]
        result["sp2_resource_labels"] = {
            key: strings[str(ident)]
            for ident, key in enumerate(SP2_RESOURCE_PREFIXES, start=100359)
            if strings.get(str(ident))
        }
    return result
