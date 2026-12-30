"""Verify BYOD UI layout compilation, engine integration, and provenance protection."""

from __future__ import annotations

from pathlib import Path

from src.client.ui.layouts.template_layout import (
    all_template_layouts,
    resolve_template_layout,
    set_layout_directory,
)
from src.client.ui.layouts.template_rows import row_layout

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


def test_compile_and_load_byod_ui_layouts(tmp_path: Path) -> None:
    mod_dir = tmp_path / "install" / "MODS" / "SP2"
    data_dir = mod_dir / "data"
    data_dir.mkdir(parents=True)
    xml_path = data_dir / "dialogs.gml"
    xml_path.write_text(SAMPLE_XML, encoding="utf-8")

    layouts, rows = compile_sp2_ui_layouts(xml_path)
    windows = layouts["windows"]
    assert isinstance(windows, dict)
    assert "Budget_Window" in windows
    assert "lstMailItem" in rows

    installation = SP2Installation(
        root=tmp_path / "install",
        mod_dir=mod_dir,
        mod_id="SP2",
        mod_name="SuperPower 2",
        version="1.5.7",
        signature="test",
        is_supported_version=True,
    )
    out_dir = build_ui_layout_assets(tmp_path / "cache", installation=installation)
    assert (out_dir / "ui_layouts.json").is_file()
    assert (out_dir / "ui_rows.json").is_file()

    try:
        set_layout_directory(out_dir)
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


def test_provenance_guard_blocks_derived_layout_dumps(tmp_path: Path) -> None:
    for name in ("gml_layouts.json", "gml_rows.json", "ui_layouts.json", "ui_rows.json"):
        (tmp_path / name).write_text("{}", encoding="utf-8")
    violations = {p.name for p in find_forbidden_proprietary_files(tmp_path)}
    assert {"gml_layouts.json", "gml_rows.json", "ui_layouts.json", "ui_rows.json"} <= violations
