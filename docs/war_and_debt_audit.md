# Free Play · Why short wars recur and how debt falls

[Block 16 comparison](free_play_recovery.md) · [Verification matrix](capability_verification_matrix.md#16-fiscal-recovery-relations-and-diplomatic-opportunities)

Two 730-day replays used the same installed start as Block 16 at `93e195b`. In each campaign one government remained manual and issued no orders, with 193 foreign governments under management. US and Ukraine below identify the manual seat. The results describe two histories of one world. They do not establish a general frequency or equivalence with the original game.

This is the pre-17 baseline. [Block 17](conflict_and_repayment.md) changes the decision rules, instruments the same checks on current code and gives the follow-up results.

## Why short wars recur

| Observation | US | Ukraine |
| --- | ---: | ---: |
| Wars declared and settled | 13 | 16 |
| Repeated pairs in the same campaign, either direction | 0 | 0 |
| Ended after 32–33 days | 12 | 12 |
| Of those, initiated by India / Israel | 5 / 7 | 5 / 7 |
| Of those, defender ready and attacker accepted at first eligible review | 12 | 12 |
| Of those, random seed zero | 11 | 12 |

**Why another declaration occurs.** [Conflict review](../modules/sp2/conflict_review.py) remembers former opponents. A settled principal pair needs a dated settlement, observed recovery to at least −60 and renewed hostility below −60 to become eligible again. A different target can still qualify. Help for an ally takes priority, then the lowest relation wins within that priority. In this world an ordinary target also needs a land border or a policy forecast below −40. The force check considers the defender and its allies. The attacker can pass while deeply in debt.

The 90-day [review clock](../modules/sp2/country_management.py) restarts at the review, regardless of the date of peace. The [scheduler](../modules/sp2/systems/sp2_scheduler_system.py) gives each country a turn every 194 × 2 hours here. Six turns take 97 days. Israel declared on days 104, 201, 298, 395, 492, 589 and 686 in both campaigns. India declared on day 104 and on the last four of those dates. China fought India during the intervening period. A typical new declaration therefore came only 64–65 days after peace.

**Why peace comes so quickly.** The [defender starts willing](../modules/sp2/systems/sp2_military.py) and can change position, including after losing territory. The [attacker cannot offer peace](../modules/sp2/war_positions.py) during the first 31 days of autonomous review. Its next eligible turn came at age 31.77 days for India and 32.19 for Israel. Review timestamps refer to scheduled turns. The daily histories first show the settlement after 32 and 33 days respectively. Both sides consented without full occupation in every short case.

The offensive review compares a draw with a score of 50% relative strength, 30% budget coverage and 20% expected stability. Strength counts **all active countries with relations below −60**. It reaches zero when the attacker's force value is at most one fifth of that total. Budget coverage reaches zero at or below half of projected expenses, including interest. A zero factor makes the product used to seed the generator zero, even with positive stability. The current local generator then always returns 0.844422, above every short-war score observed here (0.066–0.210). In 21 of the 24 short cases strength was zero. Two more had zero budget coverage with nonzero strength. The SDK lacks the implementation of GQuick, so this draw is specific to the port.

**Example from the Ukraine replay.** A separate continuation from day 365 reproduced the daily war rows and player balances through day 428. Both declarations occurred on day 395. The two force columns use the same attacker's unit value as numerator.

| Attack | Eligibility route | Against defender and allies at selection | Against all hostile countries at peace review | Revenue / expense | Peace score |
| --- | --- | ---: | ---: | ---: | ---: |
| India → Nepal | Land border | 58.16× | 0.0063× across 20 | 0.820 | 0.141 |
| Israel → Cuba | Aid to an ally | 4.52× | 0.0294× across 146 | 0.666 | 0.168 |

India's first review in the US run illustrates the limit of the seed explanation. It counted seven hostile countries and drew 0.1344 from seed 1, still above 0.0697. In the Ukraine run it counted eight and used seed 0. Conversely, China drew above its score against India on the first review in both histories, but India withheld consent. In the three longer US-initiated wars under foreign management, the US draw fell below its score on the first review. With the observed scores held fixed, an independent uniform draw would still exceed the threshold in about 84–85% of short-war reviews on average (mean of 1 − score, conditional on these cases). Changing the generator alone would leave the low scores, consent rules and declaration cadence in place.

## How repayment works

[The treasury](../modules/sp2/treasury.py) holds one signed balance. Debt is the magnitude of a negative balance. There is no separate principal schedule. At each [budget settlement](../modules/sp2/systems/sp2_budget_system.py) the game applies

```text
annual interest = max(0, −opening balance) × 0.1f
cash change = (annual primary balance − annual interest) × elapsed days / 365
```

The rate is the widened single-precision constant, independent of the central bank slider. With debt of 100, annual primary surpluses of 8 and 12 imply initial net rates of −2 and +2 respectively. Each settlement recalculates interest on the remaining debt. [IMF grants](../modules/sp2/systems/sp2_imf_system.py) and [aid agreements](../modules/sp2/treaty_finance.py) affect recurring flows. Other treasury changes can occur between settlements.

The [fiscal controller](../modules/sp2/pilot.py) uses two consecutive primary losses for a tax response. Eight consecutive primary losses let it include interest in the target. Interest alone cannot trigger the increase. The 40% rate cap, step size, political checks and 180-day minimum tax cooldown constrain recovery. A balanced budget after interest stops additional borrowing from that flow but leaves outstanding principal in place.

## Two years of balances

The replay matched [the retained Block 16 histories](free_play_recovery.md#installed-results) on every day from 0 to 730 for the full war rows, the manual country's balance and the set of indebted countries. Each campaign recorded 45 settlements per country, or 8,730 postings. Every one of the 194 countries is included. Gross debt sums negative balances without offsetting them against other countries' reserves.

| Measure | US | Ukraine |
| --- | ---: | ---: |
| Debtors on days 0 → 365 → 730 | 186 → 187 → 168 | 186 → 187 → 169 |
| Gross debt in trillions, same dates | 5.089 → 8.015 → 9.484 | 5.089 → 7.862 → 8.387 |
| Opening debtors clear at the end | 20 | 19 |
| Opening debtors owing less but still negative | 44 | 39 |
| Opening debtors owing more | 122 | 128 |
| Additional debtors relative to opening | 2 | 2 |
| Countries crossing out of debt at a settlement at least once | 27 | 27 |
| Of those, back in debt by day 730 | 3 | 3 |
| Bankruptcy resolutions | 0 | 0 |

For example, Albania first closed a day with nonnegative cash on day 501 in both histories. Conversely the manual US treasury went from −862.01 billion to −2,027.85 billion. The manual Ukrainian treasury went from −10.30 billion to −61.91 billion. These are passive player histories. Other conditions also differed between campaigns.

**What the outstanding balances mean.** For each settlement, the [analysis](../tests/war_debt_observations.py) reconstructs interest from the opening balance and elapsed days. It adds that cost back to the observed net change to infer primary flow. Changes outside these postings remain a separate residual. The first three rows below partition the day-730 debtors by cumulative flow over all 45 settlements. The other rows describe different time windows and can overlap.

| Among day-730 debtors | US | Ukraine |
| --- | ---: | ---: |
| Cumulative primary deficit | 101 | 107 |
| Cumulative primary balance nonnegative but insufficient for interest | 26 | 23 |
| Cumulative surplus after interest | 41 | 39 |
| Positive net flow on each of the last eight settlements | 77 | 64 |
| Negative net flow on each of the last eight settlements | 70 | 76 |
| Current annual projection covers interest and other spending | 93 | 92 |

At day 365 the cumulative split was 130 / 19 / 38 in both runs. Even refunding all observed interest at day 730 with other cash flows held fixed would clear only four remaining debtors per campaign. That accounting check cannot predict a campaign run at a different interest rate.

Across all governments, the cumulative primary deficit was 2.973 / 1.944 trillion, interest cost 1.549 / 1.488 trillion and net changes outside settlements +0.167 / +0.173 trillion (US / Ukraine). These amounts reconcile the change in signed balances. They include countries with reserves. At day 730, just one foreign government in each campaign with a projected primary deficit was at or above the tax cap. The other 39 / 46 were below it. Each manual country also projected a primary deficit. Another 34 / 29 debtors had a projected interest-only gap, which cannot by itself trigger the tax response.

### Controlled player orders

On separate copies of each day-365 checkpoint, a single budget order changed personal income tax to 40%. A second branch also set each of the ten program ratios to 30% of its previous value. Cash stayed unchanged when the order was accepted. The next settlement on day 372 began with the same balance in all branches. The table reports the change in cash during that settlement, in millions of game currency.

| Manual country | No orders | Tax only | Tax and program cuts | Immediate approval before → after both changes |
| --- | ---: | ---: | ---: | ---: |
| US | −30,431.60 | −20,035.29 | +40,489.31 | 86.0% → 25.0% |
| Ukraine | −1,160.65 | −1,033.74 | +200.03 | 68.2% → 34.0% |

The positive amounts reduced principal automatically. These intentionally severe cuts isolate the sign change and carry a large political cost. This one-cycle check cannot establish that the policy is sustainable.

**Assume Debt.** [Final consent](../modules/sp2/debt_assumption.py) clears recipients' current negative balances and charges the payers proportionally to economic strength. A payer can go into debt. Zero total payer weight produces no cash transfer. In a separate installed test, a request was rejected and a voluntary offer paid 90,001,353,015.29 once. The recipient reached zero, the payer lost exactly that amount within cent tolerance and all other balances stayed unchanged at transfer. Reload and continued play matched all 31 tables on day 16. This branch was separate from the passive histories.

## Bankruptcy

The [scheduled check](../modules/sp2/sovereign_bankruptcy.py) requires `budget_expense_debt`, absent from the installed country table. Normal settlement computes interest directly. The failure test also reads `budget_revenue_trade` where the [decoder](../sp2_importer/country_save_decoder.py) supplies `budget_revenue_exports`. The resolution code expects program suffixes `environment` and `infrastructure` where the imported fields use `environ` and `infra`.

Read-only threshold checks on days 1, 365 and 730 in both histories kept the current player classification and the tenfold burden divisor for other countries. The installed check found no candidates. Substituting computed interest alone flagged Sierra Leone on day 365 in both campaigns. In the US run its adjusted annual burden was 12.02 million against 10.91 million in counted income, omitting 537.34 million in exports. Including exports removed both flags. No country exceeded that combined threshold at the six checkpoints. These comparisons say nothing about intervening turns under a changed rule.

Bankruptcy resets cash, applies substantial penalties and can end a player's game. Synthetic resolution coverage does not establish that the installed trigger works. Keep the [existing activation constraints](technical_debt.md) while verifying the mappings, player classification and atomic side effects.

## Questions carried into Block 17

1. Compare declaration and peace assessments on the same prospective conflict. Measure how many launches immediately predict withdrawal and separate ally support from independent aggression. Evaluate any post-peace cooldown across targets separately from random seeding.
2. Follow principal and net cash by country beyond two years. Separate persistent operating losses, interest-only gaps and positive but slow repayment before changing the fiscal rules. Validate bankruptcy independently.

## Reproduction

The fast check passed 170 tests. The first full run exceeded the day-commit time limit while other workloads ran. After the campaign replays finished, full verification passed 3,641 tests with 116 pyglet deprecation warnings under the unchanged limit. The separate static check and four analysis tests passed after the final observer cleanup.

Run from the SP2 root with the local installation. The observer now checks the Block 17 scoring and threshold inputs. Running it at the current revision measures the new policy. The [opt-in observer](../tests/production_war_debt_audit.py) records daily temporary JSONL, candidate requests before final approval, first and subsequent military reviews, settlements and closing balances. It checks the decision against the reconstructed inputs. The analysis counts a settlement on the first review when the war first appears inactive on the same observation day. The two full traces captured peace and treasury data. The additional candidate fields and player orders were checked on day-365 continuations and the bankruptcy inputs on the six saved checkpoints. Temporary saves and observations stay outside the repository.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_war_debt_audit.py
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_debt.py tests/test_war_debt_observations.py
./quality.ps1 -Mode verify
```
