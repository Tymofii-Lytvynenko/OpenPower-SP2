"""Compare local authored SP2 dialog element paths against the BYOD layout compiler."""

from xml.etree import ElementTree

from sp2.group_split import SPLIT_ROW
from sp2.production_queue import PRODUCTION_ROW
from sp2.reserve_rows import DEPLOY_ROW
from sp2.service_records import _EVENT_ROW
from sp2.trade_items import TRADE_ROW
from sp2.treaty_rows import DOUBLE_ROW, ELIGIBLE_ROW, PRESSURE_ROW, SINGLE_ROW
from sp2.unit_list import UNIT_ROW

from sp2_importer.discovery import discover_sp2_installation
from sp2_importer.ui_layout_assets import compile_sp2_ui_layouts


def paths(node, prefix=""):
    path = prefix + node.findtext("NAME")
    yield path, node
    for child in node.findall("CHILDREN/OBJECT"):
        yield from paths(child, path + "/")


def check_row(source, row):
    assert source.findtext("NAME") == row["name"]
    assert (source.findtext("BASE") or source.findtext("TYPE")) == row["type"]
    for key in ("Left", "Top", "Width", "Height"):
        expected = source.findtext("PROPERTIES/" + key)
        if expected:
            assert int(row["properties"][key]) == int(expected), (row["name"], key)
    children = source.findall("CHILDREN/OBJECT")
    for child, compiled in zip(children, row.get("children", []), strict=True):
        check_row(child, compiled)


def check_module_row(objects, layout):
    row = objects[layout.name]
    assert int(row.findtext("PROPERTIES/Width")) == layout.width
    assert int(row.findtext("PROPERTIES/Height")) == layout.height
    parts = {name.partition("/")[2]: obj for name, obj in paths(row) if "/" in name}
    assert set(parts) == {slot.path for slot in layout.slots}
    for slot in layout.slots:
        component = parts[slot.path]
        parent, _, name = slot.path.rpartition("/")
        inherited = None
        offset = (0, 0)
        if parent:
            frame = parts[parent]
            base = objects[frame.findtext("BASE") or frame.findtext("TYPE")]
            inherited = next(child for child in base.findall("CHILDREN/OBJECT") if child.findtext("NAME") == name)
            offset = (int(frame.findtext("PROPERTIES/Left")), int(frame.findtext("PROPERTIES/Top")))
        values = []
        for key in ("Left", "Top", "Width", "Height"):
            value = component.findtext("PROPERTIES/" + key)
            if not value and inherited is not None:
                value = inherited.findtext("PROPERTIES/" + key)
            values.append(int(value))
        x, y, w, h = values
        assert (slot.x, slot.y, slot.width, slot.height) == (x + offset[0], y + offset[1], w, h), slot.path
    print(layout.name, "matching module row")


def main():
    original = discover_sp2_installation().mod_dir / "data" / "dialogs.gml"
    layouts_payload, rows = compile_sp2_ui_layouts(original)
    templates = layouts_payload["windows"]
    objects = {
        node.findtext("NAME"): node
        for node in ElementTree.parse(original).findall("OBJECT")
    }
    assert "lstThematicLegendItem" in rows
    for layout in (
        _EVENT_ROW, UNIT_ROW, SPLIT_ROW, PRODUCTION_ROW, DEPLOY_ROW,
        SINGLE_ROW, DOUBLE_ROW, PRESSURE_ROW, TRADE_ROW,
    ):
        check_module_row(objects, layout)
    assert ELIGIBLE_ROW in rows
    for name, row in rows.items():
        check_row(objects[name], row)
        print(name, "matching row")
    assert templates.keys() <= objects.keys()
    assert {
        "System_Bar_Window",
        "Save_Game_Window",
        "Load_Saved_Game",
        "Main_Bar",
        "Economic_Window",
        "Economic_Health_Window",
        "Increase_Production_Window",
        "Budget_Window",
        "Thematic_Map_Legend",
        "Advisor_Settings_Window",
        "History_Window",
        "Event_Log",
        "Mail_Window",
        "Covert_Actions_Mission_Outcome_Attacked",
        "Unit_List_Window_New",
        "Generic_Question_Window",
        "Unit_Ground_Deployment_Window",
        "Unit_Attack_Confirm_Window",
        "Unit_Movement_Denial",
        "Unit_Buy_Used_Window",
        "Internal_Laws",
        "Treaties_Window",
        "Treaty_Details_Window",
        "Add_Remove_Window",
        "Battle_Window",
        "Battle_Info_Window",
        "Battle_Summary_Window",
        "Options_Window",
        "Tooltip_Window",
        "Tutorial_Window",
    } <= templates.keys()
    for key in sorted(templates):
        nodes = dict(paths(objects[key]))
        source = sorted(nodes)
        actual = sorted(c["path"] for c in templates[key]["components"])
        assert source == actual, key
        for component in templates[key]["components"]:
            node = nodes[component["path"]]
            assert (node.findtext("BASE") or node.findtext("TYPE")) == component[
                "type"
            ], component["path"]
            for attr, field in (
                ("Width", "width"),
                ("Height", "height"),
                ("Left", "x"),
                ("Top", "y"),
            ):
                value = node.findtext("PROPERTIES/" + attr)
                if value and (component["parent"] or field in {"width", "height"}):
                    assert int(value) == component["local_rect"][field], (
                        component["path"],
                        attr,
                        value,
                        component["local_rect"],
                    )
        print(key, len(actual), "matching paths")


if __name__ == "__main__":
    main()
