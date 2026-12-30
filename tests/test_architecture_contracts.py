"""Verify OpenPower-SP2 architectural boundaries via AST and manifest checks."""

from __future__ import annotations

from tools.architecture_check import ROOT, check_ast_boundaries


def test_openpower_sp2_ast_and_manifest_contracts() -> None:
    findings = check_ast_boundaries(ROOT)
    assert findings == [], "\n".join(finding.format(ROOT) for finding in findings)
