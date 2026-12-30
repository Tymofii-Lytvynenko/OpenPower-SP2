"""Syntax and hygiene guard across all discovered and non-discovered SP2 test scripts."""

from __future__ import annotations

import ast
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent

# Removed or forbidden module imports that must never reappear in any test script.
FORBIDDEN_IMPORTS: frozenset[str] = frozenset(
    {
        "sp2_importer.export_gml",
        "src.client.ui.layouts.gml_layouts",
    }
)


def _iter_imported_modules(tree: ast.AST) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.append(node.module)
    return found


def test_every_test_script_parses_cleanly_and_avoids_removed_modules() -> None:
    """Catch syntax bit-rot and stale imports across all tests/*.py scripts."""
    scripts = sorted(TESTS_DIR.glob("*.py"))
    assert len(scripts) >= 50

    syntax_errors: list[tuple[str, str]] = []
    forbidden_hits: list[tuple[str, str]] = []

    for script in scripts:
        source = script.read_text(encoding="utf-8")
        try:
            tree = ast.parse(source, filename=str(script))
        except SyntaxError as exc:
            syntax_errors.append((script.name, str(exc)))
            continue
        forbidden_hits.extend(
            (script.name, mod)
            for mod in _iter_imported_modules(tree)
            if mod in FORBIDDEN_IMPORTS
        )

    assert syntax_errors == [], f"Test scripts with syntax errors: {syntax_errors}"
    assert forbidden_hits == [], (
        f"Test scripts importing removed/forbidden modules: {forbidden_hits}"
    )
