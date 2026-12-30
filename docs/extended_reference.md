# Sequential campaign evidence

This review supersedes earlier claims about missing post-cycle saves and inferred day-zero scheduler initialization. There is no exact day365 file. Files labelled 100 and 375 were withheld until after the model and diagnostics were frozen. The latter is the independent long-horizon holdout.

## Reproduction

In PowerShell from OpenPower-SP2, set the following environment and pass the local save directory as the first argument. Omit --final for the investigation subset.

```powershell
$env:PYTHONPATH="tests;modules;../OpenPower-Core"
$env:POLARS_MAX_THREADS="4"
& ../OpenPower-Core/.venv/Scripts/python.exe -m reference_timeline "C:/Program Files (x86)/Steam/steamapps/common/SuperPower 2/MODS/SP2/save" --final
```

### Finding repeated discrepancies

Each run writes `comparison_outcomes.csv` and `comparison_priorities.csv`
next to `metrics.csv`. To rank an earlier run without advancing another world,
run `python -m reference_priorities <timeline-directory>` with the same
environment. This replaces only those two derived CSV files.

For each field and capture, compare the sum of absolute errors across keys
against the error from retaining the day-zero values. A smaller total is
`better`. A larger total is `worse` if the original field moved and `drift`
if the original field stayed fixed. Equal nonzero totals are a `tie`. Two
zero errors mean `unchanged`. Neither comparison can discard missing rows.
A zero-size union, incomplete match, nonfinite error or missing baseline
is `incomplete`. Nonnumeric or absent inputs are `unavailable`.

Rank by the number of worse or drifting observations, then by the earliest
affected capture. Inspect the per-key Parquet files before changing rules.
Repeated discrepancies can reflect cached fields, enum identifiers,
unobserved player actions, different event paths or roundoff. A rank is
a lead for investigation. It carries no cross-field measure of magnitude
and makes no claim about the correctness of a formula. Compare the
[production Free Play sessions](history/treasury_and_diplomacy.md#free-play-against-the-eight-usa-captures)
separately when assessing controller behavior.

### Detailed outputs

Every run creates a separate temporary directory. timeline.json lists actual server days, fractional lag, speed field, cursor and budget timestamps. Independent results compare the last complete deterministic day with the capture, never advance past it. The maximum lag is under one day. metrics.csv contains union coverage, direction including unchanged pairs, signed and absolute sums, median and maximum absolute errors. Initial and previous use a no-change prediction, so reference_delta gives the observed movement. Independent uses day zero and all 13 systems. Per-table Parquet files retain matching and unmatched IDs and numeric inputs. Unsupported types are flagged. Country and category reports are annual currency units with cash as a stock. ID zero aggregates. Comparison uses 2604 owned territories. The older two-save demographic diagnostic also includes the unowned record.

## Native scheduling evidence

The v7 client header identifies country 184. The server clock orders the captures. Country IDs 1–194, monotonic country clocks and cyclic order support continuity, without proving unique campaign identity. The importer locates a unique WorldBehavior prefix using the next signed 16-bit ordinal and the last turn plus the SDK single-precision deadline increment promoted to double. Two double timers intervene before the last budget timestamp, independently checked against country 1. See SDK Server/Source/sp2_world_behavior.cpp 1910–2017 and 4449–4467. This is a validated layout match for these saves, not a generic native checkpoint decoder. Native RNG, news and relationship timers are not restored.

| Server day | Next ID | Native turns since prior | Last budget day | Model budget day | Cash error, billions |
|---:|---:|---:|---:|---:|---:|
| 0.22825 | 5 | 0 | .00772 | .00772 | 0 |
| 14.46327 | 158 | 153 | .00772 | .00772 | 0 |
| 19.73166 | 30 | 66 | 17.28962 | 16.16667 | +89.810 |
| 29.07555 | 136 | 106 | 17.28962 | 16.16667 | +107.927 |
| 59.58233 | 75 | 327 | 52.74540 | 48.50000 | +280.383 |
| 88.00953 | 188 | 307 | 70.79357 | 80.83333 | +269.337 |
| 102.05740 | 145 | 151 | 88.68257 | 97.00000 | +353.971 |

Ordinal progress plus the strict minimum interval rules out an additional rotation in each short interval. Overwritten turn times cannot be replayed. Median spacing moves from about .0928 to .0745 and back to .0928 days across the first three intervals. Saved speed is zero, so assigning speed levels is unsupported. The independent hourly contract still produces 170 turns at the exact day15 minute versus 153 recorded (167 at the last complete day). No timing parameter was fitted.

## Fiscal diagnosis

The first settlement previously charged from zero instead of .00771922. Restoring this time changes 30-day modeled cash from −5186.079 to −5186.033 billion. It does not fix the premature grid wrap. At day20 the cash overestimate increases by about 46 million. The initial modeled annual expense of 5854.861 billion versus 7245.483 remains. Both native aggregate fields are unchanged through day90 despite changing tax, tourism, trade, upkeep and funding inputs. Treat them as cached comparators. The SDK settlement sums individual annual lines and prorates by actual elapsed days. The [category funding basis](spec/03_economy_and_budget.md#discretionary-program-funding-basis) describes supported and inferred funding bases.

From day15 to day20 cash falls 186.683 billion. Treating all of that as the 17.282-day settlement implies −3942.8 billion annual net against −2247.7 using endpoint inputs. This is a diagnostic bound on interpretation, not a recovered formula. Between day20 and day30 another 18.117 billion disappears across 192 changed balances without a new budget time. Upkeep changes for 95 countries and education funding for 16. These observations do not identify individual external commands.

SDK ExecuteMarket credits net imports but computes treasury taxes on gross trades. At day20 recorded imports total 5865.58 billion and exports 4957.77 billion. Treating these as identical gross units is unsupported. With recorded volumes, public import charges reconcile within a cent, while aggregate absolute trade receipt error is 198.225 billion versus 216.497 independently. IMF receipts are 82.921 billion versus a modeled contribution basis of 37.418 billion at that snapshot. The OnAverage getters and inflation adjustments remain opaque. Day20 tax absolute error is 91.000 billion. Dividing the residual among the ten sliders or using observed IMF receipts as a multiplier would confound trade, missing transfers, changed policy and timing.

## Cross-domain limits

By server day 88 the absolute under-15 error totals 1,124,995. Isolated consecutive timestamp replay totals 141, 7733 and 6671 for the first three intervals, using starting rates. It cannot recover overwritten clocks. Mean absolute error is .00195 for infrastructure, .00231 for telecom, .02380 approval, .000385 stability, .00436 corruption, .00129 HDI and .000099 poverty. Across 27 categories production and demand absolute errors total 1024.74 and 176.55 billion. Use resource rows for flows, since several imported country totals are snapshots. Unit quantity comparisons have 9353 common IDs and nine missing reference IDs. All 114 matched treaty activation flags agree, yet relation direction agreement is only about 0.1%. No autonomous diplomatic deployment is justified. Funding ratios are observable, research progress and production queues are not decoded here. Net population changes do not identify gross migration. Changes in controls do not establish the identity of the decision-maker. These snapshots lack event and action journals.

## Holdout and verification

The approximate 375 file actually records day 344.250055, 344.021804 days after baseline. There was no exact one-year capture. The next ordinal was 29, the deadline 344.266858 and last settlement day 341.737471 against modeled 339.5. The number of intervening native rotations is ambiguous. Cash was −8.373720 trillion versus −7.257499 trillion predicted, with 6.418 billion mean absolute country error. Mean absolute approval, stability, corruption and development errors were .063013, .001614, .022309 and .005576. Cohort mean absolute errors were 4264, 6054 and 1396 people per territory. Mean bilateral error reached 4.5004 and direction agreement rounded to zero. Two original treaty IDs and 68 unit IDs were absent from the capture relative to the initial inventory. These are independent measurements with no holdout tuning.

The 94 collected regressions, 46 fast checks, Ruff and five-year synthetic gate passed. Full-world 30, 365 and 1826 day milestones took 6.95, 75.32 and 375.08 seconds. Peak working set reached 147.5 MB. Final cash was −17.397057 trillion. All 21911 turns passed the hourly schedule check. These are stability results only.

The 730-day control and two pilot arms passed in 433.68 seconds. One controller made nine accepted changes and improved cash by 242 million. Ten controllers made 113 accepted changes and improved cash by 6.163 billion. Approval fell by .73 and .69 percentage points respectively relative to controls. No reserve guard breach, rejected choice or reversal was observed. The installation supplied an expanded ENTITY_LIST with 193 identical inertia values of .5. The adapter requires unanimity before exposing shared inertia. No autonomous objectives were added.
