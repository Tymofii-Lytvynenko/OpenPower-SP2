param(
    [ValidateSet("check-fast", "check", "smoke", "ui-audit", "fuzz", "fidelity", "verify", "extended", "world", "free-play", "pilot", "fix", "coverage", "security", "audit")]
    [string]$Mode = "check-fast"
)
$ErrorActionPreference = "Stop"
$oldThreads = $env:POLARS_MAX_THREADS
Push-Location $PSScriptRoot
try {
    $python = Join-Path $PSScriptRoot "../OpenPower-Core/.venv/Scripts/python.exe"
    if (-not (Test-Path -LiteralPath $python)) { $python = "python" }

    if ($Mode -in @("check", "fix", "coverage", "security", "audit")) {
        & $python -m tools.quality $Mode
        if ($LASTEXITCODE) { exit $LASTEXITCODE }
        exit 0
    }

    & $python -m ruff check --select E4,E9,F821,TID251,TID252 modules sp2_importer tools
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $python -m basedpyright --warnings
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    & $python -m tools.architecture_check
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    [string[]]$targets = switch ($Mode) {
        "check-fast" {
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
            "tests/test_sp2_provenance_guard.py"
        }
        "smoke" {
            "tests/test_controller_host.py",
            "tests/test_controller_matrix.py",
            "tests/test_stabilization.py",
            "tests/test_session_lifecycle.py"
        }
        "ui-audit" {
            "tests/test_ui_crawler_sp2.py",
            "tests/test_ui_geometry_headless.py",
            "tests/test_ui_layout_assets.py",
            "tests/test_panel_inventory.py"
        }
        "fuzz" {
            "tests/test_command_fuzz_and_rollback.py",
            "tests/test_simulation_invariants_and_audits.py"
        }
        "fidelity" {
            "tests/test_fidelity_regression_gate.py",
            "tests/test_sdk_constant_drift.py"
        }
        "verify" { "tests", "--sp2-command-matrix" }
        "pilot" { $env:POLARS_MAX_THREADS = "4"; "-s", "tests/pilot_trial.py" }
        "free-play" { $env:POLARS_MAX_THREADS = "4"; "-s", "tests/production_free_play.py" }
        "world" { $env:POLARS_MAX_THREADS = "4"; "-s", "tests/world_endurance.py" }
        "extended" { "-s", "tests/extended_simulation.py" }
    }
    & $python -m pytest -q @targets
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
} finally {
    $env:POLARS_MAX_THREADS = $oldThreads
    Pop-Location
}
