# Free Play verification

See the [readiness report and reproduction commands](free_play_readiness.md).

## First release

The [source and package checks](free_play_readiness.md#source-checks-on-windows)
cover the Windows environment and release layout. The player package uses
the engine's checked-in module configuration and locked runtime dependencies.

| Boundary | What to verify |
| --- | --- |
| Source and distribution | [Provenance tests](../tests/test_sp2_provenance_guard.py) check local data exclusions and tracked file types. Inspect the final ZIP separately for unexpected entries. |
| Panel inventory | [Standalone checks](../tests/test_panel_inventory.py) cover all 36 expected IDs, links and the war list. [Engine integration](../tests/test_engine_panel_inventory.py) resolves those rows against the actual registry and panel sources. |
| Missing input | [World provider checks](../tests/test_sp2_p0_p1.py) cover invalid and absent inputs. With no starting save the error must identify the expected file and override. |
| Extracted module | Resolve only `sp2`, register the client, open the local day-zero world and start as Ukraine with foreign management off. Expect 194 active countries, the selected player and a paused clock. |
| Checkpoint | Save and reopen `quick` in a temporary profile. Compare every table, country selection, pause state and management mode. |
| Long sessions | [Block 19 results](economic_growth.md#193-five-year-campaigns) cover two manual seats, including the interrupted US run. |

[Earlier verification records](history/capability_verification_matrix.md)
contain the detailed evidence preceding the milestone checks below.

## 19 Economic growth and production investment

The [production and trade investigation](economic_growth.md) compares regional control, output, sales and tax receipts. [Focused tests](../tests/test_investment.py) exercise public and private returns, accessible demand, purchase tiers, permissions and treasury debits. The [matched replay](../tests/investment_replay.py) changes investment decisions from one common save. The [five-year campaign](../tests/production_recovery.py) checks actual purchase costs, annual fiscal history, reopening and save continuity.

## 18 Managed economic recovery

[Reference and policy checks](economic_recovery.md). The [focused tests](../tests/test_managed_recovery.py) exercise primary gaps after the maximum tax rise, the idle-month order path, protection of basic services, actual trade evidence and the cost of expansion. The [installed runner](../tests/production_recovery.py) checks paused saves and step partitions at the start and each year with both manual seats.

## 17 Conflict assessment, repayment and sovereign failure

[Policy changes and two-year comparison](conflict_and_repayment.md). Focused tests cover coalition strength, dated recovery, independent draws, debt reduction and rollback. The installed observer records decisions and balances under both manual seats. Controlled failure tests advance the real scheduler across pause and save boundaries.

The [primary budget audit](primary_budget_audit.md) reconciles each posting with program costs, trade receipts, other expenses and interest. It separates cumulative deficits from current shortfalls and checks the decisions of managed governments.

## 16 Fiscal recovery, relations and diplomatic opportunities

[Control replay and two-country comparison](free_play_recovery.md). The focused tests cover tax repricing and prolonged losses (`test_fiscal_response.py`), defensive alliances and observer reactions (`test_conflict_review.py`, `test_declaration_relations.py`), and public eligibility, privacy, dues and entry (`test_public_opportunities.py`). The installed runner records debt composition and hostile pairs, keeps public opportunities separate from invitations and restores public membership after an explicit player order.

The [pre-17 audit](war_and_debt_audit.md) traces first eligible peace decisions and budget settlements. It identifies the missing inputs in the former bankruptcy trigger.

## 15 Strategic Free Play

The [policy and comparison](strategic_free_play.md) cover strategic sanctions and relief, market invitations, renewed hostility, peace after occupation, persistent losses and private notices. Focused coverage lives in `test_strategic_diplomacy.py`, `test_conflict_review.py`, `test_war_positions.py`, `test_budget_review.py` and `test_gameplay_observations.py`. The installed audit runs both countries separately with manual player authority and foreign management enabled.

## Block 14 verification

### 14.1 Native Free Play setup

Use a fresh PowerShell session in the sibling Core root. The probe uses a
temporary profile, the installed local world and real client input. Leave
the launch overrides, foreign management variable and screenshot capture unset.

```powershell
$env:PYTHONPATH = $PWD.Path
$env:POLARS_MAX_THREADS = '4'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:OPENPOWER_NATIVE_SETUP_ONLY = '1'
./.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

| Check | Evidence |
| --- | --- |
| Native client | Filtering by `ukr` selected Ukraine (181). The new-world option started off. Enabling it started a paused world with an exclusive human grant and 193 foreign controllers. All three player advisers remained manual. |
| Management and restore | The paused hourglass disabled and re-enabled administrations with executed receipts. The running clock menu did not expose a management change. F3, return to setup, and loading with the new-game option off restored the paused country and exact manager grants. |
| Activity | The extended 1280×720 run at speed 4 crossed a day boundary. Seven budget reviews had occurred by committed minute 1,769. The extended run at emulated 150% recorded 14 reviews by committed minute 3,209. Each controller's review count and committed time matched after loading in both runs. A review can end without a policy change. |
| Display profiles | The startup and restore sequence passed at 1280×720 and 100% and with 1440×900 framebuffer emulation at 125% and 150%. Set `OPENPOWER_TEST_PIXEL_RATIO` to `1.25` or `1.5` for emulation. The native feedback probe also passed at default management settings. No physical HiDPI certification. |
| All active choices | From SP2 run `../OpenPower-Core/.venv/Scripts/python.exe -m pytest -q tests/production_ai_options.py::test_every_active_player_keeps_exclusive_control`. The installed day-zero roster supplied 194 choices. Each selection went through the same encoder and session provider. Each world passed grant checks at start, suspension and restart. This is a server sweep, with native input separately checked for Ukraine. |
| Failure paths | The setup and session tests cover invalid options, filter invalidation, explicit overrides, unprivileged and running requests, pending and rejected orders, and conflicting launch preferences on restore. |

### 14.2 Player access audit

- [Command inventory](free_play_command_audit.md) covers 70 operations. There are 61 source-level UI paths, four operations without a located control and five rejected by the interactive adapter. Server acceptance and replay counts have a different scope.
- [Control audit](free_play_control_audit.md) covers 36 panels plus the HUD and context menu. It observed 296 own-country and 206 foreign-inspection control records, 355 enabled probes and zero broken navigation targets. A registered target may still need a conditional entry point.
- The focused 169-test run included the two inventories, synthetic UI crawler, politics dialogs, internal laws, reserve rows, strategic reserves and reserve drops. It checked the five rejected tags through the interactive session. It also exercised populated alternatives to several initial-state probes with no observed effect.

SP2 passed 3,579 tests and all three import contracts. Every tracked command had rejection and successful replay coverage. Core passed 2,739 tests, with 15 skipped and two deselected. Both suites reported 116 pyglet deprecation warnings on Windows.

For the full regression and architectural gates run `./quality.ps1 -Mode verify` in SP2 and `./.venv/Scripts/python.exe -m tools.quality verify` in Core.

### 14.3 Military and treaty controls

The updated [command audit](free_play_command_audit.md) accounts for all 70 operations. There are 68 UI paths and two non-player tags. The fresh [control crawl](free_play_control_audit.md) found 297 own and 206 foreign controls, 356 enabled probes and no broken links. This measures initial states, with multi-step checks below.

- Unit List → Orders cancels movement or deployment and changes the carrier of a selected missile. Tests exercise an ineligible carrier, disabled nuclear play, pending orders and missing reserves.
- Reserves → Split off moves half of one eligible stack into a new stack, rounding down. Both stack splitting and deployment cancellation refresh the reserve count. Training, listed stock and attached missiles block splitting.
- A war proposal defaults to declaration only. Dispatch land groups opts into invasion upon confirmation. The declaration can succeed even when no land group can move. Check the dispatch count in the receipt.
- Treaty Details → Manage lets the administrator select an active member for suspension or terminate a treaty. Both require confirmation. Tests cover denial, lost authority and membership changes during confirmation.
- Interactive synthetic session reloads preserved the changed tables after movement cancellation, carrier assignment, suspension and termination. A cancelled deployment also remained in reserve on reload.

The native installed-world run selected reserve stack 44 and split 30 into 15 and 15. The client received an executed order and both stacks remained in the same reserve. Reproduce from Core using the 14.1 environment at 1280×720 with `OPENPOWER_NATIVE_SETUP_ONLY` unset, `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` and `OPENPOWER_NATIVE_GROUP_ORDERS=stack`. No captures are required. Other new paths were tested with synthetic frames and session state.

Full SP2 verification passed 3,595 tests, all three import contracts and the rejection and successful replay checks. There were 116 pyglet deprecation warnings. A separate 24-test run passed, including five additional regression cases for reloads and membership changes added after full-suite collection.

Run the focused checks with the SP2 environment described in the command audit and `python -m pytest -q tests/test_free_play_orders.py tests/test_group_controls14.py tests/test_treaty_management_ui.py tests/test_free_play_command_audit.py`.

### 14.4 Installed Free Play scenarios

Run `./quality.ps1 -Mode free-play` in SP2 with the sibling Core environment and local installation. The [scenario suite](../tests/production_free_play.py) starts each new world using the setup encoder, opts into 193 foreign controllers, submits commands through the interactive session and stores checkpoints in a temporary profile. No direct simulation writes or scripted AI replies are used.

Each checkpoint banks 240 minutes before saving. The uninterrupted session advances the remaining 1,200 minutes in one step. The restored session advances in five steps. Compare the clock, all table names and ordered contents, controller grants and histories, pending time, review schedules and selected event streams. Continue from the loaded session. Review counts denote evaluations, including decisions to keep current policy.

| Player | Scenario and acceptance checks | Evidence |
| --- | --- | --- |
| Ukraine | Change personal income tax. Check projected receipts before settlement, manual budget allocations, cash, daily history, population and continuing foreign reviews. | Days 1, 30, 90, 180 and 365 matched 29, 32, 32, 36 and 37 tables. The player retained the chosen rate and allocation ratios. The 366 daily records included changes in budget and population. The 193 foreign administrations completed 2,351 budget reviews. |
| United States | Propose two common markets. After two expense refusals, negotiate a different agreement with Canada. | Days 1, 2 and 30 matched 30, 30 and 33 tables. Canada accepted economic partnership. Both countries joined the partnership, it remained active at day 30 and the three replies did not repeat. |
| Turkey | Declare war on Cyprus. Offer peace after the defender opts to continue. Return regions 534 and 535 through a proposal. | Days 1, 7 and 25 matched 30, 31 and 34 tables. Cyprus continued, accepted the proposal and settled. Neither country remained at war. |

These are installed-world session checks. They do not drive the native UI or establish historical equivalence or balance. The regression suite and the separate [49-offer test](../tests/production_partnerships.py) run independently.

Standard `./quality.ps1 -Mode verify` passed 3,600 tests, all three import contracts, rejection coverage and successful replay coverage. There were 116 pyglet deprecation warnings. An earlier four-thread override exceeded the existing 100 ms N-01 limit (109.06 ms in the suite and 102.88 ms alone). The standard suite uses one Polars thread. No simulation or threshold changes were made.

### 14.5 Gameplay audit

The [two-year gameplay audit](free_play_gameplay_audit.md) separates autonomous changes from policy reviews and player choices. The main timeline starts with the US under manual control and 193 foreign administrations. A separate test checks the daily counter against retained messages, repeated invitations, missing days and retained wars. The installed observer and alternative branches were run in stages using temporary saves. See the report for the command and evidence limits.

The 730-day observer passed. Continuations matched all 29 tables on day 1 and 37 tables on days 365 and 730. Replay branches verified Mail, war entry and the 30-day aid difference. Standard verification passed 3,602 tests with 116 pyglet warnings. Both counting tests passed again after adding the final pair breakdown. Ruff and diff whitespace checks passed.

## Block 13 verification

Run from the sibling Core root in a fresh PowerShell session with the local game installation. Each run uses a temporary user profile. Check visibility, labels and layout automatically through widget telemetry. Leave `OPENPOWER_PANEL_SCREENSHOTS` unset. For a rendering issue that the measurements cannot explain, opt in to private captures for that run.

```powershell
$env:PYTHONPATH = $PWD.Path
$env:OPENPOWER_NATIVE_PRESENTATION_ONLY = '1'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
$env:POLARS_MAX_THREADS = '4'
./.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

For emulation, use `OPENPOWER_NATIVE_SIZE=1440x900` and set `OPENPOWER_TEST_PIXEL_RATIO` to `1.25` or `1.5`. The telemetry checks passed without captures at 1280×720 and 100%, and at 1440×900 with emulated 125% and 150% scaling. Physical testing was limited to a 96 DPI display.

| Check | Evidence and limits |
| --- | --- |
| Globe | The native client entered political mode, disabled clock effects with Reduce motion, opened government approval from the context menu and returned to geographic mode. Only the explicit resume and pause actions changed the clock. Tests cover invalid pending minutes and resetting the shader uniforms. |
| Settings | The probe checks the six UI options and the geographic selector, loads a temporary legacy profile with unsupported language settings and verifies the English fallback. It applies both choices through the live settings service and reloads the saved profile. It checks the rendered Objectives header in English, French, German, Spanish, Italian and Ukrainian. It checks the Ukrainian thematic submenu, rank and high endpoint. It does not click through every settings combo. |
| Geometry | `test_ui_geometry_headless.py` renders the HUD and all 36 registered panels across six languages and three display profiles. All 18 cases passed. It checks invalid rectangles, duplicate IDs, offscreen windows and new control overlaps. The existing three allowed overlap pairs still apply. The native probe also checks the complete Free Play description, progress rows and legend for missing or clipped text, overflow and overlap. |
| Authority | Before explicit clock commands, the player, source names and command count were unchanged. `test_client_presentation_effects.py` checks separate UI and geographic choices, label fallback, read-only overrides and identity of the clock, journal and tables. |
| Local data | Each installed German, French, Spanish and Italian table resolved 194 country names, 2,604 region names and 27 resources. Synthetic files in `test_presentation_locales.py` cover missing and malformed data, mixed-case paths, absent IDs and cache isolation. Counts measure data availability, not translation quality. |
| Combat | Tests sample reordered, removed and returning formations, interrupt a move and switch arenas. `test_battle_orders.py` also renders a synthetic encounter at the start and midpoint, then checks the final marker offsets on pause and Reduce motion with no new orders. The native 1280×720 live battle probe passed from attack through formation orders, strategy, withdrawal and settlement. The probe checks outcomes. It does not measure the smoothness of the rendered movement. |

For the live battle run, use a fresh shell in Core with the same Python path, four Polars threads and 1280×720. Set `OPENPOWER_NATIVE_MOVEMENT_ONLY`, `OPENPOWER_NATIVE_ATTACK_ONLY` and `OPENPOWER_NATIVE_BATTLE_LIVE` to `1` and run the same script.

**Repository checks.** SP2 verification passed 3,552 tests, all three import contracts and the command coverage checks. Every tracked command had rejection and successful replay evidence. Core passed 2,735 tests with 15 skipped and two deselected. Both suites reported 116 Windows pyglet warnings. The expanded language and geometry matrix ran separately after the full SP2 suite.

See the [inventory](ui_port_inventory.md#block-13-presentation) for the remaining English text and animation gaps.

## Block 12 verification

From the SP2 repository, use a fresh PowerShell session with the local reference installation. Both probes use isolated profiles and leave the installed saves untouched.

```powershell
$env:POLARS_MAX_THREADS = '1'
$env:PYTHONPATH = '.;tests;modules;../OpenPower-Core'
../OpenPower-Core/.venv/Scripts/python.exe -u tests/reference_free_play.py
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/managed_world.py::test_managed_advisor_continuation
```

**Independent comparisons.** The reference probe uses a manual player and two production sessions. It reads the server timestamp and compares the last completed day since the opening save. Each `SETTLEMENT` is one country 184 posting from the rolling fiscal history. The probe reads new rows in the interval (previous minute, current minute] after each day, retaining multiple settlements at one timestamp. Each `INTERVAL` reports the observed change, simulated budget postings and remaining simulated movement in billions. Approval and bilateral errors are measured at the interval endpoint. A full key match and finite observations are required.

The [campaign comparison](history/treasury_and_diplomacy.md#block-12-campaign-comparison) records 21 US settlements per run and the distributions of approval and bilateral errors. Each `EVENT` line measures US cash at entry and exit of the production economic event handler. Each `MARKET` line records a used-unit trade affecting the US and checks that the transaction succeeded and the cash postings balanced within one cent. The 42 settlement lines, 16 interval lines and 16 results matched at printed precision across the original run, the event-only trace and the combined trace. The eight US event observations also matched between traced runs. To repeat the separate event hypothesis check, run `../OpenPower-Core/.venv/Scripts/python.exe -u tests/reference_depression.py` in the same environment.

**Controlled trials.** Separate synthetic tests reproduce invalid cash or tax data in the comparative analysis. Each four-arm comparison checks the selected countries for finite inputs and the existing 25-times-tax debt bound before classifying a loss. The two production sessions above cannot establish a four-arm attribution. In a synthetic two-country checkpoint, the foreign manager restored infrastructure at day 31, left education closed at day 61 during its cooldown and reopened it at day 91 in both branches. The player's row and cash stocks stayed unchanged through these decisions.

**Controller behavior.** The continuation probe used automatic economic advice for country 184, confirmation for the other two domains and opt-in management of 193 foreign countries. This differs from the manual player in the historical comparison. Counts are cumulative. A review without a choice issued no command. A skipped review due to an exhausted burst budget is counted separately.

| Completed day | Reviews per country | Total reviews | Accepted | Rejected | No choice | Skipped at burst limit | Recovery / reopening orders |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 365 | 12–13 | 2,351 | 522 | 0 | 1,829 | 0 | 3 / 2 |
| 396 | 13–14 | 2,551 | 551 | 0 | 2,000 | 0 | 4 / 2 |
| 731 | 22–25 | 4,690 | 918 | 0 | 3,772 | 19 | 26 / 10 |

Every country had another review during days 366–396. The 200 additional reviews yielded 29 accepted orders and 171 decisions to take no action. The live branch advanced in six 100 ms steps per day and the restored branch in one 600 ms step. All 37 tables, controller state, review diagnostics, timing, scheduled reviews, random streams and serialized system state matched after that month. One-day branches from days 1 and 731 also matched. A separate live-conflict import passed at offsets 0, 3 and 30 with 33, 36 and 36 tables respectively. These checks establish continuity and accounting. They do not determine whether each country's policy was optimal.

**Repository verification.** The fast suite passed 155 tests. Full verification passed 3,541 tests, all three import contracts, Ruff, basedpyright and the AST and manifest checks. The command matrix covered rejection and successful replay for each command. Pytest reported 116 pyglet deprecation warnings on Windows.

## Block 11 verification

The [Free Play binding inventory](ui_port_inventory.md#block-11-free-play-changes) lists the affected controls. Reproduce the focused run from the sibling engine root in a fresh PowerShell session with a local installation. The client uses a temporary profile.

```powershell
$env:PYTHONPATH = $PWD.Path
$env:OPENPOWER_NATIVE_FEEDBACK_ONLY = '1'
$env:OPENPOWER_NATIVE_SIZE = '1280x720'
./.venv/Scripts/python.exe ../OpenPower-SP2/tests/native_client_smoke.py
```

| Display | Evidence |
| --- | --- |
| Physical 100%, 1280×720 | The native probe switched the economic advisor to confirmation and back to manual. Both submissions had executed receipts and matching snapshots. |
| Emulated 125%, 1440×900 framebuffer, 1152×720 logical | The same input sequence passed, including design comparison, progress, battle picker close, map centering and command filters. |
| Emulated 150%, 1440×900 framebuffer, 960×600 logical | The same sequence passed. Inspection and camera requests left the principal unchanged and produced no extra server commands. |

For the emulated runs set `OPENPOWER_NATIVE_SIZE=1440x900` and `OPENPOWER_TEST_PIXEL_RATIO` to `1.25` or `1.5`. Emulation uses the real client and input bridge with patched monitor metrics. Physical 125% and 150% displays were unavailable. The 36-panel sweep checks opening and closing. It cannot certify every command and saved state in every panel.

**Movement and restore.** With only `OPENPOWER_NATIVE_MOVEMENT_ONLY=1` enabled, country 2 moved group 7 from region 53 through 50, 73, 55 and 71. The GDP growth overlay reflected 95 changed countries. F3 saved the paused game at minute 11,849 with 1,140 pending minutes. Both the setup picker and F4 restored the clock, country, arrived group, history and growth data. The process exited with `NATIVE PASS`.

**Full workflow.** With `OPENPOWER_NATIVE_FEEDBACK_ONLY` and `OPENPOWER_NATIVE_MOVEMENT_ONLY` unset, `OPENPOWER_NATIVE_SIZE=1280x720` and `POLARS_MAX_THREADS=4`, the native run passed all 216 input actions and the 36-panel sweep. It restored the first session, started a new game as country 2 and checked movement, GDP growth and both restore paths. The F4 load returned to the game after 281.208 seconds from probe start. The final snapshot matched at minute 13,289 with 87 pending minutes. The process exited with `NATIVE PASS`. The thread setting applied only to the test process and its children.

With the host's default thread count, the 300-second watchdog expired twice. At 1440×900 it stopped at the GDP growth menu. At 1280×720 the client had loaded the F4 save and returned to the game at 301.082 seconds, before the probe could verify the final snapshot. These runs did not pass the full gate. The passing run establishes functional coverage under the stated conditions. The impact of thread count has not been isolated.

**Regression coverage.** Tests exercise unrelated and intermediate receipts, duplicate submissions, simultaneous advisor results, retry after rejection, battle status persistence, inventory ownership, signed cost differences, invalid camera positions and the 30-day history boundary. Multiple active contacts and the fourth advisor recommendation use synthetic fixtures.

**Repository verification, 2026-12-26.** `./quality.ps1 -Mode verify` passed 3,524 tests. Ruff, basedpyright, AST and manifest checks passed. All three import contracts held. The command matrix recorded 2,908 acceptances, 2,010 replays, 2,506 rejections and 1,727 JSON cases. Every tracked command had a rejection and a successful replay. The 116 warnings came from pyglet's use of a deprecated ctypes API on Windows.

## Block 10 verification

See [Spec 07](spec/07_roadmap_and_reusability.md#current-status--active-roadmap) for scope. The following isolated local checks supplement the standard command matrix. Run from the SP2 repository with the sibling engine environment.

```powershell
$env:POLARS_MAX_THREADS = '1'
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -q -s tests/production_treaties.py tests/test_treaty_finance.py tests/test_rankings_missile_value.py tests/managed_world.py::test_pending_advisor_confirmation_survives_restore_once tests/managed_world.py::test_managed_advisor_continuation
```

| Capability | Observed result | Evidence boundary |
| --- | --- | --- |
| First settlement | 194 ranks unchanged after one day. Active payer charges after the first budget matched the sum of applicable imported dues within 0.01 per country after subtracting outgoing aid. | Local day-zero world, 114 agreements and 5,017 allocations. |
| Advisor confirmation | The queued economy decision survived a paused restore. Each branch accepted it once and refused the duplicate. System checkpoints, time and all tables matched after six 100 ms steps versus one 600 ms step. | Production session with foreign management disabled. |
| Managed Free Play | Day 1, 365 and 731 branches matched all 29, 37 and 37 tables respectively. The day-365 checkpoint had 193 foreign controllers and seven advisor history records. | Local day-zero world, country 184, automatic economy and confirmation for politics and military. |
| Active mid-campaign import | The session began with an active arena. Branches at offsets 0, 3 and 30 days matched all 33, 36 and 36 tables respectively. | Local October 2002 save. This checks internal continuation across a save boundary. |

Both managed runs saved with 240 minutes pending, loaded paused and continued from the restored branch. At each checkpoint, the next six 100 ms steps on the live branch matched a single 600 ms step after restore. Checks cover time, tables, controller state, grants, advisor data and selected clocks. The long tests compare one day after each checkpoint. They do not compare two complete independent multi-year histories.

### High-speed Free Play probe

Run `tests/free_play_latency.py` from the sibling engine root with the engine on `PYTHONPATH` and `POLARS_MAX_THREADS=4`. Use `--speed 4` and `--speed 5` separately. For the managed sample, supply `--checkpoint` with a detached copy of the managed day-365 slot (minute 525929 plus 240 pending minutes, 193 controllers, automatic economic advisor). The continuation test reuses its temporary branch slot, so retain the day-365 copy before the next checkpoint. Each probe uses its own temporary profile. Repeated speed commands sample the acknowledged IPC path without drawing frames.

All six 22-second probes acknowledged 129 of 129 requests each. For the matched control, disable foreign management with `ManageForeignCountries` while paused and save a separate slot. Verify the same 37 tables, clock, pending minutes and advisor settings after loading the control. Latencies below are milliseconds. Receipt and client columns use the 126 repeated commands, excluding the initial speed and pause changes. The day column includes only ticks that advanced the simulation day. Small samples make the day p95 sensitive to individual slow steps.

| World | Speed | Days | Day median / p95 | Send to server receipt p95 | Receipt to client p95 | Send to client p95 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh, management off | 4 | 9 | 83.54 / 115.05 | 99.43 | 38.25 | 136.00 |
| Fresh, management off | 5 | 36 | 84.68 / 242.93 | 100.06 | 142.97 | 240.32 |
| Day 365, management off | 4 | 9 | 337.15 / 675.20 | 277.87 | 116.52 | 472.35 |
| Day 365, management off | 5 | 36 | 293.38 / 540.00 | 326.24 | 418.71 | 494.03 |
| Day 365, management on | 4 | 8 | 816.20 / 1429.07 | 789.20 | 150.33 | 995.82 |
| Day 365, management on | 5 | 21 | 794.16 / 1356.99 | 1152.68 | 138.47 | 1282.22 |

At speed 5 the day-365 median rose from 293 ms with management off to 794 ms with it on. Both exceed the 100 ms target. The runs share starting tables, but controller decisions change subsequent work and the number of days completed. This comparison does not isolate CPU cost per controller.

The managed speed-5 run recorded 84 extra catch-up steps. Its slowest day took 1,837.53 ms and the longest command-to-client delay was 1,915.10 ms. The server missed the 100 ms budget on both managed runs. A separate five-day diagnostic profile of the same checkpoint placed `SP2MilitarySystem.update` first among simulation systems by cumulative time. During the active mid-campaign test, 61 of 77 usable SP2 stack samples in a short window included `land_routes.shortest_path` under `dispatch_defense`. These diagnostics identify profiling priorities. They cannot assign a fraction of end-to-end latency to any one function.

### Historical fixed charges (FG-4)

The two figures in the retired readiness report (commit `ef7625e`, `docs/playable_slice_readiness.md`, ledger decomposition) compare simulated controller arms. The retained local `cash_attribution_result.json` records these annual ledger totals for the fiscal-only and fiscal-plus-diplomacy endpoints.

| Country ID | Fiscal only | Fiscal plus diplomacy | Difference |
| --- | ---: | ---: | ---: |
| 13 | 281,878,593.91 | 313,708,721.19 | +31,830,127.28 |
| 25 | 67,320,494.76 | 83,044,571.13 | +15,724,076.36 |

The original probe advanced in whole 30-day batches. Its default 730-day request ends at day 750. The output omits the exact input fingerprint, endpoint saves and component breakdown. The historical `pilot.ledger` summed upkeep, security, diplomacy, imports and corruption. At that revision `treaty_save_decoder.py` skipped the cost entries and the simulation did not reprice the imported diplomacy field. Changes in that aggregate cannot be treated as observed treaty fees. Exact component attribution would require matching endpoints or a reproducible historical run with identical inputs and component traces. The current first-settlement check covers a separate question.

### Regression checks

`quality.ps1 -Mode check-fast` passed 155 tests. `quality.ps1 -Mode verify` passed 3,516 tests and all three architecture contracts. All 65 expected operations had a successful replay and a rejection. The 116 warnings came from the pyglet Windows COM adapter using a deprecated ctypes cache. The standard suite excludes the opt-in production treaty and managed continuation checks above.
