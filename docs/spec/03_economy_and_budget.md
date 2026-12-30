# Spec 03 — Economy, Resources, Markets, Budget & IMF

## Player policy and settlement

An accepted change to personal income tax immediately reprices annual
receipts as GDP × human development × rate / 4. Multiply approval by
`1 + (old - new) * weight` using rates expressed as fractions and a
weight of 0.5 for a cut or 1.75 for an increase.
Clamp approval to [0, 1] and preserve SDK
single-precision rounding of the shock. No-op requests do not change
approval. A rejected multi-field Apply rolls back all effects. The cash
posting waits for the global budget cycle. See SDK 1.5.7
`sp2_data_control_layer.cpp` lines 1528–1590, 3333–3344 and 7712–7720.

Sovereign interest is the magnitude of negative cash times the SDK
constant `DEBT_INTEREST_RATE` (0.1f widened to double). Recompute it for
each settlement and use the same rate in the player budget, aid basis,
history and fiscal controllers. This rule is supported by
`sp2_constants.h` line 732, `sp2_country_data_holder.cpp` line 536,
`sp2_have_no_debt.cpp` lines 22–34 and `sp2_client_advisor.cpp` line 1048.
The compiled debt getter is unavailable. The central bank policy rate
instead enters the economic health calculation.

## Public commodity orders

At the global market boundary, Free Play recalculates state-sector orders
for active foreign administrations with a matching controller registration
and grant. New Free Play sessions enable management by default, with a manual off option. Preserve the player's orders,
private sectors and countries without a valid grant. A sparse scenario
without the fiscal and resource inputs retains its previous order policy.
Orders use the existing resource table and persist with the world.

Start with annual tax, tourism and IMF receipts including aid. Deduct
current security, military upkeep, diplomacy, the last posted corruption
charge, the ten program costs and interest on debt. Exclude previous
trade revenue and import costs. The SDK resets previous volumes before
the private tax calculation in this pass. Prior exports still contribute
to the separate private buyer capacity.

Offer every public surplus at its full volume and add it to projected
income before reserving any imports. For each public shortfall in SDK
resource order, request at most the remaining positive annual balance.
Set each planned sector's consumption-matching flag to false. Common
markets and the global pass fill these orders subject to the same rank,
capacity and conflict rules. Only actual legal public trades post the
quarter-value receipts and costs. No cash moves on order entry.

SDK 1.5.7 references are `sp2_world_behavior.cpp` lines 2984–3002 and
3093–3132, `sp2_country_data_holder.cpp` lines 41–49,
`sp2_data_control_layer.cpp` lines 7635–7709 and `sp2_constants.h`
lines 363–396. The SDK's adviser state is unavailable in the imported
world. The explicit foreign grant is OpenPower's authority boundary.
The [checks](../history/treasury_and_diplomacy.md#public-sector-trade-orders)
cover planning and settlement separately.

## Market access and available supply

Each active common market clears its side A roster before the world
market sees remaining orders. The same import capacity applies across
all 27 resources in both passes. GDP base times 0.5 plus previous
exports supplies that capacity. A buyer needs positive capacity to
enter a market. Only private legal purchases spend it. A blocked seller
retains its supply and the buyer keeps its capacity for another seller.
Active economic embargoes block A selling to B. War closes both
directions between opposing sides. Pending invitations and suspended
participants have no power to impose a restriction. An arms embargo
does not block commodities.

The server updates production shares on market settlement as well as
explicit supply changes. At load and market settlement it stores
`sp2_market_availability` once per resource. For each active country,
subtract domestic demand and exports from output, clip at zero and
sum in country ID order. Imports do not enter this statistic. The
Resources window displays the global value in millions and the
national market share as a percentage. An explicit production increase
reprices shares immediately. Available supply waits for the next
market. Older checkpoints without this observation show an unknown
value until clearing.

The two picture boxes under `Resources_Window/frmInner/frmResources/frmStockMarket`
form one static illustration. The local importer resolves pictures 724
and 726 together from the player's installation and caches them in the
profile. Missing artwork leaves the picture boxes empty. The numeric
fields remain usable independently of the illustration.

SDK 1.5.7 evidence includes `sp2_world_behavior.cpp` lines 2974–2999
and 3090–3285, `sp2_data_access_layer.cpp` line 706,
`sp2_data_control_layer.cpp` lines 7611–7632 and
`sp2_resources_window.cpp` lines 1215–1218. OpenPower sorts common
markets by treaty ID and breaks rank ties by country ID for replay
stability. The SDK hash iteration order remains unverified. The ledger
conserves matched gross units.
See [the embargo replay](../history/treasury_and_diplomacy.md#commodity-embargo-replay).

### Economic rank and treaty weights

At the scheduled ranking pass before the market, convert GDP and economic
health to REAL32, then multiply in REAL32. Use this score for ranking and
refresh the economic strength of active countries with both observations.
Keep the stored precision of the country table. An inactive country ranks
with zero and retains its last recorded strength. Cold loads and paused
sessions keep the captured values until the next pass.

The same strength feeds variable treaty fees, projections and debt
allocation. Agreements with recorded cost shares retain those shares.
Ranking writes no cash. The existing deterministic ID tie break remains.
SDK 1.5.7 references are `sp2_world_behavior.cpp` line 1938 and
`sp2_data_access_layer.cpp` lines 84–150. OpenPower ranks once per scheduled batch. A day can contain several
batches around a market boundary.

### Import credit and gross deliveries

Before global clearing, recompute demand for all active countries from
controlled population, poverty and human development. Apply the current
government factor once. Leave the program cost basis at the last country
synchronization during this demand pass. The SDK calls `IterateDemand`
before planning orders, including for countries between scheduled turns
(`sp2_world_behavior.cpp` lines 2986–2998 and 3107).

Publish the current shortfall or surplus to `<resource>_import_order` or
`<resource>_export_order` on market opening and after each national supply
synchronization. This includes investment on pause. Private sectors and
public sectors that match consumption use automatic requests. Keep manual
public orders and inactive entries intact. In `Resources_Window`, Desired
can therefore change between markets while Actual still shows the last
fill. See `sp2_country_data_holder.cpp` lines 176–196.

Every successful supplier fill adds the same amount to the seller's
exports and the buyer's gross deliveries (`<resource>_import_gross`).
The buyer's `<resource>_import` holds the credited quantity. Use that
quantity for domestic coverage, the Resources window, political factors
and economic partnership decisions. The country import total sums the
27 credits. Only gross flows affect trade taxes, government purchases,
private economic activity and the private purchasing limit.

For sector rate `s` and national modifier `m`, use `t = float32(s + m)`
and `k = float32(float32(1 + s) + m)` with both inputs rounded to REAL32.
Before each available supplier calculate `prior = credit * k`. Limit
the purchase by the original order minus prior, remaining offered volume
and any applicable private capacity. For a positive fill `q`, replace the
credit with `prior + q * (1 - t)`. Keep quantities in REAL64. Blocked or
empty offers leave the credit untouched. Reuse credit and cumulative gross
deliveries across common markets and the global pass. A sequence of small
fills can leave the credit above the gross volume. SDK 1.5.7
`sp2_world_behavior.cpp` lines 3195–3279 and `sp2_country_data_itf.h`
lines 468–469 and 650–664 specify the operations and field widths.

Combined rates at or above 100% are outside the eight local observations.
OpenPower floors the credit at zero and reduces the open request by gross
fills there. This protects against repeated purchases with a zero or
negative credit. Taxation still uses the submitted combined rate. Verify
the compiled setter before claiming parity at this boundary.

Source saves have no gross import field. Preserve their observed imports
until clearing. Older OpenPower saves may hold gross observations in
`_import` until the next market. Never infer past fills from a current
tax slider. The next clearing creates both observations and checkpoints
carry them together. See the [fixed-order comparisons](../history/treasury_and_diplomacy.md#import-credit-replay).

## IMF pool and the Budget window

At each global wrap the market clears before the IMF assesses need.
For a full Free Play world the benchmark is half of full funding for
each of the ten programs. The sum is 7.5% of current resource demand
under the [funding model](#funding-decisions). The SDK's individual
`OnAverage` getters are unavailable. This is a measured approximation.
The design note at `sp2_world_behavior.cpp` line 1779 describes 25%
as half the required level. The pool still uses actual IMF contributions.

Subtract current tax, trade, tourism and the prior combined IMF receipt
from this benchmark. Clamp negative needs to zero. The prior receipt
is read before replacement, consistent with SDK 1.5.7
`sp2_world_behavior.cpp` lines 3287–3362 and the revenue components in
`sp2_country_data_holder.cpp` lines 523–524. Voluntary cuts, actual
military costs and old aggregate expense totals do not change this
benchmark. Scenarios without demand retain their explicit budget totals.

Only active countries contribute or receive grants. Half of the pool
is apportioned by positive need and half by
`max(0, overall diplomatic relations + 100)` among those countries. Cap each grant
at that country's need. Unassigned funds do not roll forward. Zero
weight leaves the diplomatic half undistributed. The independent
implementation sums in country ID order using double precision and
restores the input row order. This differs from the SDK's rank order
and single-precision diplomatic accumulator.

The server records the IMF allocation separately from economic aid.
The combined receipt enters the budget once. The Budget window and
diplomatic budget checks use the same current corruption charge as
settlement, even between a tax edit and the next wrap. Inspecting a
country changes neither its balance nor its last stored charge.
See the [eight-capture diagnostic](../history/treasury_and_diplomacy.md#current-imf-eligibility).

## Funding decisions

Both a single domestic command and an atomic budget Apply use the same
server handler. The change is the new ratio minus the stored ratio.
Apply a relative shock of `change × 0.25 × weight` to government approval,
clamping each result to [0, 1]. Use the same single-precision multiplier
and approval path as income tax. A duplicate value in the column's
precision has no effect. See SDK 1.5.7 `sp2_data_control_layer.cpp`
lines 1340–1474 and 3333–3344, and `sp2_constants.h` line 811.

| Program | Immediate approval weight | Other immediate effect |
| --- | --- | --- |
| Education, healthcare | 0.5 plus preference for low hierarchy and low male/female rating | None |
| Environment | As above, also favor low uncertainty (1 minus stability) | None |
| Telecom | 0.5 plus preference for high individualism and low hierarchy | None |
| Infrastructure, tourism | 1 | None |
| Government, research | 0 | None |
| IMF | 0 | Add 15 times the change to each active bilateral relation |
| Propaganda | 0 | Subtract 15 times the change from each active bilateral relation |

The preference uses the same `CalculateProbabilityOfAction` response as
politics. Use the exact targets in `budget_effects.py`. The IMF and
propaganda commands affect the observed symmetric pair only. Preserve
the historical modifier and expected relation. Clamp to [−100, 100]
after each program. See `sp2_ehe_constants.h` line 25 and
`sp2_data_access_layer.cpp` lines 781–838. The server processes the ten
programs in `sp2_economic_event_handler.cpp` lines 148–157 order even
if the click order differs. Combined module orders apply tax and policy
interest first. The original budget window submits only program ratios.

Worlds with an activation roster require exactly one observed relation
per active peer for an IMF or propaganda change. Missing or ambiguous
pairs reject the whole Apply. Standalone economies without a roster or
relation table have no diplomatic update. A scenario without approval
has no approval update. Missing required preferences in an approval
model reject the edit. These effects leave cash untouched until the next
settlement. They do not validate the [assumed program cost bases](#discretionary-program-funding-basis).

## Regional production and tourism

New v7 worlds retain `sp2_territories.tourism_income` and the ordered
27-element Float64 list `resource_production`. National supply is the
effective amount stored in each resource's `_export_desired` field.
Preserve the saved regional values and the separately recorded national
cache on import. National data alone cannot reconstruct the distribution
of production in older checkpoints.

On a country's scheduled turn, apply [local population losses](02_demographics_and_infra.md)
first. Let `f` be the elapsed days divided by 365 in single precision.
Compute the annual tourism multiplier from the infrastructure and tourism
funding ratios and government stability. SDK `sp2_world_behavior.cpp`
lines 795–841 uses `0.8 + 0.4 × (0.15 × infrastructure + 0.50 × tourism
+ 0.35 × stability)`. Halve this multiplier while the owner is at war.
For positive income Y, apply `max(0, Y + (Y × multiplier - Y) × f)`.
If Y is zero, start at `multiplier × f / 10` only above one. If the result
exceeds 1% of pre-growth regional production, replace it with 5% of
that production times the tourism funding ratio. This can exceed 1%.

After demand updates, compare prior national supply against current
demand and compare market totals. Either shortfall permits regional
growth on volumes of at least one. The tax, budget, economic health,
partnership, child labour and public-sector modifiers use the existing
resource rules. Apply the growth and minimum of one per eligible region
and resource. Sum in ascending region ID order under matching political
and military ownership. Apply the saved country multiplier once, using
half the current approval under anarchy. Only controlled regions supply
annual tourism revenue. Cash settles at the next budget wrap. Occupied
regions keep their local output. A missing holding cannot silently become
zero supply. See `sp2_world_behavior.cpp` lines 845–893 and 1636–1692,
`sp2_country_data_holder.cpp` lines 80–153 and `tests/test_regional_economy.py`.

## Player investment in production

The increase is an immediate command. It uses the player's selected
resource and the current national gross output. The SDK declares
`IncreaseProductionApproxCost` in `sp2_dcl_interface.h:133` without its
implementation. Free Play uses OpenPower's shared estimate of one year of
additional output, rounded to cents. A 5% order on $100 million costs
$5 million. This assumption needs independent price observations.

The server validates ownership and the quoted gross output, then recomputes
the price. It multiplies the chosen raw volume in every politically owned
region, including occupied ones. Only regions held by the same military
owner contribute to national production. Sum in ascending region order,
then apply the current country production modifier. After a control or
approval change, this value can differ from the last cached national
amount multiplied by the selected factor. Reject the order if effective
output would fail to grow. Missing regional data, invalid quotes and stale
orders leave the treasury and all tables unchanged.

Refresh the investor's demand, automatic requests, total production and
GDP from the updated ledger before returning the receipt. Keep last trade
flows, market availability and the annualized growth observation unchanged.
This synchronization posts no additional tax payment.

All active countries receive updated shares for each recorded sector.
The denominator is one plus the sum of current national production in
country ID order. This substitutes for the SDK's separate market cache.
The debit can deepen debt. No tax, price or trade order is issued implicitly.
See SDK `sp2_economic_event_handler.cpp:165–177` and
`sp2_data_control_layer.cpp:5770–5811`. The command receipt records the
charge. The SDK's separate raw-volume history marker remains outstanding.

## Scheduled indicators

1. Preserve saved economic activity and cached demand at import. Clear
   activity at the market boundary. Legal private exporters add gross
   exports less their trade taxes. Private legal importers subtract gross
   imports. Government and illegal flows do not affect activity. Refresh
   country totals from credited imports and gross exports. See `sp2_world_behavior.cpp` lines
   2974–2999 and 3247–3274.
2. At the country's turn, sum the 27 effective production and demand
   values in resource order. Production is base GDP. GDP is
   `max(0, base GDP + 0.5 * activity)`. Avoid extrapolating absent activity
   from earlier module checkpoints. Use the [regional update](02_demographics_and_infra.md)
   for the next population and service levels.
   Preserve the signed annualized growth observation from the v7 save
   (SDK `sp2_country_data_holder.cpp` lines 2167–2172). On each scheduled
   synchronization, divide the relative change in GDP by elapsed years.
   Keep both GDP values in double precision. Round the relative change,
   year fraction, reciprocal and product to REAL32 as in
   `sp2_world_behavior.cpp` lines 1560, 1633 and 1690–1695. A nonpositive
   previous GDP or interval yields zero. An unscheduled or inactive country
   retains its observation. A legacy save with no observation stays null
   until an eligible refresh. This indicator does not drive national demand.
3. Update human development and tax receipts. Use incoming economic health
   to target inflation at 0.04 × health up to 0.5, then 0.16 × health
   minus 0.06. Current inflation approaches the prior target over a
   120-day period. Imported political and inflation clocks start at the
   capture time. New economic health combines infrastructure (40%),
   the human development factor (35%) and the interest factor (25%).
   At rates up to 2% the interest factor is `1 - 25 * rate`. Above 2%
   it is `(0.2 - rate) / 0.36`. See `sp2_world_behavior.cpp` lines
   746–756, 1688–1728, 2752–2834 and 4216–4249.

See the [eight-capture comparison](../treasury_and_diplomacy.md),
[discretionary program funding basis](#discretionary-program-funding-basis) and
[reproduction steps](../free_play_readiness.md). Most discretionary expense
bases still rely on modeled category weights.

## Sovereign economic failure

On an unpaused scheduled turn, compare annual interest on negative
cash with revenues from exports, IMF receipts, tourism and potential
income tax. Legacy scenarios may supply an explicit debt charge and
trade revenue. Use the higher of GDP and politically held production,
including occupied regions, for potential tax. Require a strict excess.
Only a registered, authorized, active foreign pilot under enabled
management receives the SDK tenfold AI tolerance. A grant alone, a
human player or an unmanaged country uses the ordinary threshold.
Missing or invalid required fiscal inputs block the check.

At failure, resolve the consequences in one rollback boundary. Remove
eligible stacks except design 1 and preserve those unavailable during
deployment or combat, together with their missiles. Clear owned covert
cells and affected production requests without refunds. Reset the
builder's remaining capacity, withdraw aid donor memberships, reduce
regional production and reset the fiscal parameters and cash. Reprice
stored tax receipts immediately to keep the port's ledger consistent.
Only the player country's failure issues an economic game-over result.
A rejected internal operation or exception must leave no partial result.

See SDK 1.5.7 `sp2_world_behavior.cpp` lines 1735–1888,
`sp2_data_control_layer.cpp` lines 2027–2090 and 8395–8424, and
`sp2_unit_productor.cpp` lines 469–495. See [Block 17](../conflict_and_repayment.md)
for the installed tests and evidence limits.

## Discretionary program funding basis

For each discretionary budget line, modeled annual funding equals effective total demand (with the country's government demand multiplier applied once across all 27 resources) multiplied by `0.15`, the category weight from `includes/common_lib/sp2_constants.h`, and the country's slider ratio. The client research display (`sp2_budget_window.cpp`) directly confirms this basis for Research (`0.09`); the remaining nine lines are an inferred model because their `sp2_country_data_itf.h` average-cost getters are absent from SDK 1.5.7.

| Category | Weight | Evidence |
| --- | ---: | --- |
| Healthcare | 0.25 | Inferred from SDK constant + research basis |
| Education | 0.23 | Inferred from SDK constant + research basis |
| Government | 0.14 | Inferred from SDK constant + research basis |
| Environment | 0.10 | Inferred from SDK constant + research basis |
| Research | 0.09 | Verified (`sp2_budget_window.cpp`) |
| Infrastructure | 0.07 | Inferred from SDK constant + research basis |
| Telecommunications | 0.04 | Inferred from SDK constant + research basis |
| IMF | 0.04 | Inferred from SDK constant + research basis |
| Propaganda | 0.03 | Inferred from SDK constant + research basis |
| Tourism | 0.01 | Inferred from SDK constant + research basis |

## Reference and scope

- **SDK Reference**: `GWorldBehavior::Iterate_Production`, `Iterate_Demand`, `ExecuteMarket`, `IterateBudget`, `IterateIMF`, `VerifyEconomicFailure`, `BankruptCountry`.
- **Source Tables**: `RESOURCES` (194 × 244 cols), `RESOURCE_NAME` (27), `COUNTRY` (194 × 86 cols).
- **Market Clearing Order**: Common-market treaties (`ExecuteMarket(treatyID, false, pool)`) before global market (`ExecuteMarket(0, true, pool)`).
- **Dependencies**: Spec 01, Spec 02.
- **Verification**: Resource conservation, budget balance identity (`revenue - expense = delta_treasury`), bankruptcy trigger thresholds.
