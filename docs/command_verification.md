# Command verification

Run `./quality.ps1 -Mode check-fast` for the initial authority sweep and
`./quality.ps1 -Mode verify` for the whole matrix. Use the engine environment
and module paths in [Free Play readiness](free_play_readiness.md). Only the
full suite should request `--sp2-command-matrix`. An intentionally narrowed
test selection will usually fail the coverage requirement.

## Player access

The [command inventory](free_play_command_audit.md) traces command types
and tagged operations to client entry points or access gaps. The
[control audit](free_play_control_audit.md) examines the opposite direction
by activating controls in two synthetic contexts. Server replay coverage
alone cannot establish reachability from the game.

## How to read a failure

The terminal prints the path to a fresh temporary `coverage.json`.
`no_successful_replay` and `no_rejection` list missing cases. `problems`
contains pytest node IDs, operations and replay failures. `examples` gives
a test to rerun for each observed success and refusal. Reproduce an
individual case with `python -m pytest -q <nodeid>` and rerun full verification
after a fix. No command payload or world snapshot is exported.

To find the thinnest coverage after a passing run, use the report path
printed by pytest as `$path` in PowerShell.

```powershell
$report = Get-Content -Raw -LiteralPath $path | ConvertFrom-Json
$report.expected | ForEach-Object {
    $n = $report.counts.$_
    [pscustomobject]@{ Operation = $_; Replays = $n.replayed; Refusals = $n.rejected }
} | Sort-Object Replays, Refusals, Operation | Select-Object -First 12
```

## What is checked

- `command_catalog.py` discovers direct equality and membership comparisons
  on `action_type` in the military, covert and diplomacy handlers, plus the
  military order registry. A separate hand-maintained list protects the
  previous minimum. Six invalid combinations of principal and country
  are submitted before and after JSON conversion. The 51 operations produce
  612 refusal probes. Each probe checks the reason, globals, tables and revisions.
- `test_controller_matrix.py` generates commands from every registered
  controller objective. It checks wrong-country submissions, restored queue
  entries that borrow the player's identity or country, revocation, partial
  intervals and late dispatch across three deadlines. The queue must deliver
  each valid order once. Domain eligibility and the decisions made by each
  government still need scenario tests.
- `command_audit.py` adds four trade operations and ten untagged country
  action classes visible to the interactive module. When adding a different
  dispatch pattern or a different transaction wrapper, extend discovery first.
  Coverage is limited to the recognized entry points.
- During pytest, observe returns from the actual `atomic` wrapper. Keep the
  first accepted example per operation, populated fields, domestic field and
  treaty type in each test. Replay from copies of the pre-command state,
  comparing a direct call with a multiprocessing serialization round trip.
  For command families handled by the pending-controller decoder also
  compare JSON reconstruction. This checks the data shape, without granting
  a controller permission to issue every variant.
- Compare results, table schemas and values, revisions, time, globals, system
  state, deterministic streams, events, journal and queued actions. Repeat
  with an empty principal and require refusal with unchanged state. A separate
  refusal observed during a regular test is also required for every operation.
  Replays do not contribute to the original acceptance or refusal counts.
- `test_roster_matrix.py` covers 64 ordered pairs of unit-list states and
  36 reserve pairs through the UI test adapter. It checks training confirmation,
  dispatched selections, accepted training queues and reserve deployment
  requests. Native smoke runs exercise selected paths in the real client.

The audit runs in the test process. It checks serialization without measuring
queue delay, frame latency or actual client delivery. A successful replay can
still reproduce an incorrect rule. Check numerical discrepancies separately
with the [reference timeline](extended_reference.md). Keep original data,
matrix output and screenshots outside both repositories.

## Native input audit

From the module root with the engine environment active, run the eight
scenarios in sequence. Supply the optional path printed by a passing
`./quality.ps1 -Mode verify` to compare exact operation names.

```powershell
python tests/run_native_audit.py --matrix $path
python tests/run_native_audit.py --baseline $previousSummary --matrix $path
python tests/run_native_audit.py --cases panels rates --size 1440x900
python tests/run_native_audit.py --cases roster
python tests/run_native_audit.py --cases treaty_participants treaty
python tests/run_native_audit.py --cases aid_request aid_offer aid_group aid_departure --size 1280x720 --matrix $path
```

The first line of output names a fresh temporary directory. Keep its
`summary.json` as `$previousSummary` for the same size and scenario set.
Each run uses isolated input, a separate temporary profile per scenario,
the installed world and one native client at a time. A failed scenario
keeps its log, contributes no coverage and makes the batch fail after the
remaining cases. A baseline also fails on a lost scenario or panel close
binding. It compares counts per scenario for each direct target, executed
operation and target-operation pair. A drop from four to three applications
of the same law control appears in `lost` with both counts.

- `panels` enumerates the registry, opens each window through the manager
  and subtracts the previous background controls. If one new enabled
  visible interactive ID ends in `.close`, the bridge clicks it. The
  window must disappear without submitting a game command. Other windows
  close through the manager and earn no click credit. See `closed` for
  the exact panel-to-target mapping, including shared controls.
- `rates`, `borders`, `trade`, `treaty` and `cells` reuse the existing
  workflows and their domain assertions. The recorder observes submissions
  inside the test process. It matches each returned ID and actor to a new
  journal entry from the same session, even when the reply arrives during
  a later input. A missing receipt or wrong action class fails the run.
  `revised_tables` lists revision changes through the observed snapshot.
  Concurrent time advancement or batched orders can also change tables.
- `treaty_participants` scrolls the available countries, moves a party in
  all six directions between lists, applies the edited sides, then clears
  the last invitee. It checks the disabled confirmation and unchanged
  treaty table after applying the empty draft.
- `roster` [scrolls the US unit list](history/free_play_readiness.md#scrolling-the-unit-list).
  A double-click counts as one gesture. The native ImGui input queue
  must deliver both clicks to the intended row within 400 ms. A slow
  input pair fails separately from a selection or design mismatch.
- `aid_request`, `aid_offer` and `aid_group` run the
  [foreign aid invitations](history/free_play_readiness.md#foreign-aid-initiatives).
  These cases check the donor and recipient replies through Mail and
  Treaty Details, then reload each saved answer. The group case keeps
  assistance from the other donor active when the player declines.
  The report records the server receipts for joining and declining.
- `aid_departure` resumes a signed agreement until the donor leaves,
  reads the withdrawal from Mail, then saves and reloads the treaty and
  its single notice. The report records time control and save receipts.
- `overall.enabled_untested` lists sampled IDs without direct click or text
  input. `untested_by_panel_frame` groups initial candidates by window.
  `disabled_only` separates unavailable controls. Exact IDs can include
  multiple rows of a list. A shortcut earns no direct widget credit.
  `without_native_execution` lists matrix operations unseen during these
  inputs. Other native workflows may cover them. These lists guide new
  cases and do not establish a defect or a percentage of game readiness.

For another existing smoke workflow set `OPENPOWER_NATIVE_AUDIT` to a
fresh JSON file path outside both repositories. The report excludes text
values, command payloads and world data. Use the separate GML audit to
investigate missing bindings. Unsampled controls, visual fidelity and the
correct outcome of each game rule still require their own evidence.
