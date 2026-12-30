"""Unified cross-platform Python Quality Harness for OpenPower-SP2.

Mirrors OpenPower-Core/tools/quality.py so both repositories enforce the same
Ruff, basedpyright, Import Linter, AST boundary, Repowise, coverage, and
dependency security gates.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_RUFF_SELECT = "E4,E9,F821,TID251,TID252"
CHANGED_RUFF_SELECT = "E7,I,B,C901,S,BLE,UP,SIM,C4,RET,PGH,PERF,ISC001"
FAST_TEST_TARGETS = (
    "tests/test_architecture_contracts.py",
    "tests/test_schema_and_migrations.py",
    "tests/test_transactions_and_boundaries.py",
    "tests/test_ui_layout_assets.py",
    "tests/test_ui_crawler_sp2.py",
    "tests/test_ui_geometry_headless.py",
    "tests/test_command_fuzz_and_rollback.py",
    "tests/test_simulation_invariants_and_audits.py",
    "tests/test_sdk_constant_drift.py",
    "tests/test_script_inventory_hygiene.py",
    "tests/test_economics.py",
    "tests/test_pilot.py",
    "tests/test_script_gate.py",
    "tests/test_stabilization.py",
    "tests/test_controller_host.py",
    "tests/test_controller_matrix.py",
    "tests/test_sp2_byod_pipeline.py",
    "tests/test_sp2_provenance_guard.py",
)
ENDURANCE_SMOKE_TARGETS = (
    "tests/test_controller_host.py",
    "tests/test_controller_matrix.py",
    "tests/test_stabilization.py",
    "tests/test_session_lifecycle.py",
)
UI_AUDIT_TARGETS = (
    "tests/test_ui_crawler_sp2.py",
    "tests/test_ui_geometry_headless.py",
    "tests/test_ui_layout_assets.py",
    "tests/test_panel_inventory.py",
)
FUZZ_TARGETS = (
    "tests/test_command_fuzz_and_rollback.py",
    "tests/test_simulation_invariants_and_audits.py",
)
FIDELITY_TARGETS = (
    "tests/test_fidelity_regression_gate.py",
    "tests/test_sdk_constant_drift.py",
)


def _venv_env(*, include_pythonpath: bool = True) -> dict[str, str]:
    env = os.environ.copy()
    # Do not call .resolve() on sys.executable: on Windows venvs that
    # dereferences the symlink to the base system Python.
    scripts_dir = str(Path(sys.executable).parent)
    env["PATH"] = scripts_dir + os.pathsep + env.get("PATH", "")
    if include_pythonpath:
        entries = [str(ROOT / "modules"), str(ROOT)]
        sibling_engine = ROOT.parent / "OpenPower-Core"
        if sibling_engine.is_dir():
            entries.append(str(sibling_engine))
        if existing := env.get("PYTHONPATH"):
            entries.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(entries)
    else:
        env.pop("PYTHONPATH", None)
    return env


def _run(
    cmd: list[str],
    *,
    check: bool = False,
    include_pythonpath: bool = True,
) -> int:
    print(f"+ {' '.join(cmd)}", flush=True)
    result = subprocess.run(  # noqa: S603 -- trusted argv list, shell=False
        cmd,
        cwd=ROOT,
        env=_venv_env(include_pythonpath=include_pythonpath),
        check=False,
    )
    if check and result.returncode != 0:
        raise SystemExit(result.returncode)
    return result.returncode


def _changed_python_files(base_ref: str = "HEAD") -> list[str]:
    files: set[str] = set()
    for args in (
        ["git", "diff", "--name-only", base_ref],
        ["git", "ls-files", "--others", "--exclude-standard"],
    ):
        proc = subprocess.run(  # noqa: S603 -- fixed git argv list, shell=False
            args,
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode == 0:
            for line in proc.stdout.splitlines():
                path = line.strip()
                if (
                    path.endswith(".py")
                    and not path.startswith("scratch/")
                    and (ROOT / path).is_file()
                ):
                    files.add(path)
    return sorted(files)


def _repowise_cmd(*args: str) -> list[str] | None:
    exe = shutil.which("repowise", path=_venv_env().get("PATH"))
    if not exe:
        return None
    return [exe, *args]


def cmd_fix(paths: list[str]) -> int:
    targets = paths or _changed_python_files()
    if not targets:
        print("No changed Python files to fix.")
        return 0
    rc = _run([sys.executable, "-m", "ruff", "check", "--fix", *targets])
    if rc != 0:
        return rc
    return _run([sys.executable, "-m", "ruff", "format", *targets])


def cmd_check_fast(paths: list[str]) -> int:
    targets = paths or _changed_python_files()
    if targets:
        rc = _run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--select",
                CHANGED_RUFF_SELECT,
                *targets,
            ]
        )
        if rc != 0:
            return rc
        rc = _run([sys.executable, "-m", "ruff", "format", "--check", *targets])
        if rc != 0:
            return rc
    rc = _run(
        [sys.executable, "-m", "basedpyright", "--warnings"],
        include_pythonpath=False,
    )
    if rc != 0:
        return rc
    rc = _run([sys.executable, "-m", "tools.architecture_check"])
    if rc != 0:
        return rc
    impacted = _repowise_cmd("impacted-tests")
    if impacted:
        _run(impacted)
    return _run([sys.executable, "-m", "pytest", "-q", *FAST_TEST_TARGETS])


def cmd_check(paths: list[str]) -> int:
    rc = _run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "--select",
            REPO_RUFF_SELECT,
            "modules",
            "sp2_importer",
            "tools",
        ]
    )
    if rc != 0:
        return rc
    targets = paths or _changed_python_files()
    if targets:
        rc = _run(
            [
                sys.executable,
                "-m",
                "ruff",
                "check",
                "--select",
                CHANGED_RUFF_SELECT,
                *targets,
            ]
        )
        if rc != 0:
            return rc
        rc = _run([sys.executable, "-m", "ruff", "format", "--check", *targets])
        if rc != 0:
            return rc
    rc = _run(
        [sys.executable, "-m", "basedpyright", "--warnings"],
        include_pythonpath=False,
    )
    if rc != 0:
        return rc
    rc = _run([sys.executable, "-m", "tools.architecture_check"])
    if rc != 0:
        return rc
    for gate in ("health", "security"):
        cmd = _repowise_cmd(gate, "check")
        if cmd:
            rc = _run(cmd)
            if rc != 0:
                return rc
    return 0


def cmd_test(extra: list[str]) -> int:
    targets = extra or ["tests", "--sp2-command-matrix"]
    return _run([sys.executable, "-m", "pytest", "-q", *targets])


def cmd_coverage(extra: list[str]) -> int:
    rc = _run(
        [
            sys.executable,
            "-m",
            "pytest",
            "--cov",
            "--cov-branch",
            "--cov-context=test",
            "--cov-report=xml:coverage.xml",
            *extra,
        ]
    )
    if rc != 0:
        return rc
    add_cmd = _repowise_cmd("coverage", "add", "coverage.xml")
    if add_cmd:
        return _run(add_cmd)
    return 0


def cmd_security(_: list[str]) -> int:
    sec_cmd = _repowise_cmd("security", "check")
    if sec_cmd:
        rc = _run(sec_cmd)
        if rc != 0:
            return rc
    return _run([sys.executable, "-m", "pip_audit"])


def cmd_smoke(extra: list[str]) -> int:
    """Run a fast deterministic controller/session endurance smoke profile."""
    targets = extra or list(ENDURANCE_SMOKE_TARGETS)
    return _run([sys.executable, "-m", "pytest", "-q", *targets])


def cmd_verify(paths: list[str]) -> int:
    rc = cmd_check(paths)
    if rc != 0:
        return rc
    rc = cmd_smoke([])
    if rc != 0:
        return rc
    return cmd_test([])


def cmd_audit(paths: list[str]) -> int:
    rc = cmd_verify(paths)
    if rc != 0:
        return rc
    rc = cmd_coverage([])
    if rc != 0:
        return rc
    rc = cmd_security([])
    if rc != 0:
        return rc
    drift_cmd = _repowise_cmd("doc-drift", "--check")
    if drift_cmd:
        return _run(drift_cmd)
    return 0


def cmd_ui_audit(extra: list[str]) -> int:
    """Run headless UI crawler, ImGui geometry sweep, and layout slot audits."""
    targets = extra or list(UI_AUDIT_TARGETS)
    return _run([sys.executable, "-m", "pytest", "-q", *targets])


def cmd_fuzz(extra: list[str]) -> int:
    """Run Hypothesis 59-command fuzzing, SystemAccess, and invariant audits."""
    targets = extra or list(FUZZ_TARGETS)
    return _run([sys.executable, "-m", "pytest", "-q", *targets])


def cmd_fidelity(extra: list[str]) -> int:
    """Run synthetic & local BYOD fidelity regression gates plus SDK drift checks."""
    targets = extra or list(FIDELITY_TARGETS)
    return _run([sys.executable, "-m", "pytest", "-q", *targets])


COMMANDS = {
    "fix": cmd_fix,
    "check-fast": cmd_check_fast,
    "check": cmd_check,
    "smoke": cmd_smoke,
    "ui-audit": cmd_ui_audit,
    "fuzz": cmd_fuzz,
    "fidelity": cmd_fidelity,
    "test": cmd_test,
    "coverage": cmd_coverage,
    "security": cmd_security,
    "verify": cmd_verify,
    "audit": cmd_audit,
}


class _CliArgs(argparse.Namespace):
    command: str = ""
    args: list[str]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OpenPower-SP2 Python Quality Harness")
    parser.add_argument("command", choices=sorted(COMMANDS))
    parser.add_argument(
        "args", nargs="*", help="Optional target paths or pytest arguments"
    )
    parsed = parser.parse_args(argv, namespace=_CliArgs())
    return COMMANDS[parsed.command](list(parsed.args))


if __name__ == "__main__":
    raise SystemExit(main())
