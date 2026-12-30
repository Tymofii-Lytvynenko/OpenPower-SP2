# Strategic Free Play · Block 15

[Decision and roadmap](spec/07_roadmap_and_reusability.md#block-15--strategic-free-play) · [14.5 baseline](free_play_gameplay_audit.md)

## What changed

These are OpenPower policy choices for managed Free Play. Existing permission checks and the normal command handlers still govern execution.

- **15.1 Diplomacy.** The US baseline had 1, 88 and 524 country pairs at or below −80 in the opening, first-year and second-year checkpoint saves. Disapproval alone allowed remote governments to fill both sanction slots. [Initiatives](../modules/sp2/treaty_initiatives.py) now require a shared land border or a gap of at most five places in the relevant ranking. Economic sanctions use economic rank and relations below −40. Arms sanctions use military rank and relations at or below −80. The existing caps and exclusions for current opponents remain. A foreign issuer can leave after relations with every active target reach zero or higher, with no war or pending invitations. A border can also qualify a common market partner across a larger rank gap. Consent, fees and relationship checks still apply. No quota guarantees a proposal.
- **15.2 War and peace.** [War positions](../modules/sp2/war_positions.py) recognize full military control of the primary defender’s remaining territory by the attacking coalition. A scheduled attacker with sufficient evidence can seek peace after the existing 31-day delay. The defender still decides separately. [Conflict reviews](../modules/sp2/conflict_review.py) distinguish the immediate postwar penalty from renewed hostility. Former principals must have a dated settlement, a later review at −60 or better and a subsequent drop below −60. Normal eligibility checks still apply. Recovery evidence follows the latest war ID in the save even after news expires. Missing settlement evidence keeps a repeat attack blocked.
- **15.3 Budgets.** The [fiscal controller](../modules/sp2/pilot.py) checks for eight consecutive valid primary losses after accounting for debt interest, negative cash and a projected deficit. In ordinary peacetime cuts, [program planning](../modules/sp2/budget_review.py) then considers other programs before health, education, infrastructure and telecom. The annual step sizes, urgent and wartime priorities and recovery checks remain in force. A return to positive cash alone cannot authorize recurring spending.
- **15.4 Player feedback.** [Mail and News](../modules/sp2/service_records.py) show active parties and the player’s role in aid invitations. Each current embargo against the player lists its issuers and opens its treaty in Mail. Viewing is local. A changed issuer list creates a fresh notice. The restriction disappears after relief. Mail lists these items first. News reserves space within the existing category limits and keeps dated reports in chronological order.

## Reproduction

Run from the SP2 repository with an installed world.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_gameplay_audit.py
./quality.ps1 -Mode verify
```

The [observer](../tests/production_gameplay_audit.py) samples days 0 through 730 without player orders. Each campaign leaves 193 foreign governments managed. At days 1, 365 and 730 it saves 240 minutes into the daily tick, finishes the day in one step and compares the reloaded branch in five smaller steps. Every table and selected globals, including conflict recovery, must agree. Additional player decisions use separate saves.

The [counter](../tests/gameplay_observations.py) measures newly observed treaty IDs including offers, distinct active issuer–target pairs at the end, and repeat wars between the same principals in either direction. A country returning to nonnegative cash at least once can relapse. Cash counts include the player. Daily sampling can miss within-day reversals. Both campaigns use the same installed starting world. Changing the manual country changes which governments act autonomously, so these are separate histories.

## 15.5 Results

Both campaigns completed all 730 days. Each compared 29 tables on day 1 and 37 at both annual checkpoints. The run used staged verification. The final notice and response checks reopened the saved branches after the main observations. The policy refactor for static typing was covered by focused tests and the checkpoint loads. The historical column comes from 14.5. Dashes indicate metrics unavailable for that run.

| Measure | 14.5 US | 15 US | 15 Ukraine |
| --- | ---: | ---: | ---: |
| Active economic embargo pairs at year one | 166 | 27 | 29 |
| Active arms embargo pairs at year one | 84 | 16 | 19 |
| Active economic embargo pairs at year two | 385 | 43 | 129 |
| Active arms embargo pairs at year two | 384 | 22 | 83 |
| Foreign issuers at both caps | 192 | 2 | 19 |
| New embargo IDs / all new treaty IDs | 409 / 428 | 41 / 67 | 141 / 159 |
| Invitations to the player | 3 | 4 | 1 |
| Longest gap without a new invitation, days | 279 | 269 | 369 |
| Distinct wars / settled | 18 / 17 | 10 / 9 | 34 / 32 |
| Settled in 32 or 33 days | 16 | 8 | 29 |
| Days with active wars | 390 | 507 | 479 |
| Territorial control changes | 8 | 9 | 40 |
| Regional events / elections | 24 / 44 | 24 / 44 | 24 / 44 |
| Fiscal reviews / accepted orders | 4,684 / 914 | 4,683 / 880 | 4,685 / 882 |
| Countries with negative cash at year one | — | 187 | 187 |
| Countries with negative cash at year two | — | 168 | 170 |
| Returned to nonnegative cash at least once / still there at end | — | 27 / 25 | 26 / 23 |
| Program cuts / funding / reopenings | — | 264 / 17 / 10 | 272 / 17 / 7 |

**Player opportunities.** The US received human development cooperation from Kuwait on day 1, aid from Taiwan on day 181, economic partnership from Luxembourg on day 451 and a Canadian common market invitation on day 541. Ukraine received one offer of aid on day 361. Neither human country entered a war automatically.

- The US acceptance and refusal branches produced different development bonuses for Kuwait. A separate intervention joined the defense in war 1.
- Accepting the aid offer at the first annual checkpoint left cash unchanged immediately and added about 33.34 million relative to leaving it pending for 30 days.
- Opening the Canadian proposal from Mail and accepting it at the second annual checkpoint left both countries active in treaty 165. All three arms embargoes against the US appeared in both Mail and News. Ukraine had no active sanctions against it at either annual check.

**Remaining issues.** Sanctions saturation fell, but embargoes still account for 141 of 159 new IDs in the Ukraine run. Relations at or below −80 reached 182 pairs in the US run and 951 in the Ukraine run at the second annual checkpoint. Inspect the underlying sources of relationship changes and barriers to affordable agreements before adjusting more thresholds. Neither campaign produced a repeat war between the same principals. The recovery path and occupation rule have controlled regression coverage. The clustering near the peace delay persists. Eight-loss histories fell from 84 to 39 in the US run and 91 to 48 in the Ukraine run between annual checkpoints. These signals alone cannot establish the effect of changing fiscal priorities. Most governments remain in debt and 128 withdrawal receipts filled the retained response history for both players by year two.
