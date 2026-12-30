"""Derive the test inventory from executable dispatch and registered order sets."""

import ast
from inspect import getsource

from sp2.military_orders import ORDER_TYPES
from sp2.systems import sp2_covert, sp2_diplomacy, sp2_military


def _choices(module, node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return {elem.value for elem in node.elts if isinstance(elem, ast.Constant) and isinstance(elem.value, str)}
    if isinstance(node, ast.Name):
        value = vars(module).get(node.id)
    elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        value = getattr(vars(module).get(node.value.id), node.attr, None)
    else:
        value = None
    if isinstance(value, (tuple, list, set, frozenset, dict)):
        return set(value)
    raise AssertionError(f"Unresolved dispatch choice in {module.__name__}:{node.lineno}")


def operations(module):
    found = set()
    for node in ast.walk(ast.parse(getsource(module))):
        if (
            isinstance(node, ast.Compare) and isinstance(node.left, ast.Attribute)
            and node.left.attr == "action_type" and isinstance(node.ops[0], (ast.Eq, ast.In))
        ):
            found.update(_choices(module, node.comparators[0]))
    assert found and all(isinstance(name, str) and name for name in found)
    return found


DISPATCH = {
    "military": (sp2_military.SP2MilitaryAction, sp2_military.execute_military_action, operations(sp2_military) | set(ORDER_TYPES)),
    "covert": (sp2_covert.SP2CovertAction, sp2_covert.execute_covert_action, operations(sp2_covert)),
    "diplomacy": (sp2_diplomacy.SP2DiplomaticAction, sp2_diplomacy.execute_diplomatic_action, operations(sp2_diplomacy)),
}
