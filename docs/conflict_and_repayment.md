# Free Play · Conflict assessment, repayment and sovereign failure

[Approved Block 17](spec/07_roadmap_and_reusability.md#block-17--conflict-assessment-repayment-and-sovereign-failure) · [Block 16 investigation](war_and_debt_audit.md) · Decision `8c7895db`

## Two-year comparison

Both histories started from the same installed opening as the [baseline](war_and_debt_audit.md). The manual country issued no orders. All 193 foreign governments had explicit management enabled. No coefficient was fitted to the observed totals. There are two histories of one starting world, so differences do not isolate the effects of each policy.

| Measure by day 730 | 16 US | 17 US | 16 Ukraine | 17 Ukraine |
| --- | ---: | ---: | ---: | ---: |
| Wars declared | 13 | 4 | 16 | 7 |
| Still active | 0 | 1 | 0 | 1 |
| Settled after 32–33 days | 12 | 2 | 12 | 2 |
| Debtors, out of 194 | 168 | 168 | 169 | 170 |
| Opening debtors clear at end | 20 | 20 | 19 | 18 |
| Opening debtors owing less but still negative | 44 | 43 | 39 | 45 |
| Debtors with eight consecutive net gains at end | 77 | 81 | 64 | 67 |
| Gross debt in trillions | 9.484 | 9.481 | 8.387 | 8.337 |
| Bankruptcy resolutions | 0 | 0 | 0 | 1 |

**What changed.** Fewer new wars and fewer first-review settlements occurred in both runs. Short wars remain possible. The number of debtors barely changed. More debtors had a recent run of positive settlements, but total debt grew from 5.089 trillion in both campaigns. The Ukraine history includes a bankruptcy reset. The [country breakdown](#173-sovereign-bankruptcy) separates it from other movements.

## 17.1 Conflict assessment and recovery

[Autonomous declarations](../modules/sp2/conflict_review.py) now compare the committed offensive coalition with the defender and its allies. Once the existing prerequisites and individual consent checks pass, a sponsor with modeled finances also needs at least 0.5 on the [continuation score](../modules/sp2/war_positions.py). A lower score would make withdrawal more likely than continued engagement under the modeled draw. The policy retains the 50/30/20 strength, budget and stability weights. At peace review only the two actual sides enter the strength comparison. The private draw uses scheduled minute, war ID and actor, independent of the score. The SDK's GQuick implementation remains unavailable.

[Settlement](../modules/sp2/systems/sp2_military.py) retains the effective peace minute on the war row. Each participant must wait at least a full 90-day diplomatic interval before a new autonomous offensive, including co-initiation against a different target. The timer survives news eviction for new settlements. Older saves can supply a dated news entry. If both sources are absent, the elapsed time cannot be reconstructed. Prior opponents must also recover relations and subsequently become hostile again. The player can still act manually and defenders may respond immediately.

India first declared on day 201 in both histories. Its next attack on Nepal began on day 427, 194 days after the first peace. It settled after 33 days in the US run and 49 days in the Ukraine run. No offensive participant broke the recovery interval. All ten observed offensive draws in the US campaign and all 32 in the Ukraine campaign had distinct, nonzero seeds within their respective runs.

The [installed declaration test](../tests/production_conflict.py) checked the player as a defender, the manual withdrawal of peace consent and 36 matching tables across different step sizes. Of 386 isolated boundary cases for the 193 foreign countries, 55 produced a declaration. The [installed peace test](../tests/production_peace.py) also exercised occupation, restored territorial control, the 31-day lower bound and reload.

## 17.2 Principal repayment

The [fiscal pilot](../modules/sp2/pilot.py) uses the last eight settlements to distinguish a persistent shortfall from a temporary loss. It compares each annualized net change with annual interest on the opening debt. If all eight began in debt and fell below that pace, the pilot can seek a net annual surplus equal to the cost of servicing the current debt, approximately 10% of remaining principal. As debt falls, the target falls. No money is posted by the planner. The separate two-loss primary response remains available.

The target still competes with other budget decisions. The 40% tax cap, actual receipt improvement, minimum step, political checks, spending and reserve safeguards and 180-day minimum tax wait remain in force. [Tests](../tests/test_fiscal_response.py) distinguish interest-only losses, positive but slow repayment, invalid observations, sufficient recovery, manual control and delayed cash settlement.

Each trace contains 8,730 postings (45 per country). The table partitions countries still in debt on day 730 by their cumulative settlement results. A positive flow can leave outstanding debt when the opening balance was deeply negative or spending occurred outside the budget cycle.

| Day-730 debtors by cumulative result | 16 US | 17 US | 16 Ukraine | 17 Ukraine |
| --- | ---: | ---: | ---: | ---: |
| Primary deficit | 101 | 103 | 107 | 106 |
| Primary balance nonnegative but below interest | 26 | 23 | 23 | 21 |
| Break-even or better after interest | 41 | 42 | 39 | 43 |

Even if all paid interest were returned on day 730 with other flows fixed, only three US-history debtors and six Ukraine-history debtors would clear their balances. Most outstanding debtors had a primary deficit over the two years.

Separate day-365 copies received either a 40% personal tax order or the same tax order plus a reduction of all ten program ratios to 30% of their prior values. This deliberately severe stress case checks the direction of cash movement. It carries a large approval penalty. The first subsequent posting on day 372 changed balances by the following amounts, in millions. Higher tax alone still left both governments borrowing.

| Manual government | No order | Tax only | Tax and cuts |
| --- | ---: | ---: | ---: |
| US | −30,437.17 | −20,047.62 | +40,477.03 |
| Ukraine | −1,162.46 | −1,035.34 | +198.37 |

## 17.3 Sovereign bankruptcy

The [scheduled failure check](../modules/sp2/sovereign_bankruptcy.py) now uses treasury interest and export receipts under the installed schema. It counts politically owned output even when occupied. Only an active, registered foreign pilot with a valid grant receives the tenfold AI tolerance. Unmanaged countries and the player face the ordinary threshold. Missing fiscal observations cannot authorize a reset. Without exports the day-365 comparison would flag Sierra Leone in the Ukraine history. Including exports avoids that false positive.

An atomic settlement removes eligible unit stacks other than design 1, clears owned cells, scales regional production, withdraws aid donor memberships, clears orders involving the bankrupt country and resets fiscal parameters and treasury. Units unavailable during deployment or combat retain their missiles. Injected errors roll back tables and globals. [Controlled installed tests](../tests/production_bankruptcy.py) used severe negative balances on separate player and foreign branches and advanced to the real scheduled turn. Only the player's failure produced economic game over. Restoring each post-failure save reproduced all tables.

**Unforced failure.** On day 586 of the Ukraine campaign, the Democratic Republic of the Congo (country 47) crossed the threshold. Its adjusted annual burden of 300.50 million exceeded 284.19 million in eligible revenues. Treasury moved from −30.050 billion to zero, with 20 unit stacks, four sale listings and nine covert cells removed. The player remained in control of Ukraine. By day 730 the same foreign treasury was back in debt by 1.533 billion.

World debt in that run ended 49.669 billion below Block 16. The difference for country 47 alone was 30.382 billion (31.916 billion owed in Block 16). All other countries together accounted for 19.287 billion. This compares ending balances. The actual write-off was the day-586 amount, and other fiscal, military and trade decisions changed as well.

SDK-reference limits remain. The registered foreign pilot is the port's active AI equivalent. The port reprices stored tax receipts immediately and follows its own treaty membership conventions. Independent executable equivalence of timing, AI identity and every treaty deletion rule has not been established.

## Verification

The [observer](../tests/production_war_debt_audit.py) compared uninterrupted play with a partial-day save and differently partitioned continuation. Both campaigns matched 29 tables on day 1 and 37 on days 365 and 730, plus selected globals. After the final tax-receipt and bankruptcy changes, the Ukraine replay was repeated from the day-365 save through day 730. That continuation supplies the figures above. An additional reload on day 585 matched all daily balances and war rows through day 730. Splitting the day across a save reproduced all 37 tables and all globals at bankruptcy (55 keys) and at the end (56 keys).

[Flow analysis](../tests/war_debt_observations.py) separates settlement interest from primary flows and other treasury changes. The sum of the latter two less interest reconciled the signed treasury change to within ten cents per world.

The fast suite passed 170 tests and the static checks passed. The first full run under concurrent campaign load measured 104.20 ms/day against the 100 ms limit. The final full run passed 3,671 tests with the same limit, with 116 pyglet deprecation warnings. Every audited command had both a rejection and a successful replay.

Run from the SP2 root with a local installation and the sibling Core environment.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_conflict.py tests/production_peace.py tests/production_bankruptcy.py
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_war_debt_audit.py
./quality.ps1 -Mode check-fast
./quality.ps1 -Mode check
./quality.ps1 -Mode verify
```
