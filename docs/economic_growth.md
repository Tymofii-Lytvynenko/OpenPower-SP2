# Free Play · Economic growth and investment

[Block 19](spec/07_roadmap_and_reusability.md#block-19--economic-growth-and-production-investment) follows the [five-year managed recovery comparison](economic_recovery.md#comparison-with-block-17). Decision `9a067768` covers a managed policy and its verification. The investigation uses local installed data. Saves, market books and daily traces stay outside the repository.

## 19.1 Where GDP diverged

The earlier comparison measured a difference between two runs at the same date. World GDP grew in both. We inspected the retained day-1,095, 1,460 and 1,825 checkpoints and the Block 18 daily order traces. The day-1,825 US and Indian figures below are Block 18 minus Block 17 in billions. Neither country placed a paid production increase in either Block 18 run. The manual player received no AI orders.

| Manual seat | Economy | GDP | Production | Half of current trade activity | Trade receipts |
| --- | --- | ---: | ---: | ---: | ---: |
| US | India | −1,587.27 | −2,206.07 | +618.80 | −217.56 |
| US | US | −1,391.36 | −791.66 | −598.76 | −158.93 |
| Ukraine | India | −1,675.03 | −2,307.38 | +632.35 | −215.53 |
| Ukraine | US | −2,060.83 | −1,555.95 | −513.04 | −394.19 |

[Country synchronization](../modules/sp2/country_indicators.py) adds half of trade activity to production, floored at zero. The [market](../modules/sp2/systems/sp2_market_system.py) can publish newer activity before the next synchronization. In the US rows this leaves residuals of −0.94 and +8.16 billion, respectively, using the contemporaneous fields. Trade receipts include private gross import taxes and export taxes as well as public export revenue. Gross deliveries and credited imports have different meanings.

### India

China and India went to war on day 1,264 in the US run and day 1,555 in the Ukraine run. Peace followed on days 1,430 and 1,672. By day 1,825 all 32 regions still belonged to India politically. Chinese military control persisted in 25 and 14 regions, respectively. The Block 17 controls had three and zero occupied regions. The [territorial control update](../modules/sp2/systems/region_control.py) synchronizes the output of regions that the owner controls.

| Manual seat | Version | Output of all owned regions | Output under own control | National supply |
| --- | ---: | ---: | ---: | ---: |
| US | 17 | 2,474.079 | 2,215.535 | 2,215.535 |
| US | 18 | 2,434.932 | 9.464 | 9.464 |
| Ukraine | 17 | 2,570.958 | 2,570.958 | 2,570.958 |
| Ukraine | 18 | 2,552.157 | 263.580 | 263.580 |

Summing the regional vectors and applying the production modifier reproduces national supply using only regions under the owner's control. This accounts for most of the Indian production difference. The all-region sum measures installed output at that date. It cannot predict the economy after a hypothetical peace with withdrawals. The war and peace rules are unchanged.

### United States

The US held all 70 regions in both comparisons. In the US-seat run the largest output gaps were healthcare (−489 billion) and engineering (−150 billion). Healthcare and construction exports fell by 565 and 418 billion respectively. Closing sector tax rates matched the control. In the Ukraine-seat run, US output gaps included healthcare (−420 billion), fossil fuels (−183 billion) and fruit and vegetables (−147 billion). US healthcare and retail exports fell by 419 and 223 billion. These amounts measure differences in annual output and actual sales.

The [scheduled country pass](../modules/sp2/systems/sp2_country_economy_system.py) allows growth where local demand exceeds output or the world has a shortage. Growth also depends on economic health, taxes, budgets and partnerships. The [oversupply pass](../modules/sp2/systems/market_oversupply.py) can reduce output when global production exceeds demand. A large exporter therefore experiences changes in other countries' demand and output even when the player makes no purchases. Endpoint comparisons alone cannot separate every one of those effects.

### Matched fifth-year replay

The [replay](../tests/investment_replay.py) opens the US-seat Block 18 checkpoint saved four hours into day 1,460 and finishes that day under its original rules. It checks the common opening clock, cash, last eight settlements and complete country resource table. One branch retains the Block 18 selector. A second changes only the sector scan after eight gains to the earlier SDK-style choice, keeping the spending cap. A third uses the Block 19 investment policy. The first branch reproduced all 194 daily balances through day 1,825 and the saved final resource table. All three branches begin after the loss of Indian production in this campaign.

Amounts below are billions. Purchases and costs are cumulative for year five only. The other columns are day-1,825 observations. The trade column is an annual rate.

| Policy from the same opening | Purchases | Cost | Trade receipts | GDP | Debt |
| --- | ---: | ---: | ---: | ---: | ---: |
| Block 18 control | 739 | 199.712 | 2,863.350 | 59,881.351 | 9,476.147 |
| Earlier sector scan only | 721 | 170.738 | 2,839.898 | 59,868.920 | 9,474.935 |
| Block 19 | 726 | 288.653 | 3,019.506 | 59,901.362 | 9,472.776 |

Changing only the sector scan lowered world GDP by 0.021% relative to the control. The complete investment policy increased closing GDP by 0.033%, trade receipts by 5.45% and total investment spending by 44.53%. All three branches ended with 143 debtors and 16 countries below 1% on at least one basic service. The observed differences include responses by other economies. Comparing an annual receipt at one date with a year's investment cost cannot establish realized project payback.

To repeat this comparison from the SP2 root, use the retained US-seat Block 18 daily trace beside its original checkpoint.

```powershell
$env:PYTHONPATH = "modules;tests;.;../OpenPower-Core"
../OpenPower-Core/.venv/Scripts/python.exe tests/investment_replay.py $block18UsTrace
```

## 19.2 Managed investment

The [investment policy](../modules/sp2/investment.py) operates on annual values in the existing game currency. A purchase increases controlled production immediately through the [server handler](../modules/sp2/production_increase.py). Later market clearings decide actual trade and scheduled country updates reprice personal tax. The state never receives a forecast as cash.

A candidate must have positive production, legal trade, actual fills, sufficient demand and a positive estimated fiscal return. For each sector take the largest of 25%, 10%, 5% and 2% that fits both observed demand and the [spending cap](spec/06_ai_and_events.md#investment-selection-on-live-markets). Keep the exact server quote, which costs one year's nominal increment rounded to cents. Rank using estimated annual fiscal gain divided by payback in years. This gives weight to both the scale and the return on the investment. Equal scores retain the resource scan order.

- **Import substitution.** Limit the step to the smallest of domestic shortage, the live purchase order and actual gross imports. Credited imports can differ from physical deliveries.
- **Exports.** Require existing sales, a world shortage and outstanding orders in active, accessible countries. Exclude the seller, wartime opponents and buyers subject to the seller's embargo. Estimate private purchasing room from half of base GDP plus exports less gross private purchases. Public orders require positive capacity to participate and keep their own order limit. Deduct the seller's unsold surplus and limit the step to its demonstrated sales.
- **Affordability.** Keep the 110% coverage test, the cash cap and the extra restrictions following eight positive settlements. No project is selected when no tier qualifies. Resource tax relief remains a separate possible action.

For one fully used unit of extra annual output let `p` be the personal tax rate times human development divided by four, `t` the combined trade tax and `k` the share of receipts retained after the corruption charge. The planner compares the following annual changes to the treasury.

| Operation | Estimated net gain per unit |
| --- | --- |
| Replace private imports | `k × (1.5p − t)` |
| Expand private exports | `k × (p × (1 + 0.5 × (1 − t)) + t)` |
| Replace public imports | `kp + 0.25` |
| Expand public exports | `k × (p + 0.25)` |

Avoiding a public import reduces an expense. Replacing a private import loses a tax receipt. The private estimates include the change in economic activity at the next GDP refresh. Public trade does not enter that component of GDP.

These are marginal estimates under unchanged rates, positive taxable GDP and full utilization. Recorded fills can lag orders. Buyers may face competing sellers or enter a treaty pool, and a later war can disrupt production. The score cannot guarantee realized payback. No minimum service allocation, GDP adjustment or war intervention has been introduced.

## 19.3 Five-year campaigns

Both campaigns ran from the installed world for 1,825 days. The manual US and Ukraine seats each left 193 foreign governments under optional administration. The first-day country, resource and cash records matched the corresponding Block 18 run. No human policy orders were entered. The [campaign runner](../tests/production_recovery.py) checked the price and immediate treasury debit of every accepted production order. The [trace verifier](../tests/recovery_observations.py) independently reconciled the costs, daily clocks, fiscal history, player authority and service closures.

The following observations include the passive player. GDP, debt and annual trade receipts are in trillions. Spending is the cumulative cost of expansion in billions. The last column counts governments with at least one of healthcare, education, infrastructure or telecom below 1% on its funding slider. This threshold helps track very weak services and has no effect on policy.

| Seat | Year | GDP | Debt | Debtors | Trade | Purchases | Spending | Below 1% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| US | 1 | 46.138 | 7.911 | 187 | 2.434 | 104 | 2.405 | 5 |
| US | 2 | 51.137 | 9.278 | 178 | 2.955 | 311 | 28.193 | 12 |
| US | 3 | 55.024 | 9.651 | 165 | 3.110 | 770 | 163.036 | 14 |
| US | 4 | 55.799 | 9.697 | 155 | 3.062 | 1,397 | 492.790 | 17 |
| US | 5 | 60.422 | 9.452 | 146 | 3.543 | 2,159 | 1,116.785 | 16 |
| Ukraine | 1 | 45.498 | 7.628 | 187 | 2.988 | 104 | 2.375 | 5 |
| Ukraine | 2 | 48.757 | 8.266 | 181 | 3.813 | 312 | 30.475 | 13 |
| Ukraine | 3 | 50.096 | 8.148 | 169 | 3.691 | 708 | 178.592 | 14 |
| Ukraine | 4 | 51.408 | 8.048 | 161 | 3.934 | 1,280 | 597.145 | 16 |
| Ukraine | 5 | 52.563 | 7.656 | 153 | 4.390 | 1,951 | 1,493.631 | 20 |

### Comparison with Block 18

Differences below are measured between the two versions at the end of year five. Percentages use the unrounded Block 18 values as denominators.

| Worldwide measure | US seat | Ukraine seat |
| --- | ---: | ---: |
| GDP | +0.90% | +0.58% |
| Annual trade receipts | +23.73% | +17.83% |
| Annual personal tax receipts | +1.17% | +1.32% |
| Gross debt | −0.25% | −0.14% |
| Debtors | 143 → 146 | 156 → 153 |
| Eight consecutive primary losses | 6 → 6 | 10 → 8 |
| Bankruptcies | 0 → 0 | 1 → 1 |
| Countries with an unfunded basic service | 0 → 0 | 0 → 0 |
| Countries below 1% | 16 → 16 | 20 → 20 |
| Countries below 1% at all three final year ends | 11 → 11 | 12 → 13 |

**Distribution.** GDP finished higher in 107 countries in the US run and 69 in the Ukraine run. In the latter, Canada's gain of 322.43 billion exceeded the net world increase of 303.68 billion. In the US run Canada's gain was 252.98 billion out of a net 540.70 billion. Canada paid for 385.29 and 548.82 billion of expansions respectively. Its actual annual dairy exports rose from 25.60 to 248.96 billion and from 25.13 to 395.41 billion. This concentration matters when interpreting higher global receipts.

**Debt and services.** Excluding the passive player, debt rose from 7.407 to 7.413 trillion in the US run and fell from 7.513 to 7.502 trillion in the Ukraine run. The Democratic Republic of the Congo again went bankrupt on day 344 in the Ukraine run. No funded basic service closed. Afghanistan reopened both initially unfunded services on day 481 in the US run. In the Ukraine run healthcare reopened on day 691 and infrastructure on day 721. Two of the 17 countries below 1% in year four exited that group by year five in the US run. All 16 such countries in the Ukraine run remained below 1% and four joined them.

**Remaining uncertainty.** India and the US again made no direct production purchases. Chinese forces controlled 23 and 20 of India's regions at the two endpoints, compared with 25 and 14 in Block 18. India's GDP changed from 6.91 to 13.83 billion and from 203.65 to 25.42 billion. These campaigns follow two paths from one world with different manual seats. The earlier regional losses, concentration of purchases and changes in trading partners limit how far the world totals can be generalized.

### Verification and reproduction

Each campaign verified 21,728 postings, 194 country balances per day and six paused-save boundaries. All tables, clocks and selected controller globals agreed after the remaining 20 hours of each save, including 37 tables at each year end. The US process ran out of memory after day 1,791. Restarting from the day-1,460 save reproduced the opening countries, resources, clock and history, then every field of all 331 overlapping daily records. The original partial trace was preserved separately. The restored run completed the remaining days and passed full trace verification.

Run the installed cases explicitly from the SP2 root with the sibling Python environment. They print temporary trace paths and summaries. To verify a retained trace again, supply the matching manual country ID and path.

```powershell
$env:PYTHONPATH = "modules;tests;.;../OpenPower-Core"
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_recovery.py
../OpenPower-Core/.venv/Scripts/python.exe tests/recovery_observations.py 184 $usTrace
../OpenPower-Core/.venv/Scripts/python.exe tests/recovery_observations.py 181 $ukraineTrace
```

The [focused cases](../tests/test_investment.py) passed alongside the existing resource and recovery checks, 53 tests in all. Four cases use the real market matching, GDP synchronization, tax and corruption functions to compare the forecast with fully utilized public and private investments. The fast suite passed 170 tests. Static checks passed, including formatting, type checking and all three import contracts. The Repowise branch comparisons saw no committed changes relative to main. The working changes were inspected directly.

Full verification with `./quality.ps1 -Mode verify` passed 3,706 tests with 116 upstream pyglet deprecation warnings. This includes the unchanged latency and replay check. The installed campaigns and matched fifth-year branches ran separately.
