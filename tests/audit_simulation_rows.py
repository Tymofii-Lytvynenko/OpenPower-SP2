"""Report Python mapping and table extraction sites without importing the game."""

from __future__ import annotations

import argparse
import ast
from collections import Counter
from pathlib import Path


def operation(node: ast.AST) -> str | None:
    if isinstance(node, ast.Dict):
        return "dict literal"
    if isinstance(node, ast.DictComp):
        return "dict comprehension"
    if not isinstance(node, ast.Call):
        return None
    if isinstance(node.func, ast.Name):
        return node.func.id if node.func.id in {"dict", "defaultdict", "Counter"} else None
    if isinstance(node.func, ast.Attribute):
        method = node.func.attr
        if method in {"to_dicts", "to_dict", "rows_by_key", "map_rows", "map_elements"}:
            return method
        if method in {"row", "rows", "iter_rows"}:
            for kw in node.keywords:
                if kw.arg == "named" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    return method + "(named=True)"
            return method
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sites", action="store_true", help="Print paths and line numbers")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    paths = sorted((root / "modules" / "sp2").rglob("*.py"))
    counts: Counter[str] = Counter()
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for node in ast.walk(tree):
            if kind := operation(node):
                counts[kind] += 1
                if args.sites:
                    print(f"{path.relative_to(root)}:{node.lineno} {kind}")
    print(f"{len(paths)} files, syntactic sites only")
    for name, count in counts.most_common():
        print(f"{name}: {count}")


if __name__ == "__main__":
    main()
