"""Build profile-local declarative UI layout JSON from a user's SP2 installation."""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import cast
from xml.etree import ElementTree

from sp2_importer.discovery import SP2Installation, discover_sp2_installation

LAYOUT_SCHEMA_VERSION = 1
ROW_TEMPLATE_NAMES: tuple[str, ...] = (
    "lstGoalItem",
    "lstInternalLawsGroups",
    "lstInternalLawsLawsItem",
    "lstCovertActionsItem",
    "lstTreatyEligibleCountryItem",
    "lstMailItem",
    "lstUnitDeployItem",
    "lstUnitProductionItem",
    "lstThematicLegendItem",
)

# Window test_id -> SP2 dialog template name mapping, kept inside the SP2 module
# instead of hardcoded in OpenPower-Core.
SP2_WINDOW_TEMPLATE_BY_TEST_ID: dict[str, str] = {
    "hud.system_bar": "System_Bar_Window",
    "advisor.settings.panel": "Advisor_Settings_Window",
    "budget.panel": "Budget_Window",
    "constitutional_form.panel": "Constitutional_Form",
    "country_more_info.panel": "Country_Information_Window",
    "new_game.country_profile.dialog": "Country_Profile_Window",
    "new_game.scenario.dialog": "Scenarios_Window",
    "new_game.panel": "Start_Single_Player",
    "covert_ops.panel": "Covert_Actions_Window",
    "covert.cell_creation.dialog": "Covert_Actions_Cell_Creation",
    "covert.cell_training.dialog": "Covert_Actions_Cell_Training",
    "covert.new_mission.dialog": "Covert_Actions_New_Mission",
    "economic_health.panel": "Economic_Health_Window",
    "economy.panel": "Economic_Window",
    "history.panel": "History_Window",
    "generic_message.dialog": "Generic_Message_Window",
    "resources.increase_production.dialog": "Increase_Production_Window",
    "internal_laws.panel": "Internal_Laws",
    "laws.panel": "Internal_Laws",
    "mail.panel": "Mail_Window",
    "military.panel": "Military_Window",
    "news.panel": "Event_Log",
    "politics.panel": "Politic_Window",
    "relations.panel": "Relations_Window",
    "resources.panel": "Resources_Window",
    "treaties.panel": "Treaties_Window",
    "treaties.details.dialog": "Treaty_Details_Window",
    "treaty.participants.dialog": "Add_Remove_Window",
    "trade.panel": "Trade_Detailed_Window",
    "treaty_proposal.panel": "Treaty_Details_Window",
    "unit_design.panel": "Unit_Design_New",
    "unit_design.create.dialog": "Unit_New_Design",
    "unit_list.panel": "Unit_List_Window_New",
    "unit_market.panel": "Unit_Buy_Used_Window",
    "unit_production.panel": "Unit_Production_Window",
    "unit_research.panel": "Unit_Research_Window",
    "unit_reserves.panel": "Unit_Ground_Deployment_Window",
    "war_list.panel": "War_List_Window",
}
SP2_WINDOW_TEMPLATE_BY_TITLE: dict[str, str] = {
    "settings": "Options_Window",
    "treaty details": "Treaty_Details_Window",
}


@dataclass(slots=True)
class _RawNode:
    name: str
    node_type: str
    base: str
    properties: dict[str, str]
    children: list[_RawNode]


def _parse_xml_node(elem: ElementTree.Element) -> _RawNode:
    name = (elem.findtext("NAME") or "").strip()
    node_type = (elem.findtext("TYPE") or "").strip()
    base = (elem.findtext("BASE") or "").strip()
    props: dict[str, str] = {}
    props_elem = elem.find("PROPERTIES")
    if props_elem is not None:
        for child in props_elem:
            props[child.tag] = (child.text or "").strip()
    children: list[_RawNode] = []
    children_elem = elem.find("CHILDREN")
    if children_elem is not None:
        for child_obj in children_elem.findall("OBJECT"):
            children.append(_parse_xml_node(child_obj))
    return _RawNode(name=name, node_type=node_type, base=base, properties=props, children=children)


def _merge_children(base_children: list[_RawNode], own_children: list[_RawNode]) -> list[_RawNode]:
    by_name = {c.name: c for c in own_children}
    merged: list[_RawNode] = []
    used: set[str] = set()
    for base_child in base_children:
        override = by_name.get(base_child.name)
        if override is None:
            merged.append(
                _RawNode(
                    name=base_child.name,
                    node_type=base_child.node_type,
                    base=base_child.base,
                    properties=dict(base_child.properties),
                    children=list(base_child.children),
                )
            )
        else:
            used.add(override.name)
            props = dict(base_child.properties)
            props.update({k: v for k, v in override.properties.items() if v != ""})
            merged.append(
                _RawNode(
                    name=override.name,
                    node_type=override.node_type or base_child.node_type,
                    base=override.base or base_child.base,
                    properties=props,
                    children=_merge_children(base_child.children, override.children),
                )
            )
    for child in own_children:
        if child.name not in used:
            merged.append(child)
    return merged


def _resolve_node(
    node: _RawNode,
    top_level: dict[str, _RawNode],
    cache: dict[str, _RawNode],
    stack: frozenset[str] = frozenset(),
) -> _RawNode:
    # Both top-level windows (<BASE>) and nested controls (<TYPE>) inherit from top-level templates.
    base_name = node.base or node.node_type
    if not base_name or base_name not in top_level or base_name in stack:
        resolved_children = [
            _resolve_node(c, top_level, cache, stack | {node.name})
            for c in node.children
        ]
        return _RawNode(
            name=node.name,
            node_type=node.node_type or base_name,
            base=node.base,
            properties=dict(node.properties),
            children=resolved_children,
        )

    if base_name in cache:
        base_resolved = cache[base_name]
    else:
        base_resolved = _resolve_node(
            top_level[base_name], top_level, cache, stack | {node.name}
        )
        cache[base_name] = base_resolved

    props = dict(base_resolved.properties)
    props.update({k: v for k, v in node.properties.items() if v != ""})
    merged_children = _merge_children(base_resolved.children, node.children)
    resolved_children = [
        _resolve_node(c, top_level, cache, stack | {node.name})
        for c in merged_children
    ]
    return _RawNode(
        name=node.name,
        node_type=node.base or node.node_type or base_resolved.node_type,
        base=node.base or node.node_type,
        properties=props,
        children=resolved_children,
    )


def _int_prop(props: dict[str, str], key: str, default: int = 0) -> int:
    raw = props.get(key, "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        return default


def _opt_int_prop(props: dict[str, str], key: str) -> int | None:
    raw = props.get(key, "").strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def _classify_kind(node_id: str, node_type: str, path: str) -> str:
    lid = node_id.casefold()
    ltype = node_type.casefold()
    lpath = path.casefold()
    if "graph" in lpath and not lid.startswith(("btn", "tog", "lbl")):
        if lid in {"container", "frmgraph", "uigraph"} or "uigraph" in lpath:
            return "graph"
    if "meter" in ltype or "meter" in lid:
        return "meter"
    if ltype == "g_def_lstbx" or lid.startswith("lst"):
        if "combo" in ltype:
            return "combobox"
        return "list"
    if ltype == "g_def_buttn" or ltype.startswith("btn") or lid.startswith("btn"):
        return "button"
    if ltype == "g_def_toggl" or ltype.startswith("tog") or lid.startswith("tog"):
        return "toggle"
    if ltype.startswith("cbo") or "combo" in ltype or lid.startswith("cbo"):
        return "combobox"
    if ltype == "g_def_edtbx" or ltype.startswith("edt") or lid.startswith("edt"):
        return "input"
    if ltype in {"g_def_label", "lblnormal", "txtrectframe", "txttransparentlabel"} or lid.startswith(("lbl", "txt")):
        return "label"
    if ltype == "g_def_frame" or (ltype.startswith("frm") and ltype != "frmbasewindow") or lid.startswith("frm"):
        return "frame"
    return "custom"


def _row_dict(node: _RawNode) -> dict[str, object]:
    return {
        "name": node.name,
        "type": node.base or node.node_type,
        "properties": dict(node.properties),
        "children": [_row_dict(c) for c in node.children],
    }


def _parse_text_offset(raw: str) -> list[float]:
    parts = [p.strip() for p in raw.split(",")]
    if len(parts) != 2:
        return [0.0, 0.0]
    try:
        return [float(parts[0]), float(parts[1])]
    except ValueError:
        return [0.0, 0.0]


def compile_sp2_ui_layouts(source_xml: Path) -> tuple[dict[str, object], dict[str, object]]:
    """Compile a user's local SP2 dialog XML into generic declarative layout dicts."""
    root = ElementTree.parse(source_xml).getroot()  # noqa: S314 -- trusted local user game file
    top_level: dict[str, _RawNode] = {}
    ordered_names: list[str] = []
    for elem in root.findall("OBJECT"):
        raw_node = _parse_xml_node(elem)
        if raw_node.name:
            top_level[raw_node.name] = raw_node
            ordered_names.append(raw_node.name)

    resolved_cache: dict[str, _RawNode] = {}
    for name in ordered_names:
        if name not in resolved_cache:
            resolved_cache[name] = _resolve_node(top_level[name], top_level, resolved_cache)

    component_template_sizes: dict[str, dict[str, int]] = {}
    for name, node in resolved_cache.items():
        w = _int_prop(node.properties, "Width")
        h = _int_prop(node.properties, "Height")
        if w > 0 and h > 0:
            component_template_sizes[name] = {"width": w, "height": h}

    windows: dict[str, dict[str, object]] = {}
    for name in ordered_names:
        node = resolved_cache[name]
        width = _int_prop(node.properties, "Width")
        height = _int_prop(node.properties, "Height")
        if width <= 0 or height <= 0:
            continue
        # Only compile top-level window/dialog definitions that contain children or derive from window frames.
        if not node.children and node.base not in {"frmBaseWindow", "g_def_frame", "g_def_uicnt"}:
            continue

        components: list[dict[str, object]] = []

        def _visit(
            cur: _RawNode,
            parent_path: str,
            parent_x: int,
            parent_y: int,
            sibling_order: int,
            is_root: bool,
        ) -> None:
            path = cur.name if is_root else f"{parent_path}/{cur.name}"
            local_x = 0 if is_root else _int_prop(cur.properties, "Left")
            local_y = 0 if is_root else _int_prop(cur.properties, "Top")
            w = _int_prop(cur.properties, "Width")
            h = _int_prop(cur.properties, "Height")
            abs_x = parent_x + local_x
            abs_y = parent_y + local_y
            comp_type = cur.base or cur.node_type
            item: dict[str, object] = {
                "path": path,
                "id": cur.name,
                "type": comp_type,
                "kind": _classify_kind(cur.name, comp_type, path),
                "parent": "" if is_root else parent_path,
                "order": sibling_order,
                "sequence": len(components),
                "z_order": _opt_int_prop(cur.properties, "ZOrder"),
                "rect": {"x": abs_x, "y": abs_y, "width": w, "height": h},
                "local_rect": {"x": local_x, "y": local_y, "width": w, "height": h},
                "anchor": cur.properties.get("Anchor", ""),
                "text_token": cur.properties.get("Text", ""),
                "tooltip_token": cur.properties.get("ToolTipText", "0"),
                "enabled": cur.properties.get("Enabled", "True").casefold() not in {"false", "0", "no"},
                "visible": cur.properties.get("Visible", "True").casefold() not in {"false", "0", "no"},
                "text_offset": _parse_text_offset(cur.properties.get("TextOffset", "0, 0")),
                "text_align": cur.properties.get("TextAlign", ""),
            }
            font_raw = cur.properties.get("FontSize", "").strip()
            if font_raw:
                try:
                    item["font_size"] = float(font_raw)
                except ValueError:
                    pass
            if comp_type == "g_def_tabbd":
                tab_names = [
                    t.strip()
                    for t in cur.properties.get("TabNames", "").split(",")
                    if t.strip() and t.strip() != "0"
                ]
                item["tab_layout"] = {
                    "button_type": cur.properties.get("ButtonType", ""),
                    "button_width": _int_prop(cur.properties, "ButtonsWidth"),
                    "button_height": _int_prop(cur.properties, "ButtonsHeight"),
                    "button_distance": _int_prop(cur.properties, "ButtonsDistance"),
                    "button_offset_left": _int_prop(cur.properties, "ButtonsOffsetLeft"),
                    "frame_offset_top": _int_prop(cur.properties, "FrameOffsetTop"),
                    "active_tab": _int_prop(cur.properties, "ActiveTab", 1),
                    "tab_names": tab_names,
                }
            components.append(item)
            for idx, child in enumerate(cur.children):
                _visit(child, path, abs_x, abs_y, idx, False)

        _visit(node, "", 0, 0, 0, True)
        sections = [c.name for c in node.children if c.name.startswith("frm")]
        windows[name] = {
            "template": name,
            "width": width,
            "height": height,
            "sections": sections,
            "components": components,
        }

    rows: dict[str, object] = {}
    for row_name in ROW_TEMPLATE_NAMES:
        if row_name in resolved_cache:
            rows[row_name] = _row_dict(resolved_cache[row_name])

    layouts_payload: dict[str, object] = {
        "schema_version": LAYOUT_SCHEMA_VERSION,
        "reference_viewport": [1280, 720],
        "window_template_by_test_id": dict(SP2_WINDOW_TEMPLATE_BY_TEST_ID),
        "window_template_by_title": dict(SP2_WINDOW_TEMPLATE_BY_TITLE),
        "component_template_sizes": component_template_sizes,
        "windows": windows,
    }
    return layouts_payload, rows


def _source_dialog_path(installation: SP2Installation | None = None) -> Path:
    inst = installation or discover_sp2_installation(
        explicit_path=os.getenv("OPENPOWER_SP2_INSTALL_DIR") or None
    )
    candidate = inst.mod_dir / "data" / "dialogs.gml"
    if not candidate.is_file():
        raise FileNotFoundError(f"SP2 dialog layout file not found: {candidate}")
    return candidate


_LAYOUT_OUTPUTS = ("ui_layouts.json", "ui_rows.json")


def _full_digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _cache_is_current(directory: Path, source_digest: str) -> bool:
    try:
        raw_meta = cast(
            object, json.loads((directory / "meta.json").read_text(encoding="utf-8"))
        )
        if (
            not isinstance(raw_meta, dict)
            or raw_meta.get("schema_version") != LAYOUT_SCHEMA_VERSION
            or raw_meta.get("source_sha256") != source_digest
        ):
            return False
        hashes = raw_meta.get("output_sha256")
        if not isinstance(hashes, dict) or set(hashes) != set(_LAYOUT_OUTPUTS):
            return False
        return all(
            _full_digest(directory / name) == hashes[name] for name in _LAYOUT_OUTPUTS
        )
    except (OSError, ValueError):
        # An interrupted or corrupt local cache must not prevent a new session.
        return False


def build_ui_layout_assets(
    cache_dir: Path,
    installation: SP2Installation | None = None,
) -> Path:
    """Compile and cache profile-local UI layouts from the user's SP2 installation."""
    source = _source_dialog_path(installation)
    digest = _full_digest(source)
    out_dir = cache_dir / "ui_layouts"
    if _cache_is_current(out_dir, digest):
        return out_dir

    layouts_payload, rows_payload = compile_sp2_ui_layouts(source)
    outputs = {
        "ui_layouts.json": json.dumps(layouts_payload, ensure_ascii=False).encode(
            "utf-8"
        ),
        "ui_rows.json": json.dumps(rows_payload, ensure_ascii=False).encode("utf-8"),
    }
    # Existence alone cannot distinguish valid outputs from partial writes. The
    # metadata commits the exact generated bytes only after both replacements;
    # older metadata without output hashes will be rebuilt once.
    metadata = {
        "schema_version": LAYOUT_SCHEMA_VERSION,
        "source_sha256": digest,
        "output_sha256": {
            name: hashlib.sha256(payload).hexdigest()
            for name, payload in outputs.items()
        },
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".layout-stage-", dir=out_dir) as temporary:
        stage = Path(temporary)
        for name, payload in outputs.items():
            (stage / name).write_bytes(payload)
        (stage / "meta.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8"
        )
        for name in _LAYOUT_OUTPUTS:
            (stage / name).replace(out_dir / name)
        (stage / "meta.json").replace(out_dir / "meta.json")
    return out_dir
