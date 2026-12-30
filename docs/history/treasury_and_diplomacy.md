# Treasury, trade and diplomatic fidelity

> Historical record. See the [current overview](../treasury_and_diplomacy.md) for release status.

## Evidence and reproduction

Use the [sequential campaign procedure](../extended_reference.md) with --final. This is a repeat validation on all eight v7 captures through day 344.250055. No later capture was found. The local world adapter stages the GDB using the existing temporary-copy extractor. Only the lower triangle of RELATIONS.tsv supplies historical modifiers. The installation remains read-only. Report directories are disposable and outside source control.

The independent run starts from day zero without reference commands. It compares complete days against capture times and reports fractional lag. The separate replay uses observed endpoint inputs. Direction statistics use aligned pairs, signed movement from a shared baseline and a declared sensitivity threshold of 0.01 relation points. Exact-sign results are also in directions.csv. Neither threshold affects simulation.

## Cash ownership and attribution

The monetary stock is available_money or its legacy alias. The existing simulation systems remain the only writers. sp2.treasury.balance_changes joins opening and closing stocks by unique ID and rejects missing or invalid balances. Wrap one command with trace_event(state, category=..., event=...) to collect signed postings with day, absolute amount and country endpoints. A balanced two-country movement records both endpoints on both legs. Count the debit once for transfer volume. A null counterparty means unknown or external. This optional observer cannot reveal offsetting movements inside a single action. It does not add persistent accounting state.

| Path | Recognition |
|---|---|
| Market, including common-market priority | Annual trade receipts and public import costs at clearing. No immediate reserve transfer |
| IMF | Annual contribution funding and annual receipts settle at the same budget wrap |
| Treasury | Tax, trade, tourism and IMF less fixed charges, ten funded lines and negative-balance interest, multiplied by elapsed days / 365 |
| Research | Annual funding separate from immediate special project starts |
| Production and exchange | Order cost and builder markup, cancellation refund or reversal, training and buyer/seller transfer at command time |
| Other events | Supported covert expenses, scripted wealth effects and other direct balance edits must be observed at the event boundary |
| Treaties | Annual active membership costs plus economic aid sent. Recipients recognize aid in combined IMF revenue at the same wrap. |

## Free Play treaty accounting

The stock v7 import supplies 5,017 country fees totaling 61,569,997,586.26
per year. Keep these values until the corresponding agreement changes.
SDK 1.5.7 `sp2_data_control_layer.cpp` lines 6894–6948 gives the replacement
annual charge of 100 million plus 10 million per enrolled A or B member.
Pending and suspended members count toward the total. Active A, voluntary
active B and pressure members pay shares weighted by economic strength.

For active economic aid treaties, apply the SDK donor ceiling of 1% across
the donor's agreements. Each recipient requests 10% per agreement, capped
at 90% across agreements. Distribute available funds in proportion to need.
See `sp2_world_behavior.cpp` lines 3387–3522. The expense base uses modeled
allocations, security, upkeep, imports, prior corruption and debt interest.
Native intermediate spending estimates are unavailable.

Before the IMF revision the first production wrap at day 16 paid 36,728,939,206.77 in annualized
aid. Recipients matched donors within one cent. Separate IMF pool receipts
were 36,737,208,061.98. The combined revenue and diplomacy columns already
include the respective aid legs. For reconciliation use
`budget_revenue_imf_pool`, `budget_expense_foreign_aid` and
`budget_revenue_foreign_aid`. See `tests/production_treaties.py`.

### Managed five-year checkpoint

With `OPENPOWER_MANAGED_DAYS=1826`, run
`python -m pytest -qs tests/managed_world.py`. For reproducible extraction
use an unused temporary `--basetemp` directory. Read the final
`sp2_countries` and `sp2_fiscal_history` Parquet tables under the managed
slot. The run preserved the player's chosen personal tax and reviewed
193 foreign administrations. Both runs use the same installation and
player choice. The second enables the [bounded tax response](../spec/06_ai_and_events.md#foreign-income-tax-decisions)
and values corruption on current revenue in the pilot ledger.
There is no original five-year save for comparison.

For each of 1,552 ledger rows the posted change is `after - before`.
Recover debt service with `annual_interest("before") * elapsed_days / 365`
using the module's widened single-precision rate. Adding that charge back
isolates primary results. Both runs cover the same final eight settlements
(129⅓ days). Match active countries by ID and verify the final commit
minute and elapsed days per country before comparing them.

| Measure | Earlier policy | Fiscal response |
| --- | ---: | ---: |
| Active countries in debt | 165 / 194 | 165 / 194 |
| Outstanding debt, billions | 16,136.661 | 15,152.573 |
| Aggregate cash, billions | −14,038.644 | −13,056.160 |
| Median cash, billions | −5.278 | −5.207 |
| Primary balance over eight settlements, billions | +115.793 | +233.847 |
| Interest over eight settlements, billions | 552.052 | 520.149 |
| Posted change over eight settlements, billions | −436.259 | −286.301 |
| Countries with a cumulative primary deficit | 108 | 103 |
| Countries with eight consecutive primary deficits | 104 | 101 |
| Countries losing cash after interest | 133 | 131 |

Of the 193 foreign countries, 117 ended with a higher rate than in the
earlier run. Each of these 117 held more cash. Their unweighted mean
approval fell from 59.59% to 53.65%. Across all foreign countries,
142 held more cash and 51 held less. Mean stability moved from 60.06%
to 60.03%. The comparison includes indirect effects of other countries'
decisions. It cannot isolate a tax elasticity.

Three countries left the persistent deficit group and none entered it.
For the remaining 101, annualized allocations alone were 3,355.86 billion
against 2,592.49 billion in total receipts. Interest exceeded all receipts
in 12. Holding every other input fixed, increasing rates to the pilot
ceiling of 40% would cover the current primary shortfall in only 25.
For this diagnostic add `GDP × HDI / 4 × max(0, 0.4 − rate) × (1 − 0.1 × corruption)`
to the pilot's annual balance before interest. This omits future approval,
output and trade effects. Validate the spending base before changing
allocation priorities.

### Matched funding reactions

The next managed run retained the fiscal response and applied the
[immediate effects of funding decisions](../spec/03_economy_and_budget.md#funding-decisions).
Compare the same 194 IDs, settlement dates and 18,721 unordered active
pairs at day 1,826. The mean observed relation increased from 14.077 to
17.178. Of the pairs, 16,375 improved and none declined. Every expected
relation was identical across the two final snapshots. The mean approval
of the 193 managed countries fell from 60.774% to 60.695%.

Both runs completed 11,103 fiscal reviews with no rejections. The new
run accepted 4,865 decisions, two fewer than the earlier run. Both ended
with 165 negative balances and 101 persistent primary deficits. Debt
ended at 15,152.404 billion. Over the final eight settlements, a primary
surplus of 232.358 billion and interest of 520.116 billion gave a net
loss of 287.759 billion. Cumulative primary deficits affected 104 countries
and 131 lost money after interest.

This is a directional bias to investigate. The current pilot can cut
propaganda and cannot raise it. It has no IMF adjustment. SDK 1.5.7
`sp2_ai.cpp` lines 940–948 and 1092–1222 distinguish deficit cuts from
funding out of a surplus and include both lines. Check voluntary funding
against affordability, political preferences and the reserve floor before
expanding the pilot. Changing the diplomatic multiplier to offset this
bias would also change the verified response to player decisions.

### Observed funding changes in the eight v7 saves

Use the [sequential captures](../extended_reference.md) in server time order,
excluding the client country 184. Compare all ten ratios by country across
seven adjacent intervals. Treat absolute changes below 0.000001 as flat.
Of 1,351 country intervals, 211 changed and 192 of these changed at least
eight ratios. This is much broader than the pilot's one-field proposals.
There were 27 increases and 171 cuts in propaganda, affecting 25 and 159
distinct countries respectively. IMF contributions rose in 23 intervals
and fell in 21, affecting 21 and 19 countries respectively. These are
net movements between observations. The saves have no action journal.

SDK 1.5.7 `sp2_ai.cpp` lines 940–1222 gives three testable patterns.
Check for halving all ten ratios first. For regular cuts or increases,
match each changed program to a distinct zero-based rank, applying
`0.10 − 0.005 × rank` for cuts and `0.05 − 0.005 × rank` for increases.
Clamp each result to [0, 1]. Unchanged programs may consume a rank only
if already at that bound. The ranks used must form an unbroken prefix.
There were 178 compatible cuts, 28 compatible increases, four halvings
and one mixed change that matched none of the three. All four halvings
were also checked on lines that started at zero.

To check order independently, sort by ascending preference for cuts,
descending for increases and use the `EBudgetExpenses` enumeration order
for ties. Infrastructure stays neutral. All eight snapshots report zero
active wars. Of the 206 regular changes, the starting ratings and stability
explained 155 complete vectors and closing inputs explained 167. Either
endpoint explained 191. Reversing tie order explained only eight with
either endpoint. The endpoint union is a diagnostic, not prediction
accuracy. The actual decision time, stopping budget, affordability,
wartime priorities and cause of the mixed change remain unverified.

Reproduce the rank and spending comparison in the sibling module with
`python tests/reference_budget_reviews.py` and the engine, modules and
tests on PYTHONPATH. The diagnostic reads eight local peacetime endpoints.
It compares all ten lines after one review from the earlier snapshot,
without using the observed direction or the later snapshot to choose
the action. That full decision matched 123 of the 211 changed vectors.
This includes modeled expenses, the reserve and the tourism guard. The
captures provide no prior eight-settlement ledger, so the recovery rule
cannot run in this diagnostic. Unchanged intervals are excluded from
the match count. No inference about decision frequency follows.

### Ranked reviews and recovery

These three comparisons predate the v7 unit quantity correction. A fresh
run with corrected quantities kept the same 11,731 reviews, 1,267 accepted
actions, 157 countries with negative cash and 66 with an unfunded basic
service. Total debt was 7,641.754 billion and net cash −5,580.908 billion.
The last eight settlements added 534.884 billion after interest.

The [Free Play budget review](../spec/06_ai_and_events.md#ranked-free-play-budgets)
now considers all ten programs. Compare three runs from the same local
installation on day 1,826 with country 1 under player control. The middle
run blocked funding increases whenever cash was negative. The last one
allows limited recovery while paying down debt. The figures for cash and
debt include the player. Political, economic and service measures cover
only the 193 foreign administrations. Each zero counts a country once
per line regardless of duration.

| Measure | Single-field pilot | Ranked | Ranked with recovery |
| --- | ---: | ---: | ---: |
| Total debt, billions | 15,152.404 | 7,521.841 | 7,641.769 |
| Net cash, billions | −13,061.316 | −5,224.828 | −5,580.908 |
| Negative balances | 165 | 145 | 157 |
| Primary deficit at all eight last settlements | 101 | 5 | 5 |
| Annualized program funding, billions | 6,333.170 | 4,097.274 | 4,302.446 |
| Mean approval | 60.69% | 50.20% | 51.59% |
| Mean human development | 0.7040 | 0.6487 | 0.6502 |
| Mean economic health | 0.4752 | 0.4059 | 0.4080 |
| Zero healthcare funding | 0 | 38 | 30 |
| Zero education funding | 0 | 26 | 22 |
| Zero infrastructure funding | 0 | 44 | 41 |

Without recovery, 78 foreign countries had zero funding for at least
one of healthcare, education, infrastructure and telecom. Of these,
32 were in debt yet had eight positive settlements, with both the
lowest annualized surplus and current projection above 5% of receipts.
The final recovery check also requires released capacity and excludes
the debt emergency. With recovery, 66 had at least one zero line.
The day-344.25 reference has 27 such countries excluding country 184.
The managed world had 25 on day 360 excluding country 1. Different dates,
principals and actions preclude a parity claim.

The final run had 982 ranked reviews. Of those, 502 cut spending, 27
applied the debt-service rule, 94 funded from nonnegative cash and 169
restored capacity while in debt. The 792 accepted orders changed 6,034
program lines. A review with no program change could still issue a
monthly non-program order. All ten player ratios remained unchanged.
Compared with the single-field pilot, observed relations rose in 9,018
pairs and fell in 9,682, with 21 unchanged within 0.00000001. Expected
relations matched across all 18,721 pairs. This includes indirect effects.
The loss of development and economic health merits further investigation
before enabling foreign administration by default.

### Restoring unfunded services

During peacetime debt recovery a small allowed increase could repeatedly
fund a higher-ranked program while a basic service remained at zero.
A static review of the earlier day-1,826 ledger found 18 such administrations
eligible to increase funding among 66 with a zero line. In a projection
without wartime or cooldown adjustments, one would have restored any of
its missing services. The new [repayment rule](../spec/06_ai_and_events.md#ranked-free-play-budgets)
retains the ranked step and affordability limits. It changes which
eligible programs receive a constrained increase first.

For each run use the managed five-year command above, country 1 with
a 30% personal tax, the same installed source, and separate temporary
profiles. The control used the prior review order. In the second run
the peacetime recovery pass considered zero lines in the four measured
services first. Count one observation per foreign country and unfunded
service at each of the 17 checkpoints from days 360 to 1,800 inclusive,
90 days apart. A single country can contribute several observations.
The day-1,826 endpoint is separate. Cash, debt and settlement totals
include the player. Service and development measures exclude the player.

| Measure | Control | Recovery with service priority |
| --- | ---: | ---: |
| Countries with a gap at days 360 / 720 / 1,080 / 1,440 / 1,826 | 25 / 54 / 62 / 64 / 66 | 25 / 54 / 54 / 57 / 56 |
| Countries with any observed gap across 17 checkpoints | 87 | 87 |
| Zero funding observations across 17 checkpoints | 1,739 | 1,610 |
| Unfunded lines at day 1,826 | 141 | 122 |
| Healthcare / education / infrastructure / telecom at zero | 30 / 22 / 41 / 48 | 25 / 20 / 36 / 41 |
| Annual cost of the four services, billions | 2,276.418 | 2,276.766 |
| Total debt, billions | 7,641.754 | 7,641.710 |
| Countries with negative cash | 157 | 158 |
| Cash change over the last eight settlements, billions | +534.884 | +534.884 |
| Mean human development | 0.650163 | 0.650188 |
| Mean economic health | 0.408042 | 0.408080 |
| Mean approval | 51.590% | 51.607% |

The ten countries leaving the final zero group were 33, 35, 49, 52,
69, 109, 119, 162, 176 and 192. No new country entered that group.
Country 84 (Iraq) was the only one to cross into negative cash, from
+8.303 million to −7.323 million. Its last eight settlements added
about 1.97 billion in each run. The small mean gains mask mixed
outcomes. Human development rose for 73 countries and fell for 89.
Only two absolute differences exceeded 0.001.

Both runs had 11,731 controller reviews, 982 program reviews, 792 accepted
program orders, 169 of them recovery orders, and 1,267 accepted actions
overall. The changed order affected 6,045 program fields compared with
6,034 in the control. All 24 reload comparisons passed in each run,
including the next day advanced in separate step partitions. Player
tax and ten manual funding ratios stayed fixed. Other countries'
decisions can still affect the player's economic results.

The repeated observations show fewer unfunded lines over time. They
do not measure exact outage durations or establish that funding levels
are adequate. The unchanged count of 87 leaves prevention unresolved.
This is one simulated world and an independently chosen policy.

### Five years with economic partnerships

On 2026-12-21 the [managed run](#managed-five-year-checkpoint) with country
1 under player control reached day 1,826 in 415.05 seconds. The run
included development, public entry and supply-driven economic offers with
[shared annual capacity](../spec/06_ai_and_events.md#annual-capacity-for-partnerships).
It covered 193 managed countries, 11,731 fiscal reviews, 1,242 accepted
changes, zero rejected fiscal actions, 165 elections and 57 economic events.
At all 24 checkpoints the next day matched after reload, including the
player's manual tax and spending settings. This timing includes verification
and file operations on one workstation.

| Observation | Result |
| --- | ---: |
| Active new development agreements | 73 |
| Active new economic partnerships | 15 |
| Countries active in both kinds of new agreement | 12 |
| New economic invitations awaiting the player | 1 |
| Countries in debt, including the player | 156 of 194 |
| Total debt, billions | 7,663.538 |
| Aggregate cash, billions | −5,610.070 |
| Primary balance over eight settlements, billions | +803.985 |
| Interest over eight settlements, billions | 272.272 |
| Cash change over eight settlements, billions | +531.714 |
| Countries with a primary deficit / losing cash after interest | 6 / 31 |
| Mean foreign approval / human development | 51.649% / 0.659915 |
| Foreign countries missing a service at days 360 / 720 / 1,080 / 1,440 / 1,826 | 25 / 54 / 55 / 60 / 62 |
| Foreign countries missing a service at any of 17 quarterly observations | 88 |
| Unfunded lines at day 1,826 across healthcare / education / infrastructure / telecom | 25 / 22 / 40 / 45 |

Use the final managed slot before advancing the restored branch. Select
active countries for the balance totals and exclude country 1 for the
service counts and means. Use the eight-entry ledger calculation above.
In `sp2_treaties`, compare treaty IDs against the imported set and group
new agreements by type and activation. Intersect the active side A sets
of types 6 and 13 to count participants in both. Agreement 163 still
had Guinea active and the player pending. No government answered for
the player. The first observed active economic offer was at the day
900 checkpoint. The annual sample ending on day 365 missed that behavior.

These figures describe one simulation. Earlier runs used different trade,
event and diplomatic rules. They cannot isolate the effect of reserving
dues. A positive aggregate cash change still coexists with unfunded
services and continued losses in individual countries.

### Matched managed runs with current IMF needs

Repeat the [managed checkpoint procedure](#managed-five-year-checkpoint)
with country 1 under player control and all 193 other administrations
enabled. The two runs used the same installation, 30% player income tax,
manual player funding and a 240-minute partial day at checkpoints.
The revised build also reprices corruption for diplomatic decisions.
The comparison captures downstream autonomous decisions and does not
isolate the effect of a single grant.

| Outcome after 1,826 days | Cached need | Current need |
| --- | ---: | ---: |
| Fiscal reviews / accepted changes | 11,731 / 1,242 | 11,729 / 1,210 |
| Active development / economic agreements created | 73 / 15 | 74 / 15 |
| Countries active in both kinds of new agreement | 12 | 14 |
| Countries with debt, including the player | 156 | 152 |
| Total debt, billions | 7,663.538 | 7,648.640 |
| Net cash, billions | −5,610.070 | −5,624.391 |
| Net cash change over the last eight settlements, billions | +531.714 | +529.128 |
| Countries losing cash over the last eight settlements | 31 | 27 |
| Countries with a primary deficit over that interval | 6 | 5 |
| Foreign countries with at least one unfunded service | 62 | 58 |
| Unfunded healthcare / education / infrastructure / telecom | 25 / 22 / 40 / 45 | 26 / 24 / 37 / 38 |
| Countries with gaps at days 360 / 720 / 1,080 / 1,440 | 25 / 54 / 55 / 60 | 26 / 53 / 55 / 56 |
| Foreign countries ever missing a service in 17 observations | 88 | 87 |
| Unfunded service observations | 1,667 | 1,585 |
| Mean foreign approval / human development | 51.649% / 0.659915 | 52.499% / 0.657638 |

Debt counts negative balances only. Net cash also includes positive
balances, so debt can fall while total cash falls. The service test
checks zero funding and cannot measure quality. The revised run took
411.67 seconds and passed 24 next-day comparisons across restore. The
final checkpoint recorded 165 elections, 57 economic events, no
rejected fiscal orders and one unresolved economic offer from Singapore
to the player. No economic decision was made on the player's behalf.

A separate endpoint diagnostic considered the 58 affected countries in
the new run using the fiscal ledger and the same eight-settlement history.
It tested each condition in sequence. Twenty-two had a nonpositive
current balance, 18 remained at or below the reserve, six hit the debt
emergency guard, one lacked a sustained surplus and four failed the
historical reserve check. The remaining seven could reopen eight lines
under a peacetime review ignoring cooldowns. This diagnostic does not
predict the scheduled decision or justify changing the SDK ranking.

### Reopening between annual reviews

The January 2006 checkpoint from the current-need run above contained
seven peacetime administrations that could fund eight zero lines under
the existing repayment constraints. Their full reviews were two to ten
monthly decisions away. This count uses actual field cooldowns and the
saved review counter. The next settlement can change eligibility.

Start both branches from copies of that checkpoint with country 1 under
manual control. Advance 365 days on speed five. One branch limits program
decisions to the annual rotation. The other permits [limited reopening](../spec/06_ai_and_events.md#reopening-between-annual-reviews)
during an idle month. Compare 193 foreign administrations at days 5,
35, …, 365. Count a missing country-service pair once per observation.
Save on day 185, then compare 30 days of 0.6-second steps with six
0.1-second steps per day after restoring on pause. All 28 tables, time,
controllers and fiscal diagnostics matched in both continuations.

| January 2007 | Annual only | With idle months |
| --- | ---: | ---: |
| Full reviews during the year | 194 | 194 |
| Additional reopening orders | 0 | 26 |
| Unfunded observations over 13 samples | 1,645 | 1,439 |
| Countries with an unfunded service at the end | 58 | 49 |
| Unfunded healthcare / education / infrastructure / telecom | 27 / 23 / 36 / 43 | 24 / 18 / 28 / 40 |
| Lines at or below 1% / 5% | 153 / 215 | 148 / 215 |
| Active countries in debt including player | 141 | 141 |
| Outstanding debt in billions | 7,421.245 | 7,423.166 |
| Net cash change in last eight settlements in billions | +608.551 | +607.843 |
| Primary losses / net losses over those settlements | 3 / 21 | 3 / 21 |

Nineteen lines were positive only in the second branch and none changed
in the opposite direction. Their median was 0.3203% of full funding,
with a range of 0.0235% to 2.5%. Earlier action reduced the time spent
at zero while leaving the count at or below 5% unchanged. Both branches
paid down debt, with 1.920 billion less repayment in the second branch.
These thresholds describe the distribution. They do not measure the
quality of services and the simulation does not use them as targets.

To repeat the comparison from the SP2 directory, set
`OPENPOWER_MANAGED_SLOT` to the local managed save directory containing
`meta.json` and `tables` and run
`python -m pytest -qs tests/managed_recovery.py`. The test copies the
slot into two temporary profiles. The exact totals above require the
earlier five-year checkpoint. A newly generated slot has already used
monthly recovery during its first five years.

### Public sector trade orders

On the day-zero installation, 33 of 194 countries had 25 publicly
controlled sectors each. The domestic player kept direct control in
both exercises. Public planning uses the
[market-opening contract](../spec/03_economy_and_budget.md#public-commodity-orders).

For the first exercise set `OPENPOWER_MANAGED_DAYS=35` and use the
[managed checkpoint procedure](#managed-five-year-checkpoint). Compare
the country and resource tables by ID in separate temporary profiles
before and after public planning. The run kept country 1 under manual
control and used four Polars threads. The end-of-run import orders
changed for 25 countries and export orders for 31. No country without
public sectors had an order change. Private participants still encountered
a different supply and demand mix.

| Day 35, billions | Saved public orders | Replanned orders |
| --- | ---: | ---: |
| Annual legal public import expense | 7.266 | 7.298 |
| Annual trade receipts, all countries | 1,335.268 | 1,335.944 |
| Total cash | −5,311.380 | −5,311.331 |

The net cash difference was +49.16 million and the sum of absolute
country differences was 57.38 million. These short-run effects do not
explain the earlier day-344 discrepancy. That comparison uses different
country controls, time horizons and unobserved intervening orders.

For a human player with public sectors, run
`python -m pytest -qs tests/production_public_trade.py`. Country 13
set a manual cereal import order of 12,345,678. After 15 days plus
240 game minutes, save and reload on pause. Run another 18 days with
600 ms calls against six 100 ms calls per day. The first two markets
limited 432 and 430 purchase requests across 32 foreign administrations.
An independent scalar calculation checked the order amounts at each
opening. The player's order survived both, all 27 tables matched daily
and the controller rosters agreed. These checks use the same modeled
budget bases. They establish neither the original executable's sector
costs nor the exact volume filled by each seller.

#### Observed public orders in eight local snapshots

Run `python tests/reference_public_trade.py` from the SP2 checkout with
the engine, module and tests on `PYTHONPATH`. This read-only check
excludes the captured player, country 184. Each count covers only active
foreign countries and sectors marked as state-controlled at that date.
In all eight observations, no such sector had consumption matching
enabled or both positive import and export orders above one cent.

| Absolute game day | Countries | Public sectors | Export order equal to current surplus | Countries buying a later resource after an earlier unmet need |
| ---: | ---: | ---: | ---: | ---: |
| 0.228 | 33 | 825 | 825 | 0 |
| 14.463 | 33 | 825 | 705 | 13 |
| 19.732 | 33 | 825 | 803 | 3 |
| 29.076 | 33 | 825 | 710 | 11 |
| 59.582 | 33 | 825 | 801 | 2 |
| 88.010 | 33 | 825 | 674 | 17 |
| 102.057 | 33 | 825 | 712 | 11 |
| 344.250 | 34 | 826 | 797 | 3 |

Compare the order with positive output minus demand, floored at zero.
Equality includes zero orders and uses a tolerance of 0.01. For purchases,
flag a country when a positive order follows an earlier sector whose
saved request falls short of the observed need, using the same tolerance.
The captures preserve orders alongside later production and demand.
They cannot isolate the amount available at the time of the order,
changes after clearing or the actor that submitted each request.

### Five years with public orders

Repeat the [managed checkpoint procedure](#managed-five-year-checkpoint)
for 1,826 days. The run completed in 412.21 seconds and matched all 24
next-day continuations. The last 28 tables used 12,669,150 bytes by
Polars estimates and the serialized controller registry used 296,670
bytes. Those measures exclude process and rendering overhead.

| Endpoint or count | Early service recovery | With public orders |
| --- | ---: | ---: |
| Fiscal reviews / accepted orders | 11,727 / 1,252 | 11,725 / 1,227 |
| Full reviews / interim reopenings | 982 / 40 | 982 / 38 |
| Active new development / economic agreements | 73 / 16 | 75 / 15 |
| Countries with gaps at days 360 / 720 / 1,080 / 1,440 / 1,826 | 25 / 47 / 49 / 54 / 53 | 25 / 48 / 47 / 49 / 52 |
| Countries affected / unfunded observations at 17 quarterly checks | 87 / 1,465 | 84 / 1,410 |
| Unfunded healthcare / education / infrastructure / telecom | 23 / 23 / 33 / 38 | 22 / 23 / 30 / 36 |
| Lines at or below 1% / 5% | 143 / 212 | 135 / 207 |
| Active countries in debt including the player | 153 | 151 |
| Debt / net cash in billions | 7,655.523 / −5,630.659 | 7,591.869 / −5,564.814 |
| Net cash change over the latest eight settlements in billions | +527.886 | +535.603 |
| Primary losses / net losses over those settlements | 5 / 29 | 4 / 27 |
| Mean foreign approval / human development | 52.523% / 0.657665 | 52.577% / 0.659028 |

Both builds used the same initial country, tax command and source.
The comparison includes subsequent fiscal and treaty decisions. The
newer build recorded 165 elections and 57 economic events. The endpoint
still has 111 unfunded lines across 52 countries. There is no independent
five-year game capture for comparison.

### Block 12 campaign comparison

The [current probe](../capability_verification_matrix.md#block-12-verification) repeats both production runs using the same eight USA observations, from server day 0.228251 to 344.250055. The last filename contains 375. Its timestamp allows 344 complete simulated days. All 194 countries and all 18,721 bilateral pairs matched by ID at every observation. The player made no policy changes. The runs started with identical balances. Reported amounts below are billions, rounded after measurement.

| US treasury movement | Management off | 193 foreign administrations |
| --- | ---: | ---: |
| Observed change, opening to final capture | −687.588 | −687.588 |
| Sum of 21 simulated budget postings | −664.707 | −666.672 |
| Economic events observed at dispatch | +19.059 | +19.042 |
| Sales of used units | 0.000 | +0.114 |
| Simulated change less observed change | +41.940 | +40.072 |
| Signed gap across all countries | −469.103 | +478.907 |
| Sum of absolute gaps across all countries | 580.391 | 602.212 |

The observer records country 184's net balance change around each economic event in the simulated world. Its results are independent of the hypothesis replay below. At the reporting precision, the following four events explain all non-budget movement in the manual run. Four used-unit sales account for the remaining 114 million in the managed run. Countries 102 and 104 each bought two units from lot 8454 at minute 13,289. Countries 116 and 93 bought two more apiece at minutes 14,729 and 268,169. Each sale credited 28.5 million to country 184 and had an offsetting debit. The budget, event and sale totals reconcile simulated net movement to the displayed precision. None of these postings establishes which transactions occurred in the original campaign.

| Simulation minute | Event | Origin country | Management off | 193 foreign administrations |
| ---: | --- | ---: | ---: | ---: |
| 197609 | Economic boom | 91 | +12.056983 | +12.054536 |
| 232169 | Wealth discovery | 184 | +0.100000 | +0.100000 |
| 474089 | Economic depression | 68 | −6.981931 | −6.976506 |
| 495689 | Economic boom | 46 | +13.884179 | +13.863822 |

The balance difference was −2.885 billion with management off and −2.857 billion with it on at the 101-day checkpoint. The largest increase occurred in the following 243 days. The reference lost 506.385 billion over that interval. Fifteen settlements debited 480.619 and 482.527 billion respectively, with other net movements of +19.059 and +19.070 billion. The observed interval has no itemized ledger. The difference between a simulated posting total and the observed change therefore includes unknown original transactions.

Between captures at 19.732 and 29.076 days, neither simulation posted a US budget change. The observed US debit was 5.585 billion. A fresh [controlled event replay](#checking-the-day-19-to-29-cash-loss) reproduced that debit to the cent from both endpoints and identified the same 192 debited countries. The combined country errors were still 77.533 and 65.564 million. No inferred event was inserted into either simulation.

| Endpoint metric | Management off | 193 foreign administrations |
| --- | ---: | ---: |
| Median absolute approval error, fraction | 0.052764 | 0.022234 |
| US signed approval difference, percentage points | +2.4384 | +2.4384 |
| Median absolute bilateral error, points | 1.250030 | 0.827342 |
| Mean absolute bilateral error, points | 1.438708 | 5.054165 |

Management reduced the median bilateral error but increased the mean. The US approval difference persisted in both arms. These comparisons measure the combined effects of autonomous decisions, subsequent events and simulation rules. They cannot identify individual historical commands. The earlier +45.1 billion audit result and the production results below describe earlier runs. Use the table above for the current production comparison.

### Free Play against the eight USA captures

Historical production measurements follow. See the [Block 12 comparison](#block-12-campaign-comparison) for the current run.

With the engine environment and the module, tests and engine roots on
`PYTHONPATH`, run `python -u tests/reference_free_play.py`. This uses
the production session adapter in two temporary profiles. In each run
country 184 is manual. No policy actions are submitted. The second
run enables the other 193 governments. Neither run injects events
inferred from later observations. The two branches include their own
simulated events, market evolution and fiscal policies.

All eight client headers identify the US player. The server series
starts at day 0.228251 and ends at 344.250055 despite the last file's
name. Compare the last complete day since the opening cursor at each
capture. All eight fields match across all 194 countries at import.
For each field divide the sum of absolute country differences by the
sum of absolute original values. A relative error in approval is not
a percentage point change.

The first column compares unchanged day-zero values to the last
capture using the same metric. Its inputs are the `ref_` and `sim_`
columns of `usa_day_375_approx-initial-sp2_countries.parquet` from
the [eight-save timeline](../extended_reference.md).

| Day 344.25 field | Unchanged day zero | Foreign management off | 193 governments |
| --- | ---: | ---: | ---: |
| Population | 1.2209% | 0.3941% | 0.4169% |
| GDP | 7.5282% | 4.7431% | 4.5818% |
| Annual tax revenue | 18.0055% | 2.9651% | 7.2267% |
| Cash stocks | 39.4279% | 13.3023% | 16.0283% |
| Annual trade receipts | 21.9614% | 10.9716% | 10.4951% |
| Resource import total | 23.5057% | 14.3269% | 13.4544% |
| Human development | 6.8609% | 1.1608% | 0.7830% |
| Approval | 21.5273% | 11.3297% | 6.2941% |

| Capture day | Completed days | Managed cash error | Excess net cash, billions | US difference, billions |
| ---: | ---: | ---: | ---: | ---: |
| 0.228 | 0 | 0% | 0 | 0 |
| 14.463 | 14 | 0% | 0 | 0 |
| 19.732 | 19 | 1.4227% | 74.749 | 20.237 |
| 29.076 | 28 | 1.7562% | 92.865 | 25.822 |
| 59.582 | 59 | 4.1886% | 236.430 | 71.662 |
| 88.010 | 87 | 4.1991% | 209.822 | 84.169 |
| 102.057 | 101 | 5.1840% | 291.301 | 109.797 |
| 344.250 | 344 | 16.0283% | 1,335.371 | 493.779 |

In the final capture the US balance was −1,549.602 billion. The two
sessions ended near −1,056.678 and −1,055.823 billion, respectively.
Worldwide the signed differences were +912.573 and +1,335.371 billion.
Absolute differences summed to 1,114.403 and 1,342.775 billion. Earlier
economic fixture runs use a different setup. These production results
are the relevant comparison for Free Play. Unknown player commands,
event timing, AI decisions and incomplete import coverage preclude
assigning the entire gap to any one formula.

#### Checking the day 19 to 29 cash loss

Run `python tests/reference_depression.py` with the same environment.
The budget cursor stayed at day 17.289623 between days 19.73166 and
29.07555. The original debited 192 countries by 18.116857 billion.
The [regional replay](#regional-replay-and-event-attribution) independently
points to a depression in country 114 based on the pattern of production
losses. Apply the existing event once to a disposable copy of each
endpoint, with its own treaty membership and annual revenues.

| Input for event | Partners | Debit total, billions | Sum of absolute country errors, millions | Within one cent, including two unchanged |
| --- | ---: | ---: | ---: | ---: |
| Earlier snapshot | 191 | 18.156126 | 77.533 | 85 of 194 |
| Later snapshot | 191 | 18.142057 | 65.564 | 131 of 194 |

Both estimates identify exactly the 192 debited countries and reproduce
the US loss of 5,585,400,394.95 to the cent. The earlier estimate also
matches country 114's own debit of 439,889,417.01. The residuals may
include changing annual revenues or other transactions. There is no
event log to prove the exact timing or cause. Keep this diagnostic
separate from independent Free Play. Do not schedule an inferred event
or charge a recurring fee to fit this interval.

### Five years with synchronized requests

Repeat the [managed checkpoint procedure](#managed-five-year-checkpoint)
with the opening demand and automatic request updates. The run took
426.29 seconds before [batching](free_play_readiness.md#cost-of-synchronized-resource-orders)
and 417.91 seconds afterwards. Both passed all 24 continuation
comparisons and matched the final checkpoint except for its timestamp.
The previous run took 417.92 seconds on the same machine. These single runs do not
isolate the marginal cost of a refresh. The final tables used 12,711,332
bytes by Polars estimates and the controller registry used 296,834 bytes.

| Measure at day 1,826 | Live strength | Synchronized requests |
| --- | ---: | ---: |
| Fiscal reviews / accepted changes | 11,725 / 1,233 | 11,725 / 1,240 |
| Full reviews / interim reopenings | 982 / 41 | 982 / 42 |
| Active new development / economic partnerships | 73 / 14 | 76 / 15 |
| Elections / economic events | 165 / 57 | 165 / 57 |
| Foreign countries with an unfunded basic service | 49 | 49 |
| Unfunded healthcare / education / infrastructure / telecom | 20 / 22 / 28 / 35 | 20 / 22 / 29 / 33 |
| Lines at or below 1% / 5% of 772 | 134 / 208 | 131 / 206 |
| Active countries in debt including the player | 152 | 149 |
| Debt / net cash in billions | 7,523.131 / −5,615.259 | 7,530.796 / −5,623.567 |
| Net cash change over the final eight settlements in billions | +534.951 | +535.645 |
| Primary losses / net losses over those settlements | 4 / 27 | 4 / 29 |

The same count of affected countries masks changes in individual
programs. At day 1,826 apply the pilot ledger and reserve tests in
sequence to the 49 countries with any unfunded basic service. Twenty-four
had a nonpositive annual balance and 14 more did not clear the current
reserve. Five others were in a debt emergency. Four failed the reserve
test over the last eight settlements. One had no debt and one could
reopen a service while repaying debt under the interim rules. This
snapshot does not predict a decision at the next scheduled review.

#### One more year from the synchronized checkpoint

The earlier debt-only run used the day-1,826 slot and the trial branch of
`tests/managed_recovery.py` for 365 days. Sample ratios after day 5 and
every 30 days thereafter. The additional checkpoint at day 185 matched
all 28 tables and the controller state after 30 days under different
step partitions. The manual player's tax and program ratios stayed intact.

| Sixth-year observation | Result |
| --- | ---: |
| Countries with at least one unfunded basic service at year end | 47 |
| Unfunded lines / lines at or below 5% | 105 / 208 |
| Unfunded observations across 13 checks | 1,357 |
| Interim reopening orders | 10 |
| Worldwide debt, billions | 7,267.754 |

Country 92 reopened education by the first observation and telecom by
day 35. Country 58 had no debt but all four basic service ratios were
zero in every sample. Its cash rose from 165.278 million on day 5 to
392.196 million on day 365. A hypothetical review on the initial snapshot
would have increased research. The actual annual review by day 95 cut
government spending. Previously a government with no debt was ineligible
between annual reviews, even after meeting the reserve requirement.

#### Reopening after debt repayment

Set `OPENPOWER_MANAGED_SLOT` to the synchronized five-year slot and run
`python -m pytest -qs "tests/managed_recovery.py::test_matched_service_recovery[debt_only]"`.
Both paths use the same annual reviews and the same eight-settlement
reserve. Only eligibility in otherwise idle months differs. Each path
matched all 28 tables after the additional restore.

Country 58 reopened infrastructure at 2.672% on day 245. The projected
annual cost of 63.653 million fit within the smaller of the current and
historical surpluses after retaining the reserve. Its three other lines
remained at zero. Across 193 foreign countries the change brought interim
orders from 10 to 11, unfunded observations from 1,357 to 1,352 and
unfunded lines at year end from 105 to 104. No funded line was lost.
The 47 affected countries and the 208 lines at or below 5% were unchanged.
Total debt increased by 40,001 on a base of 7.268 trillion.

Starting again at day zero with the revised policy, 193 governments
completed 1,826 days in 423.75 s. There were 11,725 reviews, 1,242
accepted orders, 44 interim reopenings and 24 continuation checks.
The count at or below 1% fell from 131 to 130. There were still 104
unfunded lines in 49 countries and 206 lines at or below 5%. This
narrow decision change does not establish overall budget balance.

### Five years with import credits and live strength

Repeat the [managed checkpoint procedure](#managed-five-year-checkpoint)
with the same country 1 player, tax action and 193 foreign administrations.
The two successive builds completed in 416.49 and 417.92 seconds. Both
matched at all 24 next-day continuation checks. The second build also
publishes automatic requests at clearing. For the import calculation
see [the independent replay](#import-credit-replay).

| Measure at day 1,826 | Import credits | Plus live strength and requests |
| --- | ---: | ---: |
| Fiscal reviews / accepted changes | 11,725 / 1,230 | 11,725 / 1,233 |
| Active development / economic agreements initiated in play | 79 / 14 | 73 / 14 |
| Elections / economic events | 165 / 57 | 165 / 57 |
| Foreign countries with an unfunded service | 49 | 49 |
| Unfunded healthcare / education / infrastructure / telecom | 21 / 22 / 28 / 35 | 20 / 22 / 28 / 35 |
| Lines at or below 1% / 5% of 772 | 135 / 208 | 134 / 208 |
| Active countries in debt including the player | 152 | 152 |
| Debt / net cash in billions | 7,523.708 / −5,615.935 | 7,523.131 / −5,615.259 |
| Net cash change over the last eight settlements in billions | +534.749 | +534.951 |
| Primary losses / net losses over those settlements | 4 / 28 | 4 / 27 |

The last build recorded 41 interim reopenings. At the endpoint 105 service
lines remained at zero, down from 111 in the earlier public-order run.
The number at or below 5% rose from 207 to 208. A positive aggregate cash
change does not establish recovery in the affected countries.

### Five years with early service recovery

Repeat the [managed checkpoint procedure](#managed-five-year-checkpoint)
from day zero. Keep the player in country 1 and foreign management on
for 193 countries. The new run completed 1,826 days in 414.82 seconds.
All 24 sampled checkpoints matched on the next day with a different
step partition. At the endpoint, 28 tables occupied 12,667,662 bytes
by Polars estimates and the serialized controller registry was 297,009
bytes. The observed process peak working set through day 1,710 was
236.9 MiB. This is a headless measurement from one installation.

| Measure | Previous current-need run | Early recovery |
| --- | ---: | ---: |
| Fiscal reviews / accepted orders | 11,729 / 1,210 | 11,727 / 1,252 |
| Full reviews / interim reopenings | 982 / 0 | 982 / 40 |
| Active new development / economic agreements | 74 / 15 | 73 / 16 |
| Countries with gaps at days 360 / 720 / 1,080 / 1,440 / 1,826 | 26 / 53 / 55 / 56 / 58 | 25 / 47 / 49 / 54 / 53 |
| Affected countries / unfunded observations at 17 quarterly checks | 87 / 1,585 | 87 / 1,465 |
| Unfunded healthcare / education / infrastructure / telecom | 26 / 24 / 37 / 38 | 23 / 23 / 33 / 38 |
| Lines at or below 1% / 5% at the endpoint | 148 / 213 | 143 / 212 |
| Active countries in debt including player | 152 | 153 |
| Debt / net cash in billions | 7,648.640 / −5,624.391 | 7,655.523 / −5,630.659 |
| Net cash change over eight settlements in billions | +529.128 | +527.886 |
| Primary losses / net losses over eight settlements | 5 / 27 | 5 / 29 |
| Mean foreign approval / human development | 52.499% / 0.657638 | 52.523% / 0.657665 |

The revised run recorded 165 elections, 57 economic events and no
rejected fiscal orders. Rates and program ratios for the player matched
their manual settings throughout. The same number of countries experienced
at least one interruption. Nine services were funded only in the new
endpoint, and one only in the previous endpoint. Most restored lines still
received very little. This is a comparison of two successive builds with
different downstream treaty choices. Use the [year-six comparison](#reopening-between-annual-reviews)
to isolate the scheduling change from one identical starting point.

The new five-year slot also passed `tests/managed_recovery.py` in
169.67 seconds. On this separate starting world, the annual-only
continuation ended with 126 zero lines in 55 countries. The monthly
branch reopened 16 more lines, with a median ratio of 0.1373%, and
ended with 110 zero lines in 49 countries. Both had 215 lines at or
below 5%. Debt was 7,430.656 and 7,430.721 billion respectively.
Both 30-day comparisons matched on all 28 tables.

### Five-year comparison after military expense changes

A fresh 1,826-day managed run after the
[roster changes](../spec/05_military_and_covert.md#annual-roster-expenses)
completed in 411.74 seconds. Compare the two final managed saves by table
name, schema and values. All 28 matched the early recovery run above.
All fields in `meta.json` matched apart from `timestamp`, including the
controller registry, game clock, system state and journal. The endpoint
again had 53 countries with a gap in basic services. This comparison
checks stability in the managed scenario. Separate installed-world
orders exercise procurement, training, combat and sale cancellation.

### Voluntary economic aid

Only the original recipients can join B. At least one consenting member
on each side must remain active for a transfer. Proposals in opposite
directions are distinct. The player can offer aid from the treaty editor
or request it from the foreign territory menu. Approval of a command
creates an invitation. It does not grant the other country's consent.

With foreign management enabled, only an authorized foreign controller
may respond to a recorded player invitation. Imported memberships alone
never trigger this path. An eligible recipient accepts a peaceful offer.
For an invited donor the reference is SDK 1.5.7 `sp2_ai.cpp` lines
3171–3233 and `sp2_data_control_layer.cpp` lines 6894–6948 and 8199–8210.
Each recipient must have an economic rank no better than the donor's.
Mean relations must reach 40 less up to 20 points of military pressure.
The projected payment uses 1% of recipient spending divided among the
invited and active donors, capped at 1% of donor spending. A pending
donor has no current membership charge. The affordability ceiling is
1.05 above 20 mean relations, with the SDK lower branch at the boundary.
Missing donor inputs leave the invitation outstanding. Player advisers
stay off and this path never creates foreign proposals.

The projection uses live budget components, current interest and the
module's funding weights. It is an estimate. Actual settlement follows
the existing multi-agreement caps. Pressure uses the observed value of
units and designs. The displayed world share differs from the bilateral
ratio used in the decision.

Run `python -m pytest -qs tests/production_aid.py` with the licensed
opening world. Albania requested aid from Spain and also offered aid to
Spain. Spain rejected the request and accepted the offer. Reloading both
proposals before the response produced identical results and 26 equal
tables at day 16. Annualized aid paid by Albania and received by Spain
matched at 18,938,163.43. A positive donor decision is covered by
fixtures. No opening pair met all three donor tests in the local save.

### Foreign debt assumption evidence

Quick Treaty and New treaty both support this one-time transfer. The globe handler
passes the inspected country first for the inverted menu item. The editor
then swaps the two arguments for this treaty type. Following both calls
puts the player on A as payer and the inspected country on B as recipient.
The ordinary handler requests payment from A for the player on B.
The English menu labels describe the two directions. The exact installed
strings for 100607 and 102307 remain unverified. See SDK 1.5.7
`sp2_background_earth.cpp` lines 3931, 3944, 7991–7995 and 8116–8123 and
`sp2_treaties_detailed_window.cpp` lines 798–808.

In `sp2_data_control_layer.cpp` lines 4109–4157 each payer gains ten
relation points with each indebted recipient. This happens before the
zero-strength exit. With positive aggregate payer strength the server
clears negative balances on B and charges A in proportion to economic
strength. Positive recipient balances stay unchanged. Payers can go
further into debt. The amount displayed is an estimate at the current
balances. Acceptance uses the latest balances. We use double precision
and assign the rounding remainder to the largest payer, breaking ties
by country ID. The next interest projection uses the new balance.

The server waits for all original participants. A refusal or withdrawal
cancels the entire offer. Final consent posts the balances and the
bounded relation changes together and removes the offer. A saved maximum
retired debt ID prevents a stale acceptance from addressing a new offer.
Missing or ambiguous bilateral observations block settlement without
partially paying creditors. This is separate from ongoing aid and fees.
One-time classification follows the transfer and deletion paths in
`sp2_data_control_layer.cpp` lines 4109–4157 and 4264 and the description in
`sp2_treaty.h` lines 226–227. The SDK omits the predicate body. Unanimity
and cancellation on withdrawal are conservative consent rules.

`sp2_ai.cpp` lines 3009–3079 check budget, rank, relations and pressure
for payers. The affordability comparison uses a nonpositive debt share
against a willingness amount based on 1–5% of revenue. This leaves the
effective cutoff uncertain. No positive settlement cap is inferred.
Managed payers reject a deficit or a better-ranked recipient. Average
relations must reach 80 and the minimum must reach −40, each reduced
by up to 20 under pressure. Recipients reject a payer below −80.
Only recorded player invitations reach foreign review when enabled.
See `sp2_constants.h` lines 745 and 759–760.

The isolated Albania/Spain run of `tests/production_debt.py` recorded a
refusal of Albania's request and acceptance of its offer. Albania paid
90,001,353,015.29 to the nearest cent. Spain's balance reached zero and
the other 192 balances stayed unchanged at posting. The uninterrupted
run and a branch restored both before and after posting matched all
27 tables at day 16, with one response per proposal.

For the native probe, use the temporary profile and existing
`tests/native_client_smoke.py` invocation with `OPENPOWER_NATIVE_MOVEMENT_ONLY`,
`OPENPOWER_NATIVE_MENUS_ONLY`, `OPENPOWER_NATIVE_DEBT_ONLY` and
`OPENPOWER_SP2_FOREIGN_MANAGEMENT` all set to `1`. Leave other menu
probe flags unset. The fixture expects the opening Albania/Spain pair
at 1280×720. It checks cancellation, two dispatches, both receipts,
pending membership on opposite sides and the two responses after Resume.

## Regional rerun

Run the [sequential comparison](../extended_reference.md) with `--final`
on the eight local v7 files. The independent branch receives no reference
commands. At day 344.25 the sum of absolute country errors in annual
tourism is 0.569 billion, down from 4.487 billion with frozen opening
receipts. The direction of change matches in 186 of 194 countries.
Annual tourism is 0.515 billion high in aggregate. These are flow errors.
Net cash error increased by 2.577 billion compared with the preceding
fiscal run, reaching +810.274 billion.

### Regional replay and event attribution

Each interval below has fewer than 194 changed country clocks. Replay
one callback per changed clock from the previous capture. Compare all
2,604 territories and 27 raw resource columns by region ID. The counts
below use an absolute tolerance of 0.01 for each individual value.

| End capture | Changed clocks | Tourism values outside tolerance | Raw values outside tolerance, of 70,308 | Sum of absolute raw differences |
| --- | ---: | ---: | ---: | ---: |
| day 15 | 153 | 15 | 64,144 | 455,279,063,052 |
| day 20 | 66 | 333 | 7,552 | 317,137,020 |
| day 30 | 106 | 1,196 | 65,192 | 478,078,692,380 |
| day 100 | 151 | 1,860 | 16,473 | 609,322,118 |

The day-15 replay has 520 ratios of observed to simulated volume rounding
to 0.98 at six decimals, all in country 139. Day 30 has 864 at 0.96,
all in country 114. The respective counts at 0.99 are 62,690 and 62,640.
These signatures are consistent with a stock market crash and an
economic depression. Neither capture establishes the event time.

For a diagnostic only, use the initial political owner in each
`*-replay.parquet`. Find active side-A co-members of the target in active
treaties of types 6, 7 or 15. The union excluding the target has 191
countries at both endpoints of each interval. Multiply the replayed
volume by one minus the single-precision event fraction promoted to
double (0.02 or 0.04 for the target, 0.01 for partners), with a floor of
one on affected values. The sum of absolute differences drops to
377,584,193 and 60,122,024 respectively. There are still 11,250 and
12,493 differences above 0.01. This diagnostic omits event timing,
national supply gates and intermediate changes. It supplies no events
to the independent run, which ends with 65,103 differences above 0.01
and a sum of absolute differences of 1,063,344,275,254 at day 344.25.
See SDK `sp2_world_behavior.cpp` lines 2612–2650 and 4424–4445 and
`sp2_data_control_layer.cpp` lines 4509–4525.

### Treasury reconciliation

The following amounts are billions. Each settlement file contains the
individual credits and debits in the simulation. For each country their
signed sum agrees with its cash movement within 0.01 currency unit.
The first five settlement days were 16.167, 32.333, 48.500, 64.667 and
80.833. These dates differ from the observed budget clock.

| Country ID | Net settlement cash, first five cycles | Tourism credited, first five cycles | Cash error at 19.73 days | Cash error at 344.25 days |
| --- | ---: | ---: | ---: | ---: |
| 184 | −53.609 | 1.910 | +21.410 | +477.408 |
| 89 | −48.179 | 0.083 | +9.359 | +100.281 |
| 37 | −137.157 | 0.358 | +6.176 | −72.421 |
| 68 | −28.652 | 0.404 | +4.242 | +47.728 |
| All 194 | −564.686 | 10.967 | +74.633 | +810.274 |

Sort the `settlement-*.parquet` files by numeric day and group signed
`delta` by country ID and category. Compare `cash` in the corresponding
`sim-*.csv` and reference reports by ID, excluding the aggregate ID 0.
The first five worldwide net postings were −112.050, −112.196, −112.820,
−113.477 and −114.143 billion. Reconciliation measures internal consistency.
The captures omit intervening player and AI transactions.

The isolated country 6 session in `tests/production_economy.py` changes
the tourism slider through the player budget command. Before the first
settlement, zero and full funding yielded annual receipts of 0 and
33,700,000.20 respectively, with equal cash. Full funding left
1,336,064.75 more cash at the first wrap. A checkpoint after 200 ms
resumed paused. Continuation in 100 ms steps matched every table of
the uninterrupted branch advancing in 600 ms calls.

| Final absolute error across countries, billions | Before regional update | With regional update |
| --- | ---: | ---: |
| Cash | 1,067.887 | 1,068.976 |
| Annual income tax | 95.121 | 95.124 |
| GDP | 1,759.506 | 1,758.694 |
| Effective production | 750.847 | 747.837 |
| Annual trade receipts | 112.963 | 112.963 |

## Eight-capture comparison after correcting treaty import

The earlier [fiscal corrections](../spec/03_economy_and_budget.md) refreshed
regional totals, GDP, trade activity, policy feedback and the debt basis.
The independent run starts from the same day-zero state without replaying
human orders. The following are absolute errors summed across 194 countries
in billions at the final observation. Each row uses its own units of stock
or annual flow.

| Quantity | After treaty correction | After fiscal corrections |
| --- | ---: | ---: |
| Cash | 1,260.387 | 1,067.887 |
| Annual income tax | 309.317 | 95.121 |
| GDP | 3,516.002 | 1,759.506 |
| Production | 3,457.108 | 750.847 |
| Annual trade receipts | 146.091 | 112.963 |

Net excess cash at server day 19.73 fell from 91.691 to 74.572 billion.
At day 344.25 the excess fell from 1,155.760 to 807.697 billion. Updating
GDP and taxes alone had increased that excess to 1,257.598 billion. The
later correction included debt service, population, economic health and
inflation, so the improvement cannot be attributed to any one of them.
At day 344.25 the new annual tax shortfall is 54.021 billion. Combined IMF
revenue is 46.877 billion high and diplomacy expenses 44.508 billion high.
The continuing aid agreements below account for part of the divergence.
Neither tax nor aid flows explain the entire cash stock difference.

The explicit production checks include a controlled country-1 tax
edit at 15 days plus 240 minutes. Keep the original rate in one branch
and set it to 45% in another. The edited branch retained 14,454,975.47
more cash after the first wrap. Saving the edit and advancing five 100 ms
steps after restoration yielded the same tables as advancing 500 ms in
one call. This test measures the effect of one policy on one starting
world. It does not establish a generally optimal rate.

### Prior build with treaty corrections only

The independent run of `reference_timeline --final` reached the last
complete day before server day 344.250055. All 194 balances were present.
The model held 1,155.760 billion more cash than the capture, compared
with the historical 1,116.223 billion difference below. The absolute
country errors sum to 1,260.387 billion. This run has a larger residual.
The last annual tax revenue is 273.18 billion below the observed value.
Annual IMF receipts and diplomacy expenses exceed their observed values
by 43.20 and 40.87 billion respectively. Annual flows cannot be added
directly to the stock difference.

At the last capture the reference has 112 agreements. The two type 8
agreements (67, 71) present at day zero are absent. Both remain active
in the independent run. The endpoint has 58.09 billion in saved fees and
the same annual diplomacy expense. The captures give no termination
cause or exact timestamp. No event was scheduled to reproduce the gap.
Across 18,721 bilateral pairs, exact-sign movement agrees for 97.44%.
The median absolute error is 1.245 relation points.

## Historical ledger analysis

The following measurements predate the corrections to v7 terms, geography
and the two aid postings. They describe the earlier build.

Each settlement parquet contains signed category postings and the scheduler's actual rotation timestamp. A separate comparison checks the sum against the committed balance delta to one cent per country. All 21 observed model cycles passed. cash-*.csv contains reference interval changes with capture dates as upper bounds, not invented execution times.

Day 19.73166 to 29.07555 has 192 debits, two unchanged stocks and no credits. Total outflow is 18.117 billion, largest 5.585 billion for ID 184. The last budget clock remained 17.28962. Trade, IMF receipts and the aggregate comparators stayed fixed. Pure domestic redistribution cannot explain the net loss. Debit magnitude correlates with starting annual tax receipts (Pearson .992) but the debit/tax fraction is different across countries. The SDK includes non-budget debits for production, training, events and other commands. The captures do not identify which occurred. Do not impute a levy.

## Commodity embargo replay

The US player starts from the licensed day-zero save without foreign
management. On simulation day 15 the session banks 1,200 minutes before
saving. A US economic embargo against India takes effect immediately,
without posting money. One 100 ms step at speed five completes the next
day and crosses the first market boundary. The four paths are the live
embargo, the restored embargo, the same restored restriction terminated
before the wrap and the control without the new agreement.

| India's modeled values | Control | US embargo |
| --- | ---: | ---: |
| Credited annual imports | 1,461,486,766,545 | 879,392,731,606 |
| Annual trade revenue | 102,811,331,430 | 64,672,470,596 |
| Treasury after settlement | −105,885,292,857 | −107,461,613,882 |

The control and repeal produced identical resource tables. Matched gross
imports and exports balanced across all 27 sectors. The live and restored
branches matched all 27 tables after another day of differently partitioned
advancement. These numbers are from the independent simulation. The
change in cash includes downstream budget effects. The comparison does
not identify a historical payment or an original game's exact response.

Separately, the eight-capture timeline now joins weekly history by both
country IDs. At day 344.25 the independent replay reached −7.563217
trillion in combined treasuries against −8.373720 trillion observed.
The +810.503 billion gap slightly exceeds the previous +810.274 billion.
These endpoints cannot identify a missing transaction.

Run `tests/production_embargo.py` and `tests/test_market_restrictions.py`.
The latter includes 100 generated comparisons against a buyer-first
reference with shuffled rows, different ranks, resource mixes, purchasing
capacity, an embargo and optional hostilities. The reference covers two
sectors and four countries. A targeted case also covers inactive countries
and access restored after peace.

## Import credit replay

Run `python tests/reference_trade_credits.py` using the paths and
environment in [the sequential procedure](../extended_reference.md).
The probe keeps each capture's saved requests, offers, ranks, treaties
and taxes. Both runs derive the same initial capacity from the snapshot.
One uses gross deliveries as the remaining order basis. The other
[revalues import credit per fill](../spec/03_economy_and_budget.md#import-credit-and-gross-deliveries).
Both charge taxes on gross deliveries. This isolates the matching rule
without advancing a world or estimating missing sales from tax receipts.

The table sums absolute differences in billions. Import errors are
per country and commodity. Annual trade receipt errors are per country.

| Captured day | Imports, gross basis | Imports, credit basis | Receipts, gross basis | Receipts, credit basis |
| ---: | ---: | ---: | ---: | ---: |
| 0.228 | 1179.470 | 743.418 | 167.153 | 138.880 |
| 14.463 | 1200.914 | 230.251 | 111.000 | 87.539 |
| 19.732 | 1900.078 | 1578.307 | 220.103 | 191.612 |
| 29.076 | 1239.073 | 449.282 | 133.114 | 105.560 |
| 59.582 | 1797.227 | 1374.575 | 238.194 | 192.481 |
| 88.010 | 1542.824 | 598.613 | 142.166 | 108.367 |
| 102.057 | 1231.414 | 575.894 | 124.281 | 84.674 |
| 344.250 | 1832.472 | 729.039 | 160.889 | 106.506 |

The day-344.25 reference recorded 6,388.005 billion in credited imports
and 5,467.176 billion in exports. Per-fill revaluation produced 6,404.616
and 5,467.958 billion. Gross deliveries balanced exports within one cent
for all 27 commodities in every run. The captures do not contain each
supplier's fills, exact opening purchasing capacity or the order of the
original treaty hash table. Aggregate agreement cannot establish exact
country-level results.

### Independent continuation with import credits

The separate `reference_timeline --final` exercise starts at day zero,
keeps foreign management disabled and simulates to the last complete day
before each capture. Credit revaluation reduced absolute annual receipt
error at days 19.73 and 102.06 from 153.576 and 236.390 billion to
138.764 and 216.030 billion respectively. At day 344.25 that error rose
from 112.997 to 173.867 billion. India and the USA accounted for increases
of 28.39 and 23.48 billion. At the same endpoint, total signed cash error
fell from +808.994 to +790.225 billion and the sum of absolute cash errors
fell from 1,047.640 to 1,029.868 billion. Income tax absolute error rose
from 95.144 to 95.450 billion. These are successive builds before live
economic strength refresh. Changing country rankings, supply, demand,
taxes and external decisions remain confounded.

### Live economic strength and automatic orders

A repeat of the independent run with [live economic strength](../spec/03_economy_and_budget.md#economic-rank-and-treaty-weights)
and refreshed orders gave a day-344.25 signed cash error of +790.225
billion and an absolute cash error of 1,029.863 billion. Absolute trade
receipt and income tax errors remained 173.867 and 95.450 billion to
three decimals. All 194 simulated strength values changed from day zero.
The installed economy test compared each of 22 scheduled batches over
20 days against its own opening GDP and health. Country updates after
ranking can make end-of-day values differ.

At day 344.25 the independent run changed cereal import requests for 129
countries. The corresponding local capture changed 143. The Bahamas
started at 81.348 million, reached 88.330 million in simulation and
88.624 million in the capture. Earlier builds still showed 81.348 million
after clearing. The request measures the shortfall before purchases.
Partial fills, taxes and repeated credits can produce a different Actual
value even with the correct request.

In the day-344.25 independent tables, sort countries by the absolute
difference between simulated and captured `budget_revenue_exports`.
IDs 24, 81 and 184 account for 97.783 billion of the 173.867 billion
error (56.24%). All 5,238 sector rates and 194 global modifiers agree
within 0.000001 at this observation. This cannot establish the rates
or capacity at the time of each fill. Country 184 has 80.51 billion
less healthcare and 49.22 billion less construction on order for export.
For manual public sectors at the observation, count each import or
export order whose absolute change since day zero exceeds 0.01. The
capture has 257 changed imports and 158 changed exports. The run with
foreign management off has zero of each. Check decisions, opening
supply and purchasing capacity separately before tuning tax rates.

### Order timing through day 344

The previous run updated automatic orders only at clearing. Repeat
`reference_timeline --final` with the market demand pass and [country
synchronization](../spec/03_economy_and_budget.md#import-credit-and-gross-deliveries).
For each country and sector under private control or consumption matching,
compare `export_order - import_order` with
`export_desired - import_desired`. The second pair holds national output
and demand. Count a match when the absolute difference is below 0.01.
At day 344.25 the simulated count rose from 3,049 to 4,413 of 4,413.
The local capture has 4,385 of 4,412. At the seven earlier observations
all 4,413 automatic sectors matched within each capture. This measures
order consistency within a world. It cannot establish identical production,
purchasing decisions or trade across worlds.

| Error, billions | At clearing only | With country synchronization and opening demand |
| --- | ---: | ---: |
| Absolute annual trade receipts, day 19.73 | 138.764 | 121.109 |
| Absolute annual trade receipts, day 102.06 | 216.030 | 218.374 |
| Absolute annual trade receipts, day 344.25 | 173.867 | 178.193 |
| Absolute annual income tax, day 344.25 | 95.450 | 96.556 |
| Signed total cash, day 344.25 | +790.225 | +770.765 |
| Sum of absolute cash errors, day 344.25 | 1,029.863 | 1,017.203 |

At the endpoint, IDs 24, 81 and 184 account for 100.756 billion of the
absolute trade receipt error. Sector and national rates still agree
within 0.000001. The eight fixed-order comparisons above gave the same
results after the change. Their inputs are the original captured orders
even if opening demand would generate a new request.

## Trade and IMF

SDK Server/Source/sp2_world_behavior.cpp ExecuteMarket distinguishes gross trades, net credited imports and gross exports. Private legal trade credits the resource tax plus global modifier on gross value. Public trade recognizes one quarter of gross imports as costs and one quarter of exports as receipts. Illegal trades generate no treasury posting. Domestic supply offsets requirements before matching. Common markets use remaining orders before general clearing. The independent market now stores gross matched flows alongside [credited imports](#import-credit-replay). Do not interpret imported credits as matched gross orders.

At day 19.73 public import expense reconstructed from stored volumes matches within one cent. Annual trade receipt absolute error is 198.225 billion with observed volumes and 216.497 billion independently, unchanged. Stored aggregate imports 5865.58 billion exceed exports 4957.77 billion. The simple SDK net-credit adjustment alone cannot explain this direction. Gross transaction records and at-trade rates are missing. The difference of absolute errors is not an additive attribution.

Earlier implementation. SDK IterateIMF rebuilds the annual pool from active contributors. It evaluates needs against ten average expenses, splits the pool between relative need and diplomatic weighting and limits final aid to need. The former model used cached aggregate deficit as a proxy. No verified average-cost getters are available. The 82.921 billion observed annual receipts and 37.418 billion inferred annual contributions are endpoint totals, not a measured funding identity. In the first simulated cycle the prorated contribution was 1.67916 billion and distribution 1.62639 billion. Unassigned capacity does not roll forward. Restoring relation dynamics changes distribution slightly. Day-20 absolute IMF error moves from 71.5948 to 71.5928 billion. Neither trade nor IMF evidence supports a new multiplier.

### Current IMF eligibility

The saved `budget_revenues` and `budget_expenses` stayed identical for
every one of 194 countries across all eight v7 captures. Individual
components changed. The previous grant allocator used these fixed
totals, so a tax edit could not change the funding shortfall. The
[revised estimate](../spec/03_economy_and_budget.md#imf-pool-and-the-budget-window)
uses live receipts and the service benchmark. Actual contributions
and bilateral aid still have separate ledgers.

Run `python -X utf8 tests/reference_imf.py` with the sibling engine,
module and tests on PYTHONPATH. The diagnostic allocates the same
pool under both policies before excluding recipients of active
economic aid agreements. Their saved receipt combines two flows and
cannot identify the IMF grant. Seven captures leave 47 comparable
countries each. The last leaves all 194. These are repeated observations
of the same world. Amounts are annual currency units.

| Capture-based check | Cached totals | Current receipts and service benchmark |
| --- | ---: | ---: |
| Correct positive or zero status, 234 observed positives | 217 / 523 | 498 / 523 |
| Sum of absolute grant errors over those observations, billions | 111.836 | 10.402 |
| Correct positive or zero status on day 344.25 | 119 / 194 | 189 / 194 |
| Day 344.25 sum of absolute grant errors, billions | 29.291 | 4.930 |

The captures provide endpoint inputs, including the latest IMF receipt.
This test cannot recover the precise preceding receipt or benchmark at
distribution time. Correctly identifying eligibility does not prove
the compiled average-cost formula.

A second comparison simulated from day zero with
`python tests/reference_timeline.py <save-directory> --final`.
The following errors include all 194 countries. For each result align
`sim-<capture>.csv` and `<capture>.csv` by ID, excluding the summary
row 0. Subtract observed from simulated values. Sum absolute errors
unless a signed difference is specified. The combined IMF line includes
economic aid, including agreements still active in the simulated world.

| Independent replay, billions | Before | After |
| --- | ---: | ---: |
| Day 19.73 combined IMF error | 36.342 | 10.882 |
| Day 88.01 combined IMF error | 34.711 | 11.688 |
| Day 344.25 combined IMF error | 51.882 | 45.812 |
| Day 344.25 absolute treasury error | 1,069.199 | 1,047.640 |
| Day 344.25 signed treasury difference | +810.503 | +808.994 |
| Day 344.25 median absolute treasury error | 0.218 | 0.189 |

The day 19.73 median treasury error rose from 16.31 to 17.65 million.
The grant comparison does not explain most of the remaining treasury
gap. The endpoint and independent replay answer different questions.

In the production tax replay, changing country 1's personal income
tax to 45% before the first settlement reduced the annual IMF grant
from 183,579,687.94 to 179,743,383.82. Cash after that settlement was
14,290,285.04 higher than in the control. A reload at 240 pending
minutes reproduced all tables.

## Diplomatic correction

The original save contains actual relations. The system skipped convergence entirely because expected_relation was absent. The imported world now uses history from the staged GDB, live government and law inputs, economic ideology, cultural restrictions, border policy, supported treaty memberships and hostility. The system refreshes targets on changed input signatures, restores history cadence and starts elapsed time at the capture. It applies the SDK 3650-day convergence period. See sp2_data_access_layer.cpp LoadRelationTable and CalculateExpectedRelations, and sp2_world_behavior.cpp IterateChangingVariables. Missing historical data is never replaced by fitted targets. Scenarios without modifiers still use explicit targets. The history counter does not reconstruct all past weekly matrices. Pressure events, historical shocks and native autonomous actions cannot be recovered from these captures.

| Day | Frozen MAE | Corrected MAE | Signed mean | Median absolute | p95 | p99 | Maximum | Changed correct | Unchanged correct |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 88 | 1.3470 | .6215 | −.5177 | .2875 | 1.9636 | 2.7717 | 5.3448 | 17507/18651 | 1/70 |
| 344 | 4.5004 | 1.4761 | −1.3887 | 1.3708 | 2.9996 | 5.3778 | 11.7644 | 18130/18711 | 0/10 |

All 18721 pairs match by ID. The frozen baseline has zero correct material directions and all unchanged directions correct. The endpoint replay resets actual relations at the previous capture and holds the observed endpoint target constant using daily compounding. Its MAE is .1766 and 1.0025 respectively over shorter intervals. This is a sensitivity test. Native expected targets and intermediate changes are not serialized here. Pair 56/84 ends at −1.625 versus −13.390 predicted. Its target moves from modeled 13 to 23 with observed inputs. Pair 1/3 ends at 12.862 versus 9.478 despite both reconstructed targets being 55. A target mismatch alone cannot explain both.

## NobleCause treaty correction

The SDK NobleCause pass (sp2_data_access_layer.cpp L3283-3310) scans the whole world once per active Side A member. A member-vs-member pair therefore receives the +1 gain from each of its two members per shared treaty (+2 total), while a member-vs-non-member pair loses −2 once because only the member side is iterated. The model previously credited member pairs once. The corrected modifier mirrors the SDK loop shape. CulturalExchanges keeps +1 per pair because its inner loop starts at the first member. One regression test discriminates the doubled member gain, treaty accumulation and inactive exclusion.

The eight active NobleCause treaties in the captures reach 15,735 of 18,721 pairs. Independent-run results before and after the correction (material threshold 0.01):

| Day | MAE | Signed mean | Median | p95 | p99 | Max | Changed correct | Unchanged correct |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 90 before | .6215 | −.5177 | .2875 | 1.9636 | 2.7717 | 5.3448 | 17507/18651 | 1/70 |
| 90 after | .5993 | −.4849 | .2386 | 1.9205 | 2.6871 | 5.2977 | 17546/18651 | 5/70 |
| 344 before | 1.4761 | −1.3887 | 1.3708 | 2.9996 | 5.3778 | 11.7644 | 18130/18711 | 0/10 |
| 344 after | 1.3692 | −1.2636 | 1.2452 | 2.8385 | 5.1930 | 11.6745 | 18204/18711 | 0/10 |

MAE improved at every capture (.0822→.0793 at day 15 through 1.4761→1.3692 at day 344) and endpoint replay day-344 MAE moved 1.0025→.9345. Day-15 material direction agreement dipped 60 pairs (17058→16998 of 18010) because sub-0.01 movements flip sign classification at the declared tolerance; the SDK loop shape is authoritative and no coefficient was fitted.

## Stationary pairs

Ten pairs stay within 0.01 of their day-0 relation through day 344 (base ≈ history modifier, e.g. −3.0008→−3.0083). All ten move more than the tolerance in the independent run. Their targets are constant across the last interval (zero drift), so the movement is target mismatch, not dynamics. The native expected table refreshes only when the global cycle counter wraps (sp2_world_behavior.cpp L1992) and convergence uses the SDK setter, which refuses inactive countries. For these pairs the native effective expected value sits at the history modifier, which the captured government-type, law and treaty inputs cannot reproduce: nine law comparisons always sum to an odd multiple of 5, and pair 46/101 would need a +35 treaty bonus under the current inputs. The remaining native state behind those expected values (cycle-boundary laws, membership suspensions, discrete events) is not serialized. These pairs stay classified as an attribution limit; no damping or fitted target was introduced.

## Discrete diplomatic event inputs

Byte-level inspection of the serialized GTreaty member sets (side originals, pressure, suspension) across all eight captures establishes which discrete mechanics were natively observable:

| Capture | Day | Treaties | With pressure members | Suspended sets | Inactive side-A originals |
|---:|---:|---:|---:|---:|---:|
| day0 | 0.23 | 114 | 0 | 4 | 4 |
| day15 | 14.46 | 114 | 0 | 4 | 6 |
| day20 | 19.73 | 114 | 0 | 4 | 8 |
| day30 | 29.08 | 114 | 0 | 4 | 9 |
| day60 | 59.58 | 114 | 0 | 4 | 10 |
| day90 | 88.01 | 114 | 0 | 4 | 15 |
| day100 | 102.06 | 114 | 0 | 4 | 15 |
| day375 | 344.25 | 112 | 0 | 5 | 13 |

`IterateLossRelationsFromPressure` penalizes pressure members against non-accepted originals (15/yr) and pending RequestMilitaryPresenceRemoval treaties between their two sides (50/yr). No capture contains a pressure member or a type-16 treaty, so this pass had no observable effect in the reference campaign; it is implemented faithfully (Spec 04) and covered synthetically, with the unobservability documented here. The inactive side-A originals are invited members that never accepted; without pressure members they incurred no native relation loss. Treaty conditions are serialized for 108/114 treaties (research-level 107, military-strength 42, political 30, geographic 20, economic 11, RelationsNotAtWar 8); only the hostility restriction is enforced at runtime, and the condition matrix beyond it remains unimported.

## Approval and financial validation

Approval uses the existing 180-day convergence and separate target calculation. At day 344 target MAE is .04811 with model inputs, .00498 after substituting observed taxes, spending sliders, unemployment and development, and .00352 with all observed inputs. At day 88 these are .01734, .00378 and .00358. Endpoint substitution indicates sensitivity to economic inputs, without proving which policy decisions caused them. Actual approval MAE stays .06301 at day 344. No approval coefficients were changed.

The recovered scheduler and partition model are unchanged. Native and independent last settlement days are 70.7936 and 80.8333 at day 88, then 341.7375 and 339.5 at day 344. Day-344 independent cash error changes from +1116.221 to +1116.223 billion. The residual remains material. Diplomatic improvement does not establish fiscal equivalence. The consent and rollback prerequisites are now implemented and covered by parameterized tests and fault injection (see [Spec 04](../spec/04_politics_and_diplomacy.md), treaty command safety); autonomous diplomacy stays off pending better attribution of discrete changes and the stationary pairs.

## Verification

Ruff passed, 46 fast and 100 collected tests passed. The NobleCause correction and its regression test are included. The consent, succession, duplicate-conflict, rollback fault-injection and pending-state save/load regressions brought the collected suite to 113; the discrete diplomatic event mechanics (pressure loss, government-change deltas, participation restriction, decoder fidelity) bring it to 119, all passing. The eight-capture sequential run and stationary-pair diagnostics above include the NobleCause changes; the before/after discrete-event relation measurement is recorded in [Spec 04](../spec/04_politics_and_diplomacy.md). Diplomacy remains gated: autonomous deployment stays off pending recovery of the discrete-event inputs behind the stationary pairs.

Historical gate evidence before this correction: the synthetic gate passed in 72.01 seconds. World milestones reached 30, 365 and 1826 days in 7.32, 79.33 and 383.97 seconds. Peak working set was 148.4 MB. Diplomacy took 87.53 seconds versus 84.43 previously. The five-year cash stock was −17.3970 trillion. Matched 730-day arms passed in 441.81 seconds. One managed country gained 241.75 million and ten gained 6.163 billion versus controls. Approval costs remained .73 and .69 percentage points. No rejected pilot choices, reserve guard violations or reversals occurred. The endurance and pilot jobs started before the final live-law and war cache invalidation change. Neither intervention occurred in those arms. The final eight-capture run and complete regression include those changes.
