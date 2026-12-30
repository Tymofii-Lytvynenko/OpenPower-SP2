"""The native control audit requires every engine registry entry."""

import pytest
from audit_panel_controls import ROOT, registered_windows


def inventory():
    return (ROOT / "docs/ui_port_inventory.md").read_text(encoding="utf-8")


def test_inventory_documents_all_panels_and_links():
    # Public CI has no sibling engine. The integration test also reads its live registry.
    ids = {
        "ADVISOR_SETTINGS",
        "BATTLE_OVERVIEW",
        "BUDGET",
        "CONSOLE",
        "CONSTITUTIONAL_FORM",
        "COUNTRY_MORE_INFO",
        "COVERT_OPS",
        "DATA_INSPECTOR",
        "DEM",
        "ECO",
        "ECONOMIC_HEALTH",
        "HISTORY",
        "INSPECTOR",
        "INTERNAL_LAWS",
        "MAIL",
        "MIGRATION",
        "MIL",
        "NEWS_LOG",
        "NEW_TREATY",
        "OBJECTIVES",
        "POL",
        "POLITICAL_OVERVIEW",
        "RELATIONS",
        "RESOURCES",
        "SETTINGS",
        "STRATEGIC_WARFARE",
        "TOOLTIP_HELP",
        "TRADE",
        "TREATIES",
        "UNIT_DESIGN",
        "UNIT_LIST",
        "UNIT_MARKET",
        "UNIT_PRODUCTION",
        "UNIT_RESEARCH",
        "UNIT_RESERVES",
        "WAR_LIST",
    }
    rows = registered_windows(inventory(), ids)
    assert rows["WAR_LIST"] == (
        "src/client/ui/panels/military/war_list_panel.py",
        "War_List_Window",
        "-",
    )
    for _, _, links in rows.values():
        if links != "-":
            assert set(links.split(", ")) <= ids


def test_audit_names_misplaced_module_paths_and_missing_panels():
    misplaced = inventory().replace(
        "src/client/ui/panels/military/war_list_panel.py",
        "modules/sp2/military_panels.py",
    )
    with pytest.raises(ValueError, match="WAR_LIST requires an engine panel path"):
        registered_windows(misplaced, set())
    with pytest.raises(ValueError, match="Missing .*WAR_LIST"):
        registered_windows("## Registered windows\n", {"WAR_LIST"})
