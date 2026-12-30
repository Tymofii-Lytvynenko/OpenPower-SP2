"""Verify BYOD UI layout compilation, engine integration, and provenance protection."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest
from src.client.ui.layouts.template_layout import (
    all_template_layouts,
    resolve_template_layout,
    set_layout_directory,
)
from src.client.ui.layouts.template_rows import row_layout

from sp2_importer import ui_layout_assets
from sp2_importer.discovery import SP2Installation
from sp2_importer.provenance import find_forbidden_proprietary_files
from sp2_importer.ui_layout_assets import build_ui_layout_assets, compile_sp2_ui_layouts

SAMPLE_XML = """\
<RESOURCES>
  <OBJECT>
    <NAME>frmBaseWindow</NAME>
    <TYPE>g_def_frame</TYPE>
    <PROPERTIES>
      <Width>400</Width>
      <Height>300</Height>
    </PROPERTIES>
    <CHILDREN>
      <OBJECT>
        <NAME>frmTitle</NAME>
        <TYPE>g_def_frame</TYPE>
        <PROPERTIES>
          <Left>10</Left>
          <Top>4</Top>
          <Width>380</Width>
          <Height>24</Height>
          <Anchor>Top, Left, Right</Anchor>
        </PROPERTIES>
      </OBJECT>
    </CHILDREN>
  </OBJECT>
  <OBJECT>
    <NAME>Budget_Window</NAME>
    <BASE>frmBaseWindow</BASE>
    <PROPERTIES>
      <Width>445</Width>
      <Height>593</Height>
    </PROPERTIES>
    <CHILDREN>
      <OBJECT>
        <NAME>btnApply</NAME>
        <TYPE>g_def_buttn</TYPE>
        <PROPERTIES>
          <Left>20</Left>
          <Top>40</Top>
          <Width>80</Width>
          <Height>20</Height>
        </PROPERTIES>
      </OBJECT>
    </CHILDREN>
  </OBJECT>
  <OBJECT>
    <NAME>lstMailItem</NAME>
    <TYPE>g_def_litem</TYPE>
    <PROPERTIES>
      <Width>300</Width>
      <Height>18</Height>
    </PROPERTIES>
    <CHILDREN>
      <OBJECT>
        <NAME>txtMail</NAME>
        <TYPE>txtRectFrame</TYPE>
        <PROPERTIES>
          <Left>4</Left>
          <Top>1</Top>
          <Width>200</Width>
          <Height>16</Height>
        </PROPERTIES>
      </OBJECT>
    </CHILDREN>
  </OBJECT>
</RESOURCES>
"""


def _installation(tmp_path: Path) -> SP2Installation:
    mod_dir = tmp_path / "install" / "MODS" / "SP2"
    data_dir = mod_dir / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "dialogs.gml").write_text(SAMPLE_XML, encoding="utf-8")
    return SP2Installation(
        root=tmp_path / "install",
        mod_dir=mod_dir,
        mod_id="SP2",
        mod_name="SuperPower 2",
        version="1.5.7",
        signature="test",
        is_supported_version=True,
    )


def _assert_engine_load(directory: Path) -> None:
    try:
        set_layout_directory(directory)
        loaded = all_template_layouts()
        assert "Budget_Window" in loaded
        resolved = resolve_template_layout(None, test_id="budget.panel")
        assert resolved is not None
        assert (resolved.width, resolved.height) == (445, 593)
        assert resolved.component("Budget_Window/frmTitle") is not None
        assert resolved.component("Budget_Window/btnApply") is not None

        mail_row = row_layout("lstMailItem")
        assert (mail_row.width, mail_row.height) == (300, 18)
    finally:
        set_layout_directory(None)


def test_compile_and_load_byod_ui_layouts(tmp_path: Path) -> None:
    installation = _installation(tmp_path)
    layouts, rows = compile_sp2_ui_layouts(
        installation.mod_dir / "data" / "dialogs.gml"
    )
    windows = layouts["windows"]
    assert isinstance(windows, dict)
    assert "Budget_Window" in windows
    assert "lstMailItem" in rows

    directory = build_ui_layout_assets(tmp_path / "cache", installation=installation)
    assert (directory / "ui_layouts.json").is_file()
    assert (directory / "ui_rows.json").is_file()
    _assert_engine_load(directory)


@pytest.mark.parametrize(
    ("name", "damaged"),
    [
        ("meta.json", b'{"truncated":'),
        ("meta.json", b"[]"),
        ("ui_layouts.json", b'{"truncated":'),
        ("ui_layouts.json", b"{}"),
        ("ui_rows.json", b'{"truncated":'),
        ("ui_rows.json", b"{}"),
    ],
)
def test_damaged_profile_layout_cache_recovers(
    tmp_path: Path, name: str, damaged: bytes
) -> None:
    installation = _installation(tmp_path)
    cache = tmp_path / "cache"
    source = installation.mod_dir / "data" / "dialogs.gml"
    original_source = source.read_bytes()
    directory = build_ui_layout_assets(cache, installation=installation)
    original = (directory / name).read_bytes()
    (directory / name).write_bytes(damaged)

    assert build_ui_layout_assets(cache, installation=installation) == directory
    assert (directory / name).read_bytes() == original
    assert source.read_bytes() == original_source
    _assert_engine_load(directory)


def test_legacy_layout_cache_rebuilt_once_then_reused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installation = _installation(tmp_path)
    cache = tmp_path / "cache"
    directory = build_ui_layout_assets(cache, installation=installation)
    metadata = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    del metadata["output_sha256"]
    (directory / "meta.json").write_text(json.dumps(metadata), encoding="utf-8")

    assert build_ui_layout_assets(cache, installation=installation) == directory
    metadata = json.loads((directory / "meta.json").read_text(encoding="utf-8"))
    for name in ("ui_layouts.json", "ui_rows.json"):
        assert (
            metadata["output_sha256"][name]
            == hashlib.sha256((directory / name).read_bytes()).hexdigest()
        )

    compile_mock = Mock(side_effect=AssertionError("Intact cache should not compile"))
    monkeypatch.setattr(ui_layout_assets, "compile_sp2_ui_layouts", compile_mock)
    assert build_ui_layout_assets(cache, installation=installation) == directory
    compile_mock.assert_not_called()


def test_interrupted_layout_rebuild_cannot_commit_partial_generation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    installation = _installation(tmp_path)
    cache = tmp_path / "cache"
    source = installation.mod_dir / "data" / "dialogs.gml"
    directory = build_ui_layout_assets(cache, installation=installation)
    old_meta = (directory / "meta.json").read_bytes()
    changed_source = SAMPLE_XML.replace("<Width>445</Width>", "<Width>446</Width>")
    source.write_text(changed_source, encoding="utf-8")
    replace = Path.replace

    def fail_rows(self: Path, target: Path) -> Path:
        if target == directory / "ui_rows.json":
            raise OSError("simulated interrupted output replacement")
        return replace(self, target)

    with monkeypatch.context() as patcher:
        patcher.setattr(Path, "replace", fail_rows)
        with pytest.raises(OSError, match="interrupted output"):
            build_ui_layout_assets(cache, installation=installation)
    assert (directory / "meta.json").read_bytes() == old_meta

    assert build_ui_layout_assets(cache, installation=installation) == directory
    assert source.read_text(encoding="utf-8") == changed_source
    try:
        set_layout_directory(directory)
        resolved = resolve_template_layout(None, test_id="budget.panel")
        assert resolved is not None and resolved.width == 446
        assert row_layout("lstMailItem").height == 18
    finally:
        set_layout_directory(None)


def test_provenance_guard_blocks_derived_layout_dumps(tmp_path: Path) -> None:
    for name in ("gml_layouts.json", "gml_rows.json", "ui_layouts.json", "ui_rows.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    violations = {p.name for p in find_forbidden_proprietary_files(tmp_path)}
    assert {"gml_layouts.json", "gml_rows.json", "ui_layouts.json", "ui_rows.json"} <= violations
