"""Enforce OpenPower-SP2 architecture boundaries via Import Linter and AST checks."""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRODUCTION_DIRS = ("modules/sp2", "sp2_importer")

# Mirror OpenPower-Core engine isolation: SP2 may depend only on src.shared and src.core.
FORBIDDEN_ENGINE_PREFIXES = (
    "src.engine",
    "src.server",
    "src.client",
    "src.simulation",
    "src.modding",
)
FORBIDDEN_BASE_PREFIXES = (
    "modules.base",
    "base",
    "modules.energy_crisis",
    "energy_crisis",
)
MUTATING_STATE_METHODS = frozenset({"update_table", "remove_table"})
PASSIVE_UI_MODULES = frozenset(
    {
        "modules/sp2/battle_observer.py",
        "modules/sp2/battle_window.py",
        "modules/sp2/budget_panel.py",
        "modules/sp2/client_presentation.py",
        "modules/sp2/design_editor.py",
        "modules/sp2/economy_details.py",
        "modules/sp2/inspection.py",
        "modules/sp2/inspection_panels.py",
        "modules/sp2/map_groups.py",
        "modules/sp2/map_modes.py",
        "modules/sp2/military_panels.py",
        "modules/sp2/military_ui_units.py",
        "modules/sp2/pillars.py",
        "modules/sp2/politics_panels.py",
        "modules/sp2/politics_ui_diplomacy.py",
        "modules/sp2/service_panels.py",
        "modules/sp2/system_strip.py",
        "modules/sp2/unit_list.py",
    }
)
ALLOWED_IMPORTER_BRIDGES = frozenset(
    {
        "modules/sp2/world_provider.py",
        "modules/sp2/interactive.py",
        "modules/sp2/byod_assets.py",
    }
)
FORBIDDEN_PRIVATE_STATE_ATTRS = frozenset({"_table_revisions"})
REQUIRED_CONTRACT_IDS = frozenset(
    {
        "importer-is-independent",
        "systems-no-ui-presentation",
        "systems-no-importer",
    }
)
FORBIDDEN_CONTRACT_SUPPRESSIONS = frozenset(
    {
        "ignore_imports",
        "allow_indirect_imports",
        "skip_descendants",
        "exhaustive_ignores",
    }
)


@dataclass(frozen=True, slots=True)
class Finding:
    path: Path
    line: int
    message: str

    def format(self, root: Path) -> str:
        rel = self.path.relative_to(root).as_posix()
        return f"{rel}:{self.line}: {self.message}"


def _matches_prefix(module_name: str, prefixes: tuple[str, ...]) -> bool:
    return any(
        module_name == prefix or module_name.startswith(prefix + ".")
        for prefix in prefixes
    )


def _iter_imported_modules(tree: ast.AST) -> Iterable[tuple[int, str]]:
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield node.lineno, alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.lineno, node.module


def _check_import_boundaries(
    file_path: Path, rel: str, tree: ast.AST
) -> list[Finding]:
    findings: list[Finding] = []
    for lineno, mod_name in _iter_imported_modules(tree):
        if _matches_prefix(mod_name, FORBIDDEN_ENGINE_PREFIXES):
            findings.append(
                Finding(
                    file_path,
                    lineno,
                    f"Forbidden engine layer import '{mod_name}'; use src.shared or src.core contracts.",
                )
            )
        if _matches_prefix(mod_name, FORBIDDEN_BASE_PREFIXES):
            findings.append(
                Finding(
                    file_path,
                    lineno,
                    f"Forbidden OpenPower-Base dependency '{mod_name}'.",
                )
            )
        if mod_name == "importlib" or mod_name.startswith("importlib."):
            findings.append(
                Finding(
                    file_path,
                    lineno,
                    "Dynamic importlib usage is prohibited in OpenPower-SP2 production code.",
                )
            )
        if rel.startswith("sp2_importer/") and (
            mod_name == "sp2" or mod_name.startswith("sp2.")
        ):
            findings.append(
                Finding(
                    file_path,
                    lineno,
                    f"BYOD importer must not import runtime gameplay module '{mod_name}'.",
                )
            )
        if (
            rel.startswith("modules/sp2/")
            and rel not in ALLOWED_IMPORTER_BRIDGES
            and (mod_name == "sp2_importer" or mod_name.startswith("sp2_importer."))
        ):
            findings.append(
                Finding(
                    file_path,
                    lineno,
                    f"Runtime module must not import '{mod_name}' directly; isolate BYOD adapters to {sorted(ALLOWED_IMPORTER_BRIDGES)}.",
                )
            )
    return findings


def _check_runtime_ast_rules(
    file_path: Path, rel: str, tree: ast.AST
) -> list[Finding]:
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "__import__"
        ):
            findings.append(
                Finding(
                    file_path,
                    node.lineno,
                    "Dynamic __import__ usage is prohibited in OpenPower-SP2 production code.",
                )
            )
        if (
            rel in PASSIVE_UI_MODULES
            and isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in MUTATING_STATE_METHODS
        ):
            findings.append(
                Finding(
                    file_path,
                    node.lineno,
                    f"Passive UI module must not call '{node.func.attr}' directly; dispatch a GameAction.",
                )
            )
        if (
            rel.startswith("modules/sp2/")
            and isinstance(node, ast.Attribute)
            and node.attr in FORBIDDEN_PRIVATE_STATE_ATTRS
        ):
            findings.append(
                Finding(
                    file_path,
                    node.lineno,
                    f"Direct access to private engine attribute '{node.attr}' is prohibited; use public GameState checkpoint API.",
                )
            )
    return findings


def _check_file_ast(root: Path, file_path: Path) -> list[Finding]:
    rel = file_path.relative_to(root).as_posix()
    tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
    return [
        *_check_import_boundaries(file_path, rel, tree),
        *_check_runtime_ast_rules(file_path, rel, tree),
    ]


def check_mod_manifest(root: Path = ROOT) -> list[Finding]:
    manifest_path = root / "modules" / "sp2" / "mod.toml"
    if not manifest_path.is_file():
        return [Finding(manifest_path, 1, "Missing modules/sp2/mod.toml manifest.")]
    raw: dict[str, object] = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    findings: list[Finding] = []
    if raw.get("id") != "sp2":
        findings.append(Finding(manifest_path, 1, "mod.toml id must be 'sp2'."))
    if raw.get("api_version") != 1:
        findings.append(Finding(manifest_path, 1, "mod.toml api_version must be 1."))
    deps = raw.get("dependencies", [])
    if not isinstance(deps, list) or any(
        dep in {"base", "energy_crisis"} for dep in deps
    ):
        findings.append(
            Finding(
                manifest_path,
                1,
                "OpenPower-SP2 must not declare dependencies on OpenPower-Base modules.",
            )
        )
    return findings


def check_pyproject_contracts(root: Path = ROOT) -> list[Finding]:
    pyproject_path = root / "pyproject.toml"
    raw: dict[str, object] = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    tool_obj = raw.get("tool")
    il_obj = tool_obj.get("importlinter") if isinstance(tool_obj, dict) else None
    il: dict[str, object] = il_obj if isinstance(il_obj, dict) else {}
    findings: list[Finding] = []
    if il.get("exclude_type_checking_imports") is not False:
        findings.append(
            Finding(
                pyproject_path,
                1,
                "tool.importlinter.exclude_type_checking_imports must be false.",
            )
        )
    contracts_obj = il.get("contracts", [])
    contracts = contracts_obj if isinstance(contracts_obj, list) else []
    seen_ids: set[str] = set()
    for contract in contracts:
        if not isinstance(contract, dict):
            continue
        cid = str(contract.get("id", ""))
        seen_ids.add(cid)
        contract_keys = {str(k) for k in contract}
        bad_opts = sorted(FORBIDDEN_CONTRACT_SUPPRESSIONS & contract_keys)
        if bad_opts:
            findings.append(
                Finding(
                    pyproject_path,
                    1,
                    f"Import Linter contract '{cid}' uses forbidden suppression options: {', '.join(bad_opts)}.",
                )
            )
    missing = sorted(REQUIRED_CONTRACT_IDS - seen_ids)
    if missing:
        findings.append(
            Finding(
                pyproject_path,
                1,
                f"Missing required Import Linter contracts: {', '.join(missing)}.",
            )
        )
    return findings


def check_ast_boundaries(root: Path = ROOT) -> list[Finding]:
    findings: list[Finding] = []
    findings.extend(check_mod_manifest(root))
    findings.extend(check_pyproject_contracts(root))
    for subdir in PRODUCTION_DIRS:
        base = root / subdir
        if not base.is_dir():
            continue
        for py_file in sorted(base.rglob("*.py")):
            findings.extend(_check_file_ast(root, py_file))
    return findings


def _pythonpath_env(root: Path) -> dict[str, str]:
    env = os.environ.copy()
    scripts_dir = str(Path(sys.executable).resolve().parent)
    env["PATH"] = scripts_dir + os.pathsep + env.get("PATH", "")
    # Include modules/ so Import Linter resolves `sp2`, plus sibling engine if present.
    entries = [str(root / "modules"), str(root)]
    sibling_engine = root.parent / "OpenPower-Core"
    if sibling_engine.is_dir():
        entries.append(str(sibling_engine))
    if existing := env.get("PYTHONPATH"):
        entries.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(entries)
    return env


def run_import_linter(root: Path = ROOT) -> int:
    # Run the Click entrypoint explicitly because `python -m importlinter.cli` exits without invoking it.
    cmd = [
        sys.executable,
        "-c",
        "from importlinter.cli import lint_imports_command; lint_imports_command()",
    ]
    print("+ lint-imports (via importlinter.cli)", flush=True)
    proc = subprocess.run(  # noqa: S603 -- trusted interpreter invocation, shell=False
        cmd, cwd=root, env=_pythonpath_env(root), check=False
    )
    return proc.returncode


class _CliArgs(argparse.Namespace):
    ast_only: bool = False


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenPower-SP2 architecture checks")
    parser.add_argument(
        "--ast-only",
        action="store_true",
        help="Run AST and manifest checks without invoking Import Linter.",
    )
    parsed = parser.parse_args(argv, namespace=_CliArgs())
    ast_only = parsed.ast_only

    findings = check_ast_boundaries(ROOT)
    for finding in findings:
        print(finding.format(ROOT), file=sys.stderr)
    if findings:
        print(
            f"Architecture AST check failed with {len(findings)} finding(s).",
            file=sys.stderr,
        )
        return 1

    print("OpenPower-SP2 AST and manifest checks passed.")
    if ast_only:
        return 0
    return run_import_linter(ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
