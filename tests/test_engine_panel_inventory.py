"""Compare the documented panels with the installed OpenPower-Core source tree."""

import ast

from audit_panel_controls import ENGINE, ROOT, registered_windows


def test_inventory_resolves_all_engine_panels_including_war_list():
    registry = ENGINE / "src/client/ui/layouts/game_panel_registry.py"
    ids = {
        ast.literal_eval(item.value)
        for item in ast.walk(ast.parse(registry.read_text(encoding="utf-8")))
        if isinstance(item, ast.keyword) and item.arg == "id"
    }
    inventory = (ROOT / "docs/ui_port_inventory.md").read_text(encoding="utf-8")
    rows = registered_windows(inventory, ids)
    for source, _, _ in rows.values():
        assert (ENGINE / source).is_file()
