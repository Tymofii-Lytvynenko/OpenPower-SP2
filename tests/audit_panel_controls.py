"""Local comparison of the 36 OpenPower entry points and one SP2 native frame each.

Run after audit_ui_layouts.py and the production smoke test. Only write reports outside
version control. A missing label may belong to a nested dialog, another country,
a different state or a dynamically generated test ID. It requires inspection.
"""

import ast
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT.parent / "OpenPower-Core"
EXTRA = {
    "STRATEGIC_WARFARE": [
        "Strategic_Warfare",
        "Strategic_Target_Country_Window",
        "Strategic_Target_Multiple_Countries_Window",
        "Strategic_Select_Target_Window",
        "Strategic_Missile_List_Window",
    ],
    "MAIL": ["Mail_Window"],
    "TREATIES": ["Treaties_Window", "Treaty_Details_Window"],
    "NEW_TREATY": ["Treaty_Details_Window", "Add_Remove_Window"],
}


def literals(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and "." in node.value
        and not node.value.startswith(".")
        and node.value.replace("_", "").replace(".", "").isalnum()
        and not node.value.endswith(".")
    }


def registered_windows(inventory, observed):
    section = inventory.split("## Registered windows\n", 1)[1].split("\n## ", 1)[0]
    rows = {}
    for line in section.splitlines():
        if not line.startswith("| ") or line.startswith(("| ID |", "| ---")):
            continue
        key, source, names, links, *_ = (v.strip() for v in line.split("|")[1:-1])
        if key in rows:
            raise ValueError(f"Duplicate panel {key}")
        if not source.startswith("`src/client/ui/panels/") or not source.endswith(".py`"):
            raise ValueError(f"{key} requires an engine panel path, found {source}")
        rows[key] = source.strip("`"), names, links
    if rows.keys() != observed or len(rows) != 36:
        missing = sorted(observed - rows.keys())
        extra = sorted(rows.keys() - observed)
        raise ValueError(f"Expected 36 panels, found {len(rows)}. Missing {missing}, extra {extra}")
    return rows


def compare(report):
    from sp2_importer.discovery import discover_sp2_installation
    from sp2_importer.ui_layout_assets import compile_sp2_ui_layouts

    original_dialogs = discover_sp2_installation().mod_dir / "data" / "dialogs.gml"
    layouts = compile_sp2_ui_layouts(original_dialogs)[0]["windows"]
    inventory = (ROOT / "docs/ui_port_inventory.md").read_text(encoding="utf-8")
    panels = {}
    for key, (source, names, links) in registered_windows(inventory, report.keys()).items():
        original = ENGINE / source
        if key == "MAIL":
            original = original.with_name("mail_live.py")
        templates = EXTRA.get(key, [] if names == "-" else names.split(", "))
        targets = [] if links == "-" else links.split(", ")
        assert set(targets) <= report.keys(), (key, targets)
        controls = {
            name: [
                c["path"]
                for c in layouts[name]["components"]
                if c["id"]
                .lower()
                .startswith(("btn", "tog", "cbo", "edt", "lst", "tab"))
            ]
            for name in templates
        }
        observed = {w["id"]: w for w in report[key] if "/" not in w["id"]}
        reference = literals(original)
        panels[key] = {
            "layout_candidates": controls,
            "registry_links": targets,
            "native": sorted(observed),
            "disabled": sorted(k for k, v in observed.items() if not v["enabled"]),
            "reference_literals_absent_from_frame": sorted(reference - observed.keys()),
        }
    return panels


if __name__ == "__main__":
    print(
        json.dumps(
            compare(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))), indent=2
        )
    )
