"""Run independent real-client scenarios sequentially, then report missing native coverage."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

from native_audit import summarize

TESTS = Path(__file__).resolve().parent
ENGINE = TESTS.parents[1] / "OpenPower"
AID_INVITATIONS = {
    "aid_request": "aid", "aid_offer": "aid_offer", "aid_group": "aid_group", "aid_departure": "aid_departure",
}
SCENARIOS = (
    "panels", "rates", "borders", "trade", "treaty", "treaty_participants", "cells", "roster", *AID_INVITATIONS,
)


def run_case(name, folder, size):
    # A leftover workflow flag can silently select a different early return in the smoke test.
    env = {
        k: v for k, v in os.environ.items()
        if not k.startswith("OPENPOWER_NATIVE_")
        and k not in ("OPENPOWER_CONTROL_REPORT", "OPENPOWER_PANEL_SCREENSHOTS",
                      "OPENPOWER_SP2_SAVE", "OPENPOWER_SP2_FOREIGN_MANAGEMENT")
    }
    output = folder / f"{name}.json"
    env.update({
        "PYTHONPATH": str(ENGINE),
        "OPENPOWER_NATIVE_SIZE": size,
        "OPENPOWER_NATIVE_AUDIT": str(output),
    })
    if name in AID_INVITATIONS:
        env["OPENPOWER_NATIVE_MOVEMENT_ONLY"] = "1"
        env["OPENPOWER_NATIVE_INVITATION"] = AID_INVITATIONS[name]
    else:
        env[f"OPENPOWER_NATIVE_{name.upper()}_ONLY"] = "1"
    if name == "cells":
        env["OPENPOWER_NATIVE_CELL_GROUP"] = "1"
    log = folder / f"{name}.log"
    with log.open("w", encoding="utf-8") as stream:
        result = subprocess.run(
            [sys.executable, str(TESTS / "native_client_smoke.py")],
            check=False, cwd=ENGINE, env=env, stdout=stream, stderr=subprocess.STDOUT,
        )
    if result.returncode:
        print(f"FAILED {name} ({log})", flush=True)
        return None
    report = json.loads(output.read_text(encoding="utf-8"))
    print(f"{name}: {len(report['inputs'])} inputs, {len(report['commands'])} commands", flush=True)
    return report


def losses(previous, current):
    missing = []
    for name, prior in previous.items():
        if name not in current:
            missing.append([name, "scenario"])
            continue
        latest = current[name]
        for panel, key in prior["closed"].items():
            if latest["closed"].get(panel) != key:
                missing.append([name, "close", panel, key])
        for field in ("verified_operations", "targeted"):
            for key, expected in prior[field].items():
                count = latest[field].get(key, 0)
                if count < expected:
                    missing.append([name, field, key, expected, count])
        for key, actions in prior["executed_during_input"].items():
            for action, expected in actions.items():
                count = latest["executed_during_input"].get(key, {}).get(action, 0)
                if count < expected:
                    missing.append([name, "command", key, action, expected, count])
    return missing


def matrix_gaps(totals, matrix):
    if matrix["no_successful_replay"] or matrix["no_rejection"] or matrix["problems"]:
        raise ValueError("Use a passing command matrix")
    return sorted(set(matrix["expected"]) - set(totals["verified_operations"]))


def build_summary(reports, size, previous, matrix):
    passed = {name: report for name, report in reports.items() if report is not None}
    scenarios = {name: summarize([report]) for name, report in passed.items()}
    totals = summarize(passed.values())
    result = {
        "size": size,
        "failed": sorted(reports.keys() - passed.keys()),
        "lost": losses(previous, scenarios),
        "scenarios": scenarios,
        "overall": totals,
    }
    if matrix is not None:
        result["without_native_execution"] = matrix_gaps(totals, matrix)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=SCENARIOS, default=SCENARIOS)
    parser.add_argument("--size", default="1440x900")
    parser.add_argument("--baseline", type=Path, help="Previous summary.json at the same size")
    parser.add_argument("--matrix", type=Path, help="Command coverage.json from quality verify")
    args = parser.parse_args()
    matrix = json.loads(args.matrix.read_text(encoding="utf-8")) if args.matrix else None
    previous = {}
    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        if baseline["size"] != args.size or baseline["failed"] or baseline["lost"]:
            parser.error("Use a passing baseline at the same window size")
        previous = baseline["scenarios"]
    folder = Path(mkdtemp(prefix="sp2-native-"))
    print(folder, flush=True)
    reports = {name: run_case(name, folder, args.size) for name in dict.fromkeys(args.cases)}
    result = build_summary(reports, args.size, previous, matrix)
    totals = result["overall"]
    (folder / "summary.json").write_text(json.dumps(result, indent=2, sort_keys=True), encoding="utf-8")
    print(f"{totals['enabled']} enabled, {len(totals['enabled_untested'])} without direct input")
    print(f"{len(result['lost'])} lost checks")
    return int(bool(result["failed"] or result["lost"]))


if __name__ == "__main__":
    sys.exit(main())
