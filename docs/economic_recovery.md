# Free Play · Managed economic recovery

[Block 18](spec/07_roadmap_and_reusability.md#block-18--managed-economic-recovery) follows the [primary deficit audit](primary_budget_audit.md), under Decision `9d79a40e`.

## 18.1 Reference checks

Eight local v7 US saves yielded 1,552 country observations. The last capture was at 344.25 days according to the [simulation clock](treasury_and_diplomacy.md). The [snapshot comparison](../tests/reference_recovery.py) reads the country and resource tables without issuing orders. Reference paths below refer to the local SDK 1.5.7.

- **Funding.** The client research display uses effective demand, a 15% base and the research weight (`sp2_budget_window.cpp` 375–378). The server charges individual program getters (`sp2_world_behavior.cpp` 3544–3555). Their implementations are absent from the interface. The other nine bases and extrapolation of the funding surcharge and inflation curve remain model assumptions. No captured total expense or revenue agreed to one part per million with a complete fresh calculation from the other recorded fields. Captured totals can have a different refresh time. This comparison cannot validate a replacement curve. The [ranked review comparison](../tests/reference_budget_reviews.py) found 211 changed budgets across 1,351 foreign intervals. In 125 cases the complete opening projection matched the closing sliders.
- **Demand.** Sum the 27 effective quantities in resource order. This reproduced the cached national demand exactly in 1,505 observations. Country synchronization refreshes the total, while market opening can refresh quantities independently (`sp2_country_data_holder.cpp` 174–181 and 241–290, `sp2_world_behavior.cpp` 2986–2998). The SDK uses single precision for poverty, development and constants before widening. The port uses doubles. An independent meat calculation differed by at most 1.12 × 10⁻⁷ relative. A separate all-resource precision experiment changed modeled quantities by at most 1.62 × 10⁻⁷ relative and did not consistently improve agreement with the captures. Existing arithmetic was retained.
- **Trade.** Legal public flows book quarter value. Legal private gross imports and exports contribute taxes. The [market](../modules/sp2/systems/sp2_market_system.py) keeps physical credit separate from gross delivery, consistent with `sp2_world_behavior.cpp` 3247–3273. The [public order probe](../tests/reference_public_trade.py) found 825–826 public lines per save with no simultaneous buying and selling. The [credit replay](../tests/reference_trade_credits.py) reconciled gross imports and exports per commodity. Opening capacity, exact fills and timing remain unobserved. Captured receipts are not interchangeable with fresh order-book projections.
- **Tax.** Current GDP × development × personal rate / 4 reproduced 836 stored tax receipts within one part per million. The [traced investment delay](primary_budget_audit.md#a-separate-timing-discrepancy) is consistent with separate synchronization and receipt refreshes. A personal rate edit still reprices immediately. The next country iteration refreshes receipts after investment. The mismatch is insufficient evidence to change those boundaries.

The reference checks establish no independently verified replacement for the underlying settlement formulas. All policy changes below are decisions of the port's optional foreign administrations.

## 18.2 Managed decisions

The [policy](spec/06_ai_and_events.md#coordinating-recovery-between-annual-reviews) uses the latest eight actual settlements across fiscal and resource reviews. It keeps the player manual and adds no persistent counter, subsidy or automatic write-off.

1. **Protect ongoing services.** A ranked cut skips a step that would close a basic service. The annual review retains its ranking and tourism cost checks. An idle peacetime month may cut one non-basic line when eight primary losses persist, cash is negative and even 40% personal tax would leave a primary shortfall. It cannot replace another monthly order. Field waits, emergency handling and the action budget remain in effect.
2. **Use realized trade.** During sustained losses, price tax increases against actual legal private exports and remaining surplus. Unfilled offers cannot justify a tax rise. Preserve the ordinary ceiling on the sector and its effective rate with the national modifier. Hold resource taxes while eight positive net postings and a nonnegative projection support repayment.
3. **Finance production from gains.** After eight net gains, a solvent administration defers investment and tax relief while basic services need reopening. It ranks real import substitution before exports with buyers and skips unaffordable sectors. Investment is capped at a quarter of cash, current annual surplus and the weakest annualized gain, taking the lowest limit. The same server order still checks prices and pays for actual production.

These rules change prospective actions. Only the market can confirm a sale and only actual budget postings service debt. The [focused checks](../tests/test_managed_recovery.py) cover authorization, missing or invalid evidence, political and fiscal waits, war, affordable production tiers, targeted tax orders, closing a live service and competing actions. The [original primary audit](primary_budget_audit.md) supplies the two-year comparison for the earlier policy.

## 18.3 Campaign checks

Run the [two installed scenarios](../tests/production_recovery.py) with local game data from the SP2 root. The tests write daily temporary JSONL, print its location and automatically [verify and summarize it](../tests/recovery_observations.py). They fail on any new closure of a basic service. To repeat the summary alone, use the printed manual country ID and file. The summary checks daily clocks, player authority and posting coverage for the same 194 countries. Each year's saved history must match the last eight settlements in the daily trace per country, including opening balances, closing balances, elapsed days and timestamps. Neither the observations nor the saves are shipped.

```powershell
../OpenPower-Core/.venv/Scripts/python.exe -m pytest -qs tests/production_recovery.py
$env:PYTHONPATH = "modules;tests;.;../OpenPower-Core"
../OpenPower-Core/.venv/Scripts/python.exe tests/recovery_observations.py 184 $usaTrace
../OpenPower-Core/.venv/Scripts/python.exe tests/recovery_observations.py 181 $ukraineTrace
../OpenPower-Core/.venv/Scripts/python.exe tests/reference_recovery.py
```

Each main campaign starts with 186 debtors, 5.089 trillion in total debt, 43.221 trillion GDP and two unfunded basic lines in one country. On days 1, 365, 730, 1,095, 1,460 and 1,825 the campaign saves four hours into the pending day, reloads and compares the two ways of advancing the balance of the day. Controls continue the retained Block 17 campaigns from day 730 using `c550fc6`. For the US control a memory allocation failure after day 1,170 required restarting from the day-1,095 checkpoint. All country balances and fiscal history matched that checkpoint before continuation. On restart, discovery saw two copies of the SP2 manifest and used the requested module list. The imported budget, funding, pilot and resource files matched the archived commit byte for byte after newline normalization. With the archive alone, separate one-day continuations from days 1,095, 1,460 and 1,825 matched all 37 tables, the clock and controller state of the fallback configuration.

**Bankruptcy timing.** In the Ukraine run, country 47 (Democratic Republic of the Congo) failed on day 344 instead of the control's day 586. A second replay from the day-one checkpoint matched every daily balance for all 194 countries through that event. The IMF and aid line dropped from 266.20 million to 206.35 million between the last two reviews. With no trade revenue, eligible receipts at the trigger were 261.84 million against an adjusted debt charge of 264.33 million. Total debt therefore includes the effect of a roughly 26.43 billion write-off. A lower aggregate cannot be read as an equal amount of repayment.

### Five-year outcomes

The two main campaigns completed 1,825 daily steps each with one passive manual seat, 193 managed foreign administrations and no game over. At each of six saves per seat, resumed and uninterrupted clocks, controller data and all tables agreed after the remaining 20 hours (29 tables at day one and 37 at every year end). The US and Ukraine runs respectively recorded 11,452 and 11,439 fiscal reviews, 2,689 and 2,645 accepted resource policy orders and 2,201 and 1,971 paid production increases. No resource order or change to the observed tax and program sliders came from either manual seat. Each trace reconciled 112 settlements × 194 countries, or 21,728 postings.

The following totals include the player. Debt is the sum of negative cash balances in absolute terms. Debt and GDP are in trillions. Loss counts exclude interest. The eight-loss column counts countries in primary deficit at each of the last eight settlements. The last two columns count countries with at least one basic program at zero or below 1% respectively, including zero in the latter measure. These are funding slider values.

| Seat | Year | Debtors | Debt | GDP | Latest loss | Eight losses | Zero | Below 1% |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| US | 1 | 187 | 7.911 | 46.138 | 91 | 82 | 1 | 5 |
| US | 2 | 178 | 9.278 | 51.141 | 41 | 36 | 0 | 13 |
| US | 3 | 165 | 9.654 | 55.010 | 21 | 16 | 0 | 14 |
| US | 4 | 156 | 9.705 | 55.699 | 17 | 10 | 0 | 16 |
| US | 5 | 143 | 9.476 | 59.881 | 10 | 6 | 0 | 16 |
| Ukraine | 1 | 187 | 7.629 | 45.498 | 98 | 87 | 1 | 5 |
| Ukraine | 2 | 181 | 8.266 | 48.759 | 45 | 41 | 0 | 13 |
| Ukraine | 3 | 169 | 8.151 | 50.071 | 23 | 19 | 0 | 14 |
| Ukraine | 4 | 161 | 8.055 | 51.309 | 17 | 10 | 0 | 16 |
| Ukraine | 5 | 156 | 7.667 | 52.259 | 17 | 10 | 0 | 20 |

Afghanistan began with zero healthcare and infrastructure funding. In the US run, these reopened on days 481 and 511 respectively. Both reopened on day 691 in the Ukraine run. No funded basic program fell to zero in either daily trace. During year five, 126 of 156 opening debtors in the US run and 121 of 161 in the Ukraine run improved their cash balance. Of those, 13 and six respectively cleared their debt.

### Comparison with Block 17

Trade and tax report the recorded annual trade and personal tax lines in trillions. HDI is the unweighted mean national human development index. Figures are measured at day 1,825.

| Seat | Block | Debtors | Debt | Eight losses | Failures | Zero lines | Countries below 1% | GDP | Trade | Tax | HDI |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| US | 17 | 142 | 9.655 | 4 | 0 | 62 | 46 | 62.645 | 3.395 | 4.372 | .6010 |
| US | 18 | 143 | 9.476 | 6 | 0 | 0 | 16 | 59.881 | 2.863 | 4.225 | .5943 |
| Ukraine | 17 | 149 | 7.905 | 10 | 1 | 74 | 58 | 55.484 | 4.351 | 3.825 | .5820 |
| Ukraine | 18 | 156 | 7.667 | 10 | 1 | 0 | 20 | 52.259 | 3.725 | 3.664 | .5769 |

- **Services.** The control runs ended with at least one closed basic service in 31 and 37 countries. The new runs had none. A positive allocation still permits very low service levels. The number below 1% rose in both campaigns between years one and five.
- **Debt.** The final debt stock was 1.85% and 3.02% lower than in the respective controls, despite more countries remaining in debt. Excluding the passive player, final debt changed from 7.991 to 7.407 trillion in the US run and from 7.753 to 7.513 trillion in the Ukraine run. Both global totals remained above their opening values. The number of persistent primary deficits fell over time in both versions. Block 18 did not improve this count at year five.
- **Development.** World GDP grew from day one in both runs. It finished 4.41% and 5.81% below the controls, with lower trade receipts, personal tax receipts and average HDI. GDP was lower for 109 and 130 countries respectively. The largest differences were in India and the US. Together those two accounted for a gap of 2.979 and 3.736 trillion, exceeding the global gaps of 2.763 and 3.225 trillion because of offsets elsewhere.

These are two paths from one installed world. The comparison changes several policies together. It cannot assign the growth gap to any one of them. A useful follow-up is to compare the same checkpoints with one policy changed at a time and trace production purchases, actual fills, unsold output and tax receipts in India and the US. A separate check should follow the countries with persistent funding below 1% before establishing any minimum spending rule.

### Verification

The focused run passed 136 tests and the fast suite passed 170. Full verification with `./quality.ps1 -Mode verify` passed 3,685 tests with 116 upstream pyglet deprecation warnings. This includes the unchanged N-01 timing and deterministic replay test. Prior timing variation is recorded in the [earlier audit](primary_budget_audit.md). The two installed five-year cases are separate from that suite. The final automatic summary was exercised on both complete logs. Changing a manual slider record, dropping a country's posting or changing the saved settlement history in memory each caused the verifier to reject the trace.

The final `./quality.ps1 -Mode check` passed formatting, lint, type checks, manifest checks and all three import contracts. Repowise's branch comparison reported no committed differences from main. The working changes were inspected directly.
