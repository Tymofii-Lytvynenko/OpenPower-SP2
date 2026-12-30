# Free Play · Why primary deficits persist

This investigation uses [Block 17](conflict_and_repayment.md) at `c550fc6`. It changes no policy. A primary balance measures recurring receipts less non-interest expenses at a budget settlement. A deficit increases borrowing even before interest. Debt, outstanding debt service and off-cycle treasury changes are separate measures.

**Main finding.** Most governments in the persistent group started with program bills above all receipts. Annual cuts narrowed the gap but rarely covered it in one review. Among the governments that recovered their primary balance, growth in trade receipts made the largest difference in the closing budget checks.

## Timing matters

| Governments | US seat | Ukraine seat |
| --- | ---: | ---: |
| Primary deficit at the first posting | 162 | 162 |
| Cumulative primary deficit over all 45 postings | 103 | 106 |
| Of those, managed foreign countries | 102 | 105 |
| Managed subset with eight consecutive primary deficits at the end | 32 | 38 |
| Managed subset with eight consecutive primary surpluses at the end | 43 | 40 |
| Managed subset with mixed results at the end | 27 | 27 |
| All governments in primary deficit at the final posting | 40 | 46 |

The three eight-posting subsets partition the foreign countries with a cumulative primary deficit. Across that group the two-year shortfall totaled 2,465.93 billion and 2,438.71 billion respectively. The persistent subset accounted for 63.8% and 65.6%. Of those 32 and 38 governments, 31 and 37 ran a primary deficit every time. The two passive player governments were excluded from these groups. They contributed separate primary deficits of 929.10 billion (US) and 45.34 billion (Ukraine).

## What the budget pays for

The [settlement](../modules/sp2/systems/sp2_budget_system.py) uses personal taxes, trade revenue, IMF and aid receipts, and tourism. Non-program costs include imports, unit upkeep, diplomacy, security and a corruption charge on current receipts. The remaining ten lines use [program funding](../modules/sp2/funding.py). The [income tax base](../modules/sp2/treasury.py) is GDP times human development divided by four. The program base is 15% of effective resource demand, allocated by category weights, with an inflation multiplier above 2% and a surcharge on each slider above 50%.

The bases can diverge. [Regional demand](../modules/sp2/resource_demand.py) depends on population, poverty and human development, while [GDP](../modules/sp2/systems/sp2_country_economy_system.py) depends on production and economic activity. A country can spend heavily on services relative to its available tax base. The [specification](spec/03_economy_and_budget.md#discretionary-program-funding-basis) records the evidence limits on applying the research cost basis to the other categories.

## Why the gap persisted

The amounts below are annual rates in billions at the first and last settlements. Each pair follows the same countries throughout. The last settlement was on day 728. Country counts at the end of the run use day 730.

| Persistent subset | US day 16 | US day 728 | Ukraine day 16 | Ukraine day 728 |
| --- | ---: | ---: | ---: | ---: |
| Receipts | 622.40 | 907.03 | 625.98 | 912.27 |
| Ten programs | 1,885.10 | 1,278.17 | 1,895.71 | 1,288.67 |
| Other primary expenses | 76.84 | 88.51 | 77.78 | 88.02 |
| Primary balance | −1,339.55 | −459.65 | −1,347.52 | −464.43 |
| Median program costs / receipts | 2.43× | 1.13× | 2.50× | 1.06× |
| Countries where programs alone exceed receipts | 31 | 22 | 37 | 23 |
| Countries where other costs alone exceed receipts | 2 | 1 | 2 | 2 |
| Still negative with personal tax raised to 40% | 32 | 27 | 38 | 32 |
| Still negative with the high-funding premium removed | 32 | 31 | 38 | 34 |
| Still negative with both adjustments | 32 | 25 | 38 | 30 |

The dominant pressure in this group was the cost of funding the existing programs relative to receipts. Their annual program costs fell by about 607 billion and receipts grew by about 285–286 billion. The remaining gaps were concentrated in a few countries. China alone accounted for 913.84 and 927.41 billion of cumulative primary deficits. North Korea in both histories and Cuba in the Ukraine history still spent more than all their receipts even before programs on day 728.

The 40% check raises a lower personal rate to the pilot's ceiling and updates the corruption expense. At the last posting zero of these governments in the US run and one in the Ukraine run were already at the ceiling. The premium check keeps slider levels while removing the extra charge above 50%. These are accounting tests with other inputs held fixed. They do not simulate future trade, approval or the consequences for basic services.

## What management actually did

The [fiscal pilot](../modules/sp2/pilot.py) can respond to consecutive losses before the [full program review](../modules/sp2/budget_review.py). Tax increases are bounded by the size of a step, a minimum wait of 180 days and competing domestic priorities. The annual review changes each eligible program once, normally by 5.5–10 percentage points when cutting. The exceptional halving rule requires annual interest alone to exceed total receipts.

| Reviews of the persistent subset over two years | US | Ukraine |
| --- | ---: | ---: |
| Evaluated decisions | 775 | 921 |
| Accepted income tax increases | 108 | 128 |
| Increase blocked during the wait | 518 | 616 |
| Increase below the utility threshold | 107 | 122 |
| Preliminary tax choice displaced by a program plan | 8 | 10 |
| Accepted packages of cuts | 64 | 76 |
| Of those, projected primary balance still negative immediately after the planned changes | 63 | 75 |

Each review can consider a tax change and a program package. These counts therefore overlap. The pilot's projected impact includes lost tourism receipts. A government can respond several times yet remain far from covering ordinary expenses. Waiting periods mattered, but the ceiling check shows why more frequent tax increases alone would be inadequate.

### Would another spending review be enough?

A read-only day-730 check called the current ranked planner once more for every peaceful member still in debt and showing a primary deficit. It kept program wait periods, tourism effects and priorities. One country in the Ukraine campaign was at war and excluded. The closing projection includes updates after day 728. No commands were sent.

| Extra review | US, protected | US, ordinary | Ukraine, protected | Ukraine, ordinary |
| --- | ---: | ---: | ---: | ---: |
| Countries considered | 32 | 32 | 37 | 37 |
| Plans with changes | 26 | 26 | 29 | 29 |
| Projected annual savings in billions | 129.22 | 269.40 | 132.79 | 276.05 |
| Primary deficit closed | 5 | 11 | 3 | 14 |
| Balance covers interest as well | 0 | 0 | 0 | 0 |
| At least one basic program newly reduced to zero | 0 | 10 | 0 | 8 |

The protected calculation prevents extra cuts to health, education, infrastructure and telecom. The ordinary calculation uses the existing annual rules, which prioritize those services but can still cut them. Automatically repeating the annual policy carries a service risk and would leave every government in these groups borrowing after interest. No later behavioral or market reaction is included.

## How some countries recovered

The budget field named `budget_revenue_exports` is [trade revenue](../modules/sp2/systems/sp2_market_system.py). For legal public sectors it includes a quarter of export sales. For private sectors it includes taxes on **both** gross imports and exports. It cannot be read as physical export volume. Annual trade receipts rose from 348.89 to 1,029.68 billion for the 43 recovering governments in the US history and from 364.39 to 1,129.48 billion for the 40 in the Ukraine history. Trade receipts rose for every member of these two groups. Only 28 in each group covered interest as well at the last posting.

| Replace one day-728 input by its day-16 value | Recovering governments back in primary deficit, US | Ukraine |
| --- | ---: | ---: |
| Trade revenue, with the corresponding corruption adjustment | 39 of 43 | 36 of 40 |
| Total program expense | 26 of 43 | 28 of 40 |
| Personal tax rate on the closing tax base, with the corresponding corruption adjustment | 1 of 43 | 3 of 40 |

Each row starts from the observed closing budget. The affected countries can overlap across rows. This sensitivity check cannot tell us what market prices, production or trade orders would have been under another policy.

### Two large economies

| Annual amounts in billions | China day 16 | China day 728, US / Ukraine | Japan day 16 | Japan day 728, US / Ukraine |
| --- | ---: | ---: | ---: | ---: |
| Demand / GDP | 2.84× | 2.62× / 2.65× | 1.05× | 1.06× / 1.06× |
| Program costs | 883.79 | 537.86 / 543.72 | 506.44 | 432.39 / 432.39 |
| Trade revenue | 12.53 | 19.88 / 19.16 | 78.54 | 257.92 / 324.36 |
| Personal tax receipts | 152.18 | 218.51 / 221.22 | 138.18 | 237.55 / 238.90 |
| Primary balance | −715.56 | −308.60 / −322.18 | −308.03 | +56.86 / +122.39 |

China raised personal tax on days 37, 217, 397 and 577 from 25.8% to 33.8%. At the final posting the remaining tax headroom after corruption was 37.95 / 38.44 billion per year. China had public export receipts only at both endpoints. Japan first reached primary surplus on day 550 in both campaigns. Its taxes on private exports rose from 35.02 billion to 213.06 / 281.13 billion. Taxes on private imports were nearly flat at 43.52 billion initially and 44.86 / 43.23 billion at the end.

For these two examples, replaying the [market accounting](../modules/sp2/systems/sp2_market_system.py) with recorded quantities, gross imports, ownership and rates reproduced each receipt within one cent. Across all countries, the stored end-of-day inputs did not reconstruct one first posting in each run and four / five final postings. Day 730 saves were used for the last market books. Only the fully reconciled examples are split by source here. Group totals use the actual posted trade line.

## A separate timing discrepancy

In both histories 399 postings across 23 governments had recorded tax receipts differing by more than one cent from a fresh calculation using the current GDP, human development and tax rate. Weighting absolute differences by the elapsed share of a year gave 123.05 / 134.24 million over two years, before corruption. There were **no differences in the persistent subset**.

A traced US continuation on days 366–388 showed one source. On day 367 Norway's [production increase](../modules/sp2/production_increase.py) updated GDP immediately. The stored annual tax estimate lagged by 19.82 million until the [next country iteration](../modules/sp2/systems/sp2_country_economy_system.py) on day 383. The same pattern occurred for two other countries in that trace. The trace does not attribute every residual to that path.

The local SDK 1.5.7 reference distinguishes the two updates. Production investment synchronizes regions and GDP (`sp2_data_control_layer.cpp` 5770–5822, `sp2_country_data_holder.cpp` 66–240). The server sources explicitly reprice personal tax on a rate change and a country iteration (`sp2_data_control_layer.cpp` 1589 and 7712–7720, `sp2_world_behavior.cpp` 1528). This is consistent with a timing difference. Decisions `e8724498` and `6f08b507` should be considered together before classifying that delay as a port defect.

## Verification and scope

The [opt-in observer](../tests/production_primary_budget.py) reads the inputs in the settlement tick before later country updates, captures preliminary choices and final feedback, and reconciles each signed posting after interest. It uses 45 positive intervals per country, each weighted by its actual days divided by 365. Both extra-review variants left all 37 tables and every global value unchanged in each campaign. In both histories one country stayed manual with no orders and 193 countries had explicit management enabled.

Both years were replayed from the retained day-1 and day-365 boundaries. Cash balances for all 194 countries matched each day through day 730. All 17,460 postings matched Block 17 by country, effective minute, elapsed days, opening and closing balances. A fresh installed US start independently reproduced the observer outputs through the first settlement. This evidence covers two histories of one world. It does not establish original executable parity.

The fast suite passed 170 tests. Two full checks each passed 3,670 and failed the N-01 latency assertion at 111.91 and 114.63 ms/day. An isolated run also exceeded the unchanged 100 ms/day threshold at 105.24 ms/day. The timing assertion precedes the replay check, so that comparison was run separately. All 28 day-five table hashes matched. The cause of the timing variation is unresolved.

Run from the SP2 root with the local game installed. The command below starts fresh campaigns and writes temporary JSONL outside the repository.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_primary_budget.py
```
