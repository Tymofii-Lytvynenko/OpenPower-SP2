"""Headless Dear ImGui multi-resolution & HiDPI geometry sweep for all 36 SP2 panels.

Renders every SP2 panel and HUD through real Dear ImGui + InstrumentedWidgets +
UIRunTelemetry without OpenGL or OS windows, checking:
1. Balanced ImGui stacks and zero render exceptions across 100%, 125%, and 150% DPI.
2. Zero invalid/NaN/negative geometry rects.
3. Zero zero-size visible interactive controls.
4. Zero duplicate native ImGui IDs within any panel.
5. Zero windows overflowing the viewport when BYOD templates are loaded.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from _sp2_synthetic_world import build_synthetic_sp2_world
from imgui_bundle import imgui
from sp2.client_presentation import build_ui
from sp2.map_text import LANGUAGES
from src.client.ui.core.testability import UIRunTelemetry
from src.client.ui.layouts.template_layout import set_layout_directory
from src.client.ui.module_ui import InstrumentedWidgets
from src.client.ui.testing.layout_checks import analyze_layout
from src.shared.ui_sdk import Frame, PresentationPreferences, Resources
from src.shared.ui_testing import RecordingCommands, RecordingSettingsEditor

ROOT = Path(__file__).resolve().parents[1]

VIEWPORT_PROFILES: tuple[tuple[str, int, int, float], ...] = (
    ("1280x720@1.0", 1280, 720, 1.0),
    ("1600x900@1.25", 1600, 900, 1.25),
    ("1123x687@1.5", 1123, 687, 1.5),
)

HARD_ERROR_CODES: frozenset[str] = frozenset(
    {
        "invalid_geometry",
        "zero_size_control",
        "duplicate_imgui_id",
        "window_outside_viewport",
    }
)

# Pre-existing paired overlaps tracked by non-regression ratchet so no new
# overlapping interactive controls can slip into any of the 36 SP2 panels.
KNOWN_CONTROL_OVERLAPS: frozenset[tuple[str, str, str]] = frozenset(
    {
        ("UNIT_LIST", "unit_list.sort.type", "unit_list.sort.type.icon"),
        ("UNIT_LIST", "unit_list.sort.name", "unit_list.sort.name.icon"),
        ("COVERT_OPS", "covert_ops.cell.1.country", "covert_ops.cell.1.status"),
    }
)


@contextmanager
def _optional_byod_layouts(tmp_path: Path) -> Iterator[bool]:
    from sp2_importer.discovery import discover_sp2_installation
    from sp2_importer.ui_layout_assets import build_ui_layout_assets

    try:
        installation = discover_sp2_installation()
    except FileNotFoundError:
        yield False
        return

    if not (installation.mod_dir / "data" / "dialogs.gml").is_file():
        yield False
        return

    layout_dir = build_ui_layout_assets(tmp_path / "layouts", installation=installation)
    set_layout_directory(layout_dir)
    try:
        yield True
    finally:
        set_layout_directory(None)


def _make_frame(
    widgets: InstrumentedWidgets,
    registered: frozenset[str],
    language: str,
) -> Frame:
    commands = RecordingCommands("player")
    editor = RecordingSettingsEditor()
    return Frame(
        ui=widgets,
        preferences=PresentationPreferences(language_code=language),
        net_client=commands,
        open_panel=lambda _: None,
        target_tag="1",
        is_own_country=True,
        selected_region_id=1,
        selected_unit_id="101",
        selected_unit_ids=frozenset({"101"}),
        return_to_menu=lambda: None,
        has_panel=lambda pid: pid in registered,
        panel_visible=lambda _: False,
        toggle_panel=lambda _: None,
        select_target=lambda *_: None,
        focus_point=lambda *_: None,
        toggle_checkpoint_load=lambda: None,
        show_message=lambda *_: None,
        select_region=lambda _: None,
        clear_unit_selection=lambda: None,
        toggle_checkpoint_save=lambda _: None,
        settings_editor=editor,
    )


def _collect_hard_findings(
    surface_id: str,
    telemetry: UIRunTelemetry,
    *,
    has_byod: bool,
) -> list[tuple[str, str, str, dict[str, object]]]:
    findings: list[tuple[str, str, str, dict[str, object]]] = []
    for finding in analyze_layout(telemetry.to_dict()):
        code = str(finding["code"])
        if code == "window_outside_viewport" and not has_byod:
            continue
        if code == "controls_overlap":
            pair = (
                surface_id,
                str(finding["id"]),
                str(finding.get("related_id") or ""),
            )
            if pair not in KNOWN_CONTROL_OVERLAPS:
                findings.append((surface_id, code, str(finding["id"]), finding))
            continue
        if code in HARD_ERROR_CODES:
            findings.append((surface_id, code, str(finding["id"]), finding))
    return findings


@pytest.mark.parametrize("language", ("en", *LANGUAGES))
@pytest.mark.parametrize(
    ("profile_name", "width", "height", "scale"),
    VIEWPORT_PROFILES,
    ids=[p[0] for p in VIEWPORT_PROFILES],
)
def test_headless_imgui_geometry_sweep_across_resolutions(
    tmp_path: Path,
    profile_name: str,
    language: str,
    width: int,
    height: int,
    scale: float,
) -> None:
    """Render HUD and all 36 SP2 panels in headless Dear ImGui and analyze geometry."""
    state = build_synthetic_sp2_world()
    features = build_ui(Resources(ROOT))
    panels = {
        contribution.id: contribution
        for feature in features
        for contribution in feature.panels
    }
    huds = [feature.hud for feature in features if feature.hud is not None]
    registered = frozenset(panels.keys())

    with _optional_byod_layouts(tmp_path) as has_byod:
        context = imgui.create_context()
        try:
            io = imgui.get_io()
            io.display_size = imgui.ImVec2(float(width), float(height))
            io.display_framebuffer_scale = imgui.ImVec2(scale, scale)
            io.backend_flags |= imgui.BackendFlags_.renderer_has_textures
            io.set_ini_filename(str(tmp_path / f"{profile_name}.ini"))

            hard_findings: list[tuple[str, str, str, dict[str, object]]] = []

            # Render HUD first (2 warmup frames so ImGui auto-sizing stabilizes).
            widgets = InstrumentedWidgets()
            frame = _make_frame(widgets, registered, language)
            hud_telemetry = UIRunTelemetry(viewport_size=(width, height))
            for _ in range(2):
                imgui.new_frame()
                with hud_telemetry.frame():
                    for draw in huds:
                        draw(state, frame)
                imgui.render()
            hard_findings.extend(
                _collect_hard_findings("__hud__", hud_telemetry, has_byod=has_byod)
            )

            # Render every registered SP2 panel in isolation (2 frames each).
            for panel_id, contribution in panels.items():
                panel = contribution.factory()
                panel_widgets = InstrumentedWidgets()
                panel_frame = _make_frame(panel_widgets, registered, language)
                telemetry = UIRunTelemetry(viewport_size=(width, height))
                for _ in range(2):
                    imgui.new_frame()
                    with telemetry.frame():
                        panel.render(state, panel_frame)
                    imgui.render()
                hard_findings.extend(
                    _collect_hard_findings(panel_id, telemetry, has_byod=has_byod)
                )

            assert hard_findings == [], (
                f"Headless ImGui geometry failures at {profile_name} ({language}) "
                f"(byod={has_byod}): {hard_findings[:10]}"
            )
        finally:
            imgui.destroy_context(context)
