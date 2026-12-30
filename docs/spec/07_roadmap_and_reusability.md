# Spec 07 — Implementation Roadmap & OpenPower-Base Reusability Audit

## Reusability Audit (Zero Runtime Dependency on OpenPower-Base)
- **Directly reusable in OpenPower Engine (`OpenPower-Core`)**: `Engine`, `GameState`, `WorldSchemaRegistry`, `ModManager`, `CapabilityRegistry`, `SaveWriter`/`DataLoader`, `DeclarativeAIFramework`, `ModifierPipeline`, `StateSnapshotEncoder`/`Decoder`, and `src.shared.ui_sdk`.
- **Adaptable patterns (reimplemented independently in OpenPower-SP2)**: Polars market-clearing kernel, time-step invariant clock (`sp2.simulation.advance`), treaty/relation matrix joins.
- **SP2-specific (independent implementation)**: 27-resource SP2 `RESOURCES` schema, SP2 combat arena & nuclear systems, Firebird BYOD importer (`sp2_importer`), runtime `dialogs.gml` BYOD layout compiler (`sp2_importer/ui_layout_assets.py`).

## Current Status & Active Roadmap

[Blocks 1–9 audit](../port_parity_audit.md) · [Verification matrix](../capability_verification_matrix.md) · [Debt register](../technical_debt.md#fidelity-gaps-and-technical-debt-register)

The [first release](../free_play_readiness.md) targets single-player Free Play through [Block 19](#block-19--economic-growth-and-production-investment). The sections below record each milestone and its checks.

### Block 10 — Multi-year continuation

The goal is a reproducible multi-year single-player Free Play session with measured responsiveness. Use the production session, isolated profiles and local read-only BYOD inputs. Preserve opt-in management and advisors, player authority, scheduler and random streams. Keep scenarios, multiplayer, third-party mods and broad balance changes out of this milestone.

| Block 10 check | Acceptance | Status |
| --- | --- | --- |
| Baseline | Reconcile stale expectations, run the production treaty test through settlement and update the evidence matrix. | Verified. All 194 ranks match and per-payer charges reconcile. |
| Continuation | Exercise foreign management and advisors over multiple years. Compare a checkpoint branch with uninterrupted play across different step partitions. Cover an active mid-campaign save. | Verified at days 1, 365 and 731 and at offsets 0, 3 and 30 of the active import. |
| FG-4 | Reconcile the two historical fixed-charge changes against matched evidence. Identify any missing observations explicitly. | [Totals verified](../capability_verification_matrix.md#historical-fixed-charges-fg-4). Missing historical component traces prevent exact attribution. |
| Responsiveness | Measure speed 4 and 5 day boundaries, command receipt and snapshot delivery separately. Identify peaks and report the scope of the measurements against the 100 ms server target. | [Six runs complete](../capability_verification_matrix.md#high-speed-free-play-probe). Day-365 server steps miss the target even with management off. |
| Final verification | Run check-fast, verify and the opt-in checks above. Document blockers before closing the milestone. | Passed. 155 check-fast tests, 3,516 verify tests and the opt-in checks above. |

### Validation outcome

The Block 10 validation work is complete. High-speed Free Play remains below the responsiveness target. The [day-365 latency measurements](../capability_verification_matrix.md#high-speed-free-play-probe) remain the baseline for the later optimization phase. Historical FG-4 component attribution remains unresolved. No simulation rules were changed in this validation pass.

### Approved sequencing decision

Repowise `32db3777` records the owner's decision to complete and verify 100% of the approved game scope before dedicated performance optimization. Keep measuring performance and checking regressions during feature work. The Block 10 continuity checks (`157a1082`) remain in force.

### Block 11 — Gameplay and UI

The active milestone covers existing single-player workflows. Keep simulation and command authority on the server. Use live snapshots, the module's existing UI bindings and local BYOD data. Performance optimization remains deferred under `32db3777`.

| Work | Acceptance and status |
| --- | --- |
| Partial windows | Free Play shows observed trends. The design catalog compares two selections. The battle window lists the player's contacts when a region is ambiguous. Advisor recommendations are paged. [Bindings](../ui_port_inventory.md#block-11-free-play-changes) |
| Camera and command feedback | Native input centered the territory and home country without switching the inspected country. Advisor changes reached the server and the command log. Regression tests cover pending orders, rejection, retry and foreign receipts. |
| Native workflows | [Verification matrix](../capability_verification_matrix.md#block-11-verification). The 216-action workflow passed at 1280×720 and 100% with four Polars threads. Two default-thread runs exceeded 300 seconds. Focused UI checks passed at 100% and with 125% and 150% monitor emulation. Physical HiDPI acceptance remains open. |
| Regression suite | Verified on 2026-12-26. All 3,524 tests and three import contracts passed. The command matrix covers rejection and successful replay for every tracked command. |

The test host has one 96 DPI display. Repeat the panel and interaction checks on physical 125% and 150% displays before certifying HiDPI. No changes to scenario victory rules, 3D models or animation are included in this UI milestone.

### Block 12 — Simulation quality

The owner approved this milestone for the existing Free Play simulation. Use the [Block 10 continuation](../capability_verification_matrix.md#block-10-verification) and the local campaign captures. Keep the player in control, foreign management opt-in and profiles isolated. Decisions `95c7fdd1`, `8d19649d` and `ca810ee0` govern the comparisons and controller checks. Do not infer purchases, policy changes or random events from a closing balance.

| Work | Acceptance and status |
| --- | --- |
| Treasury and diplomatic evidence | [Compared eight captures](../history/treasury_and_diplomacy.md#block-12-campaign-comparison) with manual country 184 and management off and on. Matched 194 countries, 18,721 pairs and 21 simulated US budget postings per run. The ledger reconciles simulated cash movements. Differences from the original observations remain open. |
| Fiscal comparison safeguards | Corrected non-finite tax handling and validated all four trial arms before classification. Regression cases passed for invalid numbers, insolvency and invalid thresholds. |
| Controller decisions and continuity | All 193 administrations reviewed their budgets in the 31-day branch from day 365. The restored and uninterrupted simulations matched across unequal step partitions. Service cooldown and reopening passed in a separate controlled case. |
| Verification | [Block 12 checks](../capability_verification_matrix.md#block-12-verification) passed through day 731 and for the active campaign import. Fast and full suites passed 155 and 3,541 tests. See FG-1 through FG-3 and FG-6 in the [debt register](../technical_debt.md#fidelity-gaps-and-technical-debt-register). |

### Block 13 — Presentation and localization

The owner approved this milestone for the native Free Play client. Preserve picking, order IDs, saves and server authority. The module supplies the clock and display labels. Core exposes optional presentation preferences, legend translation and a globe clock. The [native checks and test matrix](../capability_verification_matrix.md#block-13-verification) cover the following work.

| Work | Acceptance and evidence |
| --- | --- |
| Globe | Political and geographic modes follow the current game time for lighting and cloud cover. The clock stops on pause. Statistical overlays and Reduce motion disable both effects. |
| Battle | The tactical strip interpolates confirmed formation positions. Tests cover changed order, interrupted movement, new combatants, arena switches and disabled motion. The native live battle passed through withdrawal and settlement. Motion smoothness remains a visual check. |
| Localization | The HUD, thematic menu and legend, Objectives and selected service controls use the committed UI language. Geographic names have a separate preference. Decision `398de6a6` excludes Russian localization. The native probe switches six languages, reloads the saved choices and checks that presentation changes issue no orders. |
| Coverage boundary | The 18 headless language and layout combinations passed. Translation is partial and physical HiDPI remains unverified. The [inventory](../ui_port_inventory.md#block-13-presentation) records the remaining visual gaps. |

### Current priority — Single-player Free Play

On 2026-12-26 the owner accepted the current effects as sufficient and put further localization on hold under decision `662b8be9`. Keep the existing languages and effects. Use English for upcoming gameplay work and verification. Translation and visual follow-ups are deferred. Focus on the player's experience of starting, managing and continuing a normal Free Play session in the native client. Keep the outstanding gameplay and simulation gaps in the parity audit and debt register in scope for the functional review.

### Block 14 — Playable Free Play

The owner approved 14.1 and 14.2 under decision `69804ff0`. Use English and verify normal player paths through commands, snapshots and UI telemetry. Keep existing simulation policy and opt-in autonomy. The owner then authorized 14.3 under decision `02932286` and 14.4 under `1ca1949d`. Decision `ef53c2f8` covers the 14.5 gameplay audit.

| Milestone | Tasks | Verified outcome |
| --- | --- | --- |
| 14.1 Native start | Select an active country, choose foreign management, start paused and expose the existing paused management command. | Passed. [Native startup and restore](../capability_verification_matrix.md#141-native-free-play-setup) preserved exclusive authority, all 193 foreign grants, manual advisers and review history for Ukraine. All 194 countries passed the session selection sweep. |
| 14.2 Player access audit | Inventory player commands and in-game controls. Classify missing paths, inactive controls and verification gaps. | Audit complete at the [documented scope](../capability_verification_matrix.md#142-player-access-audit). At the 14.2 baseline, 61 commands had UI paths, four lacked a located control and five were rejected by the interactive adapter. The [control report](../free_play_control_audit.md) records the limits of initial-state probes. |
| 14.3 Military and treaty controls | Bind missing orders, keep authority checks and separate AI and compatibility operations. | [Verification](../capability_verification_matrix.md#143-military-and-treaty-controls) covers seven new player paths. The remaining two tags are reserved for AI and abstract scenarios. |
| 14.4 Installed Free Play scenarios | Start three managed worlds. Check economic decisions, diplomatic replies, conflict resolution, longer development and save continuity across time steps. | Passed [three installed-world scenarios](../capability_verification_matrix.md#144-installed-free-play-scenarios). Ukraine completed 365 days, the US 30 and Turkey 25. All 11 checkpoint continuations matched. |
| 14.5 Gameplay audit | Observe two years without player orders. Count strategic actions, crises and player opportunities. Verify decisions on separate branches. | [Audit and priorities](../free_play_gameplay_audit.md). The response tests cover cooperation, intervention and aid. |

### Block 15 — Strategic Free Play

Decision `f4dd77e7` continues the [14.5 baseline](../free_play_gameplay_audit.md). Preserve opt-in autonomy, manual player control, English UI and deterministic saves. Localization, effects and optimization remain out of scope.

| Stage | Work | Acceptance |
| --- | --- | --- |
| 15.1 | Review sanction saturation, target selection, exits and regional cooperation | Distant hostility, borders, consent and relief tested |
| 15.2 | Connect peace to occupation and repeat attacks to postwar relations | Check settlement timing, renewed hostility, history eviction and player authority |
| 15.3 | Distinguish persistent peacetime deficits from temporary losses | Exercise cut priorities, urgent defense and recovery |
| 15.4 | Surface invitations and restrictions affecting the player | Verify privacy, details and removal after relief |
| 15.5 | Replay two years as the US and Ukraine | Compare diplomacy, wars and budgets, verify saves and decision branches |

15.1–15.5 implemented and checked. See [rules, measured outcomes and remaining issues](../strategic_free_play.md). Both installed campaigns reached day 730 with matching reloads. The remaining gameplay questions concern long gaps between offers, relationship decline, clustered peace dates and persistent debt.

### Block 16 — Fiscal recovery, relations and diplomatic opportunities

Decision `01e782ea` addresses the [Block 15 findings](../strategic_free_play.md). Preserve manual player control, optional foreign management, existing fiscal safeguards, the English interface and deterministic saves. Keep localization, effects and optimization outside this work.

| Stage | Work | Acceptance |
| --- | --- | --- |
| 16.1 | Separate primary losses, interest and accumulated debt. Check projected receipts against the actual tax step. | Exercise capped adjustments, political and financial guards, short losses and prolonged deficits. |
| 16.2 | Attribute bilateral losses to simulation events. Check declaration reactions and coalition formation. | Preserve legitimate bilateral hostility, prevent duplicated reactions and verify autonomous decisions under incomplete evidence. |
| 16.3 | Give the player more actionable diplomatic choices between foreign invitations. | Verify public eligibility, cost, privacy, manual acceptance, disappearance after entry and restored saves. |
| Verification | Repeat both installed two-year campaigns and compare with Block 15. | Check deterministic continuation, economic signals, relationships, player decisions and the complete test suite. |

16.1–16.3 implemented and verified. The [two-year comparison](../free_play_recovery.md) records mixed effects. Public entry choices are now visible. Debt prevalence and direct invitations changed little, and extreme hostility increased in the US history while falling in the Ukraine history.

### Block 17 — Conflict assessment, repayment and sovereign failure

Approved under Decision `8c7895db` following the [two-year investigation](../war_and_debt_audit.md). Preserve optional foreign management, manual player authority, bilateral peace consent and reproducible saves. Keep localization, effects, optimization and balance targets outside this block.

| Stage | Work | Acceptance |
| --- | --- | --- |
| 17.1 | Align voluntary launch and peace assessments. Give participants recovery time after peace. | Compare actual coalitions, unrelated hostility, independent deterministic draws, changed targets, consent and the recovery boundary. |
| 17.2 | Plan a sustainable surplus for retiring principal in managed budgets. | Check sustained shortfalls, transient losses, bounded action steps, service and political guards, and actual net postings. |
| 17.3 | Reconcile failure inputs and resolve bankruptcy atomically under Decision `0e761865`. | Verify active AI and player thresholds, occupied production, rollback, cross-table consequences, pause and installed reload. |
| Verification | Replay both installed histories through day 730. | Compare wars and treasury outcomes with Block 16, verify continuations and run the full quality suite. |

17.1–17.3 implemented and verified. The [two-year results and tests](../conflict_and_repayment.md) show two 32–33 day wars per campaign, down from twelve. Debt remained widespread. The Ukraine replay reproduced an AI bankruptcy on day 586 and matched the continued campaign through day 730. Full verification passed 3,671 tests. Original executable parity for bankruptcy remains open.

### Block 18 — Managed economic recovery

Approved under Decision `9d79a40e` after the [primary budget audit](../primary_budget_audit.md). Preserve optional foreign administration, manual player control, protected services, deterministic saves and actual settlement accounting. No localization, effects, optimization or tuning to a desired debt total.

| Stage | Work | Acceptance |
| --- | --- | --- |
| 18.1 | Check program costs, resource demand, trade receipts and tax refresh against local SDK and installed saves. | Separate measured behavior from inferred formulas and quantify discrepancies before changing policy. |
| 18.2 | Coordinate production, trade, taxes and spending over sustained deficits and recovery. | Test bounded decisions, service safeguards, real budget effects, missing data, manual authority, cooldowns and recovery. |
| 18.3 | Run managed Free Play for five years with the US and Ukraine as manual seats. | Compare debt, failures, services and economic growth. Verify save continuity, replay and the full quality suite. |

All three stages completed. [Reference checks](../economic_recovery.md#181-reference-checks) used eight installed saves and the SDK. The missing program cost getters still limit fidelity claims. [Five-year runs](../economic_recovery.md#five-year-outcomes) verified 21,728 postings and six save boundaries per seat. Both reopened the two initial service gaps without a new closure. Full verification passed 3,685 tests.

The [comparison with Block 17](../economic_recovery.md#comparison-with-block-17) shows lower total debt alongside more debtors, lower GDP and weak funding in some countries. The effect of individual policy changes on growth remains open. No spending floor or growth target was adopted.

### Block 19 — Economic growth and production investment

Approved under Decision `9a067768` following the [five-year comparison](../economic_recovery.md#comparison-with-block-17). Keep manual control, opt-in foreign management, paid production orders, basic service safeguards and deterministic saves. Exclude combat changes, localization, effects, optimization and tuning to a GDP target.

| Stage | Work | Acceptance |
| --- | --- | --- |
| 19.1 | Trace the GDP and trade gaps, especially India and the US. | Reconcile production, territorial control and trade. Separate investment effects from other causes with a matched replay. |
| 19.2 | Rank affordable expansion by demand, actual fills and estimated payback. | Check public and private flows, taxes, investment size, incomplete evidence, authority and payment. |
| 19.3 | Run both manual seats for five years. | Compare GDP, receipts, debt, service funding and bankruptcies against Block 18. Verify save continuity and the quality suite. |

All three stages completed. [The investigation and matched replay](../economic_growth.md#191-where-gdp-diverged) separated territorial control and market effects from sector selection. The investment checks cover both public and private returns. [Five-year verification](../economic_growth.md#193-five-year-campaigns) reconciled 43,456 fiscal postings, 4,110 paid expansions and 12 save boundaries. All 331 daily records repeated after the US memory interruption agreed. Full verification passed 3,706 tests.

Compared with Block 18, world GDP rose by 0.90% and 0.58% and trade receipts by 23.73% and 17.83%. The number of countries under 1% on a basic service remained 16 and 20. Managed debt moved in opposite directions across the two campaigns. Realized project payback, concentration of returns and the economic consequences of military control after peace remain open for further study.

### Optimization after functional completion

Start this phase once every feature in the approved game scope passes its end-to-end acceptance checks. Closing Free Play or finishing Blocks 11–13 alone does not certify that condition. Reprofile the complete game against the Block 10 baseline, including day-365 server cost and repeated route searches. Retain the 100 ms server target and verify equivalent state across step partitions and restore.
